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
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

from frank_google_calendar import calendar_request, ensure_valid_token, load_client_config
from frank_daily_report import (
    build_eod_context,
    collect_active_items,
    collect_done_items,
    format_ref,
    load_papers_links,
    read_text,
    render_eod,
)
from frank_paths import (
    ROBERT_EMAIL,
    ai_workspace_root,
    frank_automation_log,
    frank_creds_file,
    frank_google_calendar_client_file,
    frank_google_calendar_token_file,
    frank_sent_log,
    machine_label,
)


sys.path.insert(0, "/Users/werkstatt/ai_workspace/frank/scripts")
from chief_of_staff import live_sections as chief_live_sections, record_briefing_sent

CENTRAL = ZoneInfo("America/Chicago")
EOD_EMAILS_ENABLED = False
QBO_DAILY_FINANCE_SUMMARY = Path("/Users/werkstatt/ai_workspace/.private/finance/qbo-api-daily-finance-summary-latest.json")
OPS_TASK_BASE_URL = "https://www.koval-distillery.com/ops/tasks.php"
BID_QBO_DAILY_FINANCE_BASE_URL = "https://www.koval-distillery.com/bid/qbo_daily_finance.php"
FRANK_HTML_SIGNATURE = """<div class="assistant-signature">
<div>Frank</div>
<br>
<div>Frank Cannoli</div>
<div>Chief of Staff</div>
<div>KOVAL Distillery</div>
<div>4241 N Ravenswood Ave</div>
<div>Chicago, IL 60613</div>
<div>312 878 7988</div>
<div><a href="http://www.koval-distillery.com">http://www.koval-distillery.com</a></div>
<div><a href="http://www.x.com/kovaldistillery">X</a> | <a href="https://www.instagram.com/kovaldistillery">Instagram</a> | <a href="https://www.facebook.com/kovaldistillery">Facebook</a></div>
</div>"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Send Robert's Frank daily overview reports.")
    parser.add_argument("--for-date", help="Report date in YYYY-MM-DD. Defaults to today in America/Chicago.")
    parser.add_argument(
        "--report-type",
        choices=["auto", "morning", "eod"],
        default="auto",
        help="Report to generate. Auto uses morning before noon and EOD from noon onward.",
    )
    parser.add_argument("--calendar-id", default=ROBERT_EMAIL)
    parser.add_argument("--ops-owner-id", type=int, default=1)
    parser.add_argument("--ops-limit", type=int, default=10)
    parser.add_argument(
        "--frank-task-limit",
        type=int,
        default=6,
        help="Number of local Frank active tasks/accomplishments to include.",
    )
    parser.add_argument(
        "--frank-todo",
        default=os.environ.get("FRANK_TODO_FILE", "/Users/werkstatt/ai_workspace/frank/TODO.md"),
        help="Approved local Frank TODO file used for active/completed work selection.",
    )
    parser.add_argument(
        "--papers-metadata-file",
        default=os.environ.get("FRANK_PAPERS_METADATA_FILE", ""),
        help="Optional approved Papers metadata JSON. Only real papers.koval URLs are used.",
    )
    parser.add_argument("--to", default=ROBERT_EMAIL)
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=True) + "\n")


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
    paths = [frank_sent_log(), ai_workspace_root() / "frank" / "sent-log.jsonl"]
    for row in load_sent_rows(paths):
        if (row.get("task_id") or "") == task_id:
            return True
        if (
            (row.get("subject") or "").strip().lower() == subject.strip().lower()
            and (row.get("to") or "").strip().lower() == to_addr.strip().lower()
        ):
            return True
    return False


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


def fetch_ops_digest(owner_id: int, limit: int) -> tuple[dict | None, str | None]:
    script = ai_workspace_root() / "scripts" / "frank_ops_digest.php"
    try:
        result = subprocess.run(
            ["php", str(script), f"--owner-id={owner_id}", f"--limit={limit}", "--format=json"],
            text=True,
            capture_output=True,
            check=False,
            timeout=45,
        )
        if result.returncode != 0:
            return None, (result.stderr.strip() or result.stdout.strip() or "OPS digest failed")
        return json.loads(result.stdout), None
    except Exception as exc:
        return None, str(exc)


def fetch_qbo_finance_summary(day: datetime) -> tuple[dict | None, str | None]:
    script = Path("/Users/werkstatt/ai_workspace/.private/scripts/qbo_api_daily_finance_summary.py")
    if script.exists():
        try:
            result = subprocess.run(
                ["/usr/local/opt/python@3.15/bin/python3.15", str(script), "--date", day.strftime("%Y-%m-%d")],
                text=True,
                capture_output=True,
                check=False,
                timeout=90,
            )
            if result.returncode != 0:
                return None, (result.stderr.strip() or result.stdout.strip() or "QBO finance summary failed")
        except Exception as exc:
            return None, str(exc)
    if not QBO_DAILY_FINANCE_SUMMARY.exists():
        return None, "QBO daily finance summary is not available yet."
    try:
        payload = json.loads(QBO_DAILY_FINANCE_SUMMARY.read_text(encoding="utf-8"))
    except Exception as exc:
        return None, f"QBO daily finance summary could not be read: {exc}"
    if str(payload.get("report_date") or "") != day.strftime("%Y-%m-%d"):
        return payload, f"QBO daily finance summary is for {payload.get('report_date')}, not {day.strftime('%Y-%m-%d')}."
    return payload, None


def ops_section_rows(ops: dict | None, error: str | None) -> list[list[str]]:
    return ops_rows(ops) if not error else error_rows(["ID", "Task", "Status", "Due Date"], "Blocked", error)


def ops_section_title(owner_name: str) -> str:
    return f"{owner_name} OPS Todo"


def ops_section_subtitle(owner_name: str, total_open_tasks: int) -> str:
    return f"Open tasks assigned to {owner_name}: {total_open_tasks}"


def select_report_type(day: datetime, requested: str) -> str:
    if requested != "auto":
        return requested
    return "eod" if day.astimezone(CENTRAL).hour >= 12 else "morning"


def escape_html(value: object) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def table_html(headers: list[str], rows: list[list[str] | str], empty_message: str) -> str:
    thead = "".join(f"<th>{escape_html(header)}</th>" for header in headers)
    if rows:
        body = "".join(
            "<tr>" + "".join(f"<td>{cell}</td>" for cell in (row if isinstance(row, list) else [row])) + "</tr>"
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
  .tight td { white-space: nowrap; }
  .wrap { white-space: normal; }
  .sig { margin-top: 24px; color: #374151; }
  .sig div { line-height: 1.4; }
</style>
"""
    body = "".join(sections)
    return (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        f"<title>{escape_html(subject)}</title>{style}</head><body><div class=\"email\">"
        f"<h1>{escape_html(subject)}</h1><p>{escape_html(intro)}</p>{body}"
        f"<div class=\"sig\">{FRANK_HTML_SIGNATURE}</div></div></body></html>"
    )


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


