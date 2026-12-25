"""The shared collector with feeds that are not Vahan."""

import hashlib
import json
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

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
        "source_hash": sha256, "snapshot_id": snapshot, "schema_version": 3, "is_additive": True,
        "published_at": None,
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


# ---- Decimals ----


def save_one(root, value, **changes):
    [result] = collect(root, feed(Count("BIG AIR", date(2026, 11, 1), value), **changes), TABLES, attempts=1)
    return result["error"], [r["value"] for r in table_rows(root)]


@pytest.mark.parametrize("value", [Decimal("1234.56"), Decimal("0.0000000001"), Decimal("-3.10"), Decimal("1E+3"), 7])
def test_decimals_are_kept_exactly(tmp_path, value):
    assert save_one(tmp_path, value, decimals=True) == (None, [value])


@pytest.mark.parametrize("value", [0.1, Decimal("0.12345678901"), Decimal("NaN"), Decimal("1E+30"), True, None, "7"])
def test_a_number_that_would_not_be_kept_exactly_is_refused(tmp_path, value):
    error, values = save_one(tmp_path, value, decimals=True)
    assert "BIG AIR, 2026-11-01" in error
    assert values == []


@pytest.mark.parametrize("value", [Decimal("1.5"), Decimal(2), 1.5, True, None])
def test_a_feed_of_whole_numbers_takes_nothing_else(tmp_path, value):
    """Parquet would otherwise cut 1.5 down to 1 without a word."""
    error, values = save_one(tmp_path, value)
    assert "BIG AIR, 2026-11-01" in error
    assert values == []


def test_a_number_too_big_for_the_table_fails_only_its_own_table(tmp_path):
    error, values = save_one(tmp_path, 2**70)
    assert error is not None
    assert values == []


def test_a_feed_of_whole_numbers_keeps_the_column_type_it_always_had(tmp_path):
    save_one(tmp_path, 7)
    [path] = tmp_path.glob("table/**/*.parquet")
    assert str(pq.read_schema(path).field("value").type) == "int64"


# ---- Whether numbers may be added ----


@pytest.mark.parametrize("additive", [True, False])
def test_each_row_says_whether_its_number_may_be_added_to_others(tmp_path, additive):
    """Registrations add up. A price, a rate or a stock level at the end of a month does not."""
    collect(tmp_path, feed(Count("BIG AIR", date(2026, 11, 1), 5), additive=additive), TABLES)
    assert [(r["is_additive"], r["schema_version"]) for r in table_rows(tmp_path)] == [(additive, 3)]


# ---- When the source published it ----


def test_the_time_the_source_published_a_number_is_kept_beside_the_time_we_saw_it(tmp_path):
    new_york = timezone(timedelta(hours=-5))
    published = datetime(2026, 12, 12, 16, 5, 9, tzinfo=new_york)
    collect(tmp_path, feed(Count("BIG AIR", date(2026, 11, 1), 5, published_at=published),
                           Count("SMALL AIR", date(2026, 11, 1), 6)), TABLES)
    assert [(r["entity"], r["published_at"], r["known_at"]) for r in table_rows(tmp_path)] == [
        ("BIG AIR", published, NOW), ("SMALL AIR", None, NOW)]


def test_a_published_time_without_a_zone_is_refused(tmp_path):
    """It could be out by half a day, and nobody could tell."""
    vague = Count("BIG AIR", date(2026, 11, 1), 5, published_at=datetime(2026, 12, 12, 16, 5))
    [result] = collect(tmp_path, feed(vague), TABLES, attempts=1)
    assert "published time of BIG AIR, 2026-11-01 has no time zone" in result["error"]
    assert table_rows(tmp_path) == []


# ---- Days and quarters ----


def periods(root, frequency, *starts):
    counts = [Count("BIG AIR", start, 5) for start in starts]
    [result] = collect(root, feed(*counts, frequency=frequency), TABLES, attempts=1)
    rows = [(r["period_start"], r["period_end"], r["frequency"], r["is_period_complete"]) for r in table_rows(root)]
    return result["error"], rows


def test_daily_numbers(tmp_path):
    yesterday, today, tomorrow = (date(2026, 12, day) for day in (12, 13, 14))
    assert periods(tmp_path, "D", yesterday, today, tomorrow) == (
        None, [(yesterday, yesterday, "D", True), (today, today, "D", False)])


def test_quarterly_numbers(tmp_path):
    summer, now, later = date(2026, 7, 1), date(2026, 10, 1), date(2027, 1, 1)
    assert periods(tmp_path, "Q", summer, now, later) == (
        None, [(summer, date(2026, 9, 30), "Q", True), (now, date(2026, 12, 31), "Q", False)])


@pytest.mark.parametrize(("start", "end"), [((2024, 1), (2024, 3, 31)), ((2024, 4), (2024, 6, 30))])
def test_each_quarter_ends_on_its_last_day(tmp_path, start, end):
    _, [(_, last_day, _, _)] = periods(tmp_path, "Q", date(*start, 1))
    assert last_day == date(*end)


@pytest.mark.parametrize("start", [date(2026, 11, 1), date(2026, 7, 2)])
def test_a_quarter_that_starts_at_the_wrong_time_is_refused(tmp_path, start):
    error, rows = periods(tmp_path, "Q", start)
    assert f"{start} does not start a period" in error
    assert rows == []


def test_an_unknown_frequency_is_refused():
    with pytest.raises(ValueError, match="'W' is not one of D, M, Q"):
        feed(frequency="W")
