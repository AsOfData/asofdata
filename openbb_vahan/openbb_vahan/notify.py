"""Email a report of each collector run, through Gmail.

The password is a Gmail app password kept in this PC's own password store, never in a file here.
"""

from __future__ import annotations

import smtplib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from typing import Any

import keyring

ADDRESS = "asofdata@gmail.com"  # sends the report, and receives it
KEYRING_SERVICE = "asofdata-collector"
TIMEOUT_SECONDS = 30
SHOWN = 20  # changes listed in one email
NOTHING_NEW = "0 new, 0 changed"

Tables = list[tuple[str, int]]
Results = list[dict[str, Any]]


class EmailNotSet(RuntimeError):
    """This PC has no email password saved."""


def _failures(tables: Tables, results: Results, stopped: str | None) -> list[str]:
    """Why each table was not saved. The next table in line is where a run stopped."""
    failures = [f"- {r['dimension']} {r['year']}: {r['error']}" for r in results if r["error"] is not None]
    if stopped is not None:
        reasons = [f"the run stopped here: {stopped}"] + ["not tried"] * len(tables)
        left = tables[len(results):]
        failures += [f"- {name} {year}: {why}" for (name, year), why in zip(left, reasons, strict=False)]
        if not left:
            failures.append(f"- {reasons[0]}")
    return failures


def _to_ourselves(subject: str, lines: Sequence[str]) -> EmailMessage:
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = message["To"] = ADDRESS
    message.set_content("\n".join(lines) + "\n")
    return message


def _when(started: datetime, finished: datetime) -> str:
    end_format = "%H:%M:%S" if started.date() == finished.date() else "%Y-%m-%d %H:%M:%S"
    return f"Collected: {started:%Y-%m-%d %H:%M:%S} to {finished.strftime(end_format)} IST"


def build_report(feed: str, started: datetime, finished: datetime, tables: Tables,
                 results: Results, stopped: str | None = None,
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
    failures = _failures(tables, results, stopped)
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
    return _to_ourselves(f"{feed} collector {status}: {saved} of {len(tables)} tables saved, {started:%Y-%m-%d}", [
        _when(started, finished),
        f"Tables saved: {saved} of {len(tables)}",
        *(["Failures:", *failures] if failures else ["Failures: none"]),
        *([f"Values: {values}", *shown] if values is not None else []),
        *places,
        f"Upload: {upload}",
    ])


@dataclass(frozen=True)
class Told:
    """How a run of one feed went, for the one email of the whole morning. The words mean the same as in build_report."""

    tables: Tables
    results: Results
    stopped: str | None = None
    is_news: bool = False
    values: str | None = None
    changes: Sequence[str] = ()
    values_error: str | None = None
    upload: str | None = None
    upload_error: str | None = None

    def problems(self) -> list[str]:
        problems = _failures(self.tables, self.results, self.stopped)
        if self.values_error is not None:
            problems.append(f"- JSON and Excel files not made: {self.values_error}")
        if self.upload_error is not None:
            problems.append(f"- the next run will try again: {self.upload_error}")
        return problems

    def lines(self) -> list[str]:
        """How it went in a few words, then the details."""
        saved = sum(r["error"] is None for r in self.results)
        if problems := self.problems():
            shown = problems[:SHOWN] + ([f"- and {len(problems) - SHOWN} more"] if len(problems) > SHOWN else [])
            only_upload = len(problems) == 1 and self.upload_error is not None
            return [f"{'UPLOAD ' if only_upload else ''}FAILED, {saved} of {len(self.tables)} tables saved", *shown]
        if not self.is_news:
            return ["nothing new"]
        words = f"saved, {saved} table{'s' * (saved != 1)}"
        if self.values is not None:
            new, _, rest = self.values.partition(" new")
            words += f", {new} new value{'s' * (new != '1')}{rest}"
        return [words]


def build_summary(started: datetime, finished: datetime, feeds: Sequence[tuple[int, str, Told | None]]) -> EmailMessage:
    """One email for the whole morning. A feed without a report was saved by an earlier look this morning."""
    failed = sum(told is not None and bool(told.problems()) for _, _, told in feeds)
    lines = [_when(started, finished)]
    for number, name, told in feeds:
        first, *more = told.lines() if told else ["already saved this morning"]
        lines += [f"{number} {name}: {first}", *more]
    count = f"{len(feeds)} feed{'s' * (len(feeds) != 1)}"
    status = f"FAILED: {failed} of {count}" if failed else f"OK: {count}"
    return _to_ourselves(f"Morning collector {status}, {started:%Y-%m-%d}", lines)


def send(message: EmailMessage) -> None:
    """Send through Gmail, over an encrypted connection."""
    app_password = keyring.get_password(KEYRING_SERVICE, ADDRESS)
    if not app_password:
        raise EmailNotSet(f"no password saved; run: python -m keyring set {KEYRING_SERVICE} {ADDRESS}")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=TIMEOUT_SECONDS) as gmail:
        # Google shows it in groups with spaces, which are not part of it.
        gmail.login(ADDRESS, "".join(app_password.split()))
        gmail.send_message(message)
