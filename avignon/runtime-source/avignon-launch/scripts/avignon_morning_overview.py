#!/usr/local/opt/python@3.15/bin/python3.15

from __future__ import annotations

import argparse
import html
import json
import os
import re
import subprocess
import sys
import urllib.parse
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
FRANK_SCRIPT_DIR = Path("/Users/admin/.frank-launch/runtime/scripts")
if FRANK_SCRIPT_DIR.exists() and str(FRANK_SCRIPT_DIR) not in sys.path:
    sys.path.append(str(FRANK_SCRIPT_DIR))

from frank_google_calendar import calendar_request, ensure_valid_token, load_client_config
from frank_paths import (
    SONAT_EMAIL,
    ai_workspace_root,
    avignon_sent_log,
    frank_google_calendar_client_file,
    frank_google_calendar_token_file,
    machine_label,
)


CENTRAL = ZoneInfo("America/Chicago")
OPS_OPS_DIGEST_SCRIPT = Path("/Users/admin/.frank-launch/runtime/scripts/frank_ops_digest.php")
OUTREACH_EOD_DIGEST_SCRIPT = Path("/Users/werkstatt/ai_workspace/scripts/outreach_eod_digest.php")
OPS_BOOTSTRAP = Path("/Users/werkstatt/ops/bootstrap.php")
SONAT_OPS_OWNER_ID = 3
AVIGNON_EOD_OPS_TASK_ID = int(os.environ.get("AVIGNON_EOD_OPS_TASK_ID", "368753"))
AVIGNON_SIGNATURE = """Avignon

Avignon Rose
Assistant to Sonat Birnecker Hart
KOVAL Distillery
4241 N Ravenswood Ave
Chicago, IL 60613
http://www.koval-distillery.com

X | Instagram | Facebook"""
AVIGNON_HTML_SIGNATURE = """<div class="assistant-signature">
<div>Avignon</div>
<br>
<div>Avignon Rose</div>
<div>Assistant to Sonat Birnecker Hart</div>
<div>KOVAL Distillery</div>
<div>4241 N Ravenswood Ave</div>
<div>Chicago, IL 60613</div>
<div><a href="http://www.koval-distillery.com">http://www.koval-distillery.com</a></div>
<div><a href="http://www.x.com/kovaldistillery">X</a> | <a href="https://www.instagram.com/kovaldistillery">Instagram</a> | <a href="https://www.facebook.com/kovaldistillery">Facebook</a></div>
</div>"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Send Sonat's daily Avignon overview reports.")
    parser.add_argument("--for-date", help="Summary date in YYYY-MM-DD. Defaults to today in America/Chicago.")
    parser.add_argument(
        "--report-type",
        choices=["auto", "morning", "eod"],
        default="auto",
        help="Report to generate. Auto uses morning before noon and EOD from noon onward.",
    )
    parser.add_argument("--to", default=SONAT_EMAIL)
    parser.add_argument("--ops-owner-id", type=int, default=SONAT_OPS_OWNER_ID)
    parser.add_argument("--ops-limit", type=int, default=10)
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=True) + "\n")


def automation_log_path() -> Path:
    return Path(
        os.environ.get(
            "AVIGNON_AUTOMATION_LOG",
            str(ai_workspace_root() / "avignon" / "automation-log.jsonl"),
        )
    ).expanduser()


def avignon_workspace_root() -> Path:
    return Path(
        os.environ.get(
            "AVIGNON_WORKSPACE_ROOT",
            str(ai_workspace_root() / "avignon"),
        )
    ).expanduser()


def load_sent_rows(paths: list[Path]) -> list[dict]:
    rows: list[dict] = []
    for path in paths:
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def already_sent(subject: str, task_id: str, to_addr: str) -> bool:
    workspace_log = avignon_workspace_root() / "sent-log.jsonl"
    for row in load_sent_rows([avignon_sent_log(), workspace_log]):
        if (row.get("task_id") or "") == task_id:
            return True
        if (
            (row.get("subject") or "").strip().lower() == subject.strip().lower()
            and (row.get("to") or "").strip().lower() == to_addr.strip().lower()
        ):
            return True
    return False


def ensure_eod_ops_task_advanced(sent_day: datetime) -> dict:
    if AVIGNON_EOD_OPS_TASK_ID <= 0:
        return {"status": "disabled", "reason": "missing task id"}
    if not OPS_BOOTSTRAP.exists():
        return {"status": "failed", "reason": f"missing {OPS_BOOTSTRAP}"}
    sent_date = sent_day.strftime("%Y-%m-%d")
    php = r'''
require $argv[1];
$taskId = (int) $argv[2];
$sentDate = (string) $argv[3];
if (!preg_match('/^\d{4}-\d{2}-\d{2}$/', $sentDate)) {
    fwrite(STDERR, "invalid sent date");
    exit(2);
}
$pdo = get_tracktime_pdo();
$stmt = $pdo->prepare("
    SELECT a.activityid, a.subject, a.date_start, a.due_date, a.status, a.recurringtype, e.smownerid, e.smcreatorid, e.deleted
    FROM koval_crm.vtiger_activity a
    JOIN koval_crm.vtiger_crmentity e ON e.crmid = a.activityid
    WHERE a.activitytype = 'Task' AND a.activityid = ?
");
$stmt->execute([$taskId]);
$row = $stmt->fetch(PDO::FETCH_ASSOC);
if (!$row || (int) ($row['deleted'] ?? 1) !== 0) {
    fwrite(STDERR, "task not found");
    exit(1);
}
$due = (string) ($row['due_date'] ?: $row['date_start']);
if (!preg_match('/^\d{4}-\d{2}-\d{2}$/', $due)) {
    fwrite(STDERR, "invalid current due date");
    exit(1);
}
$sent = new DateTimeImmutable($sentDate);
$currentDue = new DateTimeImmutable($due);
if ($currentDue > $sent) {
    echo json_encode(['status' => 'already_advanced', 'task_id' => $taskId, 'due_date' => $due], JSON_UNESCAPED_SLASHES);
    exit(0);
}
$next = $sent;
do {
    $next = $next->modify('+1 day');
} while ((int) $next->format('N') >= 6);
$nextDate = $next->format('Y-m-d');
$update = $pdo->prepare("
    UPDATE koval_crm.vtiger_activity a
    JOIN koval_crm.vtiger_crmentity e ON e.crmid = a.activityid
    SET a.date_start = ?, a.due_date = ?, a.status = 'Not Started', a.sendnotification = 0,
        e.modifiedtime = NOW(), e.modifiedby = 1332
    WHERE a.activitytype = 'Task' AND a.activityid = ?
");
$update->execute([$nextDate, $nextDate, $taskId]);
echo json_encode([
    'status' => 'advanced',
    'task_id' => $taskId,
    'from_due_date' => $due,
    'to_due_date' => $nextDate,
    'recurringtype' => (string) ($row['recurringtype'] ?? ''),
], JSON_UNESCAPED_SLASHES);
'''
    result = subprocess.run(
        ["php", "-r", php, str(OPS_BOOTSTRAP), str(AVIGNON_EOD_OPS_TASK_ID), sent_date],
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        return {"status": "failed", "reason": (result.stderr or result.stdout).strip()[:240]}
    try:
        payload = json.loads(result.stdout.strip() or "{}")
    except json.JSONDecodeError:
        payload = {"status": "failed", "reason": result.stdout.strip()[:240]}
    return payload if isinstance(payload, dict) else {"status": "failed", "reason": "invalid readback"}


def collect_section(path: Path, section: str, limit: int = 6) -> list[str]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    in_section = False
    collected: list[str] = []
    for line in lines:
        if line.startswith("## "):
            in_section = line.strip().lower() == f"## {section.lower()}"
            continue
        if not in_section:
            continue
        stripped = line.strip()
        if stripped.startswith("- ") and "_No " not in stripped:
            collected.append(stripped)
        if len(collected) >= limit:
            break
    return collected


def collect_open_decisions(path: Path, limit: int = 5) -> list[str]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    in_open = False
    collected: list[str] = []
    current: str | None = None
    needed: str | None = None
    for line in lines:
        if line.startswith("## "):
            if in_open and current:
                collected.append(format_decision(current, needed))
            in_open = line.strip().lower() == "## open"
            current = None
            needed = None
            if len(collected) >= limit:
                break
            continue
        if not in_open:
            continue
        stripped = line.strip()
        if stripped.startswith("- `"):
            if current:
                collected.append(format_decision(current, needed))
                if len(collected) >= limit:
                    break
            current = stripped.strip("- ").strip("`")
            needed = None
        elif stripped.startswith("- Needed:"):
            needed = stripped.removeprefix("- Needed:").strip()
    if in_open and current and len(collected) < limit:
        collected.append(format_decision(current, needed))
    return collected[:limit]


def format_decision(item_id: str, needed: str | None) -> str:
    if needed:
        return f"- {item_id}: {needed}"
    return f"- {item_id}"


def select_report_type(day: datetime, requested: str) -> str:
    if requested != "auto":
        return requested
    return "eod" if day.astimezone(CENTRAL).hour >= 12 else "morning"


def escape_html(value: object) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def table_html(headers: list[str], rows: list[list[str]], empty_message: str) -> str:
    thead = "".join(f"<th>{escape_html(header)}</th>" for header in headers)
    if rows:
        body = "".join(
            "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>"
            for row in rows
        )
    else:
        body = f'<tr><td class="empty" colspan="{len(headers)}">{escape_html(empty_message)}</td></tr>'
    return f"<table><thead><tr>{thead}</tr></thead><tbody>{body}</tbody></table>"


def section_html(title: str, subtitle: str | None, table: str) -> str:
    subtitle_html = f"<div class=\"section-subtitle\">{escape_html(subtitle)}</div>" if subtitle else ""
    return f"<section class=\"section\"><h2>{escape_html(title)}</h2>{subtitle_html}{table}</section>"


def html_document(subject: str, intro: str, sections: list[str]) -> str:
    style = """
