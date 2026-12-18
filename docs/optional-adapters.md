# 可选适配器：Obsidian Daily 注入 与 网易邮箱大师同步

通用版只保留「生成草稿」核心。下面两个个人版脚本没有打包进来，因为它们绑定具体软件与本地路径；如果以后用回 Obsidian 或网易邮箱大师，可以按本指南在半小时内复现。

原版完整脚本仍在你的私有归档：`4. 存档/项目归档/保研套磁/自动化/advisor-outreach/scripts/`。

---

## 1. Obsidian Daily 注入（`link_daily_tasks.py`）

### 它做什么

把当天已生成的套磁草稿（`send_log.csv` 里 `date=今天`、`status=drafted` 的行）渲染成一个受控区块，写进 Obsidian 当天的 Daily 笔记：

```markdown
<!-- baoyan-outreach:start -->
### 保研套磁

- [ ] 复核并发送：王老师-示例大学
	- 定稿：[查看定稿](<../../../../drafts/2026-01-02/王老师-示例大学.md>)
	- 草稿：[打开 .eml 草稿](<../../../../drafts/2026-01-02/王老师-示例大学.eml>)
	- 收件人：`wang@example.edu`
	- 主页：[打开主页](<https://example.edu/wang>)
<!-- baoyan-outreach:end -->
```

要点：

- **幂等**：用 `<!-- ...:start/end -->` 标记定位，重复运行只替换标记之间的内容，不会重复堆叠。
- **缺 Daily 自动建**：读 `0. 周期笔记/Templates/Daily.md`，按星期几选工作日/周末块；模板不存在就写最小骨架。
- **插在 `## 日常记录`** 标题下；没有这个标题就追加到文末。
- **总开关**：`settings.outreach_enabled=false` 时直接退出，不改任何笔记。
- **干跑**：`--dry-run` 只打印区块不写文件。

### 复现步骤

1. 从归档复制 `link_daily_tasks.py` 到 `scripts/`，改顶部 3 个常量：

```python
DEFAULT_LIFEOS_ROOT = Path("F:/LifeOS")          # 你的 vault 根
DEFAULT_DAILY_TEMPLATE = Path("0. 周期笔记") / "Templates" / "Daily.md"
# Daily 路径规则：0. 周期笔记/YYYY/Daily/MM/YYYY-MM-DD.md
```

2. 改链接前缀：`daily_markdown_file_link()` 里的 `../../../../` 是从 Daily 笔记回到 vault 根的相对层数（`0. 周期笔记/2026/Daily/07/` 共 4 层）；`draft_eml_link()` 里写死的新路径改成你实际的 drafts 相对路径。
3. 把渲染区块里的 wikilink（保研项目入口、导师链接报告等）换成你自己的入口笔记，或删掉不需要的行。
4. 接进每日流程：在 `daily-outreach.ps1` 里生成草稿之后加一行：

```powershell
python .\scripts\link_daily_tasks.py            # 默认今天
python .\scripts\link_daily_tasks.py --date 2026-01-02 --dry-run
```

5. 注意：脚本通过 `importlib` 复用 `generate_daily_drafts.py` 的 `load_config / read_log / select_candidates`，所以两个脚本必须放在同一目录；如果通用版改名了这些函数，要同步改引用。

---

## 2. 网易邮箱大师状态同步（`sync_mailmaster_status.py`）

### 它做什么

**只读**网易邮箱大师的本地 SQLite 数据库，把「我发出去了 → 对方看了 → 对方回了」同步回你的记录，不发送任何邮件。

数据流：

```text
%LOCALAPPDATA%/Netease/MailMaster/data/app.db  (只读)
        │
        ├─ Account 表：按你的网易邮箱找到 DataPath（邮件实际数据目录）
        ├─ MailMeta 表：LocalId / OrigDate / Mailbox / Subject / Froms / Tos / Summary
        └─ MailContent 表：OrigBody + CompressType（0 明文 / 1 zlib 解压）拼正文纯文本
        ▼
按三类事件归类：
  1) 已发送：发件人 = 你的邮箱，收件人是配置里的导师邮箱
  2) 追踪提醒：来自 mail@service.netease.com，含「已读」→ read / 「72 小时未读」→ unread_72h
  3) 导师回信：发件人 = 导师邮箱（含别名合并），按摘要关键词粗分 replied / replied_positive / replied_rejected
        ▼
输出三处：
  • data/mailmaster_status.csv      状态明细（默认不入库）
  • data/send_log.csv               回写/新增该导师的状态与备注（幂等合并）
  • 00_总览/邮箱大师套磁跟踪.md      带状态的 Markdown 报告
```

### 关键常量（复现时必改）

```python
APP_DB = Path.home() / "AppData/Local/Netease/MailMaster/data/app.db"
USER_EMAIL = "your_name@163.com"          # 原版写死了个人邮箱
SERVICE_EMAIL = "mail@service.netease.com"
OUTREACH_KEYWORDS = [...]                   # 用来判断一封邮件是不是套磁相关（方向词、项目名等）
```

1. 从归档复制脚本到 `scripts/`，改 `USER_EMAIL`、`OUTREACH_KEYWORDS`、`OUTPUT_MD` 与 `SEND_LOG_PATH`。
2. 数据库用 `sqlite3.connect(f"file:{path}?mode=ro", uri=True)` 只读打开；邮箱大师升级后表名/字段可能变，先在 DB Browser for SQLite 里核对 `MailMeta` / `MailContent` / `Account` 三张表。
3. 运行：

```powershell
python .\scripts\sync_mailmaster_status.py
python .\scripts\sync_mailmaster_status.py --dry-run
```

4. 建议顺序：每天 `generate_daily_drafts.py` 生成草稿 → 人工在邮箱大师发送 → 次日（或手动）跑 `sync_mailmaster_status.py` → 再跑 `link_daily_tasks.py` 看 Daily 里哪些还可以催。
5. 隐私：`app.db` 与 `mailmaster_status.csv` 都绝对不能提交到仓库；脚本只读，不会改邮箱大师数据。

### 快速判断值不值得复现

- 你只在网页版/其他客户端发信：**不需要**网易大师脚本，手动改 `send_log.csv` 的 `status` 即可。
- 你每天发信量在 5 封以内：Daily 注入收益有限，直接看 `drafts/` 目录就够。
- 每天 10 封以上、且用邮箱大师发信：两个适配器一起用收益最大，可自动把「谁已读未回」汇总到 Daily。

---

## 3. 其他未纳入个人脚本

| 脚本 | 用途 | 通用版是否需要 |
|---|---|---|
| `discover_advisors.py` | 从学院官网抓导师列表 | 学校页面结构各异，通用价值低 |
| `rank_sustech_mee_faculty.py` | 按个人偏好给南科大某学院老师排序 | 学校/偏好写死，不通用 |
| `list_advisor_links.py` | 汇总导师主页链接 | 可随手改成你的清单 |

通用版保留的入口：`generate_daily_drafts.py`、`repair_eml_headers.py`、`daily-outreach.ps1`、`set-outreach-switch.ps1`。
