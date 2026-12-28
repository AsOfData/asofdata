"""Approve or reject the drafts of promises and government statements.

Run it with: python -m openbb_vahan.approve --data-dir PATH

It makes review/to-approve.xlsx in the data folder, with every row that waits for a person. Fill in Decision and what
you know, save the file, close it, and run the command again. Your decisions go into the archive, where the next
upload finds them, and the file is made again with what is left.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.worksheet.datavalidation import DataValidation

from openbb_vahan import drafts
from openbb_vahan.archive import replace_file
from openbb_vahan.client import IST
from openbb_vahan.collector import collect
from openbb_vahan.exports import export, fill, records_of
from openbb_vahan.feed import Keep, Reading
from openbb_vahan.feeds import FEEDS
from openbb_vahan.record_index import update

SHEETS = {"promise": "Promises", "statement": "Government statements"}
ASKS = {"promise": ["Decision", "Companies", "Status", "What happened", "Link to the result"], "statement": ["Decision", "Companies"]}
SHOWS = {"promise": ["What was said", "Words before it", "Due", "Due by", "Said on", "Said by", "Document", "Page", "Source link", "ID"],
         "statement": ["What was said", "Words before it", "Topics", "Said on", "Said by", "Document", "Source link", "ID"]}
WORDS = {"approve": drafts.APPROVED, "reject": drafts.REJECTED}

Row = dict[str, Any]


def _waiting(root: Path) -> dict[str, drafts.Entry]:
    """The rows a person must look at: drafts, and approved promises that are due now."""
    today = datetime.now(IST).date()
    decisions = drafts.decisions_in(records_of(root, drafts.DECIDED_IN))
    found = [entry for feed in FEEDS["ppac"].quotes for entry in drafts.entries(records_of(root, feed.id), decisions, today)]
    return {entry["id"]: entry for entry in found if entry["review"] == drafts.DRAFT
            or (entry["kind"] == "promise" and entry["review"] == drafts.APPROVED and entry["status"] is None)}


def _problem(row: Row, entry: drafts.Entry) -> str | None:
    """Why a decision cannot be saved."""
    if row["Decision"].lower() not in WORDS:
        return "Decision must be approve or reject"
    status, link = row.get("Status"), row.get("Link to the result")
    if status and status not in drafts.STATUSES:
        return f"Status must be {', '.join(drafts.STATUSES[:-1])} or {drafts.STATUSES[-1]}"
    if status == drafts.NOT_DUE and entry["status"] is None:
        return f"It was due by {entry['due_by']}"
    if status and status != drafts.NOT_DUE and not (row.get("What happened") and link):
        return "Say what happened, and give the link to the document that shows it"
    if link and not link.startswith("https://"):
        return "The link must begin with https://"
    return None


def _read(path: Path, waiting: dict[str, drafts.Entry]) -> tuple[list[Row], dict[str, Row]]:
    """The decisions in a filled file, and the rows that are not clear yet."""
    decisions, unclear = [], {}
    book = openpyxl.load_workbook(path, read_only=True)
    try:
        for title in SHEETS.values():
            head, *lines = book[title].iter_rows(values_only=True)
            for line in lines:
                row: Row = {str(name): None if value is None else str(value).strip() for name, value in zip(head, line, strict=False)}
                entry = waiting.get(str(row.get("ID")))
                if entry is None or not row["Decision"]:
                    continue
                if problem := _problem(row, entry):
                    unclear[entry["id"]] = {**row, "Problem": problem}
                    continue
                decisions.append({
                    "id": entry["id"], "review": WORDS[row["Decision"].lower()], "said": entry["said"],
                    "companies": [name.strip() for name in (row["Companies"] or "").split(";") if name.strip()],
                    "status": row.get("Status"), "what_happened": row.get("What happened"),
                    "result_url": row.get("Link to the result")})
    finally:
        book.close()
    return decisions, unclear


def save(root: Path, decisions: list[Row]) -> None:
    """Put decisions into the archive, each as a file of its own that never changes."""
    start = int(datetime.now(IST).timestamp())
    for number, decision in enumerate(decisions, start=start):
        text = json.dumps(decision, ensure_ascii=False).encode()

        def fetch(name: str, year: int, keep: Keep, text: bytes = text, decision: Row = decision) -> Reading:
            keep(text)
            return Reading([], decision=decision)

        [record] = collect(root, replace(FEEDS[drafts.DECIDED_IN], fetch=fetch), [(drafts.DECISION, number)], attempts=1)
        if record["error"]:
            raise OSError(record["error"])
    update(root)


def _write(path: Path, waiting: dict[str, drafts.Entry], unclear: dict[str, Row]) -> None:
    book = openpyxl.Workbook()
    book.remove(book.worksheets[0])
    for kind, title in SHEETS.items():
        head = [*ASKS[kind], "Problem", *SHOWS[kind]]
        lines = [{**dict.fromkeys(head), **row, "Status": None, **unclear.get(row["ID"], {})}
                 for row in drafts.rows(waiting.values(), kind)]
        sheet = book.create_sheet(title)
        fill(sheet, head, lines)
        choices = {"Decision": tuple(WORDS), "Status": drafts.STATUSES if kind == "promise" else ()}
        for column, name in enumerate(head, start=1):
            if lines and choices.get(name):
                rule = DataValidation(type="list", formula1=f'"{",".join(choices[name])}"', allow_blank=True)
                sheet.add_data_validation(rule)
                letter = sheet.cell(1, column).column_letter
                rule.add(f"{letter}2:{letter}{len(lines) + 1}")
    out = io.BytesIO()
    book.save(out)
    replace_file(path, out.getvalue())


def main(argv: list[str] | None = None) -> int:
    """Returns 1 if a decision is not clear or the file could not be made."""
    parser = argparse.ArgumentParser(description="Approve or reject drafts of promises and government statements.")
    parser.add_argument("--data-dir", type=Path, required=True, help="folder that holds the archive")
    root = parser.parse_args(argv).data_dir
    path = root / "review" / "to-approve.xlsx"
    unclear: dict[str, Row] = {}
    try:
        if path.is_file():
            decisions, unclear = _read(path, _waiting(root))
            if decisions:
                save(root, decisions)
                for feed in (*FEEDS["ppac"].quotes, FEEDS["ppac"]):
                    export(root, feed)
            print(f"{len(decisions)} decision{'' if len(decisions) == 1 else 's'} saved")
        waiting = _waiting(root)
        _write(path, waiting, unclear)
    except PermissionError:
        print(f"Close {path} in Excel, then run this again. Saved decisions are safe.", file=sys.stderr)
        return 1
    print(f"{len(waiting)} rows wait for you in {path}")
    for row in unclear.values():
        print(f"NOT CLEAR: {row['Problem']}: {row['What was said']}", file=sys.stderr)
    return 1 if unclear else 0


if __name__ == "__main__":
    sys.exit(main())
