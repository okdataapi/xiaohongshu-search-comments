# 小红书评论怎么采集？输入关键词，搜笔记、挑评论最多的几篇，评论导出成 Excel / CSV

小红书评论采集工具：给 `xhs_search_comments.py` 一个关键词，它先搜一页笔记（标题、点赞、评论、收藏、作者、链接），
再挑评论最多的几篇把评论导出来（评论内容、点赞、回复数、IP 属地、时间）；手里已经有笔记链接或分享文字，就用 `--url` 直接导评论。
结果存成 Excel 能直接打开的 CSV，也能另存 `.xlsx` 和 JSON Lines。**不用登录小红书，不用 Cookie，不开浏览器，也不用自己写爬虫**：
一个 Python 文件，只用标准库，Python 3.9 以上就能跑。

适合：小红书笔记搜索加评论导出，看一个品类、一个产品大家在问什么、夸什么、吐槽什么；竞品口碑和种草内容调研；把评论喂给 AI 归纳。

[网页版：小红书评论查看](https://okdata.online/zh/tools/xiaohongshu-comments/?src=gh-xiaohongshu-search-comments) ·
[网页版：小红书笔记搜索](https://okdata.online/zh/tools/xiaohongshu-search/?src=gh-xiaohongshu-search-comments) ·
[注册拿 Key](https://okdata.online/zh/signup/?src=gh-xiaohongshu-search-comments)（新 key 自带 $0.20 试用额度） ·
[English](#english)

## 安装

```bash
npx skills add okdataapi/xiaohongshu-search-comments     # 装成 AI 助手的 Skill（Claude Code、Codex、Cursor 等）
# 或者直接用脚本：
git clone https://github.com/okdataapi/xiaohongshu-search-comments && cd xiaohongshu-search-comments
```

## 用法

```bash
export OKDATA_API_KEY=okd_...      # 或者 cp .env.example .env 再填进去；不要写进代码或提交到仓库

python3 xhs_search_comments.py "护手霜推荐"                                   # 搜一页，评论最多的 1 篇导 1 页评论
python3 xhs_search_comments.py "露营装备" --sort popular --time week --notes 3  # 一周内最热，前 3 篇各导 1 页评论
python3 xhs_search_comments.py "防晒喷雾" --pick 2,5 --comment-pages 2 --xlsx    # 指定第 2、5 篇，各 2 页评论，另存 Excel
python3 xhs_search_comments.py --url "https://www.xiaohongshu.com/explore/<笔记ID>" --url "<另一篇的分享文字>"
python3 xhs_search_comments.py "护手霜推荐" --notes 5 --comment-pages 3 --dry-run  # 只看计划和最多花多少，不调用
```

还没有 Key 也可以先跑：脚本只打印每一步多少钱、最多花多少和去哪注册，不调用收费接口。

`--url` 收 `xiaohongshu.com/explore/…` 链接、24 位的笔记 ID，也收 App 里复制的分享文字（`xhslink.com` 短链）；短链要先解析一次笔记，多一次调用。
搜索词用中文能搜到多得多的笔记。

## 真实运行

2026 年 12 月 18 日，搜“护手霜推荐”，取评论最多的一篇读一页评论：

```text
$ python3 xhs_search_comments.py "护手霜推荐" --notes 1 --comment-pages 1 --hide-names --json --budget 0.1
计划：搜索 1 次 $0.045；1 篇笔记 × 最多 1 页评论，每页 $0.045；最多 $0.09
搜索“护手霜推荐”：18 篇笔记，扣费 $0.045
  选了 #12：搜了一晚上，成功避雷所有护手霜 感觉所有护手霜都不保湿[哭惹（379 条评论）
[6ae0809e0000000027023970]
  评论第 1 页：15 条，扣费 $0.045
笔记 18 篇，评论 15 条，存到 out/护手霜推荐/notes.csv, out/护手霜推荐/notes.jsonl, out/护手霜推荐/comments.csv, out/护手霜推荐/comments.jsonl
调用 2 次，共扣费 $0.09，余额 $…。
```

两张表的前几行在 [examples/hand-cream/](examples/hand-cream/)（用了 `--hide-names`，作者和评论者昵称换成了 用户1、用户2……，链接去掉了参数）。

`notes.csv`：

| rank | title | likes | comments | favorites |
|---:|---|---:|---:|---:|
| 1 | 冬天也要注意保湿 | 716 | 15 | 80 |
| 2 | 手纹党必囤！干纹手都被整嫩了!! | 14435 | 74 | 10513 |
| 3 | 护手霜大王在此！安野屋的每一支都在这了 | 1281 | 99 | 363 |

`comments.csv`：

| published_at_beijing | text | likes | replies | ip_location |
|---|---|---:|---:|---|
| 2026-12-17 16:56:22 | 闺蜜推荐的这个，超级好闻，很可爱，不是那种油腻的那种，滋润又清爽的感觉…… | 3 | 0 | 北京 |
| 2026-12-16 13:37:47 | 试试大白兔（做大白兔奶糖）那个公司出的护手霜，一开始比较油润，擦几下手很快就不油了…… | 0 | 0 | 陕西 |
| 2026-12-14 18:59:10 | 护手霜你就在超市买五块钱一袋特别好用 也不腻 没必要买那么贵的 | 0 | 0 | 陕西 |

## 导出哪些列

关键词模式存到 `out/<关键词>/`，`--url` 模式存到 `out/links/`（带 BOM，Excel 打开中文不乱码）；加 `--xlsx` 另存 `.xlsx`，加 `--json` 另存 `.jsonl`。

`notes.csv`（搜索结果，一行一篇）：`rank` 搜索排名，`note_id`，`title` 标题，`text` 正文摘要，`type`（`image` 图文 / `video` 视频），
`published_at_beijing` 发布时间，`likes` / `comments` / `favorites` / `shares` 点赞、评论、收藏、分享，`author_name` / `author_id` 作者，`url` 链接。

`comments.csv`（一行一条评论）：

| 列 | 意思 |
|---|---|
| `note_id` / `note_title` | 评论所在的笔记 |
| `comment_id` / `reply_to` | 评论 ID；是回复时 `reply_to` 是它回复的那条 |
| `published_at_beijing` / `published_at_utc` | 发布时间，北京时间和 UTC 各一列 |
| `text` | 评论内容，表情写成 `[哭惹R]` 这样 |
| `likes` / `replies` | 点赞数和这条评论下的回复数 |
| `ip_location` | IP 属地，平台给了才有 |
| `author_name` / `author_id` | 评论者昵称和 ID（`--hide-names` 时换成 用户1、用户2……） |

评论里的 `[搜索高亮]`、`[goods]` 这类标记是小红书自己加的，原样保留。

以 `=`、`+`、`-`、`@` 开头的文字，CSV 里会在前面加一个 `'`，免得 Excel 把它当公式执行；要原样的文字用 `--xlsx` 或 `--json`。

## 花多少

| 做什么 | 接口 | 价格 |
|---|---|---|
| 关键词搜笔记，一页约 20 篇（`--url` 时跳过） | `xiaohongshu.search.notes` | $0.045 / 次 |
| 笔记评论，一页十来条 | `xiaohongshu.list.note_comments` | $0.045 / 页 |
| 解析 xhslink 短链或分享文字 | `xiaohongshu.get.note` | $0.045 / 次 |

价格以 [接口目录](https://api.okdata.online/v1/catalog) 为准，脚本每次运行前会读一次。按次计费，没有订阅，详见 [计费说明](https://okdata.online/zh/docs/billing/?src=gh-xiaohongshu-search-comments)。

- 默认（搜一次 + 1 篇 × 1 页评论）最多 $0.09；`--notes 3 --comment-pages 2` 最多 $0.315。开跑前先打印最多花多少，超过 `--budget`（默认 $0.5）就不跑。
- 翻页时和前面重复的评论按 ID 去掉；一整页都重复就不再往下翻。
- 每次调用带一个新的 `Idempotency-Key`；网络断了重试同一页时沿用同一个，服务端直接返回第一次的结果。

## 参数

| 参数 | 默认 | 说明 |
|---|---|---|
| 关键词 | | 搜索词，和在小红书搜索框里输入的一样 |
| `--url` | | 笔记链接、分享文字或笔记 ID，可以给多次；给了就不搜索 |
| `--sort` | `general` | 搜索排序：`general` 综合，`latest` 最新，`popular` 最热 |
| `--type` | `all` | `all`、`video` 只看视频、`image` 只看图文 |
| `--time` | `all` | `all`、`day` 一天内、`week` 一周内、`half_year` 半年内 |
| `--notes N` | 1 | 导出评论最多的 N 篇的评论 |
| `--pick` | | 改成按搜索排名挑笔记，如 `2,5` |
| `--comment-pages N` | 1 | 每篇读几页评论 |
| `--comment-sort` | 平台顺序 | `latest` 最新在前，`most_liked` 点赞最多在前 |
| `--hide-names` | 关 | 作者和评论者昵称换成 用户1、用户2……，正文里的 @昵称 换成 @某用户 |
| `--xlsx` | 关 | 另存 Excel（需要 `pip install openpyxl`） |
| `--json` | 关 | 另存 JSON Lines |
| `--out` | `out` | 输出目录 |
| `--budget` | 0.5 | 这次最多花多少美元 |
| `--dry-run` | 关 | 只看计划和最多花多少 |

## 在 AI 助手里用

装成 Skill（`npx skills add okdataapi/xiaohongshu-search-comments`）后直接说：“搜小红书上的‘护手霜推荐’，挑评论最多的三篇，
把评论导出成 Excel，再总结大家最常问的问题，先告诉我最多花多少。”写法见 [SKILL.md](SKILL.md)。

也可以把 okdata 的远程 MCP（`https://api.okdata.online/mcp`）接进 Claude Code、Cursor 等，让 AI 直接调同样的接口。
Claude Code 在项目里放一个 `.mcp.json`，Key 从环境变量 `OKDATA_API_KEY` 读，不写进文件：

```json
{
  "mcpServers": {
    "okdata": {
      "type": "http",
      "url": "https://api.okdata.online/mcp",
      "headers": { "Authorization": "Bearer ${OKDATA_API_KEY}" }
    }
  }
}
```

其他客户端看 [MCP 接入说明](https://okdata.online/zh/mcp/?src=gh-xiaohongshu-search-comments)。只想在 AI 里搜小红书、不导表格，用
[xiaohongshu-search-mcp](https://github.com/okdataapi/xiaohongshu-search-mcp)。

## 常见问题

**采集小红书评论要登录吗？** 不用。脚本用你的 okdata Key 调接口，不需要小红书账号、Cookie 或浏览器，你自己的账号完全不参与，也就不存在被风控的问题。

**能导出一篇笔记的全部评论吗？** 用 `--comment-pages` 多读几页；翻到一整页都是重复的会自动停。

**楼中楼回复的内容能导吗？** 这个脚本导一级评论，回复数在 `replies` 列。回复内容的接口见 [小红书评论回复](https://okdata.online/zh/apis/xiaohongshu/comments/replies/list/?src=gh-xiaohongshu-search-comments)。

**一次能搜多少篇？** 一页约 20 篇。挑出来导评论的篇数由 `--notes` 或 `--pick` 决定。

---

## English

**Xiaohongshu (RedNote) keyword search and comment export, no login.** Give `xhs_search_comments.py` a keyword: it searches one page
of notes (title, likes, comments, saves, author, link), takes the most-commented ones and exports their comments (text, likes, reply count,
IP region, time). Already have note links? `--url` skips the search. Results go to CSV files that open in Excel (`--xlsx` for .xlsx,
`--json` for JSON Lines). No Xiaohongshu account, no cookies, no browser, no scraper to maintain: one Python 3.9+ file, standard library only.

```bash
git clone https://github.com/okdataapi/xiaohongshu-search-comments && cd xiaohongshu-search-comments
export OKDATA_API_KEY=okd_...
python3 xhs_search_comments.py "护手霜推荐" --notes 3 --comment-pages 2 --xlsx
```

A search is $0.045 and a page of comments $0.045, pay per call with no subscription: the default run (one search, one page of comments
on one note) costs at most $0.09, and the script prints the most a run can cost before it starts. Chinese keywords find far more notes.
Without a key it prints the plan and where to sign up, and calls nothing.
[Get a key](https://okdata.online/signup/?src=gh-xiaohongshu-search-comments): a new key comes with $0.20 of trial credit.
[Search docs](https://okdata.online/apis/xiaohongshu/notes/search/?src=gh-xiaohongshu-search-comments) ·
[Comments docs](https://okdata.online/apis/xiaohongshu/notes/comments/list/?src=gh-xiaohongshu-search-comments) ·
[MCP server](https://okdata.online/mcp/?src=gh-xiaohongshu-search-comments)

## 说明

- 这是 [okdata](https://okdata.online/zh/?src=gh-xiaohongshu-search-comments) 的示例工具，和小红书没有关系；脚本只调用 okdata 的接口，本身没有爬虫。
- 只导出公开笔记和评论。请尊重作者和评论者的隐私：分析说了什么，不要给人建档；分享导出结果前用 `--hide-names`。
- 测试：`python3 -m unittest discover -s tests`（本地模拟服务器，不联网、不花钱）。
- 问题和建议请提 issue。MIT 许可证。
