"""The email sent after each run: what it says, and how it is sent."""

import smtplib
from datetime import datetime
from typing import ClassVar

import keyring
import pytest

from openbb_vahan.client import IST
from openbb_vahan.notify import EmailNotSet, build_report, send

STARTED = datetime(2026, 12, 23, 20, 0, 5, tzinfo=IST)
FINISHED = datetime(2026, 12, 23, 20, 1, 9, tzinfo=IST)
TABLES = [("maker", 2026), ("fuel", 2026), ("norms", 2026)]


def result(dimension, error=None):
    return {"dimension": dimension, "year": 2026, "error": error}


def test_report_of_a_good_run():
    mail = build_report("Vahan", STARTED, FINISHED, TABLES, [result(d) for d, _ in TABLES])
    assert mail["Subject"] == "Vahan collector OK: 3 of 3 tables saved, 2026-12-23"
    assert mail["From"] == mail["To"] == "asofdata@gmail.com"
    assert mail.get_content() == (
        "Collected: 2026-12-23 20:00:05 to 20:01:09 IST\n"
        "Tables saved: 3 of 3\n"
        "Failures: none\n"
        "Upload: not set up\n"
    )


def test_report_gives_the_reason_for_each_failure():
    results = [result("maker"), result("fuel", "VahanError: page changed"), result("norms", "Timeout: slow")]
    mail = build_report("Vahan", STARTED, FINISHED, TABLES, results)
    assert mail["Subject"] == "Vahan collector FAILED: 1 of 3 tables saved, 2026-12-23"
    assert mail.get_content() == (
        "Collected: 2026-12-23 20:00:05 to 20:01:09 IST\n"
        "Tables saved: 1 of 3\n"
        "Failures:\n"
        "- fuel 2026: VahanError: page changed\n"
        "- norms 2026: Timeout: slow\n"
        "Upload: not set up\n"
    )


def test_report_of_a_run_that_stopped_early():
    mail = build_report("Vahan", STARTED, FINISHED, TABLES, [result("maker")], stopped="OSError: disk full")
    assert mail["Subject"] == "Vahan collector FAILED: 1 of 3 tables saved, 2026-12-23"
    assert mail.get_content() == (
        "Collected: 2026-12-23 20:00:05 to 20:01:09 IST\n"
        "Tables saved: 1 of 3\n"
        "Failures:\n"
        "- fuel 2026: the run stopped here: OSError: disk full\n"
        "- norms 2026: not tried\n"
        "Upload: not set up\n"
    )


def test_report_of_a_good_upload():
    mail = build_report("Vahan", STARTED, FINISHED, TABLES, [result(d) for d, _ in TABLES],
                        upload="9 new files sent and checked")
    assert mail["Subject"] == "Vahan collector OK: 3 of 3 tables saved, 2026-12-23"
    assert mail.get_content().endswith("\nUpload: 9 new files sent and checked\n")


def test_report_of_a_failed_upload():
    mail = build_report("Vahan", STARTED, FINISHED, TABLES, [result(d) for d, _ in TABLES], upload_error="offline")
    assert mail["Subject"] == "Vahan collector UPLOAD FAILED: 3 of 3 tables saved, 2026-12-23"
    assert mail.get_content().endswith("\nUpload: FAILED, the next run will try again: offline\n")


def test_failed_table_comes_before_a_failed_upload_in_the_subject():
    mail = build_report("Vahan", STARTED, FINISHED, TABLES, [result("maker", "x")], upload_error="offline")
    assert mail["Subject"].startswith("Vahan collector FAILED:")


def test_report_shows_both_dates_when_a_run_passes_midnight():
    mail = build_report("Vahan", datetime(2026, 12, 23, 23, 59, 30, tzinfo=IST),
                        datetime(2026, 12, 24, 0, 1, 0, tzinfo=IST), [], [])
    assert "Collected: 2026-12-23 23:59:30 to 2026-12-24 00:01:00 IST\n" in mail.get_content()


def test_report_says_where_the_data_is_stored():
    mail = build_report("Vahan", STARTED, FINISHED, TABLES, [result(d) for d, _ in TABLES],
                        stored=["This PC: D:\\archive", "Hugging Face: https://example.com/data"])
    assert ("Failures: none\nStored in:\n- This PC: D:\\archive\n"
            "- Hugging Face: https://example.com/data\nUpload: ") in mail.get_content()


def test_report_does_not_claim_storage_when_nothing_was_saved():
    mail = build_report("Vahan", STARTED, FINISHED, TABLES, [result("maker", "x")], stored=["This PC: D:\\archive"])
    assert "\nStored in: nothing was saved in this run\n" in mail.get_content()
    assert "archive" not in mail.get_content()


class FakeSMTP:
    """Stands in for Gmail and notes what it was asked to do."""

    log: ClassVar[list] = []

    def __init__(self, host, port, timeout):
        self.log.append(("connect", host, port, timeout))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.log.append("close")

    def login(self, user, word):
        self.log.append(("login", user, word))

    def send_message(self, message):
        self.log.append(message)


@pytest.fixture
def gmail(monkeypatch):
    monkeypatch.setattr(FakeSMTP, "log", [])
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    return FakeSMTP.log


def test_email_goes_through_gmail_with_the_password_from_this_pc(gmail, monkeypatch):
    saved = {("asofdata-collector", "asofdata@gmail.com"): "stored-on-pc"}
    monkeypatch.setattr(keyring, "get_password", lambda service, user: saved.get((service, user)))
    mail = build_report("Vahan", STARTED, FINISHED, [], [])
    send(mail)
    assert gmail == [
        ("connect", "smtp.gmail.com", 465, 30),
        ("login", "asofdata@gmail.com", "stored-on-pc"),
        mail,
        "close",
    ]


def test_spaces_pasted_with_the_password_are_ignored(gmail, monkeypatch):
    """Google shows an app password in groups of four, sometimes with non-breaking spaces."""
    monkeypatch.setattr(keyring, "get_password", lambda service, user: "ab cd\xa0ef ")
    send(build_report("Vahan", STARTED, FINISHED, [], []))
    assert gmail[1] == ("login", "asofdata@gmail.com", "abcdef")


def test_missing_password_says_how_to_add_it(gmail, monkeypatch):
    monkeypatch.setattr(keyring, "get_password", lambda service, user: None)
    with pytest.raises(EmailNotSet, match="keyring set asofdata-collector asofdata@gmail.com"):
        send(build_report("Vahan", STARTED, FINISHED, [], []))
    assert gmail == []


def test_a_feed_that_stopped_before_its_first_table_is_not_reported_as_good():
    mail = build_report("Flights", STARTED, FINISHED, [], [], stopped="KeyError: 'x'")
    assert mail["Subject"] == "Flights collector FAILED: 0 of 0 tables saved, 2026-12-23"
    assert "- the run stopped here: KeyError: 'x'\n" in mail.get_content()


def test_report_lists_the_values_that_changed():
    changes = [f"item {i}, fuel_use, 2026-11: 1 to 2 thousand tonnes" for i in range(23)]
    mail = build_report("PPAC", STARTED, FINISHED, TABLES, [result(d) for d, _ in TABLES],
                        values="4 new, 23 changed", changes=changes)
    text = mail.get_content()
    assert "Values: 4 new, 23 changed\n- item 0, fuel_use, 2026-11: 1 to 2 thousand tonnes\n" in text
    assert "- item 19," in text
    assert "- item 20," not in text
    assert "- and 3 more, in the Changes sheet\n" in text
