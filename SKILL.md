---
name: advisor-outreach
description: Draft and review tailored academic advisor outreach emails for graduate admissions and research-group inquiries. Generates individualized Chinese/English emails from a student profile, advisor list, research interests and professor webpages; supports daily draft automation (Markdown + .eml), reply tracking and safe manual-send workflows. Never sends email automatically.
---

# Advisor Outreach

> 导师套磁邮件草稿生成与核验 Skill。只生成草稿（Markdown + `.eml`），**不发送任何邮件**；所有邮件必须人工核对后在邮件客户端发送。

## Core Rules

- Generate drafts only. Do not send email, log in to mail accounts, scrape private groups, or mass-message advisors.
- Keep every email truthful, specific, and short enough for a busy professor to read in under one minute.
- Do not invent grades, rankings, awards, papers, internships, code repositories, or advisor research directions.
- If a required fact is missing, insert a bracketed placeholder such as `[GPA/rank]` instead of guessing.
- Prefer one clear research connection over generic praise.
- Personalize each email by matching 1–2 advisor directions to 1–2 student experiences.
- Avoid exaggerated language such as "I have long admired" / "your prestigious research".
- For China mainland graduate outreach, default to polite, concise Chinese with a formal but not stiff tone.

## Required Inputs (fill `references/`)

Copy the `.example.*` files and replace them with your own data:

- `user-profile.md`: background, research interests, project highlights, constraints, contact details.
- `daily-outreach-config.json`: structured student data + target schools/advisors + settings.
- `reviewed-email-specs.json`: per-advisor reviewed email specification — **the single source of truth for the email body**.
- `advisor-list.yaml`: optional target advisor list (links, interests, fit notes, priority).
- `email-style.md`: tone, structure, subject patterns, attachment checklist.
- `assets/resume.pdf`: your resume PDF (placeholder included; replace it).

If a resume is provided in `assets/`, extract facts from it but treat `user-profile.md` and the config as editable sources of truth. Resolve conflicts before generating.

## Workflow

1. Read the student profile, config and advisor list.
2. For each advisor, identify the strongest fit angle from their official page/publications, record it in `reviewed-email-specs.json` (`verified_at`, `source_url`, `direction`, `evidence`, `connection`, `ask`, `subject`, `keywords`).
3. Run the draft generator to produce per-advisor Markdown + `.eml` pairs:
   - subject line
   - concise email body
   - source URL + verification date
   - body length + SHA256
   - pre-send checklist
4. Script-level guards block: missing verified source, missing email, rank conflicts, forbidden words, placeholder text, duplicate/too-similar bodies, oversized body, wrong attachment.
5. Human review, then send manually in your mail client.

## Daily Draft Automation

`scripts/generate_daily_drafts.py`:

- reads `references/daily-outreach-config.json`;
- reads `references/reviewed-email-specs.json` as the only reviewed body specification;
- selects up to the configured daily limit per school by priority;
- permanently skips advisors with sent/read/replied/contacted records;
- skips advisors without an email address when `settings.require_email_for_draft` is true;
- writes Markdown drafts under `drafts/YYYY-MM-DD/` and a sibling `.eml` file (`X-Unsent: 1`);
- names files as `导师-学校.md/.eml`;
- validates ranking, school names, body length, keyword coverage, PDF attachment and Markdown/`.eml` body equality;
- appends deduplicated rows + body SHA256 to `data/send_log.csv`;
- never sends email or opens a mail client.

Run:

```powershell
# dry run (no files written)
python .\scripts\generate_daily_drafts.py --dry-run

# generate drafts for today
python .\scripts\generate_daily_drafts.py

# one-off batch for a date
python .\scripts\generate_daily_drafts.py --date 2026-08-11 --all-eligible

# wrapper + switch
.\scripts\daily-outreach.ps1
.\scripts\set-outreach-switch.ps1 -Off
```

Use `--regenerate-unsent` when replacing an existing same-day draft. Never edit `.md` without regenerating the paired `.eml`.

`scripts/repair_eml_headers.py` repairs missing `From`/`Reply-To`/`To`/`Date` headers in existing `.eml` drafts from config and file mtime.

## Default Chinese Email Shape

```text
主题：硕士研究生报考咨询 - [方向关键词] - [姓名]

[老师称谓]您好：

我是[姓名]，[学校][学院][专业][年级]学生，计划申请[年份]级硕士研究生。近期了解到您课题组在[导师方向]方面的研究，尤其是[具体点]，与我希望继续深入的[学生方向]比较契合。

我目前有以下相关经历：[1-2 句概括项目/竞赛/科研，不超过 3 点]。其中，[最相关经历] 让我对 [对应问题] 产生了进一步兴趣。

想请教老师今年是否有硕士招生名额，以及我的背景是否适合报考您的课题组。附件附上我的简历，若老师方便，期待得到您的建议。

祝好！
[姓名]
[学校/专业]
[电话]
[邮箱]
```

## Fit Rationale Format

After each draft, add a short note for the user:

```text
匹配点：...
需要补充：...
风险：...
```

## Follow-Up Rules

- Wait 5–7 days before a first follow-up unless there is an approaching deadline.
- Send at most one follow-up to the same advisor unless they replied.
- Keep follow-up under 120 Chinese characters plus signature.
- Do not imply urgency, entitlement, or that the advisor owes a response.

## Safety and Privacy

- Treat resumes, grades, phone numbers, and email addresses as private.
- Do not commit real personal data, advisor emails, or `data/send_log.csv` to a public repository.
- Do not include ID numbers or unrelated personal details in the first email.
- Recommend PDF attachments with clear names, e.g. `姓名-简历-学校.pdf`.
