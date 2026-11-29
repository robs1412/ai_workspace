#!/usr/local/opt/python@3.15/bin/python3.15
"""Build the corrected Avignon barrel prospecting approval packet."""

from __future__ import annotations

import csv
import re
from datetime import datetime
from pathlib import Path


ROOT = Path("/Users/werkstatt/ai_workspace")
BASE = ROOT / "avignon/.private/barrel-prospecting-2026-08-14"
CSV_PATH = BASE / "prospects-first-sheet.csv"
REVISED_SOURCE = (
    ROOT
    / "avignon/.private/drive-exports/b2b-email-instructions-2026-08-14/KOVAL_Avignon_Outreach_Revised.txt"
)
OUT = BASE / "avignon-barrel-prospecting-drafts-revised-2026-08-16.md"

FORBIDDEN_CASE_INSENSITIVE = [
    "writing for Sonat",
    "KOVAL team",
    "stood out because",
    "practical hook is simple",
    "preferred intake route",
    "Either way, thank you",
    "[Avignon Rose signature block]",
    "on behalf of Sonat",
]
FORBIDDEN_CASE_SENSITIVE = ["VERIFIED"]


EARLY_DRAFTS = {
    2: [
        "SUBJECT  A local organic single barrel for Binny's",
        "Hello Barrel-to-Bottle team,",
        "I'm Avignon Rose, from KOVAL Distillery here in Chicago. Your Whiskey Hotline and the scale of your store-pick program make Binny's the first place I wanted to bring a local KOVAL barrel conversation.",
        "Every KOVAL whiskey is single barrel to begin with, so a Binny's pick would be genuinely your own barrel, chosen by your team and bottled at cask strength if you like. It's certified organic, distilled in Chicago from grain to bottle, and traceable back to the field the grain grew in.",
        "If the Whiskey Hotline is the right first step, could I send a short sample note there, or could you point me to the buyer who handles local single-barrel picks?",
        "With thanks,",
        "Avignon Rose",
        "KOVAL Distillery, Chicago",
    ],
    3: [
        "SUBJECT  A neighborhood KOVAL barrel for Warehouse Liquors",
        "Hi Gene,",
        "I'm Avignon Rose, from KOVAL Distillery, just up the road from you in Chicago. You've built a serious barrel program and clearly make room for smaller distillers, so I wanted to reach out about a KOVAL pick of your own.",
        "Every KOVAL whiskey is single barrel to start with, so a Warehouse pick would be genuinely your barrel: chosen by you, at cask strength if you like. It's certified organic, distilled here in Chicago from grain to bottle, and traceable back to the field the grain came from.",
        "Since we're practically neighbors, the easy next step might be for you to come by and taste through a few barrels, or I can send samples straight to you. Whatever is simplest.",
        "Looking forward to it,",
        "Avignon Rose",
        "KOVAL Distillery, Chicago",
    ],
    7: [
        "SUBJECT  An organic Chicago single barrel for your North Shore shelves",
        "Hi there,",
        "I'm Avignon Rose, from KOVAL Distillery in Chicago. Your North Shore stores have a deep single-barrel collection, and a local organic KOVAL pick would give your customers something distinctly Illinois to compare with the national names.",
        "Every KOVAL whiskey is single barrel by nature, so a Liquor Barn pick would be your own barrel, chosen by your team and available at cask strength if you want it. It's certified organic, distilled in Chicago from grain to bottle, and made from unusual grains that give the whiskey a bright, grain-forward profile.",
        "Could I send barrel samples for your buying team, or point this to the right person for single-barrel selections?",
        "With thanks,",
        "Avignon Rose",
        "KOVAL Distillery, Chicago",
    ],
    8: [
        "SUBJECT  A Chicago organic cask for Justins' House of Bourbon",
        "Hi there,",
        "I'm Avignon Rose, from KOVAL Distillery in Chicago. I know your customers know Kentucky whiskey deeply, which is why I think a KOVAL or Thresh & Winnow cask could be interesting: it brings a different organic, grain-to-bottle point of view to a serious bourbon audience.",
        "Every KOVAL whiskey is single barrel to begin with, and our ultra-premium sibling label, Thresh & Winnow, is made in the same Chicago distillery around aged, bottled-in-bond single casks. For a premium room, it gives you a collectible Chicago option with real provenance.",
        "Could I send samples for your team to taste, or set up a short call to see which expression fits your customers best?",
        "With respect and thanks,",
        "Avignon Rose",
        "KOVAL Distillery, Chicago",
    ],
}


def clean_line(line: str) -> str:
    return line.strip().lstrip("\ufeff").strip()


