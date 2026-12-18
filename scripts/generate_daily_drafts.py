#!/usr/bin/env python
"""生成逐导师核验的套磁草稿，不发送邮件。

reviewed-email-specs.json 是邮件正文的唯一真源。Markdown 和 .eml 在同一次
渲染中生成，并在写入后做正文、收件人、主题和附件校验。
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from difflib import SequenceMatcher
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.policy import SMTP
from email.utils import format_datetime
import hashlib
import json
from mimetypes import guess_type
from pathlib import Path
import re
from typing import Any


SKILL_DIR = Path(__file__).resolve().parents[1]
CONFIG_PATH = SKILL_DIR / "references" / "daily-outreach-config.json"
PROFILE_PATH = SKILL_DIR / "references" / "user-profile.md"
DEFAULT_SPECS_PATH = SKILL_DIR / "references" / "reviewed-email-specs.json"
LOG_PATH = SKILL_DIR / "data" / "send_log.csv"
MAILMASTER_STATUS_PATH = SKILL_DIR / "data" / "mailmaster_status.csv"
DRAFTS_DIR = SKILL_DIR / "drafts"
EMAIL_TIMEZONE = timezone(timedelta(hours=8))

LOG_FIELDS = ["date", "school", "advisor", "email", "subject", "status", "draft_path", "eml_path", "notes"]
HARD_CONTACT_STATUSES = {
    "contacted",
    "sent",
    "reviewed",
    "read",
    "unread_72h",
    "replied",
    "replied_positive",
    "replied_rejected",
    "rejected",
}
MAILMASTER_CONTACT_STATUSES = {"sent", "read", "unread_72h", "replied", "replied_positive", "replied_rejected"}
DRAFT_STATUSES = {"drafted", "reviewed"}
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
PLACEHOLDER_RE = re.compile(r"待补|占位|TODO|\[[^\]]+\]")


@dataclass(frozen=True)
class Candidate:
    school: dict[str, Any]
    advisor: dict[str, Any]


def load_config() -> dict[str, Any]:
    with CONFIG_PATH.open("r", encoding="utf-8") as handle:
        config = json.load(handle)
    configured_rank = str(config.get("student", {}).get("rank", "")).strip()
    profile_rank = load_profile_rank()
    if profile_rank and configured_rank != profile_rank:
        raise ValueError(
            f"学生排名来源不一致：daily-outreach-config.json={configured_rank or '空'}，"
            f"user-profile.md={profile_rank or '空'}"
        )
    return config


def load_profile_rank() -> str:
    """从可编辑个人资料读取排名（若存在），防止结构化配置悄悄漂移。"""
    if not PROFILE_PATH.exists():
        return ""
    text = PROFILE_PATH.read_text(encoding="utf-8")
    match = re.search(r"(?im)^\s*-\s*Rank\s*:\s*.*?(\d+\/\d+)\s*$", text)
    return match.group(1) if match else ""


def load_specs(config: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw_path = config.get("settings", {}).get("reviewed_email_specs_path", "")
    specs_path = Path(str(raw_path)) if raw_path else DEFAULT_SPECS_PATH
    if not specs_path.is_absolute():
        specs_path = SKILL_DIR / specs_path
    with specs_path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def outreach_enabled(config: dict[str, Any]) -> bool:
    return bool(config.get("settings", {}).get("outreach_enabled", True))


def ensure_log() -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not LOG_PATH.exists():
        with LOG_PATH.open("w", encoding="utf-8", newline="") as handle:
            csv.DictWriter(handle, fieldnames=LOG_FIELDS).writeheader()


def read_log() -> list[dict[str, str]]:
    ensure_log()
    with LOG_PATH.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_log(rows: list[dict[str, str]]) -> None:
    ensure_log()
    with LOG_PATH.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=LOG_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def append_log(rows: list[dict[str, str]]) -> None:
    """按日期、学校、导师去重写回，避免重复生成造成重复日志。"""
    if not rows:
        return
    current = read_log()
    keys = {(row.get("date", ""), row.get("school", ""), row.get("advisor", "")) for row in rows}
    kept = [row for row in current if (row.get("date", ""), row.get("school", ""), row.get("advisor", "")) not in keys]
    for row in rows:
        kept.append({field: row.get(field, "") for field in LOG_FIELDS})
    write_log(kept)


def parse_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def safe_filename(value: str) -> str:
    value = re.sub(r'[<>:"/\\|?*\s]+', "-", value.strip())
    return value.strip("-") or "draft"


def advisor_key(school: str, advisor: str) -> str:
    return f"{school}-{advisor}"


def advisor_label(school: str, advisor: str) -> str:
    return f"{advisor}-{school}"


def markdown_url_link(url: str, label: str) -> str:
    url = url.strip()
    return f"[{label}](<{url}>)" if url else ""


def configured_attachment_paths(config: dict[str, Any]) -> list[Path]:
    settings = config.get("settings", {})
    raw_paths = settings.get("attachment_paths", [])
    if not raw_paths and settings.get("attachment_path"):
        raw_paths = [settings["attachment_path"]]
    paths: list[Path] = []
    for raw_path in raw_paths:
        path = Path(str(raw_path)).expanduser()
        paths.append(path if path.is_absolute() else SKILL_DIR / path)
    return paths


def attachment_label(config: dict[str, Any]) -> str:
    attachments = configured_attachment_paths(config)
    if attachments:
        return "、".join(path.name for path in attachments)
    return config.get("settings", {}).get("attachment_name", "简历.pdf")


def read_mailmaster_contacted_emails() -> set[str]:
    """读取邮箱大师已发送/已读/已回复邮箱，任何模式都不能绕过。"""
    if not MAILMASTER_STATUS_PATH.exists():
        return set()
    contacted: set[str] = set()
    with MAILMASTER_STATUS_PATH.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            email = (row.get("email") or "").strip().lower()
            status = (row.get("status") or "").strip()
            if email and status in MAILMASTER_CONTACT_STATUSES:
                contacted.add(email)
    return contacted


def contacted_in_log(log: list[dict[str, str]], school: str, advisor: str, email: str) -> bool:
    email = email.lower()
    return any(
        row.get("status") in HARD_CONTACT_STATUSES
        and ((row.get("school") == school and row.get("advisor") == advisor) or (email and row.get("email", "").lower() == email))
        for row in log
    )


def selected_count_today(log: list[dict[str, str]], school: str, target_date: date) -> int:
    return sum(
        1
        for row in log
        if row.get("date") == target_date.isoformat()
        and row.get("school") == school
        and row.get("status") in DRAFT_STATUSES | HARD_CONTACT_STATUSES
    )


def contacted_recently(log: list[dict[str, str]], school: str, advisor: str, target_date: date, cooldown_days: int) -> bool:
    for row in log:
        if row.get("school") != school or row.get("advisor") != advisor or row.get("status") not in DRAFT_STATUSES | HARD_CONTACT_STATUSES:
            continue
        try:
            last = parse_date(row.get("date", ""))
        except ValueError:
            continue
        if 0 <= (target_date - last).days < cooldown_days:
            return True
    return False


def select_candidates(
    config: dict[str, Any],
    log: list[dict[str, str]],
    target_date: date,
    force: bool = False,
    all_eligible: bool = False,
) -> list[Candidate]:
    if not outreach_enabled(config):
        return []
    settings = config.get("settings", {})
    cooldown_days = int(settings.get("cooldown_days", 14))
    default_limit = int(settings.get("default_daily_limit_per_school", 1))
    require_email = bool(settings.get("require_email_for_draft", True))
    mailmaster_contacted_emails = read_mailmaster_contacted_emails()
    selected: list[Candidate] = []

    for school in config.get("schools", []):
        school_name = school["name"]
        limit = int(school.get("daily_limit", default_limit))
        existing_today = selected_count_today(log, school_name, target_date)
        if not all_eligible and existing_today >= limit:
            continue
        advisors = sorted(school.get("advisors", []), key=lambda item: int(item.get("priority", 9999)))
        count = existing_today
        for advisor in advisors:
            if advisor.get("status", "pending") != "pending":
                continue
            # 新增导师可设置生效日期，避免历史日期重现未来才核验的候选。
            eligible_from = str(advisor.get("eligible_from", "")).strip()
            if eligible_from and target_date.isoformat() < eligible_from:
                continue
            email = (advisor.get("email") or "").strip().lower()
            if require_email and not email:
                continue
            if email and email in mailmaster_contacted_emails:
                continue
            if contacted_in_log(log, school_name, advisor.get("name", ""), email):
                continue
            if not all_eligible and not force and contacted_recently(log, school_name, advisor.get("name", ""), target_date, cooldown_days):
                continue
            selected.append(Candidate(school=school, advisor=advisor))
            count += 1
            if not all_eligible and count >= limit:
                break
    return selected


def pending_missing_email_advisors(config: dict[str, Any], limit: int = 20) -> list[str]:
    results: list[str] = []
    for school in config.get("schools", []):
        for advisor in school.get("advisors", []):
            if advisor.get("status", "pending") == "pending" and not (advisor.get("email") or "").strip():
                results.append(advisor_label(school.get("name", ""), advisor.get("name", "未知导师")))
                if len(results) >= limit:
                    return results
    return results


def student_intro(student: dict[str, Any]) -> str:
    gpa = student.get("gpa", "")
    rank = student.get("rank", "")
    status = str(student.get("status", "")).strip()
    honor = str(student.get("honor", "")).strip()
    status_part = f"{status}，" if status else ""
    honor_part = f"，曾获{honor}" if honor else ""
    return (
        f"我是{student['name']}，{student['school']}{student['college']}{student['major']}专业{student.get('grade', '')}学生，"
        f"计划申请{student['target_admission']}硕士研究生。{status_part}GPA为{gpa}，排名为{rank}{honor_part}。"
    )


def render_email_body(config: dict[str, Any], school: dict[str, Any], advisor: dict[str, Any], spec: dict[str, Any]) -> str:
    student = config["student"]
    title = advisor.get("title", "老师")
    ask = spec["ask"]
    signature_lines = [
        student["name"],
        f"{student['school']} {student['major']}",
    ]
    website = str(student.get("portfolio_url", "")).strip()
    if website:
        signature_lines.append(f"网站：{website}")
    signature_lines.append(f"电话：{student.get('phone', '')}")
    signature_lines.append(f"邮箱：{student['email']}")
    if student.get("wechat"):
        signature_lines.append(f"微信：{student['wechat']}")
    if "附件" not in ask:
        ask += "附件附上个人简历，供老师参考。"
    return "\n\n".join(
        [
            f"{advisor['name']}{title}您好：",
            student_intro(student),
            f"我关注到您围绕{spec['direction']}开展研究，这与我希望继续深入的方向有直接联系。",
            spec["evidence"],
            spec["connection"],
            ask,
            "祝好！\n\n" + "\n".join(signature_lines),
        ]
    ) + "\n"


def email_body_length(body: str) -> int:
    main = body.split("\n\n祝好！", 1)[0]
    return len(re.sub(r"\s+", "", main))


def body_sha256(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def validate_candidate(
    config: dict[str, Any],
    school: dict[str, Any],
    advisor: dict[str, Any],
    spec: dict[str, Any] | None,
    target_date: date,
) -> tuple[str, str]:
    """返回主题和正文；任何事实冲突都在这里阻断。"""
    label = advisor_label(school["name"], advisor["name"])
    settings = config.get("settings", {})
    min_len, max_len = settings.get("body_length_range", [220, 380])
    if not spec:
        raise ValueError(f"{label} 缺少逐导师核验规格，禁止生成")
    email = (advisor.get("email") or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise ValueError(f"{label} 邮箱无效：{email or '空'}")
    source_url = str(spec.get("source_url", "")).strip()
    if not re.match(r"^https?://", source_url) or not spec.get("verified_at"):
        raise ValueError(f"{label} 缺少官方来源或核验日期")
    if target_date.isoformat() < str(spec["verified_at"]):
        raise ValueError(f"{label} 的核验日期晚于草稿日期")
    subject = str(spec.get("subject", "")).strip()
    body = render_email_body(config, school, advisor, spec)
    student = config["student"]
    if not student.get("rank") or not student.get("gpa"):
        raise ValueError(f"{label} 学生主数据缺少 GPA 或排名，禁止生成")
    required = [student["name"], student["school"], str(student["rank"]), str(student["gpa"]), advisor["name"]]
    missing = [value for value in required if value and value not in body]
    if missing:
        raise ValueError(f"{label} 正文缺少事实：{'、'.join(missing)}")
    rank_values = re.findall(r"(?<![\d.])\d+/\d{2,4}\b", body)
    forbidden = settings.get("forbidden_words", [])
    if any(value != str(student.get("rank", "")) for value in rank_values) or any(word in body for word in forbidden) or PLACEHOLDER_RE.search(body):
        raise ValueError(f"{label} 正文含排名冲突、禁用词或占位符")
    other_schools = {item.get("name", "") for item in config.get("schools", []) if item.get("name") != school["name"]}
    wrong_school = [name for name in other_schools if name and name in body]
    if wrong_school:
        raise ValueError(f"{label} 正文串入其他学校：{'、'.join(wrong_school)}")
    if email_body_length(body) < int(min_len) or email_body_length(body) > int(max_len):
        raise ValueError(f"{label} 正文长度为 {email_body_length(body)} 字，需控制在{min_len}-{max_len}字")
    keyword_hits = sum(1 for keyword in spec.get("keywords", []) if keyword and keyword in body)
    if keyword_hits < 2:
        raise ValueError(f"{label} 个性化关键词不足，只有 {keyword_hits} 个命中")
    if student.get("email") not in body:
        raise ValueError(f"{label} 正文缺少学生邮箱")
    return subject, body


def validate_batch(config: dict[str, Any], candidates: list[Candidate], specs: dict[str, dict[str, Any]], target_date: date) -> dict[tuple[str, str], tuple[str, str]]:
    rendered: dict[tuple[str, str], tuple[str, str]] = {}
    for candidate in candidates:
        key = (candidate.school["name"], candidate.advisor["name"])
        rendered[key] = validate_candidate(config, candidate.school, candidate.advisor, specs.get(advisor_key(*key)), target_date)
    bodies = list(rendered.values())
    for index, (_, body) in enumerate(bodies):
        for other_subject, other_body in bodies[index + 1 :]:
            similarity = SequenceMatcher(None, re.sub(r"\s+", "", body), re.sub(r"\s+", "", other_body)).ratio()
            if similarity >= 0.92:
                raise ValueError(f"邮件正文相似度过高（{similarity:.1%}）：{other_subject}")
    return rendered


def draft_email_datetime(draft_date: date) -> datetime:
    now = datetime.now(EMAIL_TIMEZONE).replace(microsecond=0)
    return now if draft_date == now.date() else datetime.combine(draft_date, time(hour=9), tzinfo=EMAIL_TIMEZONE)


def write_eml(from_addr: str, to_addr: str, subject: str, body: str, path: Path, attachments: list[Path], draft_date: date) -> None:
    message = EmailMessage(policy=SMTP)
    message["X-Unsent"] = "1"
    message["X-Body-SHA256"] = body_sha256(body)
    if from_addr:
        message["From"] = from_addr
        message["Reply-To"] = from_addr
    message["To"] = to_addr
    message["Date"] = format_datetime(draft_email_datetime(draft_date))
    message["Subject"] = subject
    message.set_content(body, subtype="plain", charset="utf-8")
    for attachment in attachments:
        if not attachment.exists():
            raise FileNotFoundError(f"附件不存在：{attachment}")
        if attachment.suffix.lower() != ".pdf":
            raise ValueError(f"首封邮件只允许 PDF 简历附件：{attachment.name}")
        content_type, _ = guess_type(str(attachment))
        maintype, subtype = (content_type or "application/pdf").split("/", 1)
        message.add_attachment(attachment.read_bytes(), maintype=maintype, subtype=subtype, filename=attachment.name)
    path.write_bytes(bytes(message))


def extract_email_body(markdown: str) -> str:
    start_marker = "## 邮件正文"
    end_marker = "## 发送前核对"
    start = markdown.index(start_marker) + len(start_marker)
    end = markdown.index(end_marker, start)
    return markdown[start:end].strip() + "\n"


def draft_paths(school: str, advisor: str, target_date: date) -> tuple[Path, Path]:
    day_dir = DRAFTS_DIR / target_date.isoformat()
    filename = safe_filename(advisor_label(school, advisor))
    current_paths = (day_dir / f"{filename}.md", day_dir / f"{filename}.eml")
    legacy_filename = safe_filename(f"{school}-{advisor}")
    legacy_paths = (day_dir / f"{legacy_filename}.md", day_dir / f"{legacy_filename}.eml")
    # 历史草稿不批量重命名；新命名不存在时，继续复用旧命名的成对文件。
    if any(path.exists() for path in current_paths) or not any(path.exists() for path in legacy_paths):
        return current_paths
    return legacy_paths


def verify_existing_draft_pair(
    markdown_path: Path,
    eml_path: Path,
    config: dict[str, Any],
    advisor: dict[str, Any],
    subject: str,
    body: str,
) -> None:
    """确认可复用草稿仍与当前定稿完全一致，避免重跑时静默沿用旧内容。"""
    if not markdown_path.exists() or not eml_path.exists():
        raise ValueError("草稿文件不完整，必须成对存在")
    markdown = markdown_path.read_text(encoding="utf-8")
    markdown_body = extract_email_body(markdown).replace("\r\n", "\n").rstrip()
    message = BytesParser(policy=policy.default).parsebytes(eml_path.read_bytes())
    plain_part = message.get_body(preferencelist=("plain",))
    if plain_part is None:
        raise ValueError(".eml 缺少纯文本正文")
    eml_body = plain_part.get_content().replace("\r\n", "\n").rstrip()
    expected_filenames = [path.name for path in configured_attachment_paths(config)]
    attachment_filenames = [part.get_filename() or "" for part in message.iter_attachments()]
    if (
        markdown_body != body.rstrip()
        or eml_body != body.rstrip()
        or markdown_body != eml_body
        or (message.get("To") or "").lower() != str(advisor.get("email", "")).lower()
        or message.get("Subject") != subject
        or attachment_filenames != expected_filenames
        or message.get("X-Body-SHA256") != body_sha256(body)
    ):
        raise ValueError("已有草稿与当前定稿、收件人、主题或附件不一致")


def render_markdown(config: dict[str, Any], school: dict[str, Any], advisor: dict[str, Any], spec: dict[str, Any], subject: str, body: str) -> str:
    attachment = attachment_label(config)
    return f"""# {advisor['name']}-{school['name']} 邮件定稿

