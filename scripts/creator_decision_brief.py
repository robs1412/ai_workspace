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


BRIEF_STYLE = """
<style>
.creator-decision-brief{font:16px/1.5 system-ui,sans-serif;max-width:46rem;margin:1rem auto;padding:0 1rem;color:inherit}
.creator-decision-brief h2{font-size:.8rem;font-weight:700;letter-spacing:.06em;text-transform:uppercase;margin:0 0 .4rem}
.creator-decision-brief p{margin:0;overflow-wrap:anywhere}
.creator-decision-brief table{width:100%;border-collapse:collapse;table-layout:auto}
.creator-decision-brief th,.creator-decision-brief td{padding:.4rem 0;vertical-align:top;text-align:left}
.creator-decision-brief th{width:12em;padding-right:1rem;font-weight:650}
.creator-decision-brief .decision-question{margin:1.1rem 0;padding:1rem;border-inline-start:3px solid #6483ae;background:rgba(100,131,174,.12);border-radius:.35rem}
.creator-decision-brief .decision-question p{font-size:1.125rem;font-weight:650}
.creator-decision-brief .answer-instructions{margin-bottom:1rem}
.creator-decision-brief details{border-top:1px solid rgba(117,131,153,.4);padding:.65rem 0}
.creator-decision-brief summary{cursor:pointer;font-weight:600;width:fit-content}
.creator-decision-brief dl{margin:.65rem 0 0}
.creator-decision-brief dt{font-weight:650;margin-top:.5rem}
.creator-decision-brief dd{margin:0;overflow-wrap:anywhere}
@media(max-width:520px){
.creator-decision-brief{margin:.65rem 0;padding:0 .8rem}
.creator-decision-brief .date-table th,.creator-decision-brief .date-table td{display:block;width:auto;padding:.05rem 0}
.creator-decision-brief .date-table tr+tr th{padding-top:.55rem}
}
</style>
"""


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
        items.append(
            f'<tr><th scope="row"><time datetime="{day.isoformat()}">{display}</time></th>'
            f"<td>{escape(entry['label'])}</td></tr>"
        )
    date_table = '<table class="date-table"><tbody>' + "".join(items[:2]) + "</tbody></table>"
    if len(items) > 2:
        more = "".join(items[2:])
        date_table += '<details><summary>More occurrence dates</summary><table class="date-table"><tbody>' + more + '</tbody></table></details>'
    detail_fields = {"verified": "Verified", "after": "Next step", "source": "Source"}
    details = "".join(f"<dt>{label}</dt><dd>{escape(brief[key].strip())}</dd>" for key, label in detail_fields.items())
    html = (
        BRIEF_STYLE + '<article class="creator-decision-brief">'
        '<section><h2>Occurrence</h2>' + date_table + '</section>'
        '<section class="decision-question"><h2>Decision needed</h2><p>' + escape(brief["question"].strip()) + '</p></section>'
        '<section class="answer-instructions"><h2>In your answer</h2><p>' + escape(brief["needed"].strip()) + '</p></section>'
        '<details><summary>Evidence and next steps</summary><dl>' + details + '</dl></details></article>'
    )
    return {"type": "html", "html": html}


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
