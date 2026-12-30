"""A feed that hangs, or is very slow, must not use up the evening of the feeds after it."""

import json
import threading
import time
from dataclasses import replace
from datetime import date

import pytest

from archive_maker import FLIGHTS
from openbb_vahan import collector, notify
from openbb_vahan.collector import collect, main
from openbb_vahan.feed import RUNS, Count
from openbb_vahan.feeds import FEEDS

TWO_TABLES = [("airline", 2026), ("airport", 2026)]


@pytest.fixture(autouse=True)
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "send", sent.append)
    return sent


@pytest.fixture
def stuck():
    """A source that never answers, until the test ends."""
    release = threading.Event()
    yield release
    release.set()


def works(dimension, year, keep):
    keep(b"original")
    return [Count("A NAME", date(2026, 1, 1), 5)]


def use(monkeypatch, **feeds):
    for name in list(FEEDS):
        monkeypatch.delitem(FEEDS, name)
    for name, changes in feeds.items():
        monkeypatch.setitem(FEEDS, name, replace(FLIGHTS, id=name, name=name.title(), **changes))


def records(root):
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(root.glob("captures/*/*.json"))]


def test_a_feed_that_hangs_is_given_up_and_the_next_one_runs(tmp_path, monkeypatch, outbox, stuck):
    def hangs(dimension, year, keep):
        stuck.wait(20)
        return []

    use(monkeypatch, boats={"fetch": hangs, "time_limit": 0.2, "tables": lambda now: TWO_TABLES}, flights={"fetch": works})
    began = time.monotonic()
    assert main(["--data-dir", str(tmp_path)]) == 1
    assert time.monotonic() - began < 10
    assert [r["source"] for r in records(tmp_path) if r["error"] is None] == ["flights"]
    assert [mail["Subject"].split(":")[0] for mail in outbox] == ["Boats collector FAILED", "Flights collector OK"]
    text = outbox[0].get_content()
    assert "- airline 2026: TimeoutError: no answer within Boats's time limit" in text
    assert "- airport 2026: the run stopped here: time limit of 0.2 seconds reached" in text


def test_a_file_that_arrives_after_the_limit_is_not_kept(tmp_path, stuck):
    """Nothing would record it, so it could never be found or proved."""
    told = []

    def late(dimension, year, keep):
        stuck.wait(20)
        try:
            keep(b"too late")
        except TimeoutError as e:
            told.append(e)
        done.set()
        return []

    done = threading.Event()
    [result] = collect(tmp_path, replace(FLIGHTS, fetch=late), TWO_TABLES[:1], until=time.monotonic() + 0.1)
    assert result["error"].startswith("TimeoutError")
    stuck.set()
    assert done.wait(10)
    assert len(told) == 1
    assert not (tmp_path / "raw").exists()


def test_it_does_not_wait_for_a_try_that_would_come_after_the_limit(tmp_path):
    def fails(dimension, year, keep):
        raise ConnectionResetError("dropped")

    waits = []
    [result] = collect(tmp_path, replace(FLIGHTS, fetch=fails), TWO_TABLES[:1], wait=30, sleep=waits.append,
                       until=time.monotonic() + 5)
    assert (result["error"], waits) == ("ConnectionResetError: dropped", [])


def test_each_feed_has_its_own_number_of_tries_and_wait(tmp_path):
    calls, waits = [], []

    def fails(dimension, year, keep):
        calls.append(year)
        raise ConnectionResetError("dropped")

    collect(tmp_path, replace(FLIGHTS, fetch=fails, attempts=2, wait=7), TWO_TABLES[:1], sleep=waits.append)
    assert (len(calls), waits) == (2, [7])


def test_a_disk_problem_while_fetching_still_stops_the_feed(tmp_path, monkeypatch):
    def full(root, content):
        raise OSError("disk full")

    monkeypatch.setattr(collector, "save_raw", full)
    with pytest.raises(OSError, match="disk full"):
        collect(tmp_path, replace(FLIGHTS, fetch=works), TWO_TABLES[:1])


@pytest.mark.parametrize("changes", [{"time_limit": 0}, {"attempts": 0}, {"wait": -1}])
def test_a_limit_that_makes_no_sense_is_refused(changes):
    with pytest.raises(ValueError, match="time_limit"):
        replace(FLIGHTS, **changes)


@pytest.mark.parametrize("run", RUNS)
def test_the_limits_of_all_feeds_of_a_run_fit_in_the_time_it_has(run):
    """Windows stops the evening's task after two hours, which would cost the last feeds their report."""
    assert sum(feed.time_limit for feed in FEEDS.values() if feed.run == run) <= 100 * 60
