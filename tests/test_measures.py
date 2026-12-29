"""Feeds whose tables differ in unit and frequency, and what a source may say about a whole file."""

import itertools
import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal

import pyarrow.parquet as pq
import pytest
import requests

from archive_maker import FLIGHTS
from openbb_vahan import collector, notify
from openbb_vahan.client import IST
from openbb_vahan.collector import collect, main
from openbb_vahan.dashboard import create_app
from openbb_vahan.feed import Count, Feed, Measure, Reading, Recovered, SourceRefused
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


def test_a_number_for_a_financial_year_ends_in_march(tmp_path):
    collect(tmp_path, feed([Count("BIG AIR", date(2025, 4, 1), 60, frequency="A"), Count("BIG AIR", NOVEMBER, 6)]),
            [("airline", 2026)])
    assert [(r["frequency"], r["period_end"], r["is_period_complete"]) for r in rows(tmp_path)] == [
        ("A", date(2026, 3, 31), True), ("M", date(2026, 11, 30), True)]


def test_a_half_year_ends_five_months_later(tmp_path):
    collect(tmp_path, feed([Count("BIG AIR", date(2026, 4, 1), 60, frequency="H")]), [("airline", 2026)])
    assert [(r["frequency"], r["period_end"]) for r in rows(tmp_path)] == [("H", date(2026, 9, 30))]


def test_a_filing_says_in_its_record_what_was_scanned_and_where_it_is(tmp_path):
    about = Recovered(datetime(2026, 10, 22, 23, 59, 59, tzinfo=IST), date(2026, 9, 1), basis="filing date")
    reading = Reading([Count("BIG AIR", NOVEMBER, 5)], recovered=about, from_scans=["BIG AIR"],
                      address="https://flights.example/q2.pdf")
    [record] = collect(tmp_path, feed(reading), [("airline", 2026)])
    assert (record["recovered"]["basis"], record["from_scans"], record["source_url"]) == (
        "filing date", ["BIG AIR"], "https://flights.example/q2.pdf")


def test_a_file_that_never_changes_is_asked_for_once(tmp_path, monkeypatch):
    asked = []
    ticks = itertools.count()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=next(ticks))

    def fetch(dimension, year, keep):
        asked.append(year)
        keep(b"original")
        return [Count("BIG AIR", NOVEMBER, 5)]

    monkeypatch.setattr(collector, "datetime", Clock)
    monkeypatch.setitem(FEEDS, "flights", feed([], fetch=fetch, once=True, tables=lambda now: [("airline", 1), ("airline", 2)]))
    for expected in ([1, 2], []):
        asked.clear()
        assert main(["--data-dir", str(tmp_path), "--feed", "flights"]) == 0
        assert asked == expected


def test_a_number_with_an_unknown_frequency_is_refused():
    with pytest.raises(ValueError, match="'Y' is not one of"):
        Count("BIG AIR", NOVEMBER, 6, frequency="Y")


def test_an_old_report_says_in_its_record_what_its_file_name_says(tmp_path):
    about = Recovered(datetime(2022, 12, 7, 16, tzinfo=IST), date(2021, 3, 1), date(2021, 4, 22))
    reading = Reading([Count("BIG AIR", date(2021, 3, 1), 5)], recovered=about, needs_review=["page 21: a new layout"])
    [record] = collect(tmp_path, feed(reading), [("airline", 1670413991)])
    assert record["recovered"] == {"uploaded_at": "2022-12-07T16:00:00+05:30", "report": "2021-03",
                                   "older_date_in_file_name": "2021-04-22", "basis": "file name"}
    assert record["needs_review"] == ["page 21: a new layout"]
    assert record["known_at"] == NOW.isoformat()


@pytest.fixture
def old_reports(tmp_path, monkeypatch):
    """A feed with three old reports, of which the second cannot be read. Returns a run, which says what it asked for."""
    asked = []
    ticks = itertools.count()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=next(ticks))

    monkeypatch.setattr(collector, "datetime", Clock)

    def fetch(dimension, year, keep):
        asked.append((dimension, year))
        keep(b"original")
        if year == 2:
            raise ValueError("no text")
        return [Count("BIG AIR", NOVEMBER, 5)]

    monkeypatch.setitem(FEEDS, "flights", replace(
        FLIGHTS, fetch=fetch, tables=lambda now: [("airline", 2026)], recover=lambda now: [("report", n) for n in (1, 2, 3)]))
    monkeypatch.delitem(FEEDS, "ppac")  # which has old reports of its own
    monkeypatch.setitem(FEEDS, "cars", replace(FLIGHTS, id="cars", fetch=fetch))

    def run(*more):
        asked.clear()
        code = main(["--data-dir", str(tmp_path), *more])
        return code, list(asked)

    return run


def test_old_reports_are_collected_only_when_asked_and_without_the_daily_tables(old_reports):
    assert old_reports("--feed", "flights") == (0, [("airline", 2026)])
    code, asked = old_reports("--feed", "flights", "--recover")
    assert (code, asked) == (1, [("report", 1), ("report", 2), ("report", 3)])  # one that cannot be read is tried once


def test_an_old_report_that_was_saved_is_not_asked_for_again(old_reports):
    old_reports("--feed", "flights", "--recover")
    assert old_reports("--feed", "flights", "--recover") == (1, [("report", 2)])


def test_a_report_that_could_not_be_read_waits_for_those_not_tried_yet(old_reports, monkeypatch):
    old_reports("--recover")
    monkeypatch.setitem(FEEDS, "flights", replace(
        FEEDS["flights"], recover=lambda now: [("report", n) for n in (1, 2, 3, 4)]))
    assert old_reports("--recover")[1] == [("report", 4), ("report", 2)]


def test_recovering_stops_when_the_site_no_longer_answers(old_reports, monkeypatch, capsys):
    """It may be tired of us. The next run goes on from here."""
    asked = []

    def silent(dimension, year, keep):
        asked.append(year)
        if year in (1, 4):
            keep(b"original")
            return [Count("BIG AIR", NOVEMBER, 5)]
        raise requests.ConnectTimeout("no answer")

    monkeypatch.setitem(FEEDS, "flights", replace(
        FEEDS["flights"], fetch=silent, recover=lambda now: [("report", n) for n in range(1, 10)]))
    assert old_reports("--recover")[0] == 1
    assert asked == [1, 2, 3, 4, 5, 6, 7]


def test_recovering_skips_feeds_that_have_no_old_reports(old_reports):
    _, asked = old_reports("--recover")
    assert {dimension for dimension, _ in asked} == {"report"}


def test_a_feed_with_an_unknown_kind_of_workbench_is_refused(tmp_path):
    (tmp_path / "captures").mkdir()
    with pytest.raises(ValueError, match="pages of its own"):
        create_app(tmp_path, {"flights": replace(FLIGHTS, page={**FLIGHTS.page, "workbench": "pages of its own"})})
