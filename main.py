#!/usr/bin/env python3
"""Daily Freebies Tracker —— 追踪羊毛 / 免费活动，避免过期漏领。

零依赖、纯标准库，数据存放在一个 CSV 文件里（默认脚本旁的 freebies.csv，
可用 --file 指定其他路径，方便测试或分开记账）。

旧用法（保持兼容）::

    python3 main.py add "Epic free game" 2026-12-25 "https://store.epicgames.com"
    python3 main.py list
    python3 main.py soon --days 3

扩充用法::

    python3 main.py add "示例咖啡券" 2026-12-25 "https://example.com/coffee" --category 餐饮 --value 15 --cost 0 --region 深圳 --source 示例
    python3 main.py list --status 未领 --sort value
    python3 main.py expired
    python3 main.py claim "示例咖啡券"
    python3 main.py search 咖啡
    python3 main.py stats
    python3 main.py report --days 3
    python3 main.py export json
    python3 main.py import examples/sample.csv

真 0 元口径：总实付（含运费）<= ¥0.01，且不是靠砍一刀 / 助力 /
付费会员才能拿到的活动；实付未知（没填 cost）不算真 0 元。
"""

import argparse
import csv
import json
import os
import re
import sys
import tempfile
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlparse

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

DEFAULT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "freebies.csv")

# CSV 列顺序。旧版只有 name/expires/url/note 四列，读入时自动补齐其余列，
# 下次保存时写出完整表头（旧数据不会丢）。
FIELDS = [
    "name",           # 名称（必填）
    "expires",        # 到期日 YYYY-MM-DD（必填）
    "url",            # 链接
    "category",       # 类别，如 餐饮 / 游戏 / 电商 / 云服务
    "value",          # 价值（元），面值或原价，未知留空
    "cost",           # 总实付（元，含运费），未知留空；真 0 元判定看这一列
    "card_required",  # 是否需绑卡：是 / 否
    "region",         # 地区，如 深圳 / 香港 / 全国 / 线上
    "status",         # 状态：未领 / 已领 / 放弃
    "added",          # 添加日期 YYYY-MM-DD
    "source",         # 来源，如 某 App 活动页 / 朋友转发（不要写邀请码）
    "note",           # 备注
]

STATUS_PENDING = "未领"
STATUS_CLAIMED = "已领"
STATUS_DROPPED = "放弃"
STATUSES = (STATUS_PENDING, STATUS_CLAIMED, STATUS_DROPPED)

# 状态别名：命令行和导入 CSV 时都接受，统一存成中文。
STATUS_ALIASES = {
    "未领": STATUS_PENDING,
    "待领": STATUS_PENDING,
    "pending": STATUS_PENDING,
    "todo": STATUS_PENDING,
    "已领": STATUS_CLAIMED,
    "已领取": STATUS_CLAIMED,
    "claimed": STATUS_CLAIMED,
    "done": STATUS_CLAIMED,
    "放弃": STATUS_DROPPED,
    "已放弃": STATUS_DROPPED,
    "dropped": STATUS_DROPPED,
    "skip": STATUS_DROPPED,
    "skipped": STATUS_DROPPED,
}

CARD_YES = "是"
CARD_NO = "否"
CARD_YES_VALUES = {"是", "需要", "需绑卡", "绑卡", "yes", "y", "true", "1"}
CARD_NO_VALUES = {"否", "不需要", "不需绑卡", "免绑卡", "no", "n", "false", "0", ""}

DEFAULT_CATEGORY = "未分类"

# 出现这些词的活动即使实付 <= 0.01 也不算真 0 元：
# 砍一刀 / 助力要拉人，付费会员要先花钱开通，都不是「白拿」。
FAKE_ZERO_KEYWORDS = (
    "砍一刀",
    "助力",
    "拉人头",
    "付费会员",
    "开通会员",
    "会员专享",
    "付费订阅",
)

# 真 0 元上限：总实付（含运费）<= ¥0.01。
TRUE_ZERO_LIMIT = Decimal("0.01")

# URL 规范化时丢掉的追踪参数（同一活动带不带这些参数都算同一条）。
TRACKING_PARAMS = {
    "spm", "scm", "ref", "ref_src", "fbclid", "gclid", "yclid",
    "mc_cid", "mc_eid", "igshid", "share_token", "from_source",
    "from", "source", "campaign",
}

# 导入 CSV 时接受的中文表头，映射到内部字段名。
HEADER_ALIASES = {
    "名称": "name", "活动": "name", "活动名称": "name",
    "到期": "expires", "到期日": "expires", "截止": "expires", "截止日期": "expires",
    "链接": "url", "网址": "url",
    "类别": "category", "分类": "category",
    "价值": "value", "面值": "value", "原价": "value",
    "实付": "cost", "总实付": "cost", "花费": "cost", "价格": "cost",
    "需绑卡": "card_required", "是否绑卡": "card_required", "绑卡": "card_required",
    "地区": "region", "区域": "region",
    "状态": "status",
    "添加日期": "added", "添加": "added",
    "来源": "source",
    "备注": "note", "说明": "note",
}

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# 基础解析 / 校验
# ---------------------------------------------------------------------------