def calendar_rows(events: list[dict]) -> list[list[str]]:
    rows: list[list[str]] = []
    for event in events[:10]:
        start = event.get("start", {})
        when = format_time(start.get("dateTime") or start.get("date") or "")
        title = (event.get("summary") or "Untitled event").strip()
        location = (event.get("location") or "").strip()
        notes = (event.get("description") or "").strip()
        details = " · ".join(part for part in [location, notes] if part)
        rows.append([escape_html(when), f'<span class="wrap">{escape_html(title)}</span>', f'<span class="wrap muted">{escape_html(details)}</span>' if details else '<span class="muted">-</span>'])
    return rows


def important_date_rows(items: list[dict]) -> list[list[str]]:
    rows: list[list[str]] = []
    for item in items[:10]:
        rows.append(
            [
                escape_html(str(item.get("date") or "")),
                f'<span class="wrap">{escape_html(str(item.get("title") or "Important Date"))}</span>',
                f'<span class="wrap muted">{escape_html(str(item.get("description") or ""))}</span>' if str(item.get("description") or "").strip() else '<span class="muted">-</span>',
            ]
        )
    return rows


def ops_rows(ops: dict | None) -> list[list[str]]:
    rows: list[list[str]] = []
    if not ops:
        return rows
    for task in (ops.get("tasks") or [])[:10]:
        task_id = int(task.get("task_id") or 0)
        subject = (task.get("subject") or "Untitled task").strip()
        due = task.get("due_date") or "No due date"
        status = task.get("status") or "Open"
        rows.append(
            [
                task_link_html(task_id),
                f'<span class="wrap">{escape_html(subject)}</span>',
                escape_html(status),
                escape_html(due),
            ]
        )
    return rows


