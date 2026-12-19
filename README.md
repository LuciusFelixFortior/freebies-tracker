# Daily Freebies Tracker（羊毛 / 免费活动追踪）

追踪羊毛、免费试用和限时优惠，避免过期漏领。零依赖、纯 Python 标准库，
数据存在一个 CSV 文件里，可以用 Excel / 表格软件直接打开改。

核心口径先说清：**真 0 元 = 总实付（含运费）≤ ¥0.01**。
商品 0 元但运费 5 元不算；砍一刀 / 好友助力不算；付费会员专享不算；
没填实付（未知）也不算。详见下面「真 0 元口径」一节。

## 功能一览

| 命令 | 用途 |
| --- | --- |
| `add` | 添加活动，自动去重（名称+URL、URL 规范化后相同都跳过） |
| `list` | 列出全部，可按类别 / 状态 / 地区 / 真0元筛选，按到期日或价值排序 |
| `soon --days N` | 未来 N 天内到期（含今天）的未领活动 |
| `expired` | 已过期未领的活动 |
| `claim` / `drop` | 标记已领 / 放弃 |
| `remove` | 删除一条记录 |
| `search 关键词` | 在名称、链接、类别、地区、来源、备注里搜索 |
| `stats` | 按类别 / 状态统计、总价值、总实付、真 0 元数量 |
| `report --days N` | 生成 Markdown 日报小节（今日到期 / N 天内 / 真0元 / 需绑卡提醒 / 已过期未领） |
| `export json` / `export markdown` | 导出 JSON 或 Markdown 表格 |
| `import 文件.csv` | 导入 CSV，自动去重，支持中文表头，可 `--dry-run` 预览 |

旧用法保持兼容：`add "名称" 2026-12-25 "URL"`、`list`、`soon --days 3` 照常能用，
旧版四列 CSV（`name,expires,url,note`）读入时自动补齐新列，下次保存写出完整表头，
旧数据不丢。

## 快速开始

需要 Python 3.9+，不用装任何包。在仓库目录里：

```bash
# 添加一条（旧用法，只有名称、到期日、链接）
python3 main.py add "Epic free game" 2026-12-25 "https://store.epicgames.com"

# 添加一条（完整字段）
python3 main.py add "示例咖啡券" 2026-12-25 "https://example.com/coffee" \
  --category 餐饮 --value 15 --cost 0 --region 深圳 --source 示例 --note "到店出示"

# 看全部 / 看 3 天内到期的
python3 main.py list
python3 main.py soon --days 3
```

数据默认存在脚本旁的 `freebies.csv`（已写进 `.gitignore`，不会被提交）。
想用别的文件（比如测试、或按月分开记），任何命令都可以加 `--file 路径`，
写在命令前面或后面都行：

```bash
python3 main.py --file /tmp/my.csv list
python3 main.py list --file /tmp/my.csv
```

还有一个 `--today YYYY-MM-DD` 参数，把「今天」固定成某一天，
主要给测试和补录用，平时不用加。

## 字段说明

CSV 一共 12 列：

| 字段 | 含义 | 说明 |
| --- | --- | --- |
| `name` | 名称 | 必填 |
| `expires` | 到期日 | 必填，格式 `YYYY-MM-DD`，会校验是不是真实日期 |
| `url` | 链接 | 活动页地址；去重以它为准（见下） |
| `category` | 类别 | 如 餐饮 / 游戏 / 电商 / 云服务；不填默认「未分类」 |
| `value` | 价值（元） | 面值或原价，未知留空 |
| `cost` | 总实付（元） | **含运费**的实际总支出，未知留空；真 0 元判定看这一列 |
| `card_required` | 需绑卡 | `是` / `否`，默认否 |
| `region` | 地区 | 如 深圳 / 香港 / 全国 / 线上 |
| `status` | 状态 | `未领` / `已领` / `放弃`，默认未领 |
| `added` | 添加日期 | `add` 时默认填今天 |
| `source` | 来源 | 如「某 App 活动页」；**不要写邀请码、账号、密码** |
| `note` | 备注 | 任意说明；写了「砍一刀 / 助力 / 付费会员」等词会影响真 0 元判定 |

## 真 0 元口径

一条活动算「真 0 元」，必须同时满足：

1. `cost`（总实付，**含运费**）已填写，且 ≤ ¥0.01；
2. 名称 / 备注 / 来源 / 类别里没有「砍一刀、助力、拉人头、付费会员、
   开通会员、会员专享、付费订阅」这类词。

对照例子：