def parse_date(value, field="日期"):
    """严格解析 YYYY-MM-DD，非法日期（如 2026-02-30）抛 ValueError。"""
    text = str(value).strip()
    if not _DATE_RE.match(text):
        raise ValueError(f"{field}格式应为 YYYY-MM-DD，收到：{value!r}")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{field}不是真实存在的日期：{value!r}") from None


def try_parse_date(value):
    """宽容版日期解析：解析不了返回 None（用于读旧数据时不崩溃）。"""
    try:
        return parse_date(value)
    except (ValueError, AttributeError):
        return None


def parse_money(value, field="金额"):
    """把金额解析成规范字符串（如 '12.50'）；空值返回 ''。

    接受 '¥12.5'、'12.5元'、'1,200' 这类写法；负数 / 非数字抛 ValueError。
    """
    if value is None:
        return ""
    text = str(value).strip().replace(",", "").replace("，", "")
    text = text.replace("¥", "").replace("￥", "").removesuffix("元").strip()
    if text == "":
        return ""
    try:
        amount = Decimal(text)
    except InvalidOperation:
        raise ValueError(f"{field}不是有效数字：{value!r}") from None
    if not amount.is_finite():
        raise ValueError(f"{field}不是有效数字：{value!r}")
    if amount < 0:
        raise ValueError(f"{field}不能为负数：{value!r}")
    return format(amount.quantize(Decimal("0.01")), "f")


def money_value(row, field):
    """取一行里的金额数值（Decimal），没填或填坏了返回 None。"""
    text = str(row.get(field) or "").strip()
    if not text:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def format_money(amount):
    """Decimal / None -> '¥12.50' / '¥?'（未知）。"""
    if amount is None:
        return "¥?"
    return f"¥{amount:.2f}"


def normalize_status(value, strict=False):
    """状态归一化为 未领/已领/放弃；空值默认未领。"""
    text = str(value or "").strip()
    if not text:
        return STATUS_PENDING
    result = STATUS_ALIASES.get(text) or STATUS_ALIASES.get(text.lower())
    if result is None:
        if strict:
            raise ValueError(f"状态应为 {'/'.join(STATUSES)}，收到：{value!r}")
        return STATUS_PENDING
    return result


def normalize_card_required(value, strict=False):
    """需绑卡归一化为 是/否；空值默认否。"""
    if isinstance(value, bool):
        return CARD_YES if value else CARD_NO
    text = str(value or "").strip()
    lowered = text.lower()
    if text in CARD_YES_VALUES or lowered in CARD_YES_VALUES:
        return CARD_YES
    if text in CARD_NO_VALUES or lowered in CARD_NO_VALUES:
        return CARD_NO
    if strict:
        raise ValueError(f"需绑卡应为 是/否，收到：{value!r}")
    return CARD_NO


def normalize_name(name):
    """名称归一化（去重比较用）：去首尾空格、合并内部空白、忽略大小写。"""
    return re.sub(r"\s+", " ", str(name or "").strip()).casefold()