def read_rows() -> dict[int, dict[str, str]]:
    rows: dict[int, dict[str, str]] = {}
    with CSV_PATH.open(newline="", encoding="utf-8-sig") as handle:
        for idx, row in enumerate(csv.DictReader(handle), start=2):
            if not row.get("Prospect"):
                continue
            rows[idx] = {key: (value or "").strip() for key, value in row.items()}
    return rows


def read_revised_examples() -> dict[int, list[str]]:
    text = REVISED_SOURCE.read_text(encoding="utf-8-sig")
    matches = list(re.finditer(r"^\s*Row (\d+): .+$", text, flags=re.MULTILINE))
    examples: dict[int, list[str]] = {}
    for index, match in enumerate(matches):
        row_number = int(match.group(1))
        start = match.start()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        block = text[start:end]
        lines = [clean_line(line) for line in block.splitlines()]
        lines = [line for line in lines if line and line != "________________"]
        if lines:
            examples[row_number] = lines
    return examples


def normalize_example(row_number: int, lines: list[str]) -> list[str]:
    first = re.sub(r"^Row \d+:\s*", "", lines[0])
    cleaned = [first]
    for line in lines[1:]:
        if line in {"Retailers / barrel picks", "Societies / tasting clubs", "Subscription boxes", "Whiskey bars / venues"}:
            continue
        if line.startswith("Note:"):
            continue
        cleaned.append(line)
    return cleaned


def main() -> int:
    rows = read_rows()
    revised = read_revised_examples()
    skipped = [4, 5, 6, 9]
    draft_rows = [2, 3, 7, 8] + list(range(10, 48)) + list(range(49, 65))

    missing = [row for row in draft_rows if row not in EARLY_DRAFTS and row not in revised]
    if missing:
        raise RuntimeError(f"Missing revised examples for rows: {missing}")

    lines: list[str] = [
        "# Avignon Barrel Prospecting Drafts, Revised",
        "",
        f"Prepared: {datetime.now().strftime('%Y-%m-%d %H:%M %Z')}",
        "",
        "Draft-only approval packet for Sonat. No external emails have been sent.",
        "",
        "## Source Guidance Used",
        "",
        "- Avignon_B2B_Barrel-Pick_Guide.md",
        "- Avignon_Barrel-Pick_Preamble.md",
        "- Avignon_Codex_Instructions.md",
        "- KOVAL_Avignon_Outreach_Revised",
        "- B2B_EMAIL_GUIDANCE.md pre-send checklist",
        "",
        "## Guardrails Verified",
        "",
        "- Written as Avignon herself, from KOVAL.",
        "- Research notes translated into natural account-specific reasons.",
        "- Retailers use shelf and single-barrel language; bars use back-bar language only where appropriate.",
        "- No em dashes.",
        "- No known forbidden stock phrases from the Avignon guidance.",
        "- One easy next step per draft.",
        "- No prospect or account emails have been sent.",
        "",
        "## Skipped Yellow Rows",
        "",
    ]
    for row_number in skipped:
        lines.append(f"- Row {row_number}: {rows[row_number]['Prospect']}")
    lines.extend(["", "## Drafts For Approval", ""])

    for ordinal, row_number in enumerate(draft_rows, start=1):
        row = rows[row_number]
        block = EARLY_DRAFTS.get(row_number) or normalize_example(row_number, revised[row_number])
        lines.extend(
            [
                f"### {ordinal}. Row {row_number}: {row['Prospect']}",
                "",
                f"- Priority: {row['Priority']}",
                f"- Channel: {row['Channel']}",
                f"- City / region: {row['City / Region']}",
                f"- Contact route: {row['Best contact']}",
                f"- KOVAL fit: {row['KOVAL fit']}",
                f"- T&W fit: {row['T&W fit']}",
                "",
            ]
        )
        lines.extend(block)
        lines.append("")

    text = "\n".join(lines).strip() + "\n"
    if "\u2014" in text or "--" in text:
        raise RuntimeError("Draft packet contains a forbidden dash sequence.")
    hits = [
        phrase
        for phrase in FORBIDDEN_CASE_INSENSITIVE
        if re.search(re.escape(phrase), text, flags=re.IGNORECASE)
    ]
    hits.extend([phrase for phrase in FORBIDDEN_CASE_SENSITIVE if phrase in text])
    if hits:
        raise RuntimeError(f"Draft packet still contains forbidden phrases: {hits}")
    OUT.write_text(text, encoding="utf-8")
    print(f"ok revised_drafts={len(draft_rows)} skipped={len(skipped)} path={OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