| 情况 | 总实付 | 算真 0 元吗 |
| --- | --- | --- |
| 免费券，到店直接领 | ¥0.00 | ✅ 算 |
| 0.01 元包邮小样 | ¥0.01 | ✅ 算 |
| 商品 0 元，运费 5 元 | ¥5.00 | ❌ 不算（运费也是钱） |
| 砍一刀砍到 0 元 | ¥0.00 | ❌ 不算（要拉人助力） |
| 付费会员专享 0 元购 | ¥0.00 | ❌ 不算（会员本身要花钱） |
| 没填实付，不知道要不要钱 | 未知 | ❌ 不算（未知不等于免费） |

## 去重规则

`add` 和 `import` 都会自动去重，重复的跳过并说明原因：

- 规范化 URL 相同即重复。规范化包括：域名小写、去掉 `www.`、去掉末尾斜杠、
  去掉 `#fragment`、丢掉 `utm_*` 等追踪参数、其余参数排序。
  所以 `https://example.com/coffee?utm_source=share` 和
  `https://www.example.com/coffee/` 是同一条。
- 名称+URL 相同自然也算重复。
- 没有链接时，退回「名称 + 到期日」相同判重。

同一链接的下一期活动（比如每周免费游戏，链接不变）想再记一条，
用 `add ... --force` 跳过去重。

## 命令详解（示例 + 预期输出）

下面所有示例共用一组演示数据。为了让输出可复现，先把「今天」固定在
2026-12-19、数据文件放在 /tmp；你自己用的时候把 `$F` 去掉即可
（默认就是脚本旁的 `freebies.csv` 和真实的今天）。

```bash
cd daily-freebies-tracker
F="--file /tmp/freebies-demo.csv --today 2026-12-19"
rm -f /tmp/freebies-demo.csv
```

### add：添加

```bash
python3 main.py $F add "示例咖啡券" 2026-12-19 "https://example.com/coffee" --category 餐饮 --value 15 --cost 0 --region 深圳
python3 main.py $F add "示例游戏礼包" 2026-12-22 "https://example.com/game" --category 游戏 --value 60 --cost 0.01 --region 线上
python3 main.py $F add "示例云试用" 2026-12-28 "https://example.com/cloud" --category 云服务 --value 100 --cost 0 --card-required
python3 main.py $F add "示例过期券" 2026-12-10 "https://example.com/old" --category 餐饮 --value 9 --cost 3
```

预期输出（真 0 元会当场判定，已过期的会提醒）：

```text
已添加：示例咖啡券（到期 2026-12-19）
判定：真0元（总实付含运费 ≤ ¥0.01）。
已添加：示例游戏礼包（到期 2026-12-22）
判定：真0元（总实付含运费 ≤ ¥0.01）。
已添加：示例云试用（到期 2026-12-28）
判定：真0元（总实付含运费 ≤ ¥0.01）。
已添加：示例过期券（到期 2026-12-10）
提醒：这条活动已经过期（仍已记录，可用 expired 查看）。
```

`add` 的可选参数：`--category` 类别、`--value` 价值、`--cost` 总实付（含运费）、
`--card-required` 需绑卡（只写这个开关表示「是」，也可以写 `--card-required 否`）、
`--region` 地区、`--status` 状态（未领/已领/放弃）、`--added` 添加日期、
`--source` 来源、`--note` 备注、`--force` 跳过去重。
日期格式不对、金额为负数会直接报错（退出码 2），不会写坏数据。

重复添加同一条会被跳过：

```bash
python3 main.py $F add "示例咖啡券" 2026-12-19 "https://www.example.com/coffee/?utm_source=x"
# 已在追踪，跳过（名称+URL 已存在）：示例咖啡券
```

### list：列出（可筛选、可排序）

```bash
python3 main.py $F list
```

```text
2026-12-10  [未领]  示例过期券  餐饮  价值¥9.00/实付¥3.00  【已过期9天】  https://example.com/old
2026-12-19  [未领]  示例咖啡券  餐饮  价值¥15.00/实付¥0.00  【真0元·今日到期】  https://example.com/coffee
2026-12-22  [未领]  示例游戏礼包  游戏  价值¥60.00/实付¥0.01  【真0元】  https://example.com/game
2026-12-28  [未领]  示例云试用  云服务  价值¥100.00/实付¥0.00  【真0元·需绑卡】  https://example.com/cloud
```

筛选和排序（`--category` / `--status` / `--region` / `--true-zero`，
`--sort expiry|value|added`，默认按到期日）：

```bash
python3 main.py $F list --status 未领 --sort value
```

```text
2026-12-28  [未领]  示例云试用  云服务  价值¥100.00/实付¥0.00  【真0元·需绑卡】  https://example.com/cloud
2026-12-22  [未领]  示例游戏礼包  游戏  价值¥60.00/实付¥0.01  【真0元】  https://example.com/game
2026-12-19  [未领]  示例咖啡券  餐饮  价值¥15.00/实付¥0.00  【真0元·今日到期】  https://example.com/coffee
2026-12-10  [未领]  示例过期券  餐饮  价值¥9.00/实付¥3.00  【已过期9天】  https://example.com/old
```

