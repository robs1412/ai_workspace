#!/usr/local/opt/python@3.15/bin/python3.15
"""Export the approved barrel prospecting Drive sources for Avignon drafting.

The script writes source snapshots and row metadata locally without printing
prospect/contact content to stdout.
"""

from __future__ import annotations

import csv
import json
import os
import sys
from pathlib import Path


AI_ROOT = Path("/Users/werkstatt/ai_workspace")
BUNDLE = AI_ROOT / "project_hub/artifacts/gdrive-codex-nationaloutreach-bundle/env.sh"
DRIVE_BUNDLE = AI_ROOT / "project_hub/artifacts/gdrive-frank-metadata-bundle"
OUT_DIR = AI_ROOT / "avignon/.private/barrel-prospecting-2026-08-14"

SPREADSHEET_ID = "1eFWRlugwRsXreXd9ouHv9Qxu5sZKg-C0dVErxMtduIg"
TONE_DOC_ID = "1LvE59EuxWeueYL0Nr9zyCb6bVWaFNlKP1sddhIj2WVA"
CONTEXT_DOC_IDS = {
    "prospecting_drafts_2026_08_10": "1nD5NUvcopx00e36I5UAdX1icNEXfeuuUOKCufivbmjc",
    "club_email_intros": "1Z-708mQfUTmUyDKkFdOul3IpBKa3XGROXoeJ3wg6mNU",
    "whiskey_club_brief": "1OgdNAEnE6qVi-vFFoDhDyWABE0vo3l6wj191kxTZbgk",
}


def load_env(path: Path) -> None:
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or not line.startswith("export "):
            continue
        key, _, value = line[len("export ") :].partition("=")
        value = value.strip().strip('"')
        if "${" in value:
            continue
        os.environ[key.strip()] = value


def yellowish(cell: dict) -> bool:
    formats = [
        cell.get("userEnteredFormat", {}).get("backgroundColorStyle"),
        cell.get("userEnteredFormat", {}).get("backgroundColor"),
        cell.get("effectiveFormat", {}).get("backgroundColorStyle"),
        cell.get("effectiveFormat", {}).get("backgroundColor"),
    ]
    for fmt in formats:
        if not fmt:
            continue
        rgb = fmt.get("rgbColor") if "rgbColor" in fmt else fmt
        if (
            float(rgb.get("red", 0)) > 0.8
            and float(rgb.get("green", 0)) > 0.7
            and float(rgb.get("blue", 0)) < 0.45
        ):
            return True
    return False


def cell_value(cell: dict) -> str:
    if "formattedValue" in cell:
        return str(cell["formattedValue"])
    if "userEnteredValue" not in cell:
        return ""
    value = cell["userEnteredValue"]
    for key in ("stringValue", "numberValue", "boolValue", "formulaValue"):
        if key in value:
            return str(value[key])
    return ""


def main() -> int:
    load_env(BUNDLE)
    sys.path.insert(0, str(DRIVE_BUNDLE))

    from drive import build_credentials  # type: ignore
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build

    creds = build_credentials()
    creds.refresh(Request())
    drive = build("drive", "v3", credentials=creds)
    sheets = build("sheets", "v4", credentials=creds)

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    tone_text = drive.files().export(fileId=TONE_DOC_ID, mimeType="text/plain").execute()
    (OUT_DIR / "tone-reference.txt").write_bytes(tone_text)
    for name, file_id in CONTEXT_DOC_IDS.items():
        data = drive.files().export(fileId=file_id, mimeType="text/plain").execute()
        (OUT_DIR / f"{name}.txt").write_bytes(data)

    csv_data = drive.files().export(fileId=SPREADSHEET_ID, mimeType="text/csv").execute()
    (OUT_DIR / "prospects-first-sheet.csv").write_bytes(csv_data)

    spreadsheet = sheets.spreadsheets().get(
        spreadsheetId=SPREADSHEET_ID,
        includeGridData=True,
        fields=(
            "sheets(properties(title),data(rowData(values(formattedValue,"
            "userEnteredValue,userEnteredFormat/backgroundColorStyle,"
            "userEnteredFormat/backgroundColor,effectiveFormat/backgroundColorStyle,"
            "effectiveFormat/backgroundColor))))"
        ),
    ).execute()

    workbook = []
    actionable_rows = 0
    skipped_yellow_rows = 0
    for sheet in spreadsheet.get("sheets", []):
        title = sheet.get("properties", {}).get("title", "Sheet")
        rows = []
        for idx, row in enumerate(sheet.get("data", [{}])[0].get("rowData", []), start=1):
            cells = row.get("values", [])
            values = [cell_value(cell) for cell in cells]
            if not any(v.strip() for v in values):
                continue
            is_yellow = any(yellowish(cell) for cell in cells)
            if idx > 1 and is_yellow:
                skipped_yellow_rows += 1
            elif idx > 1:
                actionable_rows += 1
            rows.append({"row_number": idx, "yellow": is_yellow, "values": values})
        workbook.append({"title": title, "rows": rows})

    with (OUT_DIR / "prospects-with-formatting.json").open("w", encoding="utf-8") as handle:
        json.dump(workbook, handle, indent=2, ensure_ascii=False)

    summary = {
        "ok": True,
        "out_dir": str(OUT_DIR),
        "sheets": len(workbook),
        "actionable_rows_excluding_headers": actionable_rows,
        "yellow_rows_excluding_headers": skipped_yellow_rows,
        "exports": [
            "tone-reference.txt",
            "prospects-first-sheet.csv",
            "prospects-with-formatting.json",
            *[f"{name}.txt" for name in CONTEXT_DOC_IDS],
        ],
    }
    print(json.dumps(summary, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