def task_link_html(task_id: int) -> str:
    if task_id <= 0:
        return "-"
    query = urllib.parse.urlencode({"task_id": str(task_id)})
    href = f"{OPS_TASK_BASE_URL}?{query}"
    return f'<a href="{escape_html(href)}">#{task_id}</a>'


def todo_rows(items: list) -> list[list[str]]:
    rows: list[list[str]] = []
    for item in items:
        rows.append(
            [
                escape_html(item.section),
                f'<span class="wrap">{escape_html(item.text)}</span>',
                escape_html(format_ref(item)),
            ]
        )
    return rows


def blocker_rows(area: str, message: str | None) -> list[list[str]]:
    if not message:
        return []
    first_line = message.splitlines()[0].strip()
    description = first_line if first_line else "Lookup failed without a descriptive message."
    return [[escape_html(area), f'<span class="wrap">{escape_html(description)}</span>']]


def simple_text_rows(items: list[str], empty_message: str) -> list[list[str]]:
    if not items:
        return [[f'<span class="empty">{escape_html(empty_message)}</span>']]
    return [[f'<span class="wrap">{linkify_urls(item)}</span>'] for item in items]


def linkify_urls(value: str) -> str:
    parts: list[str] = []
    cursor = 0
    for match in re.finditer(r"https?://[^\s<]+", value):
        parts.append(escape_html(value[cursor:match.start()]))
        url = match.group(0).rstrip(".,);")
        trailing = match.group(0)[len(url):]
        parts.append(f'<a href="{escape_html(url)}">{escape_html(url)}</a>')
        parts.append(escape_html(trailing))
        cursor = match.end()
    parts.append(escape_html(value[cursor:]))
    return "".join(parts)


def error_rows(headers: list[str], label: str, message: str | None) -> list[list[str]]:
    if not message:
        return []
    first_line = message.splitlines()[0].strip() or "Lookup failed without a descriptive message."
    row = [escape_html(label), f'<span class="wrap">{escape_html(first_line)}</span>']
    while len(row) < len(headers):
        row.append('<span class="muted">-</span>')
    return [row[: len(headers)]]


def money(value: object) -> str:
    try:
        amount = float(value or 0)
    except (TypeError, ValueError):
        amount = 0.0
    return f"${amount:,.2f}"


def qbo_cash_row(summary: dict) -> list[str]:
    def amount(key):
        try:
            value = Decimal(str(summary[key]))
            return value if value.is_finite() else None
        except (KeyError, TypeError, ValueError, InvalidOperation):
            return None
    total, chase, unb = (amount(k) for k in ('bank_total', 'chase_checking', 'unb_checking'))
    notes = []
    for label, value in [('Chase', chase), ('UNB', unb)]:
        notes.append(label + (' ' + money(value) if value is not None else ' unavailable'))
    if all(v is not None for v in (total, chase, unb)):
        remainder = total - chase - unb
        notes.append('Other QBO bank accounts (not itemized) ' + money(remainder))
    else:
        notes.append('Account breakdown incomplete; missing balances are not zero')
    notes.append('QBO book balances; bank available cash and pending transactions are not verified')
    notes.append('As of ' + str(summary.get('report_date') or 'unknown'))
    source_time = (summary.get('source_times') or {}).get('balance_sheet')
    notes.append('Source read ' + str(source_time or 'time unavailable'))
    return ['Bank cash (QBO books)', money(total) if total is not None else 'Unavailable', escape_html('; '.join(notes))]


