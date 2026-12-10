#!/usr/local/opt/python@3.15/bin/python3.15
"""Print a read-only P27 plan, activity and order recap for review in Chat."""

import argparse
import json
import subprocess
import tempfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo


CENTRAL = ZoneInfo("America/Chicago")
# Sonat's confirmed pilot roster, resolved to OPS user IDs in H11918.
PILOT_USERS = (1351, 107, 1263, 1362, 1274, 1307, 1286, 1327, 1309, 1350, 1365, 1361, 1367)
ORDER_EXCEPTIONS = {"canceled", "cancelled", "deleted", "partner_rejected", "draft"}

READ_OPS = r"""
require '/Users/werkstatt/ops/bootstrap.php';
$input = json_decode(stream_get_contents(STDIN), true, 512, JSON_THROW_ON_ERROR);
$db = get_event_pdo();
$db->beginTransaction();
$day = $input['day'];
$tomorrow = $input['tomorrow'];
$users = implode(',', array_map('intval', $input['users']));
function rows(PDO $db, string $sql, array $bindings = []): array {
    $query = $db->prepare($sql);
    $query->execute($bindings);
    return $query->fetchAll(PDO::FETCH_ASSOC);
}
$roster = rows($db, "SELECT id, CONCAT_WS(' ', first_name, last_name) AS name
    FROM koval_crm.vtiger_users WHERE id IN ($users) AND deleted=0 AND status='Active'");
$shifts = rows($db, "SELECT DISTINCT x.user_id, s.id, s.account_id, a.accountname AS account,
        s.start_date, s.end_date, s.start_time, s.end_time
    FROM koval_tracktime.shifts s
    JOIN koval_tracktime.shift2user x ON x.shift_id=s.id
    LEFT JOIN koval_crm.vtiger_account a ON a.accountid=s.account_id
    WHERE s.deleted=0 AND COALESCE(s.is_template,0)=0 AND x.user_id IN ($users)
        AND s.start_date <= ? AND COALESCE(s.end_date,s.start_date) >= ?
    ORDER BY s.start_time,s.id,x.user_id", [$day,$day]);
$activity = rows($db, "SELECT DISTINCT a.activityid AS id, a.activitytype AS kind, a.subject,
        e.smownerid AS user_id, account.accountid AS account_id,
        account.accountname AS account
    FROM koval_crm.vtiger_activity a
    JOIN koval_crm.vtiger_crmentity e ON e.crmid=a.activityid AND e.deleted=0
    LEFT JOIN koval_crm.vtiger_seactivityrel r ON r.activityid=a.activityid
    LEFT JOIN koval_crm.vtiger_account account ON account.accountid=r.crmid
    WHERE a.date_start=? AND e.smownerid IN ($users)
        AND (a.eventstatus='Held' OR a.status='Completed')
    ORDER BY a.activityid, account.accountid", [$day]);
$accountIds = array_filter(array_unique(array_merge(
    $input['plan_accounts'],array_column($shifts,'account_id'),array_column($activity,'account_id')
)));
$accounts = $accountIds ? implode(',', array_map('intval',$accountIds)) : '0';
$accountNames = rows($db, "SELECT a.accountid AS id,a.accountname AS name
    FROM koval_crm.vtiger_account a
    JOIN koval_crm.vtiger_crmentity e ON e.crmid=a.accountid AND e.deleted=0
    WHERE a.accountid IN ($accounts)");
$orders = rows($db, "SELECT o.id,o.account_id,a.accountname AS account,o.created_by,
        o.staff_requester_user_id,o.status,COALESCE(NULLIF(o.source_surface,''),o.source) AS surface
    FROM koval_crm.order_orders o
    LEFT JOIN koval_crm.vtiger_account a ON a.accountid=o.account_id
    WHERE o.submitted_at>=? AND o.submitted_at<?
        AND COALESCE(o.is_setup_test,0)=0
        AND COALESCE(NULLIF(o.source_surface,''),o.source)
            IN ('dist','order','self_service_dist','self_service_order')
        AND (o.created_by IN ($users) OR o.staff_requester_user_id IN ($users) OR o.account_id IN ($accounts))
    ORDER BY o.submitted_at,o.id", [$day,$tomorrow]);
$db->rollBack();
echo json_encode(compact('roster','shifts','activity','accountNames','orders'), JSON_THROW_ON_ERROR);
"""