### soon：即将到期

```bash
python3 main.py $F soon --days 3
```

```text
EXPIRING 2026-12-19  [未领]  示例咖啡券  餐饮  价值¥15.00/实付¥0.00  【真0元·今日到期】  https://example.com/coffee
EXPIRING 2026-12-22  [未领]  示例游戏礼包  游戏  价值¥60.00/实付¥0.01  【真0元】  https://example.com/game
```

只看未领的；含今天，`--days` 默认 3。

### expired：已过期未领

```bash
python3 main.py $F expired
```

```text
EXPIRED 2026-12-10  [未领]  示例过期券  餐饮  价值¥9.00/实付¥3.00  【已过期9天】  https://example.com/old
```

加 `--include-all` 会连已领 / 放弃的一起列。

### search：搜索

```bash
python3 main.py $F search 咖啡
```

```text
2026-12-19  [未领]  示例咖啡券  餐饮  价值¥15.00/实付¥0.00  【真0元·今日到期】  https://example.com/coffee
```

在名称、链接、类别、地区、来源、备注里找，不区分大小写；
可再加 `--category` / `--status` 缩小范围。

### stats：统计

```bash
python3 main.py $F stats
```

```text
总记录：4 条
按状态：未领 4，已领 0，放弃 0
今日到期（未领）：1 条；3 天内到期（未领）：2 条；已过期未领：1 条

按类别（总数 / 未领）：
  餐饮：2 / 2
  云服务：1 / 1
  游戏：1 / 1

总价值（全部）：¥184.00；未领价值：¥184.00；已领价值：¥0.00
总实付（全部）：¥3.01；已领实付：¥0.00
真0元数量：3 条（未领且未过期 3 条）——口径：总实付含运费 ≤ ¥0.01，砍一刀/付费会员不算
需绑卡（未领）：1 条
```

### report：Markdown 日报小节

```bash
python3 main.py $F report --days 3
```

```markdown
# 羊毛日报小节（2026-12-19）

> 真0元口径：总实付（含运费）≤ ¥0.01；砍一刀/助力/付费会员不算，实付未知不算。需绑卡的活动领取前先确认是否会自动续费。

## 今日到期（1）

- **示例咖啡券**｜到期 2026-12-19（今日到期）｜餐饮｜深圳｜价值 ¥15.00｜实付 ¥0.00｜【真0元·今日到期】｜[链接](https://example.com/coffee)

## 未来 3 天内到期（不含今日）（1）

- **示例游戏礼包**｜到期 2026-12-22（还剩 3 天）｜游戏｜线上｜价值 ¥60.00｜实付 ¥0.01｜【真0元】｜[链接](https://example.com/game)

## 真0元（总实付含运费 ≤ ¥0.01）（3）

- **示例咖啡券**｜到期 2026-12-19（今日到期）｜餐饮｜深圳｜价值 ¥15.00｜实付 ¥0.00｜【真0元·今日到期】｜[链接](https://example.com/coffee)
- **示例游戏礼包**｜到期 2026-12-22（还剩 3 天）｜游戏｜线上｜价值 ¥60.00｜实付 ¥0.01｜【真0元】｜[链接](https://example.com/game)
- **示例云试用**｜到期 2026-12-28（还剩 9 天）｜云服务｜价值 ¥100.00｜实付 ¥0.00｜【真0元·需绑卡】｜[链接](https://example.com/cloud)

## 需绑卡提醒（1）

- **示例云试用**｜到期 2026-12-28（还剩 9 天）｜云服务｜价值 ¥100.00｜实付 ¥0.00｜【真0元·需绑卡】｜[链接](https://example.com/cloud)

## 已过期未领（1）

- **示例过期券**｜到期 2026-12-10（已过期 9 天）｜餐饮｜价值 ¥9.00｜实付 ¥3.00｜【已过期9天】｜[链接](https://example.com/old)
```

直接贴进日报就能用。想存成文件：`python3 main.py report --days 3 --output /tmp/report.md`。

### claim / drop / remove：改状态、删除

名称可以只写一部分，只要能唯一匹配；匹配到多条会报错并列出候选，
这时写全名称或加 `--url 链接` 精确指定。

```bash
python3 main.py $F claim 咖啡
# 已标记已领：示例咖啡券（到期 2026-12-19）

python3 main.py $F drop 示例过期券
# 已标记放弃：示例过期券（到期 2026-12-10）

python3 main.py $F remove 示例过期券
# 已删除：示例过期券（到期 2026-12-10）
```

### export：导出 JSON / Markdown

```bash
python3 main.py $F export json
```

