# advisor-outreach-skill

一个通用化的 **导师套磁邮件草稿自动化 Skill**：根据你的个人资料、导师清单和逐位导师核验过的研究方向，生成个性化 Markdown + `.eml` 草稿，并做发送前校验。**只生成草稿，不自动发信。**

源于个人保研套磁工作流，已去除全部个人信息，保留可复用的结构、校验规则与脚本。

## 特性

- **逐导师核验**：每封邮件的正文只来自 `reviewed-email-specs.json` 的已核验规格（含官方来源链接与核验日期）。
- **双重产物**：同一封邮件同时生成 Markdown（可读、可审阅）与 `.eml`（可直接用邮件客户端打开）。
- **硬性校验**：缺来源/缺邮箱/排名冲突/禁用词/占位符/正文过长/相似度过高/附件非 PDF 都会阻断生成。
- **防重复打扰**：`send_log.csv` 记录已联系导师，sent/read/replied 记录永久跳过，冷却期内不重复生成。
- **总开关**：`settings.outreach_enabled` 可一键停用整条流程。
- **纯标准库**：Python 3.10+，无第三方依赖；PowerShell 包装脚本（Windows）。

## 目录结构

```text
advisor-outreach-skill/
├─ SKILL.md                       # Codex/Agent 可直接加载的 Skill 说明
├─ README.md
├─ docs/optional-adapters.md     # 可选适配器复现指南（Daily 注入 / 邮箱大师同步）
├─ references/
│  ├─ daily-outreach-config.example.json
│  ├─ reviewed-email-specs.example.json
│  ├─ user-profile.example.md
│  ├─ advisor-list.example.yaml
│  └─ email-style.md
├─ scripts/
│  ├─ generate_daily_drafts.py   # 核心：筛选候选、校验、生成 md + eml、写日志
│  ├─ repair_eml_headers.py      # 修复历史 .eml 缺失的基础邮件头
│  ├─ daily-outreach.ps1         # 每日入口（检查开关 → 生成草稿）
│  └─ set-outreach-switch.ps1    # 开关 outreach_enabled
├─ assets/                       # 放你的简历 PDF（.gitignore 排除）
└─ data/                         # send_log.csv 生成于此（.gitignore 排除）
```

## 快速开始

1. 克隆/下载本仓库后，复制示例为实际配置（实际配置文件已被 `.gitignore` 排除，不会误提交）：

   ```powershell
   Copy-Item references\daily-outreach-config.example.json references\daily-outreach-config.json
   Copy-Item references\reviewed-email-specs.example.json  references\reviewed-email-specs.json
   Copy-Item references\user-profile.example.md            references\user-profile.md
   ```

2. 编辑这三个文件，并把简历 PDF 放到 `assets/resume.pdf`（或改 `attachment_paths` 指向你的文件）：
   - `daily-outreach-config.json`：你的 `student` 信息 + `schools[].advisors[]`；`settings.attachment_paths` 指向你的 PDF。
   - `reviewed-email-specs.json`：键名 `学校-导师`，每个导师一条；`source_url` 必须是导师官方主页/官方招生页，`verified_at` 为核验日期；`direction` / `evidence` / `connection` / `ask` 被拼成正文。
   - `user-profile.md`：可选的连贯资料；若写了 `- Rank: 1/10`，会与配置的 `student.rank` 做一致性校验。
3. 先干跑，再生成：

   ```powershell
   python .\scripts\generate_daily_drafts.py --dry-run
   python .\scripts\generate_daily_drafts.py
   ```

4. 到 `drafts/YYYY-MM-DD/` 里检查 `.md` 和 `.eml`，用邮件客户端打开 `.eml`（`X-Unsent: 1`），人工核对后发送。

## 配置字段

`settings`：

| 字段 | 说明 |
|---|---|
| `outreach_enabled` | 总开关，`false` 时脚本直接退出 |
| `cooldown_days` | 同一导师两次草稿/联系的冷却天数（默认 14） |
| `default_daily_limit_per_school` | 每校每日默认上限；可在 `schools[].daily_limit` 覆盖 |
| `require_email_for_draft` | 缺邮箱时跳过 |
| `attachment_paths` | 首封附件列表，仅允许 PDF |
| `reviewed_email_specs_path` | 留空用 `references/reviewed-email-specs.json` |
| `body_length_range` | `[最小, 最大]` 正文字数（不含署名），默认 `[220, 380]` |
| `forbidden_words` | 正文出现即阻断的词（例如过期背景词） |

`student`：`name`、`school`、`college`、`major`、`grade`、`gpa`、`rank`、`honor`（可选）、`target_admission`、`status`（可选）、`email`、`phone`、`wechat`（可选）、`portfolio_url`（可选）。

`schools[]`：`name`、`daily_limit`、`advisors[]`（`name`、`title`、`email`、`homepage`、`research_interests`、`priority`、`status`、可选 `eligible_from`）。

`reviewed-email-specs.json` 每条：

```json
"示例大学-王老师": {
  "verified_at": "2026-01-01",
  "source_url": "https://example.edu/wang",
  "direction": "机器人导航与 SLAM",
  "evidence": "导师主页中的方向 + 你的对应经历（1-2 句）",
  "connection": "为什么想继续深入这个方向",
  "ask": "询问名额与匹配度",
  "subject": "硕士研究生报考咨询 - 机器人导航与SLAM - 示例同学",
  "keywords": ["机器人导航", "SLAM"]
}
```

## 安全与隐私

- `.gitignore` 已排除真实配置、`drafts/`、`data/*.csv`、`reports/`；请勿把真实简历、导师邮箱、个人成绩提交到公开仓库。
- 邮件必须人工复核后发送；不要群发，不要编造经历，不要伪造官方来源。
- 本项目不提供任何邮件自动发送能力。

## 与个人版的差异

通用版保留了核心生成、校验、开关与 `.eml` 修复；个人版里依赖特定笔记软件/邮箱客户端的适配脚本（Obsidian Daily 链接注入、网易邮箱大师状态同步）已去掉，复现步骤与数据流见 [docs/optional-adapters.md](docs/optional-adapters.md)。
