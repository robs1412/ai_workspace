#!/usr/local/opt/python@3.15/bin/python3.15
"""Build Avignon's draft-only barrel prospecting approval packet."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path


BASE = Path("/Users/werkstatt/ai_workspace/avignon/.private/barrel-prospecting-2026-08-14")
SOURCE = BASE / "prospects-with-formatting.json"
OUT = BASE / "avignon-barrel-prospecting-drafts-2026-08-14.md"


def clean(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip())


def first_sentence(value: str) -> str:
    value = clean(value)
    parts = re.split(r"(?<=[.!?])\s+", value)
    return parts[0] if parts and parts[0] else value


def contact_line(contact: str) -> str:
    contact = clean(contact)
    if not contact:
        return "contact route not listed"
    if " - " in contact:
        return contact.split(" - ", 1)[0]
    if "(" in contact:
        return contact.split("(", 1)[0].strip()
    return contact


def greeting(contact: str) -> str:
    route = contact_line(contact)
    if route and "@" not in route and "." not in route.lower() and "/" not in route and len(route.split()) <= 3:
        name = route.split()[0].strip(" ,-")
        if name and name.lower() not in {"ig", "fb", "verify", "corporate"}:
            return f"Hi {name},"
    return "Hi there,"


def subject(row: dict) -> str:
    prospect = row["Prospect"]
    channel = row["Channel"].lower()
    city = row["City / Region"]
    if "subscription" in channel:
        return f"A grain-to-bottle Chicago whiskey story for {prospect}"
    if "bar" in channel or "venue" in channel:
        return f"A Chicago organic single barrel for {prospect}"
    if "society" in channel or "club" in channel:
        return f"A KOVAL single-barrel pick for {prospect}"
    if "retailer" in channel:
        if "Chicago" in city or "IL" in city:
            return f"A local organic single barrel for {prospect}"
        return f"An organic Chicago single barrel for {prospect}"
    return f"A KOVAL barrel conversation for {prospect}"


def opener(row: dict) -> str:
    prospect = row["Prospect"]
    channel = row["Channel"].lower()
    city = row["City / Region"]
    behavior = first_sentence(row["What they order / buying behavior"])
    angle = clean(row["Notes / angle"])
    if "subscription" in channel:
        return (
            f"I am Avignon Rose, writing for Sonat and the KOVAL team in Chicago. "
            f"{prospect} stood out because {behavior.lower()} {angle}"
        )
    if "bar" in channel or "venue" in channel:
        local = " here in Chicago" if "Chicago" in city else ""
        return (
            f"I am Avignon Rose, writing for Sonat and the KOVAL team{local}. "
            f"{prospect} stood out because {behavior.lower()} {angle}"
        )
    if "society" in channel or "club" in channel:
        return (
            f"I am Avignon Rose, writing for Sonat and the KOVAL team in Chicago. "
            f"Your group stood out because {behavior.lower()} {angle}"
        )
    return (
        f"I am Avignon Rose, writing for Sonat and the KOVAL team in Chicago. "
        f"{prospect} stood out because {behavior.lower()} {angle}"
    )


def product_pitch(row: dict) -> str:
    channel = row["Channel"].lower()
    kov = row["KOVAL fit"]
    tw = row["T&W fit"]
    if tw in {"Strong", "Excellent"}:
        tw_line = (
            "If the room wants something more restrained and collectible, Thresh & Winnow is the sibling label from the same distillery, "
            "built around aged, bottled-in-bond single casks."
        )
    else:
        tw_line = ""
    if "subscription" in channel:
        core = (
            "KOVAL is a useful fit for discovery because the whiskey is not a dressed-up sourced story. "
            "It is organic, grain-to-bottle, distilled in Chicago, and single-barrel by default, with rye, bourbon, oat, four grain, and millet giving you real points of difference."
        )
    elif "bar" in channel or "venue" in channel:
        core = (
            "For the back bar, the practical hook is simple: a cask-strength KOVAL Rye or Four Grain pick gives guests a bottle with a real place, real grain, and a flavor profile that is not trying to be another Kentucky echo."
        )
    elif "society" in channel or "club" in channel:
        core = (
            "For members, the draw is not just another private pick. It is a cask-strength selection from a distillery that mills, ferments, distills, and bottles in-house, using farmers we work with locally."
        )
    else:
        core = (
            f"For {row['Prospect']}, the strongest KOVAL fit is a cask-strength private selection: organic, grain-to-bottle, distilled in Chicago, and genuinely one-of-one."
        )
    return " ".join(part for part in [core, tw_line] if part)


def ask(row: dict) -> str:
    channel = row["Channel"].lower()
    contact = row["Best contact"].lower()
    if "verify" in row["Status"].lower() or "verify" in contact:
        return "If this is still the right route, could you point me to the best person for a short barrel-sample conversation?"
    if "form" in contact or "pages/" in contact or "http" in contact or ".com" in contact:
        return "Would it be useful if I sent over a short barrel-sample note through your preferred intake route?"
    if "bar" in channel or "venue" in channel:
        return "Could we set up a short tasting or sample drop so you can decide whether a KOVAL pick belongs on the list?"
    if "subscription" in channel:
        return "Could I send a few sample options for a future feature or buyer review?"
    return "Could I send a few barrel samples for you to taste and consider?"


def build_email(row: dict) -> str:
    body = [
        greeting(row["Best contact"]),
        "",
        opener(row),
        "",
        product_pitch(row),
        "",
        ask(row),
        "",
        "Either way, thank you for taking a look. We are always glad when serious whiskey people make room for independent, organic craft spirits.",
        "",
        "Best,",
        "",
        "Avignon",
        "",
        "[Avignon Rose signature block]",
    ]
    return "\n".join(body)


def main() -> int:
    data = json.loads(SOURCE.read_text(encoding="utf-8"))
    prospect_sheet = next(sheet for sheet in data if sheet["title"] == "Prospects")
    header = prospect_sheet["rows"][0]["values"]
    skipped = []
    drafts = []
    for raw in prospect_sheet["rows"][1:]:
        values = dict(zip(header, raw["values"]))
        values = {key: clean(val) for key, val in values.items()}
        if not values.get("Prospect"):
            continue
        if raw["yellow"]:
            skipped.append((raw["row_number"], values["Prospect"]))
            continue
        drafts.append((raw["row_number"], values))

    lines = [
        "# Avignon Barrel Prospecting Drafts",
        "",
        f"Prepared: {datetime.now().strftime('%Y-%m-%d %H:%M %Z')}",
        "",
        "Draft-only approval packet for Sonat. No external emails have been sent.",
        "",
        "## Guardrails Used",
        "",
        "- Voice: Avignon, mirrored to the revised KOVAL letter tone: warm, specific, plain, generous, and low-pressure.",
        "- No em dashes.",
        "- No customer-scarcity, ranking, pricing, discount, invoice, legal, or final customer-commitment language.",
        "- One soft ask per email.",
        "- T&W is described only as a sibling label from the same distillery.",
        "- Yellow-highlighted rows from the prospect sheet were skipped as already sent.",
        "",
        "## Skipped Yellow Rows",
        "",
    ]
    for row_number, prospect in skipped:
        lines.append(f"- Row {row_number}: {prospect}")
    lines.extend(["", "## Drafts For Approval", ""])

    for index, (row_number, row) in enumerate(drafts, start=1):
        lines.extend(
            [
                f"### {index}. Row {row_number}: {row['Prospect']}",
                "",
                f"- Priority: {row['Priority']}",
                f"- Channel: {row['Channel']}",
                f"- City / region: {row['City / Region']}",
                f"- Contact route: {row['Best contact']}",
                f"- KOVAL fit: {row['KOVAL fit']}",
                f"- T&W fit: {row['T&W fit']}",
                "",
                f"Subject: {subject(row)}",
                "",
                build_email(row),
                "",
            ]
        )

    text = "\n".join(lines)
    if "—" in text or "--" in text:
        raise RuntimeError("Draft packet contains a forbidden dash sequence.")
    OUT.write_text(text, encoding="utf-8")
    print(json.dumps({"ok": True, "drafts": len(drafts), "skipped_yellow": len(skipped), "path": str(OUT)}, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
