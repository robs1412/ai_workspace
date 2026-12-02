"""Create a Decide manifest from a dated, source-backed creator decision brief."""
import argparse
from datetime import date
from html import escape
import json
from pathlib import Path

SECTIONS = {
    "question": "Decision needed",
    "verified": "What we verified",
    "needed": "What to include in your answer",
    "after": "What happens next",
    "source": "Source",
}


def brief_block(brief):
    if brief.get("version") != 1 or not isinstance(brief.get("dates"), list) or not brief["dates"]:
        raise ValueError("A verified occurrence date is required")
    fields = ("title", *SECTIONS)
    if any(not isinstance(brief.get(field), str) or not brief[field].strip() for field in fields):
        raise ValueError("Every decision brief section needs plain-language content")
    items = []
    for entry in brief["dates"]:
        day = date.fromisoformat(entry["date"])
        if day.isoformat() != entry["date"] or not entry["label"].strip():
            raise ValueError("Each occurrence needs an exact ISO date and a human-readable label")
        display = f"{day:%B} {day.day}, {day.year}"
        items.append(f"<time datetime=\"{day.isoformat()}\">{display}</time> · {escape(entry['label'])}")
    occurrences = items[0]
    if len(items) > 1:
        extra = "".join(f"<li>{item}</li>" for item in items[1:])
        extra_count = len(items) - 1
        label = "date" if extra_count == 1 else "dates"
        occurrences += f"<details><summary>{extra_count} more {label}</summary><ul>{extra}</ul></details>"
    summary = (
        '<table><tbody><tr><th scope="row">Occurrence</th><td>' + occurrences + '</td></tr>'
        '<tr><th scope="row">Decision needed</th><td>' + escape(brief["question"].strip()) + '</td></tr>'
        '<tr><th scope="row">In your answer</th><td>' + escape(brief["needed"].strip()) + '</td></tr></tbody></table>'
    )
    detail_fields = {"verified": "Verified", "after": "Next step", "source": "Source"}
    details = "".join(f"<dt>{label}</dt><dd>{escape(brief[key].strip())}</dd>" for key, label in detail_fields.items())
    return {"type": "html", "html": "<article>" + summary + "<details><summary>Details</summary><dl>" + details + "</dl></details></article>"}


def decision_manifest(brief, answers):
    if not any(choice.get("value") == "already_resolved" and choice.get("label") == "Already resolved"
               for choice in answers.get("choices", [])):
        raise ValueError("The page must offer Already resolved")
    return {"version": 2, "layout": "full", "title": brief["title"].strip(), "blocks": [brief_block(brief)], "answers": answers}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("brief", type=Path, help="JSON with version, title, dates, question, verified, needed, after and source")
    parser.add_argument("answers", type=Path, help="Existing signed-response choice and field schema JSON")
    args = parser.parse_args()
    print(json.dumps(decision_manifest(json.loads(args.brief.read_text()), json.loads(args.answers.read_text())), ensure_ascii=False))


if __name__ == "__main__":
    main()
