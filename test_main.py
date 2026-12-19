#!/usr/bin/env python3
"""daily-freebies-tracker 的单元测试（纯标准库 unittest，临时文件，不碰真实数据）。

运行：在仓库目录执行  python3 -m unittest -v
"""

import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import main as tracker

REPO_DIR = os.path.dirname(os.path.abspath(__file__))
MAIN_PY = os.path.join(REPO_DIR, "main.py")
TODAY = date(2026, 12, 19)
TODAY_TEXT = "2026-12-19"


def make_row(**overrides):
    """构造一行规范化数据，默认是一条未领、未过期的真 0 元活动。"""
    raw = {
        "name": "示例活动",
        "expires": "2026-12-25",
        "url": "https://example.com/offer",
        "category": "餐饮",
        "value": "15",
        "cost": "0",
        "card_required": "否",
        "region": "深圳",
        "status": "未领",
        "added": TODAY_TEXT,
        "source": "示例",
        "note": "",
    }
    raw.update(overrides)
    return tracker.normalize_row(raw, strict=True)


class TrackerTestCase(unittest.TestCase):
    """基类：每个测试一个独立临时数据文件，CLI 固定 --today 保证结果稳定。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = os.path.join(self.tmp.name, "freebies.csv")

    def run_cli(self, *args):
        result = subprocess.run(
            [sys.executable, MAIN_PY, "--file", self.data, "--today", TODAY_TEXT, *args],
            capture_output=True, text=True, encoding="utf-8",
        )
        return result

    def add_cli(self, name, expires, url, *extra):
        result = self.run_cli("add", name, expires, url, *extra)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def load(self):
        return tracker.load_rows(self.data)

    def write_csv(self, path, header, rows):
        with open(path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(header)
            writer.writerows(rows)


class TestAddAndDedupe(TrackerTestCase):
    def test_old_usage_add_list_soon_still_works(self):
        result = self.add_cli("Epic free game", "2026-12-25", "https://store.epicgames.com")
        self.assertIn("已添加：Epic free game", result.stdout)
        listing = self.run_cli("list")
        self.assertIn("2026-12-25", listing.stdout)
        self.assertIn("Epic free game", listing.stdout)
        soon = self.run_cli("soon", "--days", "7")
        self.assertIn("EXPIRING", soon.stdout)
        self.assertIn("Epic free game", soon.stdout)

    def test_add_with_all_optional_fields(self):
        self.add_cli(
            "示例咖啡券", "2026-12-31", "https://example.com/coffee",
            "--category", "餐饮", "--value", "15", "--cost", "0.01",
            "--card-required", "--region", "深圳", "--source", "示例来源",
            "--note", "到店出示",
        )
        rows = self.load()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["category"], "餐饮")
        self.assertEqual(row["value"], "15.00")
        self.assertEqual(row["cost"], "0.01")
        self.assertEqual(row["card_required"], "是")
        self.assertEqual(row["region"], "深圳")
        self.assertEqual(row["status"], "未领")
        self.assertEqual(row["added"], TODAY_TEXT)
        self.assertEqual(row["source"], "示例来源")
        self.assertEqual(row["note"], "到店出示")

    def test_add_dedupe_name_and_url_with_tracking_params(self):
        self.add_cli("示例咖啡券", "2026-12-31", "https://example.com/coffee?utm_source=share")
        result = self.add_cli("示例咖啡券", "2026-12-31", "https://www.example.com/coffee/")
        self.assertIn("跳过", result.stdout)
        self.assertEqual(len(self.load()), 1)

    def test_add_dedupe_url_only_even_if_name_differs(self):
        self.add_cli("活动甲", "2026-12-31", "https://example.com/deal?id=1&utm_medium=x")
        result = self.add_cli("活动乙", "2027-01-31", "https://EXAMPLE.com/deal/?id=1#top")
        self.assertIn("URL 已存在", result.stdout)
        self.assertEqual(len(self.load()), 1)

    def test_add_force_bypasses_dedupe(self):
        self.add_cli("每周免费游戏", "2026-12-25", "https://example.com/weekly")
        self.add_cli("每周免费游戏", "2027-01-01", "https://example.com/weekly", "--force")
        self.assertEqual(len(self.load()), 2)

    def test_add_rejects_invalid_dates(self):
        for bad in ("2026-02-30", "2026/12/25", "25-12-2026", "明天"):
            result = self.run_cli("add", "坏日期", bad, "https://example.com/bad")
            self.assertEqual(result.returncode, 2, bad)
            self.assertIn("错误", result.stderr)
        self.assertEqual(self.load(), [])

    def test_add_rejects_negative_or_non_numeric_money(self):
        result = self.run_cli(
            "add", "负数", "2026-12-31", "https://example.com/neg", "--cost", "-1")
        self.assertEqual(result.returncode, 2)
        result = self.run_cli(
            "add", "非数字", "2026-12-31", "https://example.com/nan", "--value", "很多")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.load(), [])

    def test_normalize_url_rules(self):
        self.assertEqual(
            tracker.normalize_url("HTTPS://www.Example.com:443/deal/?b=2&a=1&utm_x=9#frag"),
            "https://example.com/deal?a=1&b=2",
        )
        self.assertEqual(tracker.normalize_url("example.com/deal"), "https://example.com/deal")
        self.assertEqual(tracker.normalize_url(""), "")


class TestSoonAndExpired(TrackerTestCase):
    def setUp(self):
        super().setUp()
        self.add_cli("今日到期券", "2026-12-19", "https://example.com/today", "--cost", "0")
        self.add_cli("两天后到期券", "2026-12-21", "https://example.com/soon", "--cost", "0")
        self.add_cli("十天后到期券", "2026-12-29", "https://example.com/later", "--cost", "0")
        self.add_cli("昨天已过期券", "2026-12-18", "https://example.com/expired", "--cost", "0")
        self.add_cli("已领的临期券", "2026-12-20", "https://example.com/claimed",
                     "--cost", "0", "--status", "已领")
        self.add_cli("已领的过期券", "2026-12-01", "https://example.com/claimed-old",
                     "--cost", "0", "--status", "已领")

    def test_soon_includes_today_and_window_excludes_claimed_and_expired(self):
        result = self.run_cli("soon", "--days", "3")
        self.assertIn("今日到期券", result.stdout)
        self.assertIn("两天后到期券", result.stdout)
        self.assertNotIn("十天后到期券", result.stdout)
        self.assertNotIn("昨天已过期券", result.stdout)
        self.assertNotIn("已领的临期券", result.stdout)

    def test_soon_default_days_is_three(self):
        result = self.run_cli("soon")
        self.assertIn("两天后到期券", result.stdout)
        self.assertNotIn("十天后到期券", result.stdout)

    def test_expired_lists_only_pending_by_default(self):
        result = self.run_cli("expired")
        self.assertIn("EXPIRED", result.stdout)
        self.assertIn("昨天已过期券", result.stdout)
        self.assertNotIn("已领的过期券", result.stdout)
        self.assertNotIn("今日到期券", result.stdout)

    def test_expired_include_all(self):
        result = self.run_cli("expired", "--include-all")
        self.assertIn("昨天已过期券", result.stdout)
        self.assertIn("已领的过期券", result.stdout)


class TestClaimDropRemove(TrackerTestCase):
    def setUp(self):
        super().setUp()
        self.add_cli("示例咖啡券", "2026-12-31", "https://example.com/coffee", "--cost", "0")
        self.add_cli("示例奶茶券", "2026-12-31", "https://example.com/milk-tea", "--cost", "0")
        self.add_cli("示例游戏礼包", "2026-12-31", "https://example.com/game", "--cost", "0")

    def test_claim_by_unique_substring(self):
        result = self.run_cli("claim", "咖啡")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = {r["name"]: r for r in self.load()}
        self.assertEqual(rows["示例咖啡券"]["status"], "已领")
        self.assertEqual(rows["示例奶茶券"]["status"], "未领")

    def test_claim_again_is_noop(self):
        self.run_cli("claim", "示例咖啡券")
        result = self.run_cli("claim", "示例咖啡券")
        self.assertEqual(result.returncode, 0)
        self.assertIn("已经是", result.stdout)

    def test_claim_ambiguous_name_errors_with_candidates(self):
        result = self.run_cli("claim", "示例")
        self.assertEqual(result.returncode, 2)
        self.assertIn("匹配到多条", result.stderr)

    def test_drop_marks_abandoned(self):
        result = self.run_cli("drop", "示例游戏礼包")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = {r["name"]: r for r in self.load()}
        self.assertEqual(rows["示例游戏礼包"]["status"], "放弃")

    def test_remove_deletes_row(self):
        result = self.run_cli("remove", "示例奶茶券")
        self.assertEqual(result.returncode, 0, result.stderr)
        names = [r["name"] for r in self.load()]
        self.assertNotIn("示例奶茶券", names)
        self.assertEqual(len(names), 2)

    def test_remove_missing_errors(self):
        result = self.run_cli("remove", "不存在的活动")
        self.assertEqual(result.returncode, 2)
        self.assertIn("没找到", result.stderr)
        self.assertEqual(len(self.load()), 3)


class TestTrueZero(unittest.TestCase):
    def test_cost_zero_and_one_cent_are_true_zero(self):
        self.assertTrue(tracker.is_true_zero(make_row(cost="0")))
        self.assertTrue(tracker.is_true_zero(make_row(cost="0.01")))

    def test_cost_above_one_cent_is_not_true_zero(self):
        self.assertFalse(tracker.is_true_zero(make_row(cost="0.02")))
        # 商品 0 元但运费 5 元：总实付 5 元，不算真 0 元。
        self.assertFalse(tracker.is_true_zero(make_row(cost="5", note="商品0元，运费5元")))

    def test_unknown_cost_is_not_true_zero(self):
        self.assertFalse(tracker.is_true_zero(make_row(cost="")))

    def test_kan_yi_dao_is_not_true_zero(self):
        self.assertFalse(tracker.is_true_zero(make_row(name="砍一刀免费拿", cost="0")))
        self.assertFalse(tracker.is_true_zero(make_row(cost="0", note="需好友助力")))

    def test_paid_membership_is_not_true_zero(self):
        self.assertFalse(tracker.is_true_zero(make_row(name="付费会员专享0元购", cost="0")))
        self.assertFalse(tracker.is_true_zero(make_row(cost="0", note="开通会员后可领")))


class TestStatsAndReport(TrackerTestCase):
    def setUp(self):
        super().setUp()
        rows = [
            make_row(name="今日咖啡券", expires="2026-12-19",
                     url="https://example.com/a", category="餐饮", value="15", cost="0"),
            make_row(name="三天后游戏", expires="2026-12-22",
                     url="https://example.com/b", category="游戏", value="60", cost="0.01"),
            make_row(name="需绑卡试用", expires="2026-12-28",
                     url="https://example.com/c", category="云服务", value="100",
                     cost="0", card_required="是"),
            make_row(name="砍一刀活动", expires="2026-12-28",
                     url="https://example.com/d", category="电商", value="50", cost="0"),
            make_row(name="已领奶茶", expires="2026-12-28",
                     url="https://example.com/e", category="餐饮", value="12",
                     cost="0", status="已领"),
            make_row(name="过期未领", expires="2026-12-10",
                     url="https://example.com/f", category="餐饮", value="9", cost="3"),
        ]
        tracker.save_rows(self.data, rows)

    def test_compute_stats(self):
        stats = tracker.compute_stats(self.load(), TODAY)
        self.assertEqual(stats["total"], 6)
        self.assertEqual(stats["by_status"], {"未领": 5, "已领": 1, "放弃": 0})
        self.assertEqual(stats["by_category"]["餐饮"], 3)
        self.assertEqual(stats["total_value"], Decimal("246.00"))
        self.assertEqual(stats["pending_value"], Decimal("234.00"))
        self.assertEqual(stats["claimed_value"], Decimal("12.00"))
        # 真0元：今日咖啡券、三天后游戏、需绑卡试用、已领奶茶 = 4；砍一刀不算。
        self.assertEqual(stats["true_zero_total"], 4)
        self.assertEqual(stats["true_zero_active"], 3)
        self.assertEqual(stats["card_required_pending"], 1)
        self.assertEqual(stats["expired_pending"], 1)
        self.assertEqual(stats["due_today"], 1)
        self.assertEqual(stats["due_within_3"], 2)

    def test_stats_cli_output(self):
        result = self.run_cli("stats")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("总记录：6 条", result.stdout)
        self.assertIn("按类别", result.stdout)
        self.assertIn("真0元数量：4 条", result.stdout)
        self.assertIn("总价值（全部）：¥246.00", result.stdout)

    def test_report_sections(self):
        result = self.run_cli("report", "--days", "3")
        self.assertEqual(result.returncode, 0, result.stderr)
        text = result.stdout
        self.assertIn("# 羊毛日报小节（2026-12-19）", text)
        self.assertIn("## 今日到期（1）", text)
        self.assertIn("## 未来 3 天内到期（不含今日）（1）", text)
        self.assertIn("## 真0元（总实付含运费 ≤ ¥0.01）（3）", text)
        self.assertIn("## 需绑卡提醒（1）", text)
        self.assertIn("## 已过期未领（1）", text)
        self.assertIn("今日咖啡券", text)
        self.assertIn("三天后游戏", text)
        self.assertIn("需绑卡试用", text)
        # 砍一刀活动不能出现在真0元小节里。
        true_zero_section = text.split("## 真0元")[1].split("## 需绑卡提醒")[0]
        self.assertNotIn("砍一刀活动", true_zero_section)
        self.assertNotIn("已领奶茶", true_zero_section)


class TestOldCsvCompat(TrackerTestCase):
    def test_old_four_column_csv_loads_with_defaults(self):
        self.write_csv(
            self.data,
            ["name", "expires", "url", "note"],
            [
                ["旧活动甲", "2026-12-25", "https://example.com/old-a", "旧备注"],
                ["旧活动乙", "2026-12-20", "https://example.com/old-b", ""],
            ],
        )
        rows = self.load()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["note"], "旧备注")
        self.assertEqual(rows[0]["category"], "未分类")
        self.assertEqual(rows[0]["status"], "未领")
        self.assertEqual(rows[0]["card_required"], "否")
        self.assertEqual(rows[0]["value"], "")
        self.assertEqual(rows[0]["cost"], "")
        # 旧数据实付未知，不算真 0 元。
        self.assertFalse(tracker.is_true_zero(rows[0]))

    def test_old_csv_upgraded_on_next_save_without_losing_data(self):
        self.write_csv(
            self.data,
            ["name", "expires", "url", "note"],
            [["旧活动甲", "2026-12-25", "https://example.com/old-a", "旧备注"]],
        )
        self.add_cli("新活动", "2026-12-31", "https://example.com/new", "--cost", "0")
        with open(self.data, encoding="utf-8") as handle:
            header = handle.readline().strip()
        self.assertEqual(header, ",".join(tracker.FIELDS))
        rows = self.load()
        self.assertEqual(len(rows), 2)
        old = [r for r in rows if r["name"] == "旧活动甲"][0]
        self.assertEqual(old["note"], "旧备注")
        self.assertEqual(old["expires"], "2026-12-25")

    def test_missing_file_is_empty_not_error(self):
        self.assertEqual(tracker.load_rows(self.data), [])
        result = self.run_cli("list")
        self.assertEqual(result.returncode, 0)
        self.assertIn("暂无", result.stdout)


class TestImportExportSearchList(TrackerTestCase):
    def test_import_dedupes_and_skips_invalid(self):
        self.add_cli("已有活动", "2026-12-31", "https://example.com/exist", "--cost", "0")
        import_path = os.path.join(self.tmp.name, "import.csv")
        self.write_csv(
            import_path,
            tracker.FIELDS,
            [
                ["新活动一", "2027-01-10", "https://example.com/one", "餐饮",
                 "10", "0", "否", "深圳", "未领", TODAY_TEXT, "示例", ""],
                # 与已有活动 URL 规范化后相同（utm 参数不同）→ 跳过
                ["已有活动副本", "2026-12-31", "https://example.com/exist?utm_source=x",
                 "餐饮", "10", "0", "否", "", "未领", TODAY_TEXT, "示例", ""],
                # 导入文件内部重复 → 跳过
                ["新活动一副本", "2027-01-10", "https://www.example.com/one/",
                 "餐饮", "10", "0", "否", "", "未领", TODAY_TEXT, "示例", ""],
                # 日期非法 → 跳过
                ["坏日期活动", "2027-02-30", "https://example.com/bad",
                 "餐饮", "10", "0", "否", "", "未领", TODAY_TEXT, "示例", ""],
            ],
        )
        result = self.run_cli("import", import_path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("新增 1 条", result.stdout)
        self.assertIn("跳过重复 2 条", result.stdout)
        self.assertIn("跳过无效 1 条", result.stdout)
        self.assertEqual(len(self.load()), 2)

    def test_import_dry_run_writes_nothing(self):
        import_path = os.path.join(self.tmp.name, "import.csv")
        self.write_csv(
            import_path,
            ["name", "expires", "url", "note"],
            [["预览活动", "2027-01-10", "https://example.com/preview", ""]],
        )
        result = self.run_cli("import", import_path, "--dry-run")
        self.assertIn("新增 1 条", result.stdout)
        self.assertIn("预览", result.stdout)
        self.assertEqual(self.load(), [])

    def test_import_chinese_headers(self):
        import_path = os.path.join(self.tmp.name, "import-cn.csv")
        self.write_csv(
            import_path,
            ["名称", "到期日", "链接", "类别", "价值", "实付", "需绑卡", "地区", "状态", "备注"],
            [["中文表头活动", "2027-01-10", "https://example.com/cn",
              "餐饮", "20", "0", "否", "深圳", "未领", "示例"]],
        )
        result = self.run_cli("import", import_path)
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = self.load()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "中文表头活动")
        self.assertTrue(tracker.is_true_zero(rows[0]))

    def test_export_json_and_markdown(self):
        self.add_cli("导出活动", "2026-12-31", "https://example.com/export",
                     "--category", "餐饮", "--value", "15", "--cost", "0")
        result = self.run_cli("export", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["name"], "导出活动")
        self.assertEqual(data[0]["value"], 15.0)
        self.assertEqual(data[0]["cost"], 0.0)
        self.assertIs(data[0]["card_required"], False)
        self.assertIs(data[0]["true_zero"], True)

        result = self.run_cli("export", "markdown")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("| 名称 | 到期日 |", result.stdout)
        self.assertIn("导出活动", result.stdout)
        self.assertIn("[链接](https://example.com/export)", result.stdout)

    def test_search_and_list_filters_and_sort(self):
        self.add_cli("深圳咖啡券", "2026-12-31", "https://example.com/coffee",
                     "--category", "餐饮", "--value", "15", "--cost", "0", "--region", "深圳")
        self.add_cli("线上游戏礼包", "2026-12-25", "https://example.com/game",
                     "--category", "游戏", "--value", "60", "--cost", "0", "--region", "线上")
        self.add_cli("香港奶茶券", "2026-12-28", "https://example.com/tea",
                     "--category", "餐饮", "--value", "12", "--cost", "5",
                     "--region", "香港", "--status", "已领")

        result = self.run_cli("search", "咖啡")
        self.assertIn("深圳咖啡券", result.stdout)
        self.assertNotIn("线上游戏礼包", result.stdout)

        result = self.run_cli("list", "--category", "餐饮")
        self.assertIn("深圳咖啡券", result.stdout)
        self.assertIn("香港奶茶券", result.stdout)
        self.assertNotIn("线上游戏礼包", result.stdout)

        result = self.run_cli("list", "--status", "未领", "--sort", "value")
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 2)
        self.assertIn("线上游戏礼包", lines[0])  # 价值 60 排前面
        self.assertIn("深圳咖啡券", lines[1])

        result = self.run_cli("list", "--sort", "expiry")
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertIn("线上游戏礼包", lines[0])  # 12-25 最早到期


if __name__ == "__main__":
    unittest.main()