def load_plans(path):
    if path is None:
        return []
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("Plan file must contain a JSON list.")
    for row in rows:
        if not isinstance(row, dict) or row.get("user_id") not in PILOT_USERS:
            raise ValueError("Every plan row needs a P27 roster user_id.")
        if row.get("kind") not in {"visit", "inside_sales", "tasting"}:
            raise ValueError("Plan kind must be visit, inside_sales, or tasting.")
        if row.get("account_id") is not None and (
            type(row["account_id"]) is not int or row["account_id"] <= 0
        ):
            raise ValueError("Plan account_id must be a positive CRM ID or null.")
        if row.get("source") not in {"chat", "email"}:
            raise ValueError("Plan source must be chat or email.")
        if not isinstance(row.get("label"), str) or not row["label"].strip():
            raise ValueError("Every plan row needs a label describing the work.")
    return rows


def read_sources(day, plans):
    payload = {
        "day": day.isoformat(),
        "tomorrow": (day + timedelta(days=1)).isoformat(),
        "users": PILOT_USERS,
        "plan_accounts": [r["account_id"] for r in plans if r.get("account_id")],
    }
    result = subprocess.run(
        ["php", "-r", READ_OPS], input=json.dumps(payload), capture_output=True,
        text=True, timeout=30, check=True,
    )
    return json.loads(result.stdout)


def grouped(rows):
    by_user = defaultdict(list)
    for row in rows:
        by_user[row["user_id"]].append(row)
    return by_user


def shift_line(row, day, activities, orders):
    start = row["start_time"][:5] if row["start_date"] == day else "00:00"
    end = row["end_time"][:5] if row["end_date"] in {None, day} else "24:00"
    account = row["account"] or "no account linked"
    comparison = ""
    if row["account_id"]:
        activity_ids = [f"#{a['id']}" for a in activities if a["account_id"] == row["account_id"]]
        activity = "activity " + ", ".join(activity_ids) if activity_ids else "no matching activity logged"
        comparison = f" · {activity} · {order_result(row['account_id'], orders)}"
    return f"{start}–{end} {account} (OPS #{row['id']}){comparison}"


def activity_result(plan, activities):
    account = plan.get("account_id")
    if not account:
        return "no account to match"
    kinds = {"visit": {"meeting", "visit"}, "inside_sales": {"call", "email"}, "tasting": {"tasting"}}
    matching = [r for r in activities if r["account_id"] == account]
    ids = [str(r["id"]) for r in matching if r["kind"].lower() in kinds[plan["kind"]]]
    if ids:
        return "matching activity type logged #" + ", #".join(ids)
    if matching:
        return "other activity logged at this account"
    return "no matching activity logged"


def order_line(row):
    surface = "/dist" if row["surface"] in {"dist", "self_service_dist"} else "/order"
    account = row["account"] or f"CRM #{row['account_id']}"
    return f"{surface} #{row['id']} {account} ({row['status']})"


def order_result(account, orders):
    matches = [row for row in orders if row["account_id"] == account]
    return "; ".join(map(order_line, matches)) if matches else "no account order submitted that day"