def qbo_finance_rows(summary: dict | None, error: str | None) -> list[list[str]]:
    if error:
        return error_rows(["Metric", "Value", "Notes"], "Blocked", error)
    if not summary:
        return []
    week_label = qbo_week_label(summary)
    rows = [
        qbo_cash_row(summary),
        ["5 biggest incomings, past 5 days", escape_html(qbo_total_label(summary.get("incoming_latest_biggest"), "total")), qbo_entity_notes(summary.get("incoming_latest_biggest") or [], amount_key="total", date_key="date")],
        ["5 biggest outgoings, past 5 days", escape_html(qbo_total_label(summary.get("outgoing_latest_biggest"), "total")), qbo_entity_notes(summary.get("outgoing_latest_biggest") or [], amount_key="total", date_key="date")],
        ["A/R due today", qbo_metric_link(summary, "ar_due_today", summary.get("ar_due_today_total")), qbo_entity_notes(summary.get("ar_due_today") or [])],
        ["A/R overdue", qbo_metric_link(summary, "ar_overdue", summary.get("ar_overdue_total")), qbo_entity_notes(summary.get("ar_overdue_top") or [], date_key="due_date")],
        [f"5 biggest A/R this week", escape_html(week_label), qbo_entity_notes(summary.get("ar_this_week_top") or [], date_key="due_date")],
        ["A/P due today", qbo_metric_link(summary, "ap_due_today", summary.get("ap_due_today_total")), qbo_entity_notes(summary.get("ap_due_today") or [])],
        ["A/P overdue", qbo_metric_link(summary, "ap_overdue", summary.get("ap_overdue_total")), qbo_entity_notes(summary.get("ap_overdue_top") or [], date_key="due_date")],
        [f"5 biggest A/P this week", escape_html(week_label), qbo_entity_notes(summary.get("ap_this_week_top") or [], date_key="due_date")],
        ["Credit cards", escape_html(money(summary.get("credit_cards"))), "QBO balance-sheet readback"],
    ]
    return rows


def qbo_total_label(items: object, amount_key: str) -> str:
    if not isinstance(items, list) or not items:
        return "No rows"
    total = sum(float(item.get(amount_key) or 0) for item in items if isinstance(item, dict) and not item.get("error"))
    return money(total)


def qbo_week_label(summary: dict) -> str:
    start = str(summary.get("week_start") or "").strip()
    end = str(summary.get("week_end") or "").strip()
    if start and end:
        return f"{start} to {end}"
    return "Current report week"


def qbo_metric_link(summary: dict, metric: str, value: object) -> str:
    report_date = str(summary.get("report_date") or "").strip()
    query = {"metric": metric}
    if report_date:
        query["report_date"] = report_date
    href = f"{BID_QBO_DAILY_FINANCE_BASE_URL}?{urllib.parse.urlencode(query)}"
    return f'<a href="{escape_html(href)}">{escape_html(money(value))}</a>'


def qbo_entity_notes(items: list[dict], amount_key: str = "balance", date_key: str = "") -> str:
    clean = [item for item in items if isinstance(item, dict) and not item.get("error")]
    if not clean:
        return '<span class="muted">No rows</span>'
    parts = []
    for item in clean[:5]:
        label = " ".join(
            part
            for part in [
                qbo_item_date(item, date_key),
                str(item.get("name") or "").strip(),
                f"#{item.get('doc_number')}" if str(item.get("doc_number") or "").strip() else "",
                money(item.get(amount_key)),
            ]
            if part
        )
        if label:
            parts.append(label)
    extra = len(clean) - len(parts)
    note = "; ".join(parts)
    if extra > 0:
        note += f"; +{extra} more"
    return f'<span class="wrap">{escape_html(note)}</span>'


def qbo_item_date(item: dict, preferred_key: str = "") -> str:
    for key in [preferred_key, "due_date", "date"]:
        if not key:
            continue
        value = str(item.get(key) or "").strip()
        if value:
            return value
    return ""


def load_frank_todo(path: str) -> tuple[str, str | None]:
    todo_path = Path(path).expanduser()
    text = read_text(todo_path)
    if not text:
        return "", f"Frank TODO unavailable: {todo_path}"
    return text, None


