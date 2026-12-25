"""The shared collector with feeds that are not Vahan."""

import hashlib
import json
from dataclasses import replace
from datetime import date, datetime

import pyarrow.parquet as pq
import pytest

from archive_maker import FLIGHTS
from openbb_vahan import collector
from openbb_vahan.client import IST
from openbb_vahan.collector import collect
from openbb_vahan.feed import Count

NOW = datetime(2026, 12, 13, 16, 22, 5, 123456, tzinfo=IST)
TABLES = [("airline", 2026)]


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    class Clock(datetime):
        now_is = NOW

        @classmethod
        def now(cls, tz=None):
            return cls.now_is

    monkeypatch.setattr(collector, "datetime", Clock)
    return Clock


def feed(*counts, content=b"original", **changes):
    """A made-up feed that serves these counts."""

    def fetch(dimension, year, keep):
        keep(content)
        return list(counts)

    return replace(FLIGHTS, **{"fetch": fetch, **changes})


def no_wait(seconds):
    pytest.fail("tried again")


def table_rows(root):
    return [r for p in sorted(root.glob("table/**/*.parquet")) for r in pq.ParquetFile(p).read().to_pylist()]


def records(root):
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(root.glob("captures/*/*.json"))]


def test_a_feed_only_has_to_give_names_periods_and_counts(tmp_path):
    collect(tmp_path, feed(Count("BIG AIR", date(2026, 11, 1), 9000)), TABLES)
    sha256 = hashlib.sha256(b"original").hexdigest()
    snapshot = "flights-20261213T162205123456-airline-2026-ALL-try1"
    assert table_rows(tmp_path) == [{
        "source": "flights", "metric": "passengers", "dimension": "airline", "state": "ALL", "entity": "BIG AIR",
        "period_start": date(2026, 11, 1), "period_end": date(2026, 11, 30), "frequency": "M",
        "is_period_complete": True, "value": 9000, "unit": "passengers", "known_at": NOW,
        "source_hash": sha256, "snapshot_id": snapshot, "schema_version": 1,
    }]
    assert [p.parent.parent.name for p in tmp_path.glob("table/**/*.parquet")] == ["source=flights"]
    [record] = records(tmp_path)
    assert (record["source"], record["source_url"], record["snapshot_id"], record["sha256"]) == (
        "flights", "https://flights.example", snapshot, sha256)
    assert (tmp_path / "raw" / sha256[:2] / sha256).read_bytes() == b"original"


def test_periods_that_have_not_started_are_left_out_for_every_feed(tmp_path):
    collect(tmp_path, feed(Count("BIG AIR", date(2026, 12, 1), 5), Count("BIG AIR", date(2027, 1, 1), 0)), TABLES)
    assert [(r["period_start"], r["is_period_complete"]) for r in table_rows(tmp_path)] == [(date(2026, 12, 1), False)]


def test_a_feed_that_keeps_no_original_file_saves_no_numbers(tmp_path):
    """Its numbers could never be proved."""
    unproved = replace(FLIGHTS, fetch=lambda dimension, year, keep: [Count("BIG AIR", date(2026, 11, 1), 1)])
    [result] = collect(tmp_path, unproved, TABLES, attempts=1)
    assert "no original file" in result["error"]
    assert table_rows(tmp_path) == []


def test_a_table_comes_from_one_original_file(tmp_path):
    """Each row names a single file, so a second one would be left without its numbers."""

    def fetch(dimension, year, keep):
        keep(b"page 1")
        keep(b"page 2")
        return [Count("BIG AIR", date(2026, 11, 1), 1)]

    [result] = collect(tmp_path, replace(FLIGHTS, fetch=fetch), TABLES, attempts=1)
    assert "more than one original file" in result["error"]
    assert table_rows(tmp_path) == []


def test_a_period_that_starts_on_the_wrong_day_is_refused(tmp_path):
    [result] = collect(tmp_path, feed(Count("BIG AIR", date(2026, 11, 2), 1)), TABLES, attempts=1)
    assert "2026-11-02 does not start a period" in result["error"]
    assert table_rows(tmp_path) == []


def test_a_lost_connection_is_tried_again_whatever_library_the_feed_uses(tmp_path):
    """Python's own network errors look like disk errors, which would stop the whole feed."""
    calls = []

    def fetch(dimension, year, keep):
        calls.append(year)
        if len(calls) == 1:
            raise ConnectionResetError("connection dropped")
        keep(b"original")
        return [Count("BIG AIR", date(2026, 11, 1), 1)]

    waits = []
    [result] = collect(tmp_path, replace(FLIGHTS, fetch=fetch), TABLES, wait=30, sleep=waits.append)
    assert (result["error"], waits) == (None, [30])


def test_a_disk_problem_is_not_hidden_by_a_feed_that_catches_it(tmp_path, monkeypatch):
    def full(root, content):
        raise OSError("disk full")

    def fetch(dimension, year, keep):
        try:
            keep(b"original")
        except OSError:
            return []

    monkeypatch.setattr(collector, "save_raw", full)
    with pytest.raises(OSError, match="disk full"):
        collect(tmp_path, replace(FLIGHTS, fetch=fetch), TABLES, sleep=no_wait)