def normalize_url(url):
    """URL 规范化（去重比较用），不改变实际存储的原始链接。

    规则：协议与域名小写、去掉 www.、去掉默认端口、去掉末尾斜杠、
    去掉 #fragment、丢掉 utm_* 等追踪参数、其余参数排序。
    没有协议头的裸域名按 https 处理。
    """
    text = str(url or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = "https://" + text
    parsed = urlparse(text)
    scheme = (parsed.scheme or "https").lower()
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if not host:
        return text.rstrip("/").casefold()
    try:
        host = host.encode("idna").decode("ascii")
    except (UnicodeError, ValueError):
        pass
    port = parsed.port
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        port = None
    path = re.sub(r"/{2,}", "/", unquote(parsed.path or ""))
    if len(path) > 1:
        path = path.rstrip("/")
    if path == "/":
        path = ""
    query_pairs = [
        (key, val)
        for key, val in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in TRACKING_PARAMS
    ]
    query_pairs.sort(key=lambda pair: (pair[0], pair[1]))
    query = urlencode(query_pairs, quote_via=quote)
    result = f"{scheme}://{host}"
    if port:
        result += f":{port}"
    result += quote(path, safe="/:@&=%+$,;-_.!~*'()")
    if query:
        result += "?" + query
    return result


# ---------------------------------------------------------------------------
# 行的归一化 / 读写
# ---------------------------------------------------------------------------

def normalize_row(raw, strict=False, fill_added=None):
    """把任意来源的一行（旧 CSV / 新 CSV / 命令行参数）补齐成完整字段。

    strict=True 时（add / import）名称、到期日、金额、状态、绑卡有问题就抛
    ValueError；strict=False 时（读已有数据文件）尽量容错，坏值降级为默认值，
    保证旧文件永远能打开。
    fill_added 给定日期时，added 为空就填它（add 命令用今天）。
    """
    raw = raw or {}
    row = {field: str(raw.get(field) or "").strip() for field in FIELDS}
    if strict and not row["name"]:
        raise ValueError("名称不能为空")
    if strict:
        row["expires"] = parse_date(row["expires"], "到期日").isoformat()
        if row["added"]:
            row["added"] = parse_date(row["added"], "添加日期").isoformat()
        row["value"] = parse_money(row["value"], "价值")
        row["cost"] = parse_money(row["cost"], "总实付")
    else:
        for field in ("value", "cost"):
            try:
                row[field] = parse_money(row[field], field)
            except ValueError:
                row[field] = ""
    if not row["added"] and fill_added is not None:
        row["added"] = fill_added.isoformat()
    if not row["category"]:
        row["category"] = DEFAULT_CATEGORY
    row["status"] = normalize_status(row["status"], strict=strict)
    row["card_required"] = normalize_card_required(row["card_required"], strict=strict)
    if strict and row["url"] and any(ch.isspace() for ch in row["url"]):
        raise ValueError(f"链接不能含空格：{row['url']!r}")
    return row


def load_rows(path):
    """读取数据文件；文件不存在返回空列表。旧版四列 CSV 自动补列。"""
    if not os.path.exists(path):
        return []
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        for raw in reader:
            if raw is None:
                continue
            mapped = {}
            for key, val in raw.items():
                if key is None:
                    continue
                field = HEADER_ALIASES.get(key.strip(), key.strip())
                if field in FIELDS:
                    mapped[field] = val
            if not any(str(v or "").strip() for v in mapped.values()):
                continue
            rows.append(normalize_row(mapped, strict=False))
    return rows


def save_rows(path, rows):
    """写回数据文件（完整表头）。先写临时文件再原子替换，避免写一半损坏。"""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=directory, suffix=".tmp", prefix=".freebies-")
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            for row in rows:
                writer.writerow({field: row.get(field, "") for field in FIELDS})
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# 去重
# ---------------------------------------------------------------------------

def duplicate_reason(new_row, existing_row):
    """new_row 与 existing_row 重复时返回原因字符串，否则返回 None。

    判定：规范化 URL 相同即重复（同一链接 = 同一活动，带 utm 参数也算，
    名称+URL 相同自然也包含在内）；没有 URL 时退回「名称 + 到期日」判重。
    """
    new_url = normalize_url(new_row.get("url"))
    old_url = normalize_url(existing_row.get("url"))
    if new_url and old_url and new_url == old_url:
        if normalize_name(new_row.get("name")) == normalize_name(existing_row.get("name")):
            return "名称+URL 已存在"
        return "URL 已存在（规范化后相同）"
    if not new_url and not old_url:
        same_name = normalize_name(new_row.get("name")) == normalize_name(existing_row.get("name"))
        if same_name and new_row.get("expires") == existing_row.get("expires"):
            return "名称+到期日 已存在（无链接）"
    return None


def find_duplicate(rows, new_row):
    """在 rows 里找与 new_row 重复的第一行，返回 (行, 原因) 或 (None, None)。"""
    for row in rows:
        reason = duplicate_reason(new_row, row)
        if reason:
            return row, reason
    return None, None


def add_offer(rows, new_row, force=False):
    """把 new_row 加入 rows。返回 (是否加入, 说明)。force=True 跳过去重。"""
    if not force:
        existing, reason = find_duplicate(rows, new_row)
        if existing is not None:
            return False, f"已在追踪，跳过（{reason}）：{existing['name']}"
    rows.append(new_row)
    return True, f"已添加：{new_row['name']}（到期 {new_row['expires']}）"


# ---------------------------------------------------------------------------
# 状态判定 / 筛选 / 排序 / 搜索
# ---------------------------------------------------------------------------

def row_expiry(row):
    return try_parse_date(row.get("expires"))


def is_expired(row, today):
    expiry = row_expiry(row)
    return expiry is not None and expiry < today


def days_left(row, today):
    """距到期还有几天（今天到期=0，已过期为负数）；日期坏了返回 None。"""
    expiry = row_expiry(row)
    if expiry is None:
        return None
    return (expiry - today).days


def is_true_zero(row):
    """真 0 元判定：总实付（含运费）已知且 <= ¥0.01，且非砍一刀/付费会员类。

    实付没填（未知）不算；名称/备注/来源/类别里出现砍一刀、助力、
    付费会员等关键词也不算——那类活动要拉人或先花钱，不是白拿。
    """
    cost = money_value(row, "cost")
    if cost is None or cost > TRUE_ZERO_LIMIT:
        return False
    haystack = " ".join(
        str(row.get(field) or "") for field in ("name", "note", "source", "category")
    )
    return not any(keyword in haystack for keyword in FAKE_ZERO_KEYWORDS)


def is_active(row, today):
    """未领且未过期：还来得及领的活动。"""
    return row.get("status") == STATUS_PENDING and not is_expired(row, today)