```json
[
  {
    "name": "示例咖啡券",
    "expires": "2026-12-19",
    "url": "https://example.com/coffee",
    "category": "餐饮",
    "value": 15.0,
    "cost": 0.0,
    "card_required": false,
    "region": "深圳",
    "status": "已领",
    "added": "2026-12-19",
    "source": "",
    "note": "",
    "true_zero": true
  }
]
```

（上面只截了第一条；实际会导出全部记录。金额是数字，未知为 `null`；
`card_required` 是布尔；多一个派生字段 `true_zero`。）

```bash
python3 main.py $F export markdown
```

```markdown
| 名称 | 到期日 | 类别 | 价值 | 实付 | 真0元 | 需绑卡 | 地区 | 状态 | 添加日期 | 来源 | 链接 | 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 示例咖啡券 | 2026-12-19 | 餐饮 | ¥15.00 | ¥0.00 | 是 | 否 | 深圳 | 已领 | 2026-12-19 |  | [链接](https://example.com/coffee) |  |
| 示例游戏礼包 | 2026-12-22 | 游戏 | ¥60.00 | ¥0.01 | 是 | 否 | 线上 | 未领 | 2026-12-19 |  | [链接](https://example.com/game) |  |
| 示例云试用 | 2026-12-28 | 云服务 | ¥100.00 | ¥0.00 | 是 | 是 |  | 未领 | 2026-12-19 |  | [链接](https://example.com/cloud) |  |
```

两种导出都支持 `--output 文件` 写文件而不是打印。

### import：导入 CSV（自动去重）

仓库里有示例数据 `examples/sample.csv`（全部虚构，链接都是 example.com，
无邀请码），可以先拿它练手。导入到一个新文件：

```bash
python3 main.py --file /tmp/freebies-import.csv import examples/sample.csv --dry-run
# 导入完成（预览，未写入）：新增 9 条，跳过重复 0 条，跳过无效 0 条。

python3 main.py --file /tmp/freebies-import.csv import examples/sample.csv
# 导入完成：新增 9 条，跳过重复 0 条，跳过无效 0 条。
```

再导入一次，全部被去重跳过（每条都会说明原因）：

```text
导入完成：新增 0 条，跳过重复 9 条，跳过无效 0 条。
  第 2 行：跳过重复（名称+URL 已存在）：示例：游戏平台每周免费游戏
  第 3 行：跳过重复（名称+URL 已存在）：示例：咖啡店免费券
  …（其余每行一条，略）
```

导入文件的要求：

- 至少有名称和到期日两列；表头可以用英文（`name,expires,url,...`，
  旧版四列也行），也可以用中文（`名称,到期日,链接,类别,价值,实付,需绑卡,地区,状态,备注`）。
- 与已有数据重复、或文件内部互相重复的行，跳过并计数；
  日期非法、缺名称等无效行也跳过，并报出行号和原因，其余行照常导入。
- `--dry-run` 只预览结果，不写文件。

## 跑测试

```bash
python3 -m unittest -v
```

测试用临时文件和固定的 `--today`，不碰你真实的 `freebies.csv`。
覆盖：add 去重（名称+URL / URL 规范化 / `--force`）、日期与金额校验、
soon / expired、claim / drop / remove、stats / report、旧版四列 CSV 兼容、
真 0 元判定（0.01 算、运费不算、砍一刀不算、付费会员不算、未知不算）、
import 去重与中文表头、export、search、list 筛选排序。

## 文件结构

```text
daily-freebies-tracker/
├── main.py            # 全部逻辑，零依赖
├── test_main.py       # unittest 测试
├── examples/
│   └── sample.csv     # 虚构示例数据（无真实账号 / 邀请码）
├── README.md
├── .gitignore         # freebies.csv 等不提交
└── freebies.csv       # 你的真实数据（运行时生成，不提交）
```

## 常见问题

- **同一链接下一期活动加不进去？** 去重以链接为准，加 `--force`，
  或给链接加一个区分参数（如 `?week=2027-01-01`，注意 `utm_*` 参数会被忽略）。
- **claim 时说匹配到多条？** 名称写全，或加 `--url 链接`。
- **日期必须写成什么样？** `YYYY-MM-DD`，如 `2026-12-25`；
  `2026/12/25`、`2026-02-30` 这类会被拒绝。
- **实付到底填什么？** 你实际付出去的总钱数，含运费、含税费。
  商品 0 元 + 运费 5 元，就填 `5`，这样才不会被误判成真 0 元。
- **数据会不会丢？** 保存时先写临时文件再原子替换；CSV 本身也可以随时备份、
  用表格软件打开。真实数据文件 `freebies.csv` 已在 `.gitignore` 里，
  别把邀请码、账号、密码写进任何字段。
