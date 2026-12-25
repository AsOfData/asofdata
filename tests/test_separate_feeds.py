"""One feed's trouble must not cost another feed its day."""

import json
from dataclasses import replace
from datetime import date, datetime

import pytest

from archive_maker import FLIGHTS
from openbb_vahan import collector, notify
from openbb_vahan.client import IST
from openbb_vahan.collector import main
from openbb_vahan.feed import Count
from openbb_vahan.feeds import FEEDS
from openbb_vahan.hf_upload import UploadError

NOW = datetime(2026, 12, 13, 20, 0, tzinfo=IST)
DATASET = "someone/archive"


def works(dimension, year, keep):
    keep(b"original")
    return [Count("A NAME", date(2026, 11, 1), 5)]


def fails(dimension, year, keep):
    raise RuntimeError("page changed")


def crashes(today):
    raise KeyError("a mistake in the feed")


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr(collector, "datetime", Clock)
    monkeypatch.setattr(collector.time, "sleep", lambda seconds: None)


@pytest.fixture(autouse=True)
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "send", sent.append)
    return sent


@pytest.fixture(autouse=True)
def uploads(monkeypatch):
    calls = []

    def upload(root, dataset, source):
        calls.append((dataset, source))
        return "3 new files sent and checked"

    monkeypatch.setattr(collector, "upload", upload)
    return calls


@pytest.fixture
def feeds(monkeypatch):
    """Replace the real feeds with "boats", then "flights". Both work until a test changes one."""

    def use(**changes):
        for name in list(FEEDS):
            monkeypatch.delitem(FEEDS, name)
        for name in ("boats", "flights"):
            made_up = {"id": name, "name": name.title(), "fetch": works, **changes.get(name, {})}
            monkeypatch.setitem(FEEDS, name, replace(FLIGHTS, **made_up))

    use()
    return use


def saved(root):
    records = [json.loads(p.read_text(encoding="utf-8")) for p in root.glob("captures/*/*.json")]
    return sorted(r["source"] for r in records if r["error"] is None)


def subjects(outbox):
    return [mail["Subject"] for mail in outbox]


def test_every_feed_is_collected_uploaded_and_reported_by_itself(tmp_path, feeds, uploads, outbox):
    assert main(["--data-dir", str(tmp_path), "--hf-dataset", DATASET]) == 0
    assert saved(tmp_path) == ["boats", "flights"]
    assert uploads == [(DATASET, "boats"), (DATASET, "flights")]
    assert subjects(outbox) == ["Boats collector OK: 1 of 1 tables saved, 2026-12-13",
                                "Flights collector OK: 1 of 1 tables saved, 2026-12-13"]


def test_a_feed_whose_site_changed_does_not_stop_the_next(tmp_path, feeds, outbox):
    feeds(boats={"fetch": fails})
    assert main(["--data-dir", str(tmp_path)]) == 1
    assert saved(tmp_path) == ["flights"]
    assert [subject.split(":")[0] for subject in subjects(outbox)] == ["Boats collector FAILED", "Flights collector OK"]


def test_a_feed_that_crashes_does_not_stop_the_next(tmp_path, feeds, outbox, capsys):
    feeds(boats={"tables": crashes})
    with pytest.raises(KeyError, match="a mistake in the feed"):  # still not hidden
        main(["--data-dir", str(tmp_path)])
    assert saved(tmp_path) == ["flights"]
    assert [subject.split(":")[0] for subject in subjects(outbox)] == ["Boats collector FAILED", "Flights collector OK"]
    assert "KeyError: 'a mistake in the feed'" in outbox[0].get_content()
    assert "STOPPED Boats: KeyError" in capsys.readouterr().err


def test_a_crash_while_reporting_does_not_stop_the_next(tmp_path, feeds, monkeypatch):
    def broken(root, dataset, source):
        if source == "boats":
            raise RuntimeError("unexpected")
        return "sent"

    monkeypatch.setattr(collector, "upload", broken)
    with pytest.raises(RuntimeError, match="unexpected"):
        main(["--data-dir", str(tmp_path), "--hf-dataset", DATASET])
    assert saved(tmp_path) == ["boats", "flights"]


def test_a_failed_table_in_one_feed_outranks_a_failed_upload_in_another(tmp_path, feeds, monkeypatch):
    def refuse(root, dataset, source):
        if source == "boats":
            raise UploadError("offline")
        return "sent"

    feeds(flights={"fetch": fails})
    monkeypatch.setattr(collector, "upload", refuse)
    assert main(["--data-dir", str(tmp_path), "--hf-dataset", DATASET]) == 1


def test_one_feed_can_be_run_alone(tmp_path, feeds, outbox):
    assert main(["--data-dir", str(tmp_path), "--feed", "flights"]) == 0
    assert saved(tmp_path) == ["flights"]
    assert len(outbox) == 1


def test_an_unknown_feed_is_refused(tmp_path, feeds, capsys):
    with pytest.raises(SystemExit):
        main(["--data-dir", str(tmp_path), "--feed", "trains"])
    assert "trains" in capsys.readouterr().err


def test_feed_ids_can_be_told_apart_in_file_names():
    """A file is named <id>-<time>-..., so an id with a dash could pass for another feed's."""
    for name, feed in FEEDS.items():
        assert name == feed.id
        assert name.isidentifier()