def filter_rows(rows, category=None, status=None, region=None, true_zero_only=False):
    result = list(rows)
    if category:
        result = [r for r in result if r.get("category") == category]
    if status:
        wanted = normalize_status(status, strict=True)
        result = [r for r in result if r.get("status") == wanted]
    if region:
        result = [r for r in result if r.get("region") == region]
    if true_zero_only:
        result = [r for r in result if is_true_zero(r)]
    return result


def sort_rows(rows, sort="expiry"):
    """expiry：到期日升序（坏日期排最后）；value：价值降序；added：添加日降序。"""
    if sort == "value":
        return sorted(
            rows,
            key=lambda r: (
                -(money_value(r, "value") or Decimal("0")),
                row_expiry(r) or date.max,
                r.get("name", ""),
            ),
        )
    if sort == "added":
        return sorted(
            rows,
            key=lambda r: (try_parse_date(r.get("added")) or date.min, r.get("name", "")),
            reverse=True,
        )
    return sorted(rows, key=lambda r: (row_expiry(r) or date.max, r.get("name", "")))


def search_rows(rows, keyword):
    """在名称/链接/类别/地区/来源/备注里做不区分大小写的子串搜索。"""
    needle = str(keyword).strip().casefold()
    if not needle:
        return list(rows)
    fields = ("name", "url", "category", "region", "source", "note")
    return [
        row for row in rows
        if any(needle in str(row.get(field) or "").casefold() for field in fields)
    ]


def find_matches(rows, identifier, url=None):
    """按名称（精确优先，其次子串）或链接找行，返回匹配行列表。"""
    ident = str(identifier).strip()
    if url:
        wanted = normalize_url(url)
        return [r for r in rows if normalize_url(r.get("url")) == wanted]
    exact = [r for r in rows if normalize_name(r.get("name")) == normalize_name(ident)]
    if exact:
        return exact
    by_url = [r for r in rows if normalize_url(r.get("url")) == normalize_url(ident)]
    if by_url and ("://" in ident or "." in ident):
        return by_url
    needle = ident.casefold()
    return [r for r in rows if needle in str(r.get("name") or "").casefold()]


def resolve_one(rows, identifier, url=None):
    """找到唯一一行并返回它；找不到或不唯一时抛 LookupError 并说明候选。"""
    matches = find_matches(rows, identifier, url=url)
    if not matches:
        raise LookupError(f"没找到匹配「{identifier}」的记录")
    if len(matches) > 1:
        names = "；".join(f"{r['name']}（到期 {r['expires']}）" for r in matches)
        raise LookupError(f"「{identifier}」匹配到多条，请写全名称或加 --url：{names}")
    return matches[0]


# ---------------------------------------------------------------------------
# 展示
# ---------------------------------------------------------------------------

def row_tags(row, today):
    tags = []
    if is_true_zero(row):
        tags.append("真0元")
    if row.get("card_required") == CARD_YES:
        tags.append("需绑卡")
    left = days_left(row, today)
    if left is not None and left < 0 and row.get("status") == STATUS_PENDING:
        tags.append(f"已过期{-left}天")
    elif left == 0 and row.get("status") == STATUS_PENDING:
        tags.append("今日到期")
    return tags


def format_row(row, today, prefix=""):
    """一行式展示：到期日 [状态] 名称 类别 价值/实付 标签 链接。"""
    parts = [row.get("expires") or "????-??-??", f"[{row.get('status')}]", row.get("name", "")]
    if row.get("category") and row["category"] != DEFAULT_CATEGORY:
        parts.append(row["category"])
    value = money_value(row, "value")
    cost = money_value(row, "cost")
    if value is not None or cost is not None:
        parts.append(f"价值{format_money(value)}/实付{format_money(cost)}")
    tags = row_tags(row, today)
    if tags:
        parts.append("【" + "·".join(tags) + "】")
    if row.get("url"):
        parts.append(row["url"])
    return prefix + "  ".join(parts)


def print_rows(rows, today, prefix="", empty_message="暂无记录。"):
    if not rows:
        print(empty_message)
        return
    for row in rows:
        print(format_row(row, today, prefix=prefix))

# ---------------------------------------------------------------------------
# 统计
# ---------------------------------------------------------------------------

