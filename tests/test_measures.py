"""Feeds whose tables differ in unit and frequency, and what a source may say about a whole file."""

import json
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import pyarrow.parquet as pq
import pytest

from archive_maker import FLIGHTS
from openbb_vahan import collector, notify
from openbb_vahan.client import IST
from openbb_vahan.collector import collect, main
from openbb_vahan.dashboard import create_app
from openbb_vahan.feed import Count, Feed, Measure, Reading, SourceRefused
from openbb_vahan.feeds import FEEDS

NOW = datetime(2026, 12, 13, 20, 0, tzinfo=IST)
NOVEMBER = date(2026, 11, 1)


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr(collector, "datetime", Clock)
    monkeypatch.setattr(collector.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(notify, "send", lambda message: None)


def feed(reading, **changes) -> Feed:
    def fetch(dimension, year, keep):
        keep(b"original")
        return reading

    return replace(FLIGHTS, **{"fetch": fetch, "decimals": True, **changes})


def rows(root):
    return [r for p in sorted(root.glob("table/**/*.parquet")) for r in pq.ParquetFile(p).read().to_pylist()]


def test_a_table_can_have_its_own_metric_unit_and_frequency(tmp_path):
    price = Measure("fare", "US dollars", additive=False, frequency="D")
    collect(tmp_path, feed([Count("BIG AIR", date(2026, 12, 3), Decimal("91.73"))], measures={"fare": price}),
            [("fare", 2026)])
    [row] = rows(tmp_path)
    assert (row["metric"], row["unit"], row["is_additive"], row["frequency"], row["period_end"]) == (
        "fare", "US dollars", False, "D", date(2026, 12, 3))


def test_a_table_without_its_own_measure_uses_the_feeds(tmp_path):
    collect(tmp_path, feed([Count("BIG AIR", NOVEMBER, 5)], measures={"fare": Measure("fare", "US dollars")}),
            [("airline", 2026)])
    assert [(r["metric"], r["unit"], r["frequency"]) for r in rows(tmp_path)] == [("passengers", "passengers", "M")]


def test_one_number_can_have_its_own_unit(tmp_path):
    collect(tmp_path, feed([Count("BIG AIR", NOVEMBER, 5, unit="tonnes"), Count("BIG AIR", NOVEMBER, 6)]),
            [("airline", 2026)])
    assert [r["unit"] for r in rows(tmp_path)] == ["tonnes", "passengers"]


def test_a_measure_with_an_unknown_frequency_is_refused():
    with pytest.raises(ValueError, match="'Y' is not one of"):
        Measure("fare", "US dollars", frequency="Y")


def test_what_the_source_says_about_a_file_is_in_its_record(tmp_path):
    reading = Reading([Count("BIG AIR", NOVEMBER, 5)], modified=date(2026, 12, 10), status="provisional")
    measure = Measure("passengers", "passengers", url="https://flights.example/airlines")
    [record] = collect(tmp_path, feed(reading, measures={"airline": measure}), [("airline", 2026)])
    assert (record["source_modified"], record["source_status"], record["source_url"], record["rows"]) == (
        "2026-12-10", "provisional", "https://flights.example/airlines", 1)


def test_a_source_that_says_nothing_leaves_the_record_as_it_was(tmp_path):
    [record] = collect(tmp_path, feed([Count("BIG AIR", NOVEMBER, 5)]), [("airline", 2026)])
    assert "source_modified" not in record
    assert "source_status" not in record


def test_a_source_that_refuses_us_is_not_asked_again(tmp_path):
    asked = []

    def refuse(dimension, year, keep):
        asked.append(year)
        raise SourceRefused("the site answered 403")

    results = collect(tmp_path, replace(FLIGHTS, fetch=refuse), [("airline", 2026), ("airline", 2025)])
    assert asked == [2026]
    assert [r["error"] for r in results] == ["SourceRefused: the site answered 403"]


def test_a_refusal_ends_that_feeds_run(tmp_path, monkeypatch, capsys):
    asked = []

    def refuse(dimension, year, keep):
        asked.append(year)
        raise SourceRefused("the site answered 403")

    monkeypatch.setitem(FEEDS, "flights", replace(
        FLIGHTS, fetch=refuse, tables=lambda now: [("airline", 2026), ("airline", 2025)]))
    assert main(["--data-dir", str(tmp_path), "--feed", "flights"]) == 1
    assert asked == [2026]
    assert "FAILED Flights airline 2026: SourceRefused" in capsys.readouterr().err


def test_the_whole_history_is_collected_only_when_asked(tmp_path, monkeypatch):
    monkeypatch.setitem(FEEDS, "flights", feed(
        [Count("BIG AIR", NOVEMBER, 5)], tables=lambda now: [("airline", 2026)],
        history=lambda now: [("airline", 2026), ("airline", 2023)]))

    def years():
        return sorted(json.loads(p.read_text())["year"] for p in tmp_path.glob("captures/*/*.json"))

    assert main(["--data-dir", str(tmp_path), "--feed", "flights"]) == 0
    assert years() == [2026]


def test_history_takes_every_table_once(tmp_path, monkeypatch):
    monkeypatch.setitem(FEEDS, "flights", feed(
        [Count("BIG AIR", NOVEMBER, 5)], tables=lambda now: [("airline", 2026)],
        history=lambda now: [("airline", 2026), ("airline", 2023)]))
    assert main(["--data-dir", str(tmp_path), "--feed", "flights", "--history"]) == 0
    assert sorted(json.loads(p.read_text())["year"] for p in tmp_path.glob("captures/*/*.json")) == [2023, 2026]


def test_a_hidden_feed_is_not_on_the_dashboard(tmp_path):
    (tmp_path / "captures").mkdir()
    app = create_app(tmp_path, {"flights": FLIGHTS, "secret": replace(FLIGHTS, id="secret", shown=False)})
    assert set(app.state.archives) == {"flights"}