def load_routed_task_report(day: datetime) -> tuple[str, str | None]:
    script = Path(__file__).resolve().parent / "email_routed_task_report.py"
    if not script.exists():
        return "", f"Routed-task report script unavailable: {script}"
    try:
        result = subprocess.run(
            [sys.executable, str(script), "frank", "--date", day.strftime("%Y-%m-%d")],
            text=True,
            capture_output=True,
            check=False,
            timeout=45,
        )
    except Exception as exc:
        return "", str(exc)
    if result.returncode != 0:
        return "", (result.stderr.strip() or result.stdout.strip() or "Routed-task report failed")
    report_path = Path(result.stdout.strip().splitlines()[-1]).expanduser() if result.stdout.strip() else None
    if not report_path or not report_path.exists():
        return "", "Routed-task report did not produce a readable draft."
    return report_path.read_text(encoding="utf-8", errors="replace").strip(), None


def render_morning_body(
    day: datetime,
    events: list[dict],
    calendar_error: str | None,
    ops: dict | None,
    ops_error: str | None,
    frank_ops: dict | None,
    frank_ops_error: str | None,
    frank_todo_text: str,
    frank_todo_error: str | None,
    frank_task_limit: int,
) -> str:
    important_dates, important_dates_error = fetch_important_dates(day)
    qbo_finance, qbo_finance_error = fetch_qbo_finance_summary(day)
    frank_ops_total = int(frank_ops.get("total_open_tasks") or 0) if frank_ops else 0

    sections = chief_live_sections(day) + [
        section_html(
            "Daily Finance Snapshot",
            "Live QBO API readback for the morning finance briefing.",
            table_html(
                ["Metric", "Value", "Notes"],
                qbo_finance_rows(qbo_finance, qbo_finance_error),
                "QBO daily finance summary unavailable.",
            ),
        ),
        section_html(
            "Calendar",
            "Today’s calendar readback.",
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
            "Important OPS Tasks",
            f"Open tasks assigned to Robert/admin: {int(ops.get('total_open_tasks') or 0) if ops else 0}",
            table_html(
                ["ID", "Task", "Status", "Due Date"],
                ops_rows(ops) if not ops_error else error_rows(["ID", "Task", "Status", "Due Date"], "Blocked", ops_error),
                "OPS task digest unavailable.",
            ),
        ),
        section_html(
            ops_section_title("Frank"),
            ops_section_subtitle("Frank", frank_ops_total),
            table_html(
                ["ID", "Task", "Status", "Due Date"],
                ops_section_rows(frank_ops, frank_ops_error),
                "Frank OPS task digest unavailable.",
            ),
        ),
        section_html(
            "Blockers / Follow-ups",
            "Only include items that need attention, with a description.",
            table_html(
                ["Area", "Description"],
                blocker_rows("Calendar", calendar_error)
                + blocker_rows("Important Dates", important_dates_error)
                + blocker_rows("QBO Finance", qbo_finance_error)
                + blocker_rows("OPS", ops_error)
,
                "No briefing-generation blockers detected.",
            ),
        ),
    ]
    return html_document(
        f"Morning Overview: {day.strftime('%A, %B %-d')}",
        f"Morning overview for {day.strftime('%A, %B %-d')}.",
        sections,
    )


