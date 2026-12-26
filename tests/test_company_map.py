"""Which listed company a name belonged to, on the date of each number."""

import importlib.util
from dataclasses import replace
from datetime import date

import pytest

from archive_maker import FLIGHTS, at, save, save_flights
from conftest import ROOT
from openbb_vahan.feed import link_on
from openbb_vahan.insights import Archive, sector_map
from openbb_vahan.models.registrations import maker_map

TATA = "TATA MOTORS LTD"
TATA_CARS = "TATA MOTORS PASSENGER VEHICLES LTD"
ASHOK = "ASHOK LEYLAND LTD"

spec = importlib.util.spec_from_file_location("check_data", ROOT / "ci" / "check_data.py")
check_data = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_data)


@pytest.fixture
def root(tmp_path, monkeypatch):
    save(monkeypatch, tmp_path, at(13), {
        ("maker", 2026): {TATA: [40] * 12, TATA_CARS: [60] * 12, ASHOK: [10] * 12},
        ("maker", 2025): {TATA: [30] * 12, TATA_CARS: [50] * 12, ASHOK: [9] * 12},
    })
    return tmp_path


def months(archive, symbol):
    return {m["month"]: m["value"] for m in archive.company(symbol, at(13))["months"]}


def test_a_name_belongs_to_the_company_it_had_on_that_day():
    assert link_on(maker_map(), TATA, date(2025, 9, 30))["nse_symbol"] == "TMPV"
    assert link_on(maker_map(), TATA, date(2025, 10, 1))["nse_symbol"] == "TMCV"
    assert link_on(maker_map(), TATA, date(2003, 1, 1))["isin"] == "INE155A01022"


def test_both_tata_links_are_checked_and_say_what_the_name_counts():
    before, after = maker_map()[TATA]
    assert (before["verified"], after["verified"]) == ("yes", "yes")
    assert "trucks and buses" in before["note"]  # so a fall at TMPV in October 2025 is not read as weaker car sales
    assert "trucks and buses" in after["note"]


def test_a_name_without_dates_always_belongs_to_its_company():
    for day in (date(2003, 1, 1), date(2026, 12, 26)):
        assert link_on(maker_map(), ASHOK, day)["nse_symbol"] == "ASHOKLEY"


def test_an_unknown_name_belongs_to_nobody():
    assert link_on(maker_map(), "EICHER TRACTORS", date(2026, 1, 1)) is None


def test_months_before_the_split_stay_with_the_company_that_was_listed_then(root):
    archive = Archive(root)
    cars, trucks = months(archive, "TMPV"), months(archive, "TMCV")
    assert (cars["2025-09"], cars["2025-10"], cars["2026-11"]) == (80, 50, 60)
    assert (min(trucks), trucks["2025-10"], trucks["2026-11"]) == ("2025-10", 30, 40)


def test_the_company_page_names_the_link_that_held_in_each_month(root):
    page = {m["month"]: m["makers"] for m in Archive(root).company("TMPV", at(13))["months"]}
    assert {(m["maker"], m["relation"]) for m in page["2025-09"]} == {(TATA, "former_name"), (TATA_CARS, "self")}
    assert [m["maker"] for m in page["2025-10"]] == [TATA_CARS]


def test_a_sector_total_does_not_wait_for_a_company_that_was_not_there_yet(root):
    """TMCV has no number for September 2025 because it was not a company yet, not because one is missing."""
    sectors = {s["name"]: s for s in Archive(root).overview(at(13))["sectors"]}
    goods = {m["month"]: m["value"] for m in sectors["Capital Goods"]["months"]}
    assert (goods["2025-09"], goods["2025-10"], goods["2026-11"]) == (9, 39, 50)


def test_a_sector_with_no_company_yet_has_no_total(tmp_path, monkeypatch):
    save(monkeypatch, tmp_path, at(13), {("maker", 2026): {TATA: [40] * 12}, ("maker", 2025): {TATA: [30] * 12}})
    sectors = {s["name"]: s for s in Archive(tmp_path).overview(at(13))["sectors"]}
    goods = {m["month"]: m["value"] for m in sectors["Capital Goods"]["months"]}
    assert (goods["2025-09"], goods["2025-10"]) == (None, 30)


def test_a_name_can_leave_the_listed_companies(tmp_path, monkeypatch):
    [row] = FLIGHTS.links()["BIG AIR"]
    sold = replace(FLIGHTS, links=lambda: {"BIG AIR": [{**row, "valid_to": "2026-06-30"}]})
    save_flights(monkeypatch, tmp_path, at(13), {"BIG AIR": [5] * 12}, sold)
    archive = Archive(tmp_path, sold)
    assert list(months(archive, "MARUTI"))[-1] == "2026-06"
    assert archive.overview(at(13))["total"] == 5  # it still counts in the whole market


def test_the_map_and_the_sector_list_agree_on_every_isin():
    for rows in maker_map().values():
        for row in rows:
            assert row["isin"] == sector_map()[row["nse_symbol"]]["isin"], row["nse_symbol"]


# ---- The check that runs on GitHub ----

HEAD = "vahan_maker,nse_symbol,isin,listed_parent,relation,valid_from,valid_to,verified,note\n"
OLD = "TATA MOTORS LTD,TMPV,INE155A01022,Tata,former_name,,2025-09-30,yes,\n"
NEW = "TATA MOTORS LTD,TMCV,INE1TAE01010,Tata,self,2025-10-01,,yes,\n"


@pytest.mark.parametrize(("rows", "problem"), [
    (OLD + NEW, None),
    (OLD + OLD, "overlap"),
    (OLD + NEW.replace("2025-10-01", "2025-09-30"), "overlap"),
    (OLD + NEW.replace("2025-10-01", ""), "overlap"),
    (OLD.replace("2025-09-30", "30-09-2025"), "is not a date like 2025-10-01"),
    (NEW.replace("2025-10-01,", "2025-10-01,2025-01-01"), "ends before it starts"),
    (NEW.replace("INE1TAE01010", "INE155A01022"), "ISIN"),
])
def test_wrong_dates_or_isins_are_caught(tmp_path, monkeypatch, rows, problem):
    path = tmp_path / "maker_map.csv"
    path.write_text(HEAD + rows, encoding="utf-8")
    monkeypatch.setattr(check_data, "MAKER_MAP", path)
    errors = check_data.check_maker_map()
    assert errors == [] if problem is None else any(problem in e for e in errors)
