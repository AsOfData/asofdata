"""One email for the whole morning run, with a line for each feed."""

from dataclasses import replace
from datetime import date

import pytest

from archive_maker import FLIGHTS
from openbb_vahan import collector, notify
from openbb_vahan.collector import main
from openbb_vahan.feed import Count, Item
from openbb_vahan.feeds import FEEDS


@pytest.fixture(autouse=True)
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "send", sent.append)
    return sent


def works(dimension, year, keep):
    keep(b"original")
    return [Count("A NAME", date(2026, 1, 1), 5)]


def use(monkeypatch, **feeds):
    for name in list(FEEDS):
        monkeypatch.delitem(FEEDS, name)
    for number, (name, changes) in enumerate(feeds.items(), start=5):
        monkeypatch.setitem(FEEDS, name, replace(
            FLIGHTS, **{"tables": lambda now: [("airline", 2026)], "id": name, "name": name.title(), "number": number, "run": "morning", "fetch": works, "attempts": 1} | changes))


def collect(root, *names):
    return main(["--data-dir", str(root), "--one-email", *(word for name in names for word in ("--feed", name))])


def described(dimension, name):
    return Item("port", name)


def test_each_feed_has_a_line_with_its_number(tmp_path, monkeypatch, outbox):
    def fails(dimension, year, keep):
        raise ConnectionResetError("dropped")

    use(monkeypatch, boats={}, trains={"fetch": fails}, buses={"run": "evening"}, planes={})
    assert collect(tmp_path, "boats", "trains") == 1
    [mail] = outbox
    assert mail["Subject"].startswith("Morning collector FAILED: 1 of 3 feeds, ")
    text = mail.get_content()
    assert "5 Boats: saved, 1 table\n" in text
    assert "6 Trains: FAILED, 0 of 1 tables saved\n- airline 2026: ConnectionResetError: dropped\n" in text
    assert "8 Planes: already saved this morning\n" in text
    assert "Buses" not in text


def test_it_says_when_nothing_is_new(tmp_path, monkeypatch, outbox):
    use(monkeypatch, boats={"describe": described, "tables": lambda now: [("port", 2026)]})
    collect(tmp_path, "boats")
    collect(tmp_path, "boats")
    assert "5 Boats: saved, 1 table, 1 new value, 0 changed\n" in outbox[0].get_content()
    assert "5 Boats: nothing new\n" in outbox[1].get_content()
    assert outbox[1]["Subject"].startswith("Morning collector OK: 1 feed, ")


def test_a_look_at_a_list_is_nothing_new(tmp_path, monkeypatch, outbox):
    use(monkeypatch, boats={"once": True, "looks": "list", "tables": lambda now: [("list", 1), ("filing", 1)],
                            "fetch": lambda dimension, year, keep: keep(b"page") or []})
    collect(tmp_path, "boats")
    collect(tmp_path, "boats")
    assert ["nothing new" in mail.get_content() for mail in outbox] == [False, True]


def test_a_feed_that_crashed_is_in_the_email(tmp_path, monkeypatch, outbox):
    def crash(now):
        raise KeyError("a mistake in the feed")

    use(monkeypatch, boats={"tables": crash}, trains={})
    with pytest.raises(KeyError):
        collect(tmp_path)
    [mail] = outbox
    text = mail.get_content()
    assert "5 Boats: FAILED, 0 of 0 tables saved\n- the run stopped here: KeyError" in text
    assert "6 Trains: saved, 1 table\n" in text


def test_a_failed_upload_is_told_for_its_feed(tmp_path, monkeypatch, outbox):
    def upload(root, dataset, source):
        raise collector.UploadError("offline")

    monkeypatch.setattr(collector, "upload", upload)
    use(monkeypatch, boats={})
    assert main(["--data-dir", str(tmp_path), "--one-email", "--hf-dataset", "someone/archive"]) == 3
    text = outbox[0].get_content()
    assert "5 Boats: UPLOAD FAILED, 1 of 1 tables saved\n- the next run will try again: offline\n" in text


def test_an_email_that_cannot_be_sent_gives_its_own_code(tmp_path, monkeypatch):
    def send(message):
        raise OSError("offline")

    monkeypatch.setattr(notify, "send", send)
    use(monkeypatch, boats={})
    assert collect(tmp_path) == 2


def test_without_it_each_feed_sends_its_own(tmp_path, monkeypatch, outbox):
    use(monkeypatch, boats={}, trains={})
    main(["--data-dir", str(tmp_path)])
    assert [mail["Subject"].split(":")[0] for mail in outbox] == ["Boats collector OK", "Trains collector OK"]