def render_eod_body(
    day: datetime,
    frank_todo_text: str,
    frank_todo_error: str | None,
    frank_task_limit: int,
    papers_metadata_file: str,
    routed_task_report: str,
    routed_task_error: str | None,
    frank_ops: dict | None,
    frank_ops_error: str | None,
) -> str:
    done = [] if frank_todo_error else collect_done_items(frank_todo_text, day.date(), frank_task_limit)
    papers_links = []
    if papers_metadata_file:
        try:
            papers_links = load_papers_links(Path(papers_metadata_file).expanduser())
        except Exception:
            papers_links = []
    context = build_eod_context(day.date(), frank_task_limit)
    frank_ops_total = int(frank_ops.get("total_open_tasks") or 0) if frank_ops else 0
    if frank_todo_error:
        context.blockers.append(f"Frank task lookup blocked: {frank_todo_error.splitlines()[0][:180]}")
    completed_rows = [[f"<span class=\"wrap\">{escape_html(item)}</span>"] for item in (context.outcomes or context.routed_items)]
    if not completed_rows:
        completed_rows = [['<span class="empty">No proof-backed completed Frank outcomes were found for this date.</span>']]

    done_rows = [
        [
            escape_html(item.text),
            escape_html(format_ref(item)),
        ]
        for item in done
    ]

    outbound_rows = simple_text_rows(context.sent_actions, "No confirmed outbound emails were found for this date.")
    robert_completed_rows = simple_text_rows(context.robert_completed_tasks, "No Robert/admin OPS tasks were marked completed on this date.")
    calendar_event_rows = simple_text_rows(context.calendar_events, "No calendar or meeting events were found for this date.")
    ops_task_rows = simple_text_rows(context.ops_tasks, "No OPS TODOs were visible for Robert/admin.")
    daily_input_rows = simple_text_rows(context.daily_inputs, "No Robert daily intake entries were captured.")
    workspaceboard_rows = [[f'<a href="{escape_html(url)}">{escape_html(title)}</a>'] for title, url in context.workspaceboard_links]
    papers_rows = [[f'<a href="{escape_html(url)}">{escape_html(title)}</a>'] for title, url in papers_links] if papers_links else [["<span class=\"empty\">No Papers links were supplied.</span>"]]
    blocker_rows_html = [[f'<span class="wrap">{escape_html(item)}</span>'] for item in context.blockers] if context.blockers else [["<span class=\"empty\">No blockers or next checks were found.</span>"]]

    sections = [
        section_html(
            "Completed Work Today",
            "Proof-backed outcomes and routed items.",
            table_html(["Item"], completed_rows, "No proof-backed completed Frank outcomes were found for this date."),
        ),
        section_html(
            "Frank TODO Completions",
            "Done items captured from the Frank TODO file.",
            table_html(["Task", "Reference"], done_rows, "No Frank TODO completions matched this date."),
        ),
        section_html(
            "Robert Completed OPS Tasks",
            "Completed Robert/admin tasks from the OPS task table for this date.",
            table_html(["Task"], robert_completed_rows, "No Robert/admin OPS tasks were marked completed on this date."),
        ),
        section_html(
            "Confirmed Outbound Emails",
            "Verified outbound sends for this date across Frank, Codex, Naomi/Codex, Avignon, Asher, Venetia, and National Outreach sent-log metadata.",
            table_html(["Email"], outbound_rows, "No confirmed outbound emails were found for this date."),
        ),
        section_html(
            "Workspaceboard / Task Flow",
            "General live work surfaces. Outbound rows include Workspaceboard email-message detail links when sent metadata has a Message-ID.",
            table_html(["Link"], workspaceboard_rows, "No Workspaceboard links were configured."),
        ),
        section_html(
            "Calendar / Meetings / Events",
            "Calendar and event readback.",
            table_html(["Event"], calendar_event_rows, "No calendar or meeting events were found for this date."),
        ),
        section_html(
            "OPS TODOs Still Visible",
            "Open OPS items still visible for Robert/admin.",
            table_html(["Task"], ops_task_rows, "No OPS TODOs were visible for Robert/admin."),
        ),
        section_html(
            ops_section_title("Frank"),
            ops_section_subtitle("Frank", frank_ops_total),
            table_html(
                ["ID", "Task", "Status", "Due Date"],
                ops_section_rows(frank_ops, frank_ops_error),
                "Frank OPS task digest unavailable.",
            ),
        ),
        section_html(
            "Robert Daily Intake Captured",
            "Durable daily-input items captured for this date.",
            table_html(["Item"], daily_input_rows, "No Robert daily intake entries were captured."),
        ),
        section_html(
            "Papers",
            "Verified Papers links only.",
            table_html(["Link"], papers_rows, "No Papers links were supplied."),
        ),
        section_html(
            "Blockers / Next Checks",
            "Describe every blocker before it appears here.",
            table_html(["Description"], blocker_rows_html, "No blockers or next checks were found."),
        ),
    ]
    return html_document(
        f"Frank End-of-Day Update: {day.strftime('%A, %B %-d')}",
        f"End-of-day Frank update for {day.strftime('%A, %B %-d')}.",
        sections,
    )


