#!/usr/local/opt/python@3.15/bin/python3.15
"""Build Avignon's weekly Illinois sales visit planning packet.

This is a repo-local report tool. It does not contact accounts, mutate CRM,
install schedulers, send email, or claim live route/order status. Before a
human rep acts, Avignon/Salesreport must run the approved live refresh path.
"""

from __future__ import annotations

import argparse
import csv
from datetime import date
from pathlib import Path


ROOT = Path("/Users/werkstatt/ai_workspace")
ACCOUNT_NEEDS = ROOT / "avignon/docs/integrated-super-sales-agent-illinois-account-needs-2026-07-22.csv"
OUT = ROOT / "avignon/docs/weekly-sales-visit-plan-latest.md"


CURATED_DAYS = [
    (
        "Monday",
        "North Side / Ravenswood radius",
        "Dense independent retail and bar visits near KOVAL, combining the July 12 pilot radius with the July 28 weekly top-15 and reorder lanes.",
        [
            "Bitter Pops",
            "Bottles and Cans",
            "Rayan's Wine & Fine Spirits",
            "Andersonville Wine & Spirits",
            "Gene's Sausage Shop Lincoln",
            "Paulina Meat Market",
            "Rogers Park Fine Wines & Spirits",
            "Foremost Liquors - Argyle",
            "Farm Bar Ravenswood",
        ],
    ),
    (
        "Tuesday",
        "Downtown / River North / Gold Coast / Loop",
        "High-value on-premise and retail accounts from the 60610 refresh plus Loop theater and hotel accounts where one walking/driving loop can produce a full field day.",
        [
            "Astor Club",
            "Chicago Q",
            "Maple & Ash",
            "Somerset / Devereaux",
            "Alpana",
            "Benchmark Bar and Grill",
            "The Vig Chicago",
            "The Chicago Hotel Collection - Gold Coast",
            "Eataly",
            "Uncork It",
            "Franklin Tap",
            "Goodman Theatre",
            "Harris Theater",
            "Theater Wit",
        ],
    ),
    (
        "Wednesday",
        "West suburbs / Oak Park / Elmhurst corridor",
        "A compact west-suburban route centered on the 60148/60126 live refresh, with Oak Park and self-distribution Beatrix checks folded in.",
        [
            "Sal's Beverage World - Elmhurst",
            "Famous Liquors - Lombard",
            "Sal's Beverage World - Villa Park",
            "Avanzare Italian Restaurant",
            "Sugar Beet Co-Op",
            "Mira Social",
            "LIQUOR ONE",
            "Red Violin Wine And Spirits",
            "Beatrix - Oak Brook",
        ],
    ),
    (
        "Thursday",
        "North Shore / northwest suburbs",
        "Large retail and local-chain opportunities with contact cleanup and store-level buyer discovery needs, grouped to avoid mixing them with city-center calls.",
        [
            "Liquor Barn - Vernon Hills",
            "Cindy Liquors_2",
            "Bitter & Sweet Cocktails",
            "Ema - Glenview",
            "Heinen's Grocery Store",
            "Heinen's Grocery Store - Lake Bluff",
            "Woodmans - Buffalo Grove",
            "Everett Farms & The Station",
            "Forza Meats",
        ],
    ),
    (
        "Friday",
        "Far west / southwest suburbs",
        "Store-led chains and independent reorder checks that are worth a dedicated car day because the drive burden is higher.",
        [
            "Woodman's Store - North Aurora (35)",
            "Woodman's Store # 33 - Carpentersville",
            "Woodman's Food Market #44 - Bloomingdale",
            "Sovereign Tap",
            "Kenwood Liquors - Homer Glen",
            "Main Street Liquors",
            "Butch's Family Liquors",
            "Hoppy Pig",
        ],
    ),
]


