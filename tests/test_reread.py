"""Reading saved filings again, once the reader has learned something. No site is asked."""

import json
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import pytest

from archive_maker import FLIGHTS
from openbb_vahan import collector, company_feed, reread
from openbb_vahan.client import IST
from openbb_vahan.collector import collect
from openbb_vahan.exports import export
from openbb_vahan.feed import Count, Item, Reading, Recovered
from openbb_vahan.feeds import FEEDS
from openbb_vahan.record_index import update

QUARTER, YEAR_BEFORE = date(2022, 7, 1), date(2021, 7, 1)
TABLE = ("filed", 2022071234)


def reading(*values, scanned=False):
    return Reading([Count("margin", start, Decimal(value), frequency="Q") for start, value in values], address="https://flights.example/q2.pdf",
                   from_scans=["margin"] if scanned else [],
                   recovered=Recovered(datetime(2022, 10, 25, tzinfo=IST), date(2022, 9, 1), basis="filing date"))


@pytest.fixture
def filings(tmp_path, monkeypatch):
    """A feed with one saved filing, and a reader that can be taught more."""
    now = {"now": reading((QUARTER, "4.44")), "asked": []}

    def fetch(name, number, keep):
        keep(b"the filing")
        return now["now"]

    def again(name, number, content):
        now["asked"].append((name, number, content))
        return now["now"]

    class Clock(datetime):
        day = 20

        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, cls.day, 20, tzinfo=IST)

    monkeypatch.setattr(collector, "datetime", Clock)
    feed = replace(FLIGHTS, id="flights", decimals=True, fetch=fetch, reread=again, workbook=False, once=True,
                   describe=lambda table, name: Item("margins", name, "BIG"))
    monkeypatch.setitem(FEEDS, "flights", feed)
    collect(tmp_path, feed, [TABLE], attempts=1)
    update(tmp_path)
    export(tmp_path, feed)
    Clock.day = 30
    return now


def run(root, *names):
    return reread.main(["--data-dir", str(root), "--feed", "flights", *names])


def held(root):
    return sorted((e["period"], e["value"], e["version"], e["first_seen_at"][:10], e["known_at"][:10])
                  for path in root.glob("exports/flights/margins/*.json") for e in json.loads(path.read_text(encoding="utf-8")))


def test_a_figure_the_reader_missed_is_added_with_the_day_we_first_had_it(tmp_path, filings):
    filings["now"] = reading((QUARTER, "4.44"), (YEAR_BEFORE, "5.83"))
    assert run(tmp_path, "filed 202207") == 0
    assert filings["asked"] == [(*TABLE, b"the filing")]
    assert held(tmp_path) == [("2021-07 to 2021-09", 5.83, 1, "2026-12-30", "2022-10-25"),
                              ("2022-07 to 2022-09", 4.44, 1, "2026-12-20", "2022-10-25")]


@pytest.mark.parametrize(("values", "why"), [([(YEAR_BEFORE, "5.83")], "no longer finds"), ([(QUARTER, "4.45")], "no longer finds")])
def test_a_reading_that_loses_or_changes_a_figure_is_refused(tmp_path, filings, capsys, values, why):
    """That is a misreading, then or now, and not news from the source."""
    before = held(tmp_path)
    filings["now"] = reading(*values)
    assert run(tmp_path, "filed") == 1
    assert why in capsys.readouterr().err
    assert held(tmp_path) == before


def test_a_scan_read_twice_does_not_check_itself(tmp_path, filings):
    feed = FEEDS["flights"]
    filings["now"] = reading((YEAR_BEFORE, "5.83"), scanned=True)
    collector.datetime.day = 21
    collect(tmp_path, replace(feed, fetch=lambda name, number, keep: keep(b"a scan") or filings["now"]), [("scan", 2022071234)], attempts=1)
    update(tmp_path)
    collector.datetime.day = 30
    assert run(tmp_path, "scan") == 0
    statuses = [e["status"] for path in tmp_path.glob("exports/flights/margins/*.json")
                for e in json.loads(path.read_text(encoding="utf-8")) if e["value"] == 5.83]
    assert statuses == ["needs review"]


def test_a_name_that_no_saved_file_has_is_an_error(tmp_path, filings, capsys):
    assert run(tmp_path, "filed 201904") == 1
    assert "no saved file" in capsys.readouterr().err
    assert filings["asked"] == []


def test_a_damaged_original_is_not_read(tmp_path, filings, capsys):
    [original] = [path for path in tmp_path.glob("raw/*/*") if path.is_file()]
    original.write_bytes(b"something else")
    assert run(tmp_path, "filed") == 1
    assert "damaged" in capsys.readouterr().err
    assert filings["asked"] == []


def test_companies_filings_are_read_for_their_own_quarter(monkeypatch):
    asked = []
    monkeypatch.setattr(company_feed, "read_results", lambda *a, **more: asked.append((a, more)) or Reading([]))
    FEEDS["companies"].reread("CPCL", 2022071234, b"%PDF")
    FEEDS["companies"].reread("Veedol", 2026071234, b"%PDF")
    assert [(a, more["refiner"]) for a, more in asked] == [
        (("CPCL", QUARTER, b"%PDF"), True), (("Veedol", date(2026, 7, 1), b"%PDF"), False)]


def test_only_results_are_read_again():
    with pytest.raises(ValueError, match="only results"):
        FEEDS["companies"].reread("CPCL yearly report", 20251234, b"%PDF")