def compute_stats(rows, today):
    """汇总统计，返回 dict（stats 命令和测试共用）。"""
    by_status = Counter(row.get("status") for row in rows)
    by_category = Counter(row.get("category") or DEFAULT_CATEGORY for row in rows)
    pending = [r for r in rows if r.get("status") == STATUS_PENDING]
    claimed = [r for r in rows if r.get("status") == STATUS_CLAIMED]

    def total(subset, field):
        return sum((money_value(r, field) or Decimal("0")) for r in subset)

    return {
        "total": len(rows),
        "by_status": {status: by_status.get(status, 0) for status in STATUSES},
        "by_category": dict(by_category),
        "pending_by_category": dict(
            Counter(r.get("category") or DEFAULT_CATEGORY for r in pending)
        ),
        "total_value": total(rows, "value"),
        "pending_value": total(pending, "value"),
        "claimed_value": total(claimed, "value"),
        "total_cost": total(rows, "cost"),
        "claimed_cost": total(claimed, "cost"),
        "true_zero_total": sum(1 for r in rows if is_true_zero(r)),
        "true_zero_active": sum(1 for r in rows if is_true_zero(r) and is_active(r, today)),
        "card_required_pending": sum(
            1 for r in pending if r.get("card_required") == CARD_YES
        ),
        "expired_pending": sum(1 for r in pending if is_expired(r, today)),
        "due_today": sum(1 for r in pending if days_left(r, today) == 0),
        "due_within_3": sum(
            1 for r in pending
            if days_left(r, today) is not None and 0 <= days_left(r, today) <= 3
        ),
    }