<style>
  body { font-family: Arial, Helvetica, sans-serif; color: #111827; margin: 0; padding: 24px; background: #f8fafc; }
  .email { max-width: 960px; margin: 0 auto; background: #ffffff; border: 1px solid #e5e7eb; border-radius: 14px; padding: 24px; }
  h1 { font-size: 24px; margin: 0 0 8px; }
  p { margin: 0 0 16px; line-height: 1.5; }
  .section { margin-top: 20px; }
  .section h2 { font-size: 16px; margin: 0 0 8px; }
  .section-subtitle { color: #6b7280; font-size: 12px; margin-bottom: 8px; }
  table { width: 100%; border-collapse: collapse; border: 1px solid #d1d5db; border-radius: 10px; overflow: hidden; background: #fff; }
  th, td { text-align: left; vertical-align: top; padding: 8px 10px; border-bottom: 1px solid #e5e7eb; }
  th { background: #f3f4f6; font-size: 12px; text-transform: uppercase; letter-spacing: .03em; color: #374151; }
  tr:last-child td { border-bottom: none; }
  .empty { color: #6b7280; font-style: italic; }
  .muted { color: #6b7280; }
  .wrap { white-space: normal; }
</style>
"""
    body = "".join(sections)
    return (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        f"<title>{escape_html(subject)}</title>{style}</head><body><div class=\"email\">"
        f"<h1>{escape_html(subject)}</h1><p>{escape_html(intro)}</p>{body}"
        f"<div class=\"section\" style=\"margin-top:24px;color:#374151;\">{AVIGNON_HTML_SIGNATURE}</div>"
        "</div></body></html>"
    )


def format_time(value: str) -> str:
    if not value:
        return "All day"
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(CENTRAL)
        return dt.strftime("%-I:%M %p")
    except ValueError:
        return "All day"


def fetch_calendar_events(day: datetime, calendar_id: str) -> tuple[list[dict], str | None]:
    try:
        client_config = load_client_config(frank_google_calendar_client_file())
        token_payload = ensure_valid_token(client_config, frank_google_calendar_token_file())
        start = datetime.combine(day.date(), time.min, tzinfo=CENTRAL)
        end = start + timedelta(days=1)
        payload = calendar_request(
            token_payload,
            "GET",
            f"/calendars/{urllib.parse.quote(calendar_id, safe='')}/events",
            query={
                "timeMin": start.isoformat(),
                "timeMax": end.isoformat(),
                "singleEvents": "true",
                "orderBy": "startTime",
                "maxResults": "20",
            },
        )
        return payload.get("items", []), None
    except Exception as exc:
        return [], str(exc)


def fetch_important_dates(day: datetime) -> tuple[list[dict], str | None]:
    script = (
        "require_once '/Users/werkstatt/ops/bootstrap.php';"
        "require_once '/Users/werkstatt/ops/crm_integration.php';"
        "require_once '/Users/werkstatt/ops/daily_checkin_service.php';"
        "$fromDate = $argv[1] ?? '';"
        "$toDate = $argv[2] ?? '';"
        "$items = []; $seen = [];"
        "foreach (['ops_fetch_portal_important_dates', 'fetch_tracktime_important_dates', 'fetch_crm_important_dates'] as $fn) {"
        "  if (!function_exists($fn)) { continue; }"
        "  try { $rows = $fn($fromDate, $toDate); } catch (Throwable $e) { $rows = []; }"
        "  if (!is_array($rows)) { continue; }"
        "  foreach ($rows as $row) {"
        "    if (!is_array($row)) { continue; }"
        "    $date = trim((string) ($row['date'] ?? ($row['event_date'] ?? '')));"
        "    if ($date === '') { continue; }"
        "    $title = trim((string) ($row['title'] ?? ($row['name'] ?? 'Important Date')));"
        "    if ($title === '') { $title = 'Important Date'; }"
        "    $description = trim((string) ($row['description'] ?? ''));"
        "    $key = $date . '|' . $title . '|' . $description;"
        "    if (isset($seen[$key])) { continue; }"
        "    $seen[$key] = true;"
        "    $items[] = ['date' => $date, 'title' => $title, 'description' => $description];"
        "  }"
        "}"
        "usort($items, static function ($a, $b) {"
        "  $cmp = strcmp((string) ($a['date'] ?? ''), (string) ($b['date'] ?? ''));"
        "  if ($cmp !== 0) { return $cmp; }"
        "  return strcmp((string) ($a['title'] ?? ''), (string) ($b['title'] ?? ''));"
        "});"
        "echo json_encode(array_values($items), JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE);"
    )
    try:
        result = subprocess.run(
            ["php", "-d", "display_errors=0", "-r", script, day.strftime("%Y-%m-%d"), day.strftime("%Y-%m-%d")],
            text=True,
            capture_output=True,
            check=False,
            timeout=45,
        )
    except Exception as exc:
        return [], str(exc)
    if result.returncode != 0:
        return [], (result.stderr.strip() or result.stdout.strip() or "Important dates lookup failed")
    try:
        payload = json.loads(result.stdout or "[]")
    except json.JSONDecodeError:
        return [], "Important dates lookup returned non-JSON output."
    if not isinstance(payload, list):
        return [], "Important dates lookup returned unexpected output."
    items: list[dict] = []
    for row in payload:
        if not isinstance(row, dict):
            continue
        items.append(
            {
                "date": str(row.get("date") or ""),
                "title": str(row.get("title") or "Important Date"),
                "description": str(row.get("description") or ""),
            }
        )
    return items, None


def fetch_ops_digest(owner_id: int, limit: int) -> tuple[dict | None, str | None]:
    if not OPS_OPS_DIGEST_SCRIPT.exists():
        return None, f"OPS digest helper unavailable: {OPS_OPS_DIGEST_SCRIPT}"
    try:
        result = subprocess.run(
            ["php", str(OPS_OPS_DIGEST_SCRIPT), f"--owner-id={owner_id}", f"--limit={limit}", "--format=json"],
            text=True,
            capture_output=True,
            check=False,
            timeout=45,
        )
    except Exception as exc:
        return None, str(exc)
    if result.returncode != 0:
        return None, (result.stderr.strip() or result.stdout.strip() or "OPS digest failed")
    try:
        payload = json.loads(result.stdout or "{}")
    except json.JSONDecodeError:
        return None, "OPS digest returned non-JSON output."
    if not isinstance(payload, dict):
        return None, "OPS digest returned unexpected output."
    return payload, None


def owner_ops_rows(ops: dict | None, error: str | None) -> list[list[str]]:
    return ops_rows(ops) if not error else error_rows(["ID", "Task", "Status", "Due Date"], "Blocked", error)


def owner_ops_title(owner_name: str) -> str:
    return f"{owner_name} OPS Todo"


def owner_ops_subtitle(owner_name: str, total_open_tasks: int) -> str:
    return f"Open tasks assigned to {owner_name}: {total_open_tasks}"


def calendar_rows(events: list[dict]) -> list[list[str]]:
    rows: list[list[str]] = []
    for event in events[:10]:
        start = event.get("start", {})
        when = format_time(start.get("dateTime") or start.get("date") or "")
        title = (event.get("summary") or "Untitled event").strip()
        notes = (event.get("description") or "").strip()
        rows.append([escape_html(when), f'<span class="wrap">{escape_html(title)}</span>', f'<span class="muted wrap">{escape_html(notes)}</span>' if notes else '<span class="muted">-</span>'])
    return rows


def important_date_rows(items: list[dict]) -> list[list[str]]:
    return [
        [
            escape_html(str(item.get("date") or "")),
            f'<span class="wrap">{escape_html(str(item.get("title") or "Important Date"))}</span>',
            f'<span class="muted wrap">{escape_html(str(item.get("description") or ""))}</span>' if str(item.get("description") or "").strip() else '<span class="muted">-</span>',
        ]
        for item in items[:10]
    ]


def ops_rows(ops: dict | None) -> list[list[str]]:
    rows: list[list[str]] = []
    if not ops:
        return rows
    for task in (ops.get("tasks") or [])[:10]:
        if not isinstance(task, dict):
            continue
        task_id = int(task.get("task_id") or 0)
        subject = str(task.get("subject") or "Untitled task").strip()
        status = str(task.get("status") or "Open").strip()
        due = str(task.get("due_date") or "No due date").strip()
        rows.append(
            [
                escape_html(f"#{task_id}" if task_id else "-"),
                f'<span class="wrap">{escape_html(subject)}</span>',
                escape_html(status),
                escape_html(due),
            ]
        )
    return rows


def fetch_outreach_digest(day: datetime, limit: int = 8) -> tuple[list[dict], str | None]:
    if not OUTREACH_EOD_DIGEST_SCRIPT.exists():
        return [], f"Outreach digest helper unavailable: {OUTREACH_EOD_DIGEST_SCRIPT}"
    try:
        result = subprocess.run(
            ["php", str(OUTREACH_EOD_DIGEST_SCRIPT), f"--date={day.strftime('%Y-%m-%d')}", f"--limit={limit}"],
            text=True,
            capture_output=True,
            check=False,
            timeout=45,
        )
    except Exception as exc:
        return [], str(exc)
    if result.returncode != 0:
        return [], (result.stderr.strip() or result.stdout.strip() or "Outreach digest failed")
    try:
        payload = json.loads(result.stdout or "{}")
    except json.JSONDecodeError:
        return [], "Outreach digest returned non-JSON output."
    if not isinstance(payload, dict):
        return [], "Outreach digest returned unexpected output."
    items = payload.get("items") or []
    if not isinstance(items, list):
        return [], "Outreach digest returned unexpected items payload."
    return [item for item in items if isinstance(item, dict)], None


def outreach_rows(items: list[dict]) -> list[list[str]]:
    rows: list[list[str]] = []
    for item in items[:8]:
        title = escape_html(str(item.get("title") or "Outreach event"))
        ops_link = str(item.get("ops_link") or "").strip()
        if ops_link:
            title_html = f'<a href="{escape_html(ops_link)}">{title}</a>'
        else:
            title_html = title
        location = escape_html(str(item.get("location") or "")) or "-"
        accounts = ", ".join(str(value).strip() for value in (item.get("account_labels") or []) if str(value).strip()) or "-"
        products = ", ".join(str(value).strip() for value in (item.get("display_products") or []) if str(value).strip()) or "-"
        assigned = ", ".join(str(value).strip() for value in (item.get("assigned_users") or []) if str(value).strip()) or "Unassigned"
        rows.append(
            [
                escape_html(str(item.get("time_label") or "all day")),
                f'<span class="wrap">{title_html}</span>',
                f'<span class="wrap">{escape_html(accounts)}</span><div class="muted">{location}</div>',
                f'<span class="wrap">{escape_html(products)}</span><div class="muted">Staff: {escape_html(assigned)}</div>',
            ]
        )
    return rows


def decision_rows(items: list[str], empty_message: str) -> list[list[str]]:
    if not items:
        return []
    return [[f'<span class="wrap">{escape_html(item)}</span>'] for item in items]


def report_lines_to_rows(text: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("Subject:") or line.startswith("To:"):
            continue
        if line.startswith("[DRY RUN ONLY"):
            continue
        if line.endswith(":") and len(line) < 80:
            rows.append([f'<strong>{escape_html(line[:-1])}</strong>'])
            continue
        if line.startswith("- "):
            line = line[2:].strip()
        rows.append([f'<span class="wrap">{escape_html(line)}</span>'])
    return rows


def error_rows(headers: list[str], label: str, message: str | None) -> list[list[str]]:
    if not message:
        return []
    first_line = message.splitlines()[0].strip() or "Lookup failed without a descriptive message."
    row = [escape_html(label), f'<span class="wrap">{escape_html(first_line)}</span>']
    while len(row) < len(headers):
        row.append('<span class="muted">-</span>')
    return [row[: len(headers)]]


def load_routed_task_report(day: datetime) -> tuple[str, str | None]:
    script = Path(__file__).resolve().parent / "email_routed_task_report.py"
    if not script.exists():
        return "", f"Routed-task report script unavailable: {script}"
    try:
        result = subprocess.run(
            [sys.executable, str(script), "avignon", "--date", day.strftime("%Y-%m-%d")],
            text=True,
            capture_output=True,
            check=False,
            timeout=45,
        )
    except Exception as exc:
        return "", str(exc)
    if result.returncode != 0:
        return "", (result.stderr.strip() or result.stdout.strip() or "Routed-task report failed")
    return read_routed_task_draft(result.stdout, day)


def read_routed_task_draft(stdout: str, day: datetime) -> tuple[str, str | None]:
    lines = stdout.strip().splitlines()
    if not lines:
        return "", "Routed-task report did not return a draft path."
    path_text = lines[-1].strip()
    expected_count = None
    if path_text.startswith(("{", "[")):
        try:
            receipt = json.loads(path_text)
        except ValueError:
            return "", "Routed-task report returned invalid JSON."
        if not isinstance(receipt, dict) or receipt.get("ok", True) is not True:
            return "", "Routed-task report returned an unsuccessful receipt."
        path_text = receipt.get("draft_path")
        if not isinstance(path_text, str) or not path_text.strip():
            return "", "Routed-task report receipt lacks a draft path."
        if receipt.get("mailbox", "avignon") != "avignon":
            return "", "Routed-task report receipt identifies another mailbox."
        if "record_count" in receipt:
            expected_count = receipt["record_count"]
            if type(expected_count) is not int or expected_count < 0:
                return "", "Routed-task report receipt has an invalid record count."
    try:
        path = Path(path_text).expanduser()
        if not path.is_file():
            return "", "Routed-task report did not produce a readable draft."
        report = path.read_text(encoding="utf-8").strip()
    except (OSError, ValueError, RuntimeError):
        return "", "Routed-task report did not produce a readable draft."

    header = f"Avignon routed task report - {day:%Y-%m-%d}"
    rows = report.splitlines()
    if len(rows) < 3 or rows[0] != header:
        return "", "Routed-task draft lacks the requested date or record total."
    count = re.fullmatch(r"Total email-derived decision/task records: ([0-9]+)", rows[2])
    if not count:
        return "", "Routed-task draft lacks the requested date or record total."
    entries = list(re.finditer(r"^(\d+)\. \S.*$", report, re.MULTILINE))
    if count[1] != str(len(entries)) or (expected_count is not None and expected_count != len(entries)):
        return "", "Routed-task draft record count does not match."
    if not entries and "No decision/task records were found in Avignon's automation log." not in rows:
        return "", "Routed-task draft lacks the zero-record result."
    required_fields = (
        r"^   Subjects: .+\n"
        r"   Latest classification: .*\n"
        r"   Latest decision: .*\n"
        r"   Messages recorded: [0-9]+\n"
        r"   Archived/handled seen: (?:yes|no)$"
    )
    for index, entry in enumerate(entries):
        end = entries[index + 1].start() if index + 1 < len(entries) else len(report)
        section = report[entry.end():end]
        if entry[1] != str(index + 1) or not re.search(required_fields, section, re.MULTILINE):
            return "", "Routed-task draft contains an incomplete record."
    return report, None


def render_morning_body(day: datetime) -> str:
    root = avignon_workspace_root()
    todo = root / "TODO.md"
    decisions = Path(
        os.environ.get("AVIGNON_DECISIONS_FILE", str(root / "EMAIL_DERIVED_DECISIONS.md"))
    ).expanduser()

    in_progress = collect_section(todo, "In Progress")
    backlog = collect_section(todo, "Backlog")
    open_decisions = collect_open_decisions(decisions)
    events, calendar_error = fetch_calendar_events(day, SONAT_EMAIL)
    important_dates, important_dates_error = fetch_important_dates(day)
    ops, ops_error = fetch_ops_digest(SONAT_OPS_OWNER_ID, 10)
    avignon_ops, avignon_ops_error = fetch_ops_digest(1347, 10)
    ops_total = int((ops or {}).get("total_open_tasks") or 0) if isinstance(ops, dict) else 0
    avignon_ops_total = int((avignon_ops or {}).get("total_open_tasks") or 0) if isinstance(avignon_ops, dict) else 0

    sections = [
        section_html(
            "Calendar",
            "Sonat calendar readback for today.",
            table_html(
                ["Time", "Event", "Notes"],
                calendar_rows(events) if not calendar_error else error_rows(["Time", "Event", "Notes"], "Blocked", calendar_error),
                "No calendar events found for today.",
            ),
        ),
        section_html(
            "Important Dates",
            "Pulled from OPS important-dates sources.",
            table_html(
                ["Date", "Title", "Description"],
                important_date_rows(important_dates) if not important_dates_error else error_rows(["Date", "Title", "Description"], "Blocked", important_dates_error),
                "No important dates found for today.",
            ),
        ),
        section_html(
            "OPS Todo",
            f"Open tasks assigned to Sonat/admin: {ops_total}",
            table_html(
                ["ID", "Task", "Status", "Due Date"],
                ops_rows(ops) if not ops_error else error_rows(["ID", "Task", "Status", "Due Date"], "Blocked", ops_error),
                "OPS task digest unavailable.",
            ),
        ),
        section_html(
            owner_ops_title("Avignon"),
            owner_ops_subtitle("Avignon", avignon_ops_total),
            table_html(
                ["ID", "Task", "Status", "Due Date"],
                owner_ops_rows(avignon_ops, avignon_ops_error),
                "Avignon OPS task digest unavailable.",
            ),
        ),
        section_html(
            "Open Avignon Items",
            "Current work items from Avignon TODO.",
            table_html(
                ["Item"],
                [[f'<span class="wrap">{escape_html(item)}</span>'] for item in (in_progress if in_progress else backlog[:4])] or [['<span class="empty">No open Avignon workspace items are currently listed.</span>']],
                "No open Avignon workspace items are currently listed.",
            ),
        ),
        section_html(
            "Email-Derived Decisions",
            "Open decision items derived from mail.",
            table_html(
                ["Decision"],
                decision_rows(open_decisions, "No open Avignon email-derived decision items are currently listed.") or [['<span class="empty">No open Avignon email-derived decision items are currently listed.</span>']],
                "No open Avignon email-derived decision items are currently listed.",
            ),
        ),
        section_html(
            "Today",
            "Operating guidance for the day.",
            table_html(
                ["Guidance"],
                [
                    [f'<span class="wrap">Keep routine low-risk internal tasks moving under the approved Avignon guardrails.</span>'],
                    [f'<span class="wrap">Send task-specific completion confirmations when a received task is completed.</span>'],
                    [f'<span class="wrap">Include routed email intake in the end-of-day summary.</span>'],
                ],
                "No guidance added.",
            ),
        ),
    ]
    return html_document(
        f"Morning Summary: {day.strftime('%A, %B %-d')}",
        f"Morning summary for {day.strftime('%A, %B %-d')}.",
        sections,
    )


def render_eod_body(day: datetime, routed_task_report: str, routed_task_error: str | None) -> str:
    events, calendar_error = fetch_calendar_events(day, SONAT_EMAIL)
    ops, ops_error = fetch_ops_digest(SONAT_OPS_OWNER_ID, 10)
    avignon_ops, avignon_ops_error = fetch_ops_digest(1347, 10)
    outreach_items, outreach_error = fetch_outreach_digest(day, 8)
    ops_total = int((ops or {}).get("total_open_tasks") or 0) if isinstance(ops, dict) else 0
    avignon_ops_total = int((avignon_ops or {}).get("total_open_tasks") or 0) if isinstance(avignon_ops, dict) else 0
    routed_rows = (
        report_lines_to_rows(routed_task_report)
        if routed_task_report
        else []
    )
    if routed_task_error:
        routed_rows = [[f'<span class="wrap">{escape_html(routed_task_error.splitlines()[0])}</span>']]
    elif not routed_rows:
        routed_rows = [['<span class="empty">No Avignon email-derived decision/task records were found for today.</span>']]

    sections = [
        section_html(
            "Calendar",
            "Sonat calendar readback for today.",
            table_html(
                ["Time", "Event", "Notes"],
                calendar_rows(events) if not calendar_error else error_rows(["Time", "Event", "Notes"], "Blocked", calendar_error),
                "No calendar events found for today.",
            ),
        ),
        section_html(
            "Outreach / Tastings",
            "DB-backed OPS outreach events recorded for today.",
            table_html(
                ["Time", "Event", "Account / Location", "Products / Staff"],
                outreach_rows(outreach_items) if not outreach_error else error_rows(["Time", "Event", "Account / Location", "Products / Staff"], "Blocked", outreach_error),
                "No outreach tastings were recorded for today.",
            ),
        ),
        section_html(
            "Routed Email Intake",
            "Email-derived decisions and routed task notes.",
            table_html(["Item"], routed_rows, "No Avignon email-derived decision/task records were found for today."),
        ),
        section_html(
            "OPS Todo",
            f"Open tasks assigned to Sonat/admin: {ops_total}",
            table_html(
                ["ID", "Task", "Status", "Due Date"],
                ops_rows(ops) if not ops_error else error_rows(["ID", "Task", "Status", "Due Date"], "Blocked", ops_error),
                "OPS task digest unavailable.",
            ),
        ),
        section_html(
            owner_ops_title("Avignon"),
            owner_ops_subtitle("Avignon", avignon_ops_total),
            table_html(
                ["ID", "Task", "Status", "Due Date"],
                owner_ops_rows(avignon_ops, avignon_ops_error),
                "Avignon OPS task digest unavailable.",
            ),
        ),
        section_html(
            "Source",
            "Where this summary came from.",
            table_html(
                ["Note"],
                [['<span class="wrap">Avignon automation-log email-derived decision/task metadata plus the DB-backed OPS outreach digest for the report date.</span>']],
                "No source note was recorded.",
            ),
        ),
    ]
    return html_document(
        f"Avignon End-of-Day Update: {day.strftime('%A, %B %-d')}",
        f"End-of-day Avignon update for {day.strftime('%A, %B %-d')}.",
        sections,
    )


def send_summary(subject: str, task_id: str, body_path: Path, to_addr: str, dry_run: bool) -> int:
    script = ai_workspace_root() / "scripts" / "send_frank_email.py"
    if not script.exists():
        script = Path(__file__).resolve().parent / "send_frank_email.py"
    env = os.environ.copy()
    runtime_dir = str(Path(__file__).resolve().parent)
    current_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = runtime_dir if not current_pythonpath else runtime_dir + os.pathsep + current_pythonpath
    cmd = [
        sys.executable,
        str(script),
        "--assistant",
        "avignon",
        "--to",
        to_addr,
        "--subject",
        subject,
        "--html-body-file",
        str(body_path),
        "--task-id",
        task_id,
    ]
    if dry_run:
        cmd.append("--dry-run")
    result = subprocess.run(cmd, text=True, capture_output=True, env=env, check=False)
    if result.stdout:
        print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, file=sys.stderr, end="")
    return result.returncode


def main() -> int:
    args = parse_args()
    if args.to.strip().lower() != SONAT_EMAIL:
        print("Avignon morning summary is Sonat-only.", file=sys.stderr)
        return 2

    day = (
        datetime.strptime(args.for_date, "%Y-%m-%d").replace(tzinfo=CENTRAL)
        if args.for_date
        else datetime.now(CENTRAL)
    )
    report_type = select_report_type(day, args.report_type)
    if report_type == "morning":
        subject = f"Morning Summary: {day.strftime('%A, %B %-d')}"
        task_id = f"avignon-morning-summary-{day.strftime('%Y-%m-%d')}"
        draft_name = f"morning-summary-{day.strftime('%Y-%m-%d')}.html"
        classification = "morning-summary"
    else:
        subject = f"Avignon End-of-Day Update: {day.strftime('%A, %B %-d')}"
        task_id = f"avignon-eod-summary-{day.strftime('%Y-%m-%d')}"
        draft_name = f"avignon-eod-summary-{day.strftime('%Y-%m-%d')}.html"
        classification = "avignon-eod-summary"
    if not args.dry_run and already_sent(subject, task_id, args.to):
        ops_recurrence_readback = (
            ensure_eod_ops_task_advanced(day) if report_type == "eod" else {"status": "not_applicable"}
        )
        append_jsonl(
            automation_log_path(),
            {
                "classification": classification,
                "decision": "skipped-duplicate",
                "task_id": task_id,
                "subject": subject,
                "recipient": args.to,
                "report_type": report_type,
                "ops_recurrence_readback": ops_recurrence_readback,
                "machine": machine_label(),
                "logged_at": datetime.now(CENTRAL).isoformat(),
            },
        )
        print("duplicate-skip")
        return 0

    drafts_dir = Path(
        os.environ.get(
            "AVIGNON_DRAFTS_DIR",
            str(Path(os.environ.get("AVIGNON_SUPPORT_ROOT", "/Users/admin/.avignon-launch")) / "state" / "drafts"),
        )
    ).expanduser()
    drafts_dir.mkdir(parents=True, exist_ok=True)
    body_path = drafts_dir / draft_name
    routed_task_error = None
    if report_type == "morning":
        body = render_morning_body(day)
    else:
        routed_task_report, routed_task_error = load_routed_task_report(day)
        body = render_eod_body(day, routed_task_report, routed_task_error)
    body_path.write_text(body, encoding="utf-8")

    code = send_summary(subject, task_id, body_path, args.to, args.dry_run)
    ops_recurrence_readback = (
        ensure_eod_ops_task_advanced(day) if code == 0 and not args.dry_run and report_type == "eod" else {"status": "not_applicable"}
    )
    append_jsonl(
        automation_log_path(),
        {
            "classification": classification,
            "decision": "dry-run" if args.dry_run else ("sent" if code == 0 else "send-blocked"),
            "task_id": task_id,
            "subject": subject,
            "recipient": args.to,
            "draft_path": str(body_path),
            "routed_task_error": routed_task_error,
            "report_type": report_type,
            "ops_recurrence_readback": ops_recurrence_readback,
            "machine": machine_label(),
            "logged_at": datetime.now(CENTRAL).isoformat(),
        },
    )
    return code


if __name__ == "__main__":
    raise SystemExit(main())