FALLBACKS = {
    "Andersonville Wine & Spirits": {"City": "Chicago", "Primary Need": "pilot/contact cleanup", "Next Action": "Verify buyer route, shelf condition, and next reorder timing from the Ravenswood pilot list."},
    "Astor Club": {"City": "Chicago", "Primary Need": "60610 visit-now", "Next Action": "Run as a top 60610 visit-now account after live route/order readback."},
    "Chicago Q": {"City": "Chicago", "Primary Need": "60610 visit-now", "Next Action": "Run as a top 60610 visit-now account after live route/order readback."},
    "Maple & Ash": {"City": "Chicago", "Primary Need": "60610 visit-now", "Next Action": "Run as a top 60610 visit-now account after live route/order readback."},
    "Somerset / Devereaux": {"City": "Chicago", "Primary Need": "60610 visit-now", "Next Action": "Run as a top 60610 visit-now account after live route/order readback."},
    "Alpana": {"City": "Chicago", "Primary Need": "60610 visit-now", "Next Action": "Run as a top 60610 visit-now account after live route/order readback."},
    "Benchmark Bar and Grill": {"City": "Chicago", "Primary Need": "60610 visit-now", "Next Action": "Run as a top 60610 visit-now account after live route/order readback."},
    "The Vig Chicago": {"City": "Chicago", "Primary Need": "60610 visit-now", "Next Action": "Run as a top 60610 visit-now account after live route/order readback."},
    "The Chicago Hotel Collection - Gold Coast": {"City": "Chicago", "Primary Need": "60610 visit-now", "Next Action": "Run as a top 60610 visit-now account after live route/order readback."},
    "Harris Theater": {"City": "Chicago", "Primary Need": "weekly top 15", "Next Action": "Prioritize from the July 28 live weekly top-15; verify current activity and order status."},
    "Theater Wit": {"City": "Chicago", "Primary Need": "weekly top 15", "Next Action": "Prioritize from the July 28 live weekly top-15; verify current activity and order status."},
    "Sal's Beverage World - Elmhurst": {"City": "Elmhurst", "Primary Need": "60148/60126 visit-now", "Next Action": "Top ZIP-lane visit-now account; verify current order status and buyer route."},
    "Famous Liquors - Lombard": {"City": "Lombard", "Primary Need": "60148/60126 visit-now", "Next Action": "Top ZIP-lane visit-now account; verify current order status and buyer route."},
    "Sal's Beverage World - Villa Park": {"City": "Villa Park", "Primary Need": "60148/60126 visit-now", "Next Action": "Top ZIP-lane visit-now account; verify current order status and buyer route."},
    "Avanzare Italian Restaurant": {"City": "Lombard", "Primary Need": "60148/60126 visit-now", "Next Action": "Top ZIP-lane visit-now account; verify current order status and buyer route."},
    "LIQUOR ONE": {"City": "Chicago area", "Primary Need": "weekly top 15", "Next Action": "Prioritize from the July 28 live weekly top-15; verify current activity and order status."},
    "Red Violin Wine And Spirits": {"City": "Chicago area", "Primary Need": "weekly top 15", "Next Action": "Prioritize from the July 28 live weekly top-15; verify current activity and order status."},
    "Rogers Park Fine Wines & Spirits": {"City": "Chicago", "Primary Need": "weekly top 15", "Next Action": "Prioritize from the July 28 live weekly top-15; verify current activity and order status."},
    "Foremost Liquors - Argyle": {"City": "Chicago", "Primary Need": "weekly top 15", "Next Action": "Prioritize from the July 28 live weekly top-15; verify current activity and order status."},
    "Farm Bar Ravenswood": {"City": "Chicago", "Primary Need": "weekly top 15", "Next Action": "Prioritize from the July 28 live weekly top-15; verify current activity and order status; this account was live-/dist-enabled in the July 28 readback."},
    "Everett Farms & The Station": {"City": "Lake Forest", "Primary Need": "lapsed/reorder", "Next Action": "Check placement/order status and ask whether the prior set should be restored."},
    "Forza Meats": {"City": "Glenview", "Primary Need": "lapsed/reorder", "Next Action": "Prioritize a rep touch with a specific SKU gap or reorder ask."},
    "Butch's Family Liquors": {"City": "southwest suburbs", "Primary Need": "weekly top 15", "Next Action": "Prioritize from the July 28 live weekly top-15; verify current activity and order status."},
    "Hoppy Pig": {"City": "Bradley/Kankakee area", "Primary Need": "weekly top 15", "Next Action": "Prioritize from the July 28 live weekly top-15; verify current activity and order status."},
}