def format_stats(rows, today):
    stats = compute_stats(rows, today)
    lines = [
        f"总记录：{stats['total']} 条",
        "按状态：" + "，".join(
            f"{status} {stats['by_status'][status]}" for status in STATUSES
        ),
        f"今日到期（未领）：{stats['due_today']} 条；"
        f"3 天内到期（未领）：{stats['due_within_3']} 条；"
        f"已过期未领：{stats['expired_pending']} 条",
        "",
        "按类别（总数 / 未领）：",
    ]
    if stats["by_category"]:
        for category, count in sorted(
            stats["by_category"].items(), key=lambda item: (-item[1], item[0])
        ):
            pending_count = stats["pending_by_category"].get(category, 0)
            lines.append(f"  {category}：{count} / {pending_count}")
    else:
        lines.append("  （无）")
    lines += [
        "",
        f"总价值（全部）：{format_money(stats['total_value'])}；"
        f"未领价值：{format_money(stats['pending_value'])}；"
        f"已领价值：{format_money(stats['claimed_value'])}",
        f"总实付（全部）：{format_money(stats['total_cost'])}；"
        f"已领实付：{format_money(stats['claimed_cost'])}",
        f"真0元数量：{stats['true_zero_total']} 条"
        f"（未领且未过期 {stats['true_zero_active']} 条）"
        "——口径：总实付含运费 ≤ ¥0.01，砍一刀/付费会员不算",
        f"需绑卡（未领）：{stats['card_required_pending']} 条",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Markdown 日报小节
# ---------------------------------------------------------------------------

def _md_escape(text):
    return (
        str(text or "")
        .replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("[", "\\[")
        .replace("]", "\\]")
        .replace("\r", " ")
        .replace("\n", " ")
        .strip()
    )


def _md_link(url):
    text = str(url or "").strip()
    if not text:
        return ""
    if any(ch in text for ch in " )"):
        return "[链接](<" + text.replace(">", "%3E") + ">)"
    return f"[链接]({text})"


def _report_bullet(row, today):
    left = days_left(row, today)
    if left is None:
        when = f"到期 {row.get('expires') or '未知'}"
    elif left < 0:
        when = f"到期 {row['expires']}（已过期 {-left} 天）"
    elif left == 0:
        when = f"到期 {row['expires']}（今日到期）"
    else:
        when = f"到期 {row['expires']}（还剩 {left} 天）"
    parts = [f"**{_md_escape(row.get('name'))}**", when]
    if row.get("category") and row["category"] != DEFAULT_CATEGORY:
        parts.append(_md_escape(row["category"]))
    if row.get("region"):
        parts.append(_md_escape(row["region"]))
    value = money_value(row, "value")
    cost = money_value(row, "cost")
    if value is not None:
        parts.append(f"价值 {format_money(value)}")
    if cost is not None:
        parts.append(f"实付 {format_money(cost)}")
    tags = row_tags(row, today)
    if tags:
        parts.append("【" + "·".join(tags) + "】")
    link = _md_link(row.get("url"))
    if link:
        parts.append(link)
    if row.get("note"):
        parts.append(_md_escape(row["note"]))
    return "- " + "｜".join(parts)


def _report_section(title, rows, today):
    lines = [f"## {title}（{len(rows)}）", ""]
    if rows:
        lines += [_report_bullet(row, today) for row in rows]
    else:
        lines.append("- 无")
    lines.append("")
    return lines


def build_report(rows, today, days=3):
    """生成可直接贴进日报的 Markdown 小节。"""
    if days < 0:
        raise ValueError("--days 不能为负数")
    pending = [r for r in rows if r.get("status") == STATUS_PENDING]
    due_today = sort_rows([r for r in pending if days_left(r, today) == 0])
    due_soon = sort_rows([
        r for r in pending
        if days_left(r, today) is not None and 1 <= days_left(r, today) <= days
    ])
    true_zero = sort_rows([r for r in rows if is_true_zero(r) and is_active(r, today)])
    card_required = sort_rows([
        r for r in rows if r.get("card_required") == CARD_YES and is_active(r, today)
    ])
    expired = sort_rows([r for r in pending if is_expired(r, today)])
    lines = [
        f"# 羊毛日报小节（{today.isoformat()}）",
        "",
        "> 真0元口径：总实付（含运费）≤ ¥0.01；砍一刀/助力/付费会员不算，"
        "实付未知不算。需绑卡的活动领取前先确认是否会自动续费。",
        "",
    ]
    lines += _report_section("今日到期", due_today, today)
    lines += _report_section(f"未来 {days} 天内到期（不含今日）", due_soon, today)
    lines += _report_section("真0元（总实付含运费 ≤ ¥0.01）", true_zero, today)
    lines += _report_section("需绑卡提醒", card_required, today)
    lines += _report_section("已过期未领", expired, today)
    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------------
# 导出 / 导入
# ---------------------------------------------------------------------------

def export_json_text(rows):
    """导出 JSON：金额转数字（未知为 null），需绑卡转布尔，附真0元判定。"""
    data = []
    for row in rows:
        item = {}
        for field in FIELDS:
            if field in ("value", "cost"):
                amount = money_value(row, field)
                item[field] = float(amount) if amount is not None else None
            elif field == "card_required":
                item[field] = row.get(field) == CARD_YES
            else:
                item[field] = row.get(field, "")
        item["true_zero"] = is_true_zero(row)
        data.append(item)
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def export_markdown_text(rows, today):
    """导出 Markdown 表格（含派生的真0元列）。today 参数保留给将来标注过期。"""
    headers = [
        "名称", "到期日", "类别", "价值", "实付", "真0元",
        "需绑卡", "地区", "状态", "添加日期", "来源", "链接", "备注",
    ]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in sort_rows(rows):
        cells = [
            _md_escape(row.get("name")),
            row.get("expires") or "",
            _md_escape(row.get("category")),
            format_money(money_value(row, "value")),
            format_money(money_value(row, "cost")),
            "是" if is_true_zero(row) else "否",
            row.get("card_required") or CARD_NO,
            _md_escape(row.get("region")),
            row.get("status") or STATUS_PENDING,
            row.get("added") or "",
            _md_escape(row.get("source")),
            _md_link(row.get("url")),
            _md_escape(row.get("note")),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def read_import_file(path):
    """读取待导入 CSV，返回 [(行号, 原始行 dict), ...]。

    接受内部英文字段名、旧版四列、以及中文表头（见 HEADER_ALIASES）。
    """
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"导入文件没有表头：{path}")
        field_map = {}
        for header in reader.fieldnames:
            if header is None:
                continue
            field = HEADER_ALIASES.get(header.strip(), header.strip())
            if field in FIELDS:
                field_map[header] = field
        if "name" not in field_map.values() or "expires" not in field_map.values():
            raise ValueError(
                "导入文件至少需要 name/名称 和 expires/到期日 两列，"
                f"实际表头：{reader.fieldnames}"
            )
        raw_rows = []
        for line_no, raw in enumerate(reader, start=2):
            mapped = {field: raw.get(header) for header, field in field_map.items()}
            if not any(str(v or "").strip() for v in mapped.values()):
                continue
            raw_rows.append((line_no, mapped))
    return raw_rows


def import_csv(rows, import_path, dry_run=False):
    """把 import_path 的行合并进 rows（原地修改），返回统计 dict。

    去重：与已有数据重复、或导入文件内部互相重复，都跳过并计数；
    校验不过的行（缺名称、日期非法等）跳过并记录行号与原因。
    dry_run=True 时只统计、不真正加入（rows 不变）。
    """
    raw_rows = read_import_file(import_path)
    result = {"imported": 0, "skipped_duplicate": 0, "skipped_invalid": 0, "errors": []}
    staged = list(rows)
    for line_no, raw in raw_rows:
        try:
            new_row = normalize_row(raw, strict=True)
        except ValueError as exc:
            result["skipped_invalid"] += 1
            result["errors"].append(f"第 {line_no} 行：{exc}")
            continue
        existing, reason = find_duplicate(staged, new_row)
        if existing is not None:
            result["skipped_duplicate"] += 1
            result["errors"].append(f"第 {line_no} 行：跳过重复（{reason}）：{new_row['name']}")
            continue
        staged.append(new_row)
        result["imported"] += 1
    if not dry_run:
        rows[:] = staged
    return result

# ---------------------------------------------------------------------------
# 命令行
# ---------------------------------------------------------------------------

def build_parser():
    parser = argparse.ArgumentParser(
        description="追踪羊毛/免费活动，避免过期漏领（零依赖，数据存 CSV）。",
    )
    parser.add_argument("--file", default=None, help="数据文件路径（默认脚本旁 freebies.csv）")
    parser.add_argument("--today", default=None, help="把「今天」指定为 YYYY-MM-DD（测试/补录用）")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # 每个子命令也接受 --file/--today（写在命令后面同样生效）。
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--file", default=argparse.SUPPRESS, help="数据文件路径（默认脚本旁 freebies.csv）")
    common.add_argument("--today", default=argparse.SUPPRESS, help="把「今天」指定为 YYYY-MM-DD（测试/补录用）")

    p_add = sub.add_parser("add", parents=[common], help="添加一条活动（自动去重）")
    p_add.add_argument("name", help="活动名称")
    p_add.add_argument("expires", help="到期日 YYYY-MM-DD")
    p_add.add_argument("url", help="活动链接")
    p_add.add_argument("--category", default=DEFAULT_CATEGORY, help="类别，如 餐饮/游戏/电商")
    p_add.add_argument("--value", default="", help="价值（元），面值或原价")
    p_add.add_argument("--cost", default="", help="总实付（元，含运费）；真0元判定看这个数")
    p_add.add_argument("--card-required", nargs="?", const=CARD_YES, default=CARD_NO,
                       metavar="是/否", help="是否需绑卡；只写 --card-required 表示是")
    p_add.add_argument("--region", default="", help="地区，如 深圳/香港/全国/线上")
    p_add.add_argument("--status", default=STATUS_PENDING, help="状态：未领/已领/放弃（默认未领）")
    p_add.add_argument("--added", default="", help="添加日期 YYYY-MM-DD（默认今天）")
    p_add.add_argument("--source", default="", help="来源（不要写邀请码）")
    p_add.add_argument("--note", default="", help="备注")
    p_add.add_argument("--force", action="store_true", help="跳过去重强制添加（同一链接的下一期活动）")

    p_list = sub.add_parser("list", parents=[common], help="列出全部活动")
    p_list.add_argument("--category", default=None, help="只看某个类别")
    p_list.add_argument("--status", default=None, help="只看某个状态：未领/已领/放弃")
    p_list.add_argument("--region", default=None, help="只看某个地区")
    p_list.add_argument("--true-zero", action="store_true", help="只看真0元")
    p_list.add_argument("--sort", choices=("expiry", "value", "added"), default="expiry",
                        help="排序：expiry 到期日 / value 价值 / added 添加日")

    p_soon = sub.add_parser("soon", parents=[common], help="即将到期的未领活动")
    p_soon.add_argument("--days", type=int, default=3, help="未来几天内（默认 3，含今天）")

    p_expired = sub.add_parser("expired", parents=[common], help="已过期未领的活动")
    p_expired.add_argument("--include-all", action="store_true", help="连已领/放弃的一起列")

    p_claim = sub.add_parser("claim", parents=[common], help="标记为已领")
    p_claim.add_argument("name", help="活动名称（可写一部分，须唯一匹配）")
    p_claim.add_argument("--url", default=None, help="用链接精确指定")

    p_drop = sub.add_parser("drop", parents=[common], help="标记为放弃")
    p_drop.add_argument("name", help="活动名称（可写一部分，须唯一匹配）")
    p_drop.add_argument("--url", default=None, help="用链接精确指定")

    p_remove = sub.add_parser("remove", parents=[common], help="删除一条记录")
    p_remove.add_argument("name", help="活动名称（可写一部分，须唯一匹配）")
    p_remove.add_argument("--url", default=None, help="用链接精确指定")

    p_search = sub.add_parser("search", parents=[common], help="按关键词搜索")
    p_search.add_argument("keyword", nargs="+", help="关键词")
    p_search.add_argument("--category", default=None, help="只看某个类别")
    p_search.add_argument("--status", default=None, help="只看某个状态")

    sub.add_parser("stats", parents=[common], help="统计：类别/状态/总价值/真0元数量")

    p_report = sub.add_parser("report", parents=[common], help="生成 Markdown 日报小节")
    p_report.add_argument("--days", type=int, default=3, help="「未来 N 天内到期」的 N（默认 3，不含今日）")
    p_report.add_argument("--output", default=None, help="写入文件而不是打印")

    p_export = sub.add_parser("export", parents=[common], help="导出 JSON 或 Markdown")
    p_export.add_argument("format", nargs="?", choices=("json", "markdown", "md"),
                          default=None, help="导出格式：json / markdown")
    p_export.add_argument("--format", dest="format_opt", choices=("json", "markdown", "md"),
                          default=None, help="同上（另一种写法）")
    p_export.add_argument("--output", default=None, help="写入文件而不是打印")

    p_import = sub.add_parser("import", parents=[common], aliases=["import-csv"],
                              help="导入 CSV（自动去重）")
    p_import.add_argument("path", help="待导入的 CSV 文件路径")
    p_import.add_argument("--dry-run", action="store_true", help="只预览导入结果，不写文件")

    return parser


def resolve_context(args):
    """从参数里解析出 (数据文件路径, 今天)。"""
    path = getattr(args, "file", None) or DEFAULT_FILE
    today_text = getattr(args, "today", None)
    today = parse_date(today_text, "--today") if today_text else date.today()
    return path, today


def write_output(text, output_path, label):
    if output_path:
        directory = os.path.dirname(os.path.abspath(output_path))
        os.makedirs(directory, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as handle:
            handle.write(text)
        print(f"{label}已写入：{output_path}")
    else:
        sys.stdout.write(text)


def cmd_add(args, rows, path, today):
    new_row = normalize_row(
        {
            "name": args.name,
            "expires": args.expires,
            "url": args.url,
            "category": args.category,
            "value": args.value,
            "cost": args.cost,
            "card_required": args.card_required,
            "region": args.region,
            "status": args.status,
            "added": args.added,
            "source": args.source,
            "note": args.note,
        },
        strict=True,
        fill_added=today,
    )
    added, message = add_offer(rows, new_row, force=args.force)
    print(message)
    if added:
        save_rows(path, rows)
        if is_expired(new_row, today):
            print("提醒：这条活动已经过期（仍已记录，可用 expired 查看）。")
        if is_true_zero(new_row):
            print("判定：真0元（总实付含运费 ≤ ¥0.01）。")
    return 0


def cmd_list(args, rows, path, today):
    result = filter_rows(
        rows, category=args.category, status=args.status,
        region=args.region, true_zero_only=args.true_zero,
    )
    print_rows(sort_rows(result, args.sort), today, empty_message="暂无符合条件的记录。")
    return 0


def cmd_soon(args, rows, path, today):
    if args.days < 0:
        raise ValueError("--days 不能为负数")
    limit = today + timedelta(days=args.days)
    result = [
        row for row in rows
        if row.get("status") == STATUS_PENDING
        and row_expiry(row) is not None
        and today <= row_expiry(row) <= limit
    ]
    print_rows(sort_rows(result), today, prefix="EXPIRING ",
               empty_message=f"未来 {args.days} 天内没有到期的未领活动。")
    return 0


def cmd_expired(args, rows, path, today):
    result = [
        row for row in rows
        if is_expired(row, today)
        and (args.include_all or row.get("status") == STATUS_PENDING)
    ]
    print_rows(sort_rows(result), today, prefix="EXPIRED ",
               empty_message="没有已过期未领的活动。")
    return 0


def cmd_set_status(args, rows, path, today, status, verb):
    row = resolve_one(rows, args.name, url=args.url)
    if row.get("status") == status:
        print(f"已经是「{status}」状态，无需重复操作：{row['name']}")
        return 0
    row["status"] = status
    save_rows(path, rows)
    print(f"已{verb}：{row['name']}（到期 {row['expires']}）")
    return 0


def cmd_remove(args, rows, path, today):
    row = resolve_one(rows, args.name, url=args.url)
    rows.remove(row)
    save_rows(path, rows)
    print(f"已删除：{row['name']}（到期 {row['expires']}）")
    return 0


def cmd_search(args, rows, path, today):
    keyword = " ".join(args.keyword)
    result = search_rows(rows, keyword)
    result = filter_rows(result, category=args.category, status=args.status)
    print_rows(sort_rows(result), today, empty_message=f"没找到包含「{keyword}」的记录。")
    return 0


def cmd_stats(args, rows, path, today):
    print(format_stats(rows, today))
    return 0


def cmd_report(args, rows, path, today):
    text = build_report(rows, today, days=args.days)
    write_output(text, args.output, "日报小节")
    return 0


def cmd_export(args, rows, path, today):
    fmt = args.format or args.format_opt
    if not fmt:
        raise ValueError("请指定导出格式：export json 或 export markdown")
    if fmt == "json":
        text = export_json_text(sort_rows(rows))
    else:
        text = export_markdown_text(rows, today)
    write_output(text, args.output, "导出结果")
    return 0


def cmd_import(args, rows, path, today):
    if not os.path.exists(args.path):
        raise ValueError(f"导入文件不存在：{args.path}")
    result = import_csv(rows, args.path, dry_run=args.dry_run)
    if not args.dry_run and result["imported"]:
        save_rows(path, rows)
    prefix = "（预览，未写入）" if args.dry_run else ""
    print(
        f"导入完成{prefix}：新增 {result['imported']} 条，"
        f"跳过重复 {result['skipped_duplicate']} 条，"
        f"跳过无效 {result['skipped_invalid']} 条。"
    )
    for error in result["errors"]:
        print(f"  {error}")
    return 0


COMMANDS = {
    "add": cmd_add,
    "list": cmd_list,
    "soon": cmd_soon,
    "expired": cmd_expired,
    "claim": lambda args, rows, path, today: cmd_set_status(
        args, rows, path, today, STATUS_CLAIMED, "标记已领"),
    "drop": lambda args, rows, path, today: cmd_set_status(
        args, rows, path, today, STATUS_DROPPED, "标记放弃"),
    "remove": cmd_remove,
    "search": cmd_search,
    "stats": cmd_stats,
    "report": cmd_report,
    "export": cmd_export,
    "import": cmd_import,
    "import-csv": cmd_import,
}


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        path, today = resolve_context(args)
        rows = load_rows(path)
        handler = COMMANDS[args.cmd]
        return handler(args, rows, path, today)
    except (ValueError, LookupError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"错误：文件读写失败：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