- 状态：已定稿，未发送
- 收件人：{advisor['email']}
- 官方依据：{markdown_url_link(spec['source_url'], '打开导师主页')}
- 方向核验日期：{spec['verified_at']}
- 附件：{attachment}
- 正文长度（不含署名）：{email_body_length(body)}字
- 正文 SHA256：`{body_sha256(body)}`

## 邮件主题

{subject}

## 邮件正文

{body}
## 发送前核对

- [ ] 核对收件人和导师称谓
- [ ] 打开官方主页，确认招生计划和近期方向
- [ ] 确认 `.eml` 与本定稿正文一致
- [ ] 确认只附上 PDF 简历，不添加无关材料
- [ ] 人工发送后再把状态改为 sent
"""


def write_draft(
    config: dict[str, Any],
    candidate: Candidate,
    spec: dict[str, Any],
    rendered: tuple[str, str],
    target_date: date,
    regenerate_unsent: bool = False,
) -> dict[str, str]:
    school = candidate.school
    advisor = candidate.advisor
    subject, body = rendered
    day_dir = DRAFTS_DIR / target_date.isoformat()
    day_dir.mkdir(parents=True, exist_ok=True)
    markdown_path, eml_path = draft_paths(school["name"], advisor["name"], target_date)
    if (markdown_path.exists() or eml_path.exists()) and not regenerate_unsent:
        raise FileExistsError(f"{advisor_label(school['name'], advisor['name'])} 草稿已存在；如需重建请使用 --regenerate-unsent")
    markdown = render_markdown(config, school, advisor, spec, subject, body)
    attachments = configured_attachment_paths(config)
    write_eml(config["student"].get("email", ""), advisor["email"], subject, body, eml_path, attachments, target_date)
    markdown_path.write_text(markdown, encoding="utf-8")
    parsed = BytesParser(policy=policy.default).parsebytes(eml_path.read_bytes())
    eml_body = parsed.get_body(preferencelist=("plain",)).get_content().replace("\r\n", "\n")
    markdown_body = extract_email_body(markdown).replace("\r\n", "\n")
    if eml_body.rstrip() != markdown_body.rstrip():
        raise ValueError(f"{advisor_label(school['name'], advisor['name'])} Markdown 与 .eml 正文不一致")
    return {
        "date": target_date.isoformat(),
        "school": school["name"],
        "advisor": advisor["name"],
        "email": advisor["email"],
        "subject": subject,
        "status": "drafted",
        "draft_path": markdown_path.relative_to(SKILL_DIR).as_posix(),
        "eml_path": eml_path.relative_to(SKILL_DIR).as_posix(),
        "notes": f"reviewed-spec; body_sha256={body_sha256(body)}; draft-only; requires manual review before sending",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="生成逐导师核验的套磁草稿，不发送邮件。")
    parser.add_argument("--date", default=date.today().isoformat(), help="草稿日期，YYYY-MM-DD。")
    parser.add_argument("--force", action="store_true", help="兼容旧参数：只忽略草稿冷却，不能绕过已联系保护。")
    parser.add_argument("--all-eligible", action="store_true", help="忽略每校日限额和旧草稿冷却，生成所有仍未联系且已核验的导师。")
    parser.add_argument("--regenerate-unsent", action="store_true", help="覆盖同日未发送草稿；仍不会覆盖已发送记录。")
    parser.add_argument("--dry-run", action="store_true", help="只运行预检并打印候选，不写文件。")
    args = parser.parse_args()

    target_date = parse_date(args.date)
    config = load_config()
    if not outreach_enabled(config):
        print("套磁自动化已关闭，未生成草稿。")
        return 0
    attachments = configured_attachment_paths(config)
    if not attachments or any(not path.exists() for path in attachments):
        print("附件预检失败：" + "、".join(str(path) for path in attachments))
        return 2
    specs = load_specs(config)
    log = read_log()
    candidates = select_candidates(config, log, target_date, force=args.force, all_eligible=args.all_eligible)
    if not candidates:
        print("没有可生成的未联系导师。")
        missing_email = pending_missing_email_advisors(config)
        if missing_email:
            print("仍缺邮箱：" + "、".join(missing_email))
        return 0
    try:
        rendered = validate_batch(config, candidates, specs, target_date)
    except (ValueError, KeyError) as exc:
        print(f"发送前预检失败：{exc}")
        return 2
    rows: list[dict[str, str]] = []
    for candidate in candidates:
        key = (candidate.school["name"], candidate.advisor["name"])
        if args.dry_run:
            print(f"通过预检：{advisor_label(key[0], key[1])} - {rendered[key][0]}")
            continue
        markdown_path, eml_path = draft_paths(key[0], key[1], target_date)
        if (markdown_path.exists() or eml_path.exists()) and not args.regenerate_unsent:
            try:
                verify_existing_draft_pair(
                    markdown_path,
                    eml_path,
                    config,
                    candidate.advisor,
                    rendered[key][0],
                    rendered[key][1],
                )
            except ValueError as exc:
                print(f"生成失败：{advisor_label(key[0], key[1])} 的已有草稿不可复用：{exc}；如确认需要覆盖，请使用 --regenerate-unsent")
                return 2
            print(f"已有一致草稿，未覆盖：{advisor_label(key[0], key[1])}")
            continue
        try:
            row = write_draft(config, candidate, specs[advisor_key(*key)], rendered[key], target_date, args.regenerate_unsent)
        except (ValueError, FileExistsError, FileNotFoundError) as exc:
            print(f"生成失败：{exc}")
            return 2
        rows.append(row)
        print(f"已生成：{advisor_label(row['school'], row['advisor'])} -> {row['draft_path']}")
    if rows:
        append_log(rows)
        print(f"已记录 {len(rows)} 份草稿；没有发送任何邮件。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