def recap(day, plans, sources, plan_supplied):
    users = {row["id"]: row["name"] for row in sources["roster"]}
    names = {row["id"]: row["name"] for row in sources["accountNames"]}
    missing = set(PILOT_USERS) - users.keys()
    if missing:
        raise ValueError(f"OPS roster missing active users: {', '.join(map(str, sorted(missing)))}")
    for plan in plans:
        account = plan.get("account_id")
        if account is not None and account not in names:
            raise ValueError(f"Plan CRM account #{account} is missing or inactive.")

    shifts = grouped(sources["shifts"])
    submitted_plans = grouped(plans)
    activities = grouped(sources["activity"])
    orders = grouped([
        {**row, "user_id": row["staff_requester_user_id"] or row["created_by"]}
        for row in sources["orders"]
    ])
    lines = [f"P27 evening recap · {day:%a, %b %d, %Y} · Central"]
    if not plan_supplied:
        lines.append("Plan coverage: OPS shifts only. No Chat/email plan file supplied.")
    lines.append("Activity matches use the recorded owner, account and type. Orders show submissions and current status.")
    active_users = [
        user for user in PILOT_USERS
        if any(source[user] for source in (shifts, submitted_plans, activities, orders))
    ]
    for user in active_users:
        lines.extend(["", users[user]])
        for shift in shifts[user]:
            detail = shift_line(shift, day.isoformat(), activities[user], sources["orders"])
            lines.append(f"• Shift — {detail}")
        for plan in submitted_plans[user]:
            label = " ".join(plan["label"].split())
            account = names.get(plan.get("account_id"))
            if account:
                label = f"{account} · {label}"
            kind = plan["kind"].replace("_", " ")
            result = activity_result(plan, activities[user])
            if account:
                result = f"{result} · {order_result(plan['account_id'], sources['orders'])}"
            lines.append(f"• Plan ({plan['source']}, {kind}) — {label} · {result}")
        for row in activities[user]:
            account = row["account"] or "no account linked"
            subject = " ".join((row["subject"] or "").split())
            lines.append(f"• Logged — {row['kind']} #{row['id']} {account} · {subject}")
        for row in orders[user]:
            kind = "Order exception" if row["status"] in ORDER_EXCEPTIONS else "Order"
            lines.append(f"• {kind} — {order_line(row)}")

    unassigned = [row for user, rows in orders.items() if user not in users for row in rows]
    if unassigned:
        lines.extend(["", "Orders for accounts above entered outside the roster"])
        lines.extend(f"• {order_line(row)}" for row in unassigned)
    if not active_users and not unassigned:
        lines.extend(["", "No roster shifts, supplied plans, completed CRM activities or submitted orders found."])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, default=datetime.now(CENTRAL).date())
    plan_input = parser.add_mutually_exclusive_group()
    plan_input.add_argument(
        "--plan", type=Path,
        help='Optional day-specific JSON list, e.g. [{"user_id":1351,"account_id":123,'
             '"kind":"visit","source":"chat","label":"14:00 local"}]. Account is optional.',
    )
    plan_input.add_argument("--plan-dir", type=Path, help="Look for YYYY-MM-DD.json in this directory.")
    parser.add_argument("--output-dir", type=Path, help="Save the recap privately as YYYY-MM-DD.txt.")
    args = parser.parse_args()
    try:
        path = args.plan
        if args.plan_dir:
            daily_plan = args.plan_dir / f"{args.date}.json"
            if daily_plan.is_file():
                path = daily_plan
        plans = load_plans(path)
        report = recap(args.date, plans, read_sources(args.date, plans), path is not None)
        if args.output_dir:
            target = args.output_dir / f"{args.date}.txt"
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=args.output_dir, delete=False,
            ) as staged:
                staging_path = Path(staged.name)
                try:
                    staged.write(report + "\n")
                    staged.close()
                    staging_path.replace(target)
                finally:
                    staging_path.unlink(missing_ok=True)
            print(f"Saved recap for {args.date}")
        else:
            print(report)
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        if isinstance(exc, subprocess.CalledProcessError):
            parser.exit(1, f"Could not read OPS/CRM sources (PHP exit {exc.returncode}).\n")
        parser.exit(1, f"Could not produce recap: {exc}\n")


if __name__ == "__main__":
    main()
