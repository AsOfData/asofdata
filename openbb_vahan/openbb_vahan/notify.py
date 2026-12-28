"""Email a report of each collector run, through Gmail.

The password is a Gmail app password kept in this PC's own password store, never in a file here.
"""

from __future__ import annotations

import smtplib
from collections.abc import Sequence
from datetime import datetime
from email.message import EmailMessage
from typing import Any

import keyring

ADDRESS = "asofdata@gmail.com"  # sends the report, and receives it
KEYRING_SERVICE = "asofdata-collector"
TIMEOUT_SECONDS = 30
SHOWN = 20  # changes listed in one email


class EmailNotSet(RuntimeError):
    """This PC has no email password saved."""


def build_report(feed: str, started: datetime, finished: datetime, tables: list[tuple[str, int]],
                 results: list[dict[str, Any]], stopped: str | None = None,
                 upload: str = "not set up", upload_error: str | None = None,
                 stored: Sequence[str] = (), values: str | None = None, changes: Sequence[str] = (),
                 values_error: str | None = None) -> EmailMessage:
    """Describe a run of one feed. `results` has one record per table tried, in the order of `tables`.

    stopped: why the run ended early, if it did. The next table in line is where it stopped.
    upload, upload_error: how the copy to Hugging Face went, or why it failed.
    values, changes, values_error: what is new in the JSON and Excel files, or why they could not be made.
    stored: the places that hold the data, each confirmed by this run.
    """
    saved = sum(r["error"] is None for r in results)
    failures = [f"- {r['dimension']} {r['year']}: {r['error']}" for r in results if r["error"] is not None]
    if stopped is not None:
        reasons = [f"the run stopped here: {stopped}"] + ["not tried"] * len(tables)
        left = tables[len(results):]
        failures += [f"- {name} {year}: {why}" for (name, year), why in zip(left, reasons, strict=False)]
        if not left:
            failures.append(f"- {reasons[0]}")

    end_format = "%H:%M:%S" if started.date() == finished.date() else "%Y-%m-%d %H:%M:%S"
    status = ("FAILED" if failures else "UPLOAD FAILED" if upload_error is not None
              else "JSON AND EXCEL FAILED" if values_error is not None else "OK")
    if values_error is not None:
        values = f"FAILED, the next run will try again: {values_error}"
    shown = [f"- {change}" for change in changes[:SHOWN]]
    if len(changes) > SHOWN:
        shown.append(f"- and {len(changes) - SHOWN} more, in the Changes sheet")
    if upload_error is not None:
        upload = f"FAILED, the next run will try again: {upload_error}"
    places = []
    if stored:
        places = ["Stored in:", *(f"- {place}" for place in stored)]
        if not saved:
            places = ["Stored in: nothing was saved in this run"]
    message = EmailMessage()
    message["Subject"] = (
        f"{feed} collector {status}: {saved} of {len(tables)} tables saved, {started:%Y-%m-%d}"
    )
    message["From"] = message["To"] = ADDRESS
    message.set_content("\n".join([
        f"Collected: {started:%Y-%m-%d %H:%M:%S} to {finished.strftime(end_format)} IST",
        f"Tables saved: {saved} of {len(tables)}",
        *(["Failures:", *failures] if failures else ["Failures: none"]),
        *([f"Values: {values}", *shown] if values is not None else []),
        *places,
        f"Upload: {upload}",
    ]) + "\n")
    return message


def send(message: EmailMessage) -> None:
    """Send through Gmail, over an encrypted connection."""
    app_password = keyring.get_password(KEYRING_SERVICE, ADDRESS)
    if not app_password:
        raise EmailNotSet(f"no password saved; run: python -m keyring set {KEYRING_SERVICE} {ADDRESS}")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=TIMEOUT_SECONDS) as gmail:
        # Google shows it in groups with spaces, which are not part of it.
        gmail.login(ADDRESS, "".join(app_password.split()))
        gmail.send_message(message)