def send_overview(subject: str, task_id: str, body_path: Path, to_addr: str, dry_run: bool) -> int:
    script = ai_workspace_root() / "scripts" / "send_frank_email.py"
    env = os.environ.copy()
    env.setdefault("FRANK_CREDS_FILE", str(frank_creds_file()))
    env.setdefault("FRANK_SENT_LOG", str(frank_sent_log()))
    cmd = [
        sys.executable,
        str(script),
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
    if args.to.strip().lower() != ROBERT_EMAIL:
        print("Frank daily overview reports are Robert-only.", file=sys.stderr)
        return 2

    day = (
        datetime.strptime(args.for_date, "%Y-%m-%d").replace(tzinfo=CENTRAL)
        if args.for_date
        else datetime.now(CENTRAL)
    )
    report_type = select_report_type(day, args.report_type)
    if report_type == "morning":
        subject = f"Morning Overview: {day.strftime('%A, %B %-d')}"
        task_id = f"frank-morning-overview-{day.strftime('%Y-%m-%d')}"
        draft_name = f"morning-overview-{day.strftime('%Y-%m-%d')}.html"
        classification = "morning-overview"
    else:
        subject = f"Frank End-of-Day Update: {day.strftime('%A, %B %-d')}"
        task_id = f"frank-eod-summary-{day.strftime('%Y-%m-%d')}"
        draft_name = f"frank-eod-summary-{day.strftime('%Y-%m-%d')}.html"
        classification = "frank-eod-summary"

    if report_type == "eod" and not EOD_EMAILS_ENABLED:
        append_jsonl(
            frank_automation_log(),
            {
                "classification": classification,
                "decision": "skipped-disabled",
                "task_id": task_id,
                "subject": subject,
                "recipient": args.to,
                "report_type": report_type,
                "machine": machine_label(),
                "logged_at": datetime.now(CENTRAL).isoformat(),
            },
        )
        print("eod-disabled-skip")
        return 0

    if not args.dry_run and already_sent(subject, task_id, args.to):
        append_jsonl(
            frank_automation_log(),
            {
                "classification": classification,
                "decision": "skipped-duplicate",
                "task_id": task_id,
                "subject": subject,
                "recipient": args.to,
                "machine": machine_label(),
                "logged_at": datetime.now(CENTRAL).isoformat(),
            },
        )
        print("duplicate-skip")
        return 0

    frank_todo_text, frank_todo_error = ("", None) if report_type == "morning" else load_frank_todo(args.frank_todo)
    calendar_error = None
    ops_error = None
    routed_task_error = None
    if report_type == "morning":
        events, calendar_error = fetch_calendar_events(day, args.calendar_id)
        ops, ops_error = fetch_ops_digest(args.ops_owner_id, args.ops_limit)
        frank_ops, frank_ops_error = fetch_ops_digest(1346, args.ops_limit)
        body = render_morning_body(
            day,
            events,
            calendar_error,
            ops,
            ops_error,
            frank_ops,
            frank_ops_error,
            frank_todo_text,
            frank_todo_error,
            args.frank_task_limit,
        )
    else:
        routed_task_report, routed_task_error = "", None
        frank_ops, frank_ops_error = fetch_ops_digest(1346, args.ops_limit)
        body = render_eod_body(
            day,
            frank_todo_text,
            frank_todo_error,
            args.frank_task_limit,
            args.papers_metadata_file,
            routed_task_report,
            routed_task_error,
            frank_ops,
            frank_ops_error,
        )

    drafts_dir = Path(os.environ.get("FRANK_DRAFTS_DIR", str(ai_workspace_root() / "frank" / "drafts"))).expanduser()
    drafts_dir.mkdir(parents=True, exist_ok=True)
    body_path = drafts_dir / draft_name
    body_path.write_text(body, encoding="utf-8")

    code = send_overview(subject, task_id, body_path, args.to, args.dry_run)
    if code == 0 and not args.dry_run and report_type == "morning":
        record_briefing_sent(day)
    append_jsonl(
        frank_automation_log(),
        {
            "classification": classification,
            "decision": "dry-run" if args.dry_run else ("sent" if code == 0 else "send-blocked"),
            "task_id": task_id,
            "subject": subject,
            "recipient": args.to,
            "draft_path": str(body_path),
            "calendar_error": calendar_error,
            "ops_error": ops_error,
            "frank_todo_error": frank_todo_error,
            "routed_task_error": routed_task_error,
            "report_type": report_type,
            "machine": machine_label(),
            "logged_at": datetime.now(CENTRAL).isoformat(),
        },
    )
    return code


if __name__ == "__main__":
    raise SystemExit(main())