def money(value: str) -> str:
    if not value:
        return ""
    try:
        amount = float(value)
    except ValueError:
        return ""
    if amount == 0:
        return ""
    return f"${amount:,.0f}"


def read_accounts() -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    with ACCOUNT_NEEDS.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            rows[row["Account"]] = row
    return rows


def lookup(rows: dict[str, dict[str, str]], account: str) -> dict[str, str]:
    if account in rows:
        return rows[account]
    return {"Account": account, **FALLBACKS.get(account, {})}


def render(as_of: date) -> str:
    rows = read_accounts()
    lines = [
        "# Avignon Weekly Illinois Sales Visit Plan",
        "",
        f"- Built: `{as_of.isoformat()}`",
        "- Purpose: five full days of account visits grouped by practical territory.",
        "- Basis: Integrated Super Sales Agent local packets plus the July 28 live ZIP/top-15 readbacks preserved in Avignon durable state.",
        "- Required before reps act: live Salesreport refresh, `/order` and live `/dist` route verification, Portal contact/activity check, OPS open-task check, and owner assignment.",
        "- Mutations: none; no account contact, CRM/Portal/OPS write, pricing, samples, funding, route change, or account commitment.",
        "",
        "## Efficient Prompt For Avignon",
        "",
        "Avignon, please compile the weekly Illinois sales visit packet for Monday use. Start with a live Salesreport refresh for Illinois bar/retail accounts, then verify shortlisted accounts against `/order`, the live `/dist` self-distribution account set, Portal account/contact/activity records, current OPS open tasks, and donation/relationship signals where available. Produce one ranked five-day visit plan grouped by practical territory, with account name, city/neighborhood, reason to visit this week, verified current route, current owner/last activity, buyer/contact status, concrete next action, and any exact blocker. Do not make external outreach, pricing, sample, funding, product, route, or account commitments. If live route/order data cannot be verified, label the report planning-only and name the missing source.",
        "",
        "## Five-Day Route Plan",
        "",
    ]
    for day, territory, rationale, accounts in CURATED_DAYS:
        lines.extend([f"### {day}: {territory}", "", rationale, "", "| Account | City | Need | 2026 value | Why / next action |", "| --- | --- | --- | ---: | --- |"])
        for account in accounts:
            row = lookup(rows, account)
            need = row.get("Primary Need") or row.get("Primary need") or ""
            city = row.get("City", "")
            value = money(row.get("2026 Purchased", ""))
            action = row.get("Next Action", "")
            lines.append(f"| {account} | {city} | {need} | {value} | {action} |")
        lines.append("")
    lines.extend([
        "## Durable Weekly Rule",
        "",
        "Every Sunday evening, Avignon should prepare this packet so Sonat/Robert can use it Monday morning. The report must be operational and grouped into practical driving territories, not a generic account ranking. Runtime installation or automatic email sending requires the separately approved Avignon scheduler/send path.",
        "",
    ])
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Avignon's weekly sales visit report.")
    parser.add_argument("--date", default=date.today().isoformat(), help="Report date, YYYY-MM-DD.")
    parser.add_argument("--output", type=Path, default=OUT)
    args = parser.parse_args()

    as_of = date.fromisoformat(args.date)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render(as_of), encoding="utf-8")
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
