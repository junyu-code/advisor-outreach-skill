#!/usr/bin/env python
"""修复历史 .eml 草稿缺失的基础邮件头。

只补充草稿头部，不改正文和附件：
- From / Reply-To：使用配置中的学生邮箱。
- To：优先保留原 To，其次从导师配置或同名 Markdown 草稿中回填。
- Date：使用文件原本修改时间，并显式写为 +0800 时区。
"""

from __future__ import annotations

import csv
import json
import os
import re
from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
from email.utils import format_datetime
from pathlib import Path
from typing import Any


SKILL_DIR = Path(__file__).resolve().parents[1]
CONFIG_PATH = SKILL_DIR / "references" / "daily-outreach-config.json"
DRAFTS_DIR = SKILL_DIR / "drafts"
REPORT_PATH = SKILL_DIR / "reports" / "eml-header-repair-report.csv"
EMAIL_TIMEZONE = timezone(timedelta(hours=8))
EMAIL_RE = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")


def load_config() -> dict[str, Any]:
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def build_advisor_email_map(config: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    by_school_and_name: dict[str, str] = {}
    by_name: dict[str, str] = {}
    duplicate_names: set[str] = set()

    for school in config.get("schools", []):
        school_name = str(school.get("name", "")).strip()
        for advisor in school.get("advisors", []):
            advisor_name = str(advisor.get("name", "")).strip()
            email = str(advisor.get("email", "")).strip()
            if not advisor_name or not email:
                continue
            by_school_and_name[f"{school_name}-{advisor_name}"] = email
            if advisor_name in by_name and by_name[advisor_name] != email:
                duplicate_names.add(advisor_name)
            else:
                by_name[advisor_name] = email

    for name in duplicate_names:
        by_name.pop(name, None)
    return by_school_and_name, by_name


def paired_markdown_email(path: Path) -> str:
    md_path = path.with_suffix(".md")
    if not md_path.exists():
        return ""
    text = md_path.read_text(encoding="utf-8", errors="ignore")
    for line in text.splitlines():
        if "收件人" not in line:
            continue
        match = EMAIL_RE.search(line)
        if match:
            return match.group(0)
    return ""


def configured_to_addr(path: Path, by_school_and_name: dict[str, str], by_name: dict[str, str]) -> str:
    stem = path.stem
    if stem in by_school_and_name:
        return by_school_and_name[stem]
    if stem in by_name:
        return by_name[stem]
    return paired_markdown_email(path)


def set_header(msg, name: str, value: str) -> None:
    if not value:
        return
    if name in msg:
        msg.replace_header(name, value)
    else:
        msg[name] = value


def repair_one(path: Path, from_addr: str, by_school_and_name: dict[str, str], by_name: dict[str, str]) -> dict[str, str]:
    stat = path.stat()
    msg = BytesParser(policy=policy.SMTP).parsebytes(path.read_bytes())

    original_from = msg.get("From", "")
    original_to = msg.get("To", "")
    original_date = msg.get("Date", "")
    to_addr = original_to or configured_to_addr(path, by_school_and_name, by_name)
    date_header = format_datetime(datetime.fromtimestamp(stat.st_mtime, EMAIL_TIMEZONE))

    set_header(msg, "From", from_addr)
    set_header(msg, "Reply-To", from_addr)
    if to_addr:
        set_header(msg, "To", to_addr)
    set_header(msg, "Date", date_header)

    path.write_bytes(bytes(msg))
    os.utime(path, (stat.st_atime, stat.st_mtime))

    return {
        "path": str(path.relative_to(SKILL_DIR)),
        "from_before": original_from,
        "from_after": msg.get("From", ""),
        "to_before": original_to,
        "to_after": msg.get("To", ""),
        "date_before": original_date,
        "date_after": msg.get("Date", ""),
        "to_status": "ok" if msg.get("To", "") else "missing_email",
    }


def main() -> int:
    config = load_config()
    from_addr = str(config.get("student", {}).get("email", "")).strip()
    if not from_addr:
        raise RuntimeError("配置中缺少 student.email，无法写入 From。")

    by_school_and_name, by_name = build_advisor_email_map(config)
    rows = [
        repair_one(path, from_addr, by_school_and_name, by_name)
        for path in sorted(DRAFTS_DIR.rglob("*.eml"))
    ]

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with REPORT_PATH.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "path",
                "from_before",
                "from_after",
                "to_before",
                "to_after",
                "date_before",
                "date_after",
                "to_status",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)

    missing_to = sum(1 for row in rows if row["to_status"] != "ok")
    print(f"Repaired {len(rows)} .eml draft(s). Missing To after repair: {missing_to}.")
    print(f"Report: {REPORT_PATH.relative_to(SKILL_DIR)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
