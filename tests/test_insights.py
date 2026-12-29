"""What the archive says was known at a chosen time."""

import csv
import json
from dataclasses import replace
from datetime import datetime
from decimal import Decimal

import pyarrow.parquet as pq
import pytest

from archive_maker import FLIGHTS, at, save, save_flights
from openbb_vahan import insights
from openbb_vahan.archive import ArchiveError
from openbb_vahan.feeds import FEEDS
from openbb_vahan.insights import Archive, sector_map
from openbb_vahan.models.registrations import maker_map
from openbb_vahan.vahan_feed import VAHAN, daily_tables

MARUTI = "MARUTI SUZUKI INDIA LTD"
OLD_MARUTI = "MARUTI UDYOG LTD"
ASHOK = "ASHOK LEYLAND LTD"
UNSURE = "MAHINDRA GUJARAT TRACTOR LIMITED"  # its mapping is not verified


def year_of(november, december=0, before=100):
    return [before] * 10 + [november, december]


@pytest.fixture
def root(tmp_path, monkeypatch):
    """Two evenings. On the second, November had risen and one table failed."""
    save(monkeypatch, tmp_path, at(13), {
        ("maker", 2026): {MARUTI: year_of(200, 50), ASHOK: year_of(40, 5), "SOMEONE ELSE": year_of(160, 45)},
        ("maker", 2025): {MARUTI: year_of(160, 170), ASHOK: year_of(50, 60)},
        ("fuel", 2026): {"PETROL": year_of(300, 70), "PURE EV": year_of(100, 30)},
    })
    save(monkeypatch, tmp_path, at(14), {
        ("maker", 2026): {MARUTI: year_of(210, 60), OLD_MARUTI: year_of(2, 0), ASHOK: year_of(40, 6),
                          "SOMEONE ELSE": year_of(168, 50)},
        ("maker", 2025): {MARUTI: year_of(160, 170), ASHOK: year_of(50, 60)},
        ("fuel", 2026): "refresh did not return the results table",
    })
    return tmp_path


def company(view, symbol):
    return next(c for s in view["sectors"] for c in s["companies"] if c["symbol"] == symbol)


def test_every_mapped_company_has_one_sector_and_a_valid_isin():
    assert set(sector_map()) == {row["nse_symbol"] for rows in maker_map().values() for row in rows}
    for row in sector_map().values():
        digits = "".join(str(int(c, 36)) for c in row["isin"])
        doubled = [int(d) * (2 if i % 2 else 1) for i, d in enumerate(reversed(digits))]
        assert sum(d // 10 + d % 10 for d in doubled) % 10 == 0, row["isin"]


def test_companies_are_grouped_by_nse_sector(root):
    view = Archive(root).overview(at(23))
    assert {s["name"]: [c["symbol"] for c in s["companies"]] for s in view["sectors"]} == {
        "Automobile and Auto Components": ["MARUTI"],
        "Capital Goods": ["ASHOKLEY"],
    }


def test_replay_shows_the_number_known_then_not_the_later_one(root):
    archive = Archive(root)
    assert company(archive.overview(at(13)), "MARUTI")["value"] == 200
    assert company(archive.overview(at(14)), "MARUTI")["value"] == 212


def test_a_second_before_a_table_arrived_it_is_not_known(root):
    before = at(14).replace(hour=19, minute=59, second=59)
    assert company(Archive(root).overview(before), "MARUTI")["value"] == 200


def test_nothing_known_before_the_first_collection(root):
    with pytest.raises(LookupError, match="nothing had been collected for maker by 12 Dec 2026, 20:00 IST"):
        Archive(root).overview(at(12))


def test_time_without_a_zone_is_refused(root):
    with pytest.raises(ValueError, match="time zone"):
        Archive(root).overview(datetime(2026, 12, 14))


def test_company_summary(root):
    maruti = company(Archive(root).overview(at(13)), "MARUTI")
    assert maruti["isin"] == "INE585B01010"
    assert maruti["month_on_month"] == pytest.approx(1.0)  # 200 against 100 in October
    assert maruti["year_on_year"] == pytest.approx(0.25)  # 200 against 160
    assert maruti["share"] == pytest.approx(0.5)  # 200 of the 400 registered in November
    assert maruti["month_to_date"] == 50
    assert maruti["needs_check"] is False


def test_headline_month_is_the_last_complete_one(root):
    view = Archive(root).overview(at(14))
    assert (view["month"], view["open_month"]) == ("2026-11", "2026-12")
    assert view["total"] == 420


def test_sector_total_and_growth(root):
    [autos, _] = Archive(root).overview(at(13))["sectors"]
    assert (autos["value"], autos["month_to_date"]) == (200, 50)
    assert autos["year_on_year"] == pytest.approx(0.25)


def test_sector_growth_is_unknown_when_a_company_has_no_last_year(tmp_path, monkeypatch):
    """Otherwise a newly listed name would look like growth."""
    save(monkeypatch, tmp_path, at(13), {
        ("maker", 2026): {MARUTI: year_of(200), "ATHER ENERGY LTD": year_of(100)},
        ("maker", 2025): {MARUTI: year_of(100)},
    })
    [autos] = Archive(tmp_path).overview(at(13))["sectors"]
    assert autos["year_on_year"] is None


def test_sector_has_its_own_months(root):
    [autos, _] = Archive(root).overview(at(13))["sectors"]
    assert autos["months"][0] == {"month": "2025-01", "value": 100, "complete": True}
    assert autos["months"][-1] == {"month": "2026-12", "value": 50, "complete": False}


def test_growth_is_unknown_without_last_year(tmp_path, monkeypatch):
    save(monkeypatch, tmp_path, at(13), {("maker", 2026): {MARUTI: year_of(200)}})
    maruti = company(Archive(tmp_path).overview(at(13)), "MARUTI")
    assert maruti["year_on_year"] is None


def test_growth_from_zero_is_unknown(tmp_path, monkeypatch):
    save(monkeypatch, tmp_path, at(13), {("maker", 2026): {MARUTI: year_of(200, before=0)}})
    assert company(Archive(tmp_path).overview(at(13)), "MARUTI")["month_on_month"] is None


def test_january_compares_with_december_of_last_year(tmp_path, monkeypatch):
    save(monkeypatch, tmp_path, at(10, month=2, year=2027), {
        ("maker", 2027): {MARUTI: [300, 20]},
        ("maker", 2026): {MARUTI: year_of(200, 150)},
    })
    view = Archive(tmp_path).overview(at(10, month=2, year=2027))
    assert view["month"] == "2027-01"
    assert company(view, "MARUTI")["month_on_month"] == pytest.approx(1.0)
    assert company(view, "MARUTI")["year_on_year"] == pytest.approx(2.0)


def test_unverified_company_match_is_flagged(tmp_path, monkeypatch):
    save(monkeypatch, tmp_path, at(13), {("maker", 2026): {UNSURE: year_of(200)}})
    assert company(Archive(tmp_path).overview(at(13)), "M&M")["needs_check"] is True


def test_company_page_leads_from_the_number_to_its_file(root):
    page = Archive(root).company("MARUTI", at(14))
    assert page["name"] == "Maruti Suzuki India Limited"
    assert page["sector"] == "Automobile and Auto Components"
    november = next(m for m in page["months"] if m["month"] == "2026-11")
    assert (november["value"], november["complete"]) == (212, True)
    assert {(m["maker"], m["value"]) for m in november["makers"]} == {(MARUTI, 210), (OLD_MARUTI, 2)}
    snapshot = november["snapshot"]
    assert snapshot["known_at"] == at(14).isoformat()
    assert (root / "raw" / snapshot["sha256"][:2] / snapshot["sha256"]).is_file()


def test_company_page_covers_both_years_in_order(root):
    months = [m["month"] for m in Archive(root).company("MARUTI", at(14))["months"]]
    assert (months[0], months[-1], len(months)) == ("2025-01", "2026-12", 24)


def test_unknown_company_is_an_error(root):
    with pytest.raises(LookupError, match="NOSUCH"):
        Archive(root).company("NOSUCH", at(14))


def test_revisions_show_each_value_we_knew(root):
    points = Archive(root).revisions("MARUTI", "2026-11", at(23))
    assert [(p["known_at"], p["value"]) for p in points] == [(at(13).isoformat(), 200), (at(14).isoformat(), 212)]


def test_only_the_numbers_of_listed_companies_are_taken_out_one_by_one(tmp_path, monkeypatch):
    """A maker table has 25,000 rows, and the chart reads one table for every evening of the year."""
    others = {f"SMALL MAKER {i}": year_of(3, 1) for i in range(200)}
    save(monkeypatch, tmp_path, at(13), {("maker", 2026): {MARUTI: year_of(200, 50), ASHOK: year_of(40, 5), **others}})
    handled = []
    plain = insights._plain
    monkeypatch.setattr(insights, "_plain", lambda value: handled.append(value) or plain(value))
    archive = Archive(tmp_path)
    assert [p["value"] for p in archive.revisions("MARUTI", "2026-11", at(23))] == [200]
    assert archive.overview(at(23))["total"] == 200 + 40 + 200 * 3
    assert len(handled) <= 2 * 12 + 12  # two companies' months, and one total for each month


def test_revisions_stop_at_the_replay_time(root):
    assert len(Archive(root).revisions("MARUTI", "2026-11", at(13))) == 1


def test_compare_lists_what_changed_between_two_times(root):
    result = Archive(root).compare(at(13), at(14))
    changes = {(c["symbol"], c["month"]): (c["before"], c["after"]) for c in result["changes"]}
    assert changes[("MARUTI", "2026-11")] == (200, 212)
    assert changes[("ASHOKLEY", "2026-12")] == (5, 6)
    assert ("ASHOKLEY", "2026-11") not in changes


def test_compare_says_whether_the_month_was_already_over(root):
    changes = Archive(root).compare(at(13), at(14))["changes"]
    assert {c["month"]: c["was_complete"] for c in changes if c["month"] >= "2026-11"} == {
        "2026-11": True, "2026-12": False}


def test_compare_needs_the_earlier_time_first(root):
    with pytest.raises(ValueError, match="earlier"):
        Archive(root).compare(at(14), at(13))


def test_breakdown_ranks_names_and_gives_their_share(root):
    result = Archive(root).breakdown("fuel", at(14))
    assert result["month"] == "2026-11"
    assert [(r["name"], r["value"], r["share"]) for r in result["rows"]] == [
        ("PETROL", 300, 0.75), ("PURE EV", 100, 0.25)]
    assert result["rows"][1]["series"][-1] == {"month": "2026-11", "value": 100, "share": 0.25}


def test_breakdown_says_when_it_was_known(root):
    """The second evening's fuel table failed, so the first one still stands."""
    assert Archive(root).breakdown("fuel", at(14))["known_at"] == at(13).isoformat()


def test_unknown_breakdown_is_an_error(root):
    with pytest.raises(LookupError, match="colour"):
        Archive(root).breakdown("colour", at(14))


def test_runs_report_what_was_saved_and_what_failed(root):
    [first, second] = Archive(root).runs()
    assert (first["as_of"], first["saved"], first["failures"]) == (at(13).isoformat(), 3, [])
    assert (second["saved"], len(second["failures"])) == (2, 1)
    assert "fuel 2026" in second["failures"][0]


def test_overview_has_all_india_by_month(root):
    """Every maker counts here, not only the listed companies."""
    view = Archive(root).overview(at(14))
    months = {m["month"]: m for m in view["months"]}
    assert months[view["month"]] == {"month": view["month"], "value": view["total"], "complete": True}
    assert months[view["open_month"]]["complete"] is False


def test_run_that_stopped_early_names_the_tables_it_never_tried(root):
    """A killed collector leaves no failure behind, so the gap itself has to show."""
    missing = Archive(root).runs()[0]["missing"]
    assert len(missing) == 7
    assert "norms 2026" in missing
    assert "maker 2026" not in missing


def test_full_run_is_missing_nothing(tmp_path, monkeypatch):
    save(monkeypatch, tmp_path, at(13), {table: {"A NAME": year_of(200)} for table in daily_tables(at(13))})
    assert Archive(tmp_path).runs()[0]["missing"] == []


def test_a_retry_that_worked_is_not_a_failure(tmp_path, monkeypatch):
    save(monkeypatch, tmp_path, at(13), {("maker", 2026): "connection dropped"})
    save(monkeypatch, tmp_path, at(13).replace(minute=1), {("maker", 2026): {MARUTI: year_of(200)}})
    [run] = Archive(tmp_path).runs()
    assert (run["saved"], run["failures"]) == (1, [])


def test_new_collections_appear_without_a_restart(root, monkeypatch):
    archive = Archive(root)
    assert len(archive.runs()) == 2
    save(monkeypatch, root, at(15), {("maker", 2026): {MARUTI: year_of(220)}})
    assert len(archive.runs()) == 3


def test_untouched_file_is_confirmed(root):
    archive = Archive(root)
    snapshot = archive.company("MARUTI", at(14))["months"][-1]["snapshot"]
    result = archive.verify(snapshot["id"])
    assert result["matches"] is True
    assert result["recorded"] == result["computed"] == snapshot["sha256"]


def test_changed_file_is_caught(root):
    archive = Archive(root)
    snapshot = archive.company("MARUTI", at(14))["months"][-1]["snapshot"]
    (root / "raw" / snapshot["sha256"][:2] / snapshot["sha256"]).write_bytes(b"edited")
    assert archive.verify(snapshot["id"])["matches"] is False


def test_missing_file_is_not_confirmed(root):
    archive = Archive(root)
    snapshot = archive.company("MARUTI", at(14))["months"][-1]["snapshot"]
    (root / "raw" / snapshot["sha256"][:2] / snapshot["sha256"]).unlink()
    result = archive.verify(snapshot["id"])
    assert (result["matches"], result["computed"]) == (False, None)


@pytest.mark.parametrize("snapshot_id", ["nope", "../../secret"])
def test_unknown_snapshot_cannot_be_verified(root, snapshot_id):
    with pytest.raises(LookupError):
        Archive(root).verify(snapshot_id)


def test_missing_table_is_reported_not_skipped(root):
    for path in root.glob("table/**/*-maker-2026-*.parquet"):
        path.unlink()
    with pytest.raises(ArchiveError, match="missing"):
        Archive(root).overview(at(14))


def test_damaged_table_is_a_broken_archive_not_a_bad_question(root):
    for path in root.glob("table/**/*-maker-2026-*.parquet"):
        path.write_bytes(b"not parquet")
    with pytest.raises(ArchiveError, match="damaged"):
        Archive(root).overview(at(14))


def test_table_from_another_file_than_its_record_says_is_refused(root):
    """The fingerprint shown beside a number must be of the file that number came from."""
    for path in root.glob("captures/*/*-maker-2026-*.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({**record, "sha256": "0" * 64}), encoding="utf-8")
    with pytest.raises(ArchiveError, match="different original file"):
        Archive(root).overview(at(14))


def test_folder_that_is_not_there_is_an_error(tmp_path):
    with pytest.raises(ArchiveError, match="no archive"):
        Archive(tmp_path / "nowhere")


def test_export_carries_the_proof_with_each_number(root):
    rows = list(csv.DictReader(Archive(root).export(at(13)).splitlines()))
    [row] = [r for r in rows if r["nse_symbol"] == "MARUTI" and r["month"] == "2026-11"]
    assert row["registrations"] == "200"
    assert row["nse_sector"] == "Automobile and Auto Components"
    assert row["known_at"] == at(13).isoformat()
    assert len(row["source_sha256"]) == 64


# ---- More than one feed ----


def test_feeds_in_one_archive_do_not_mix(root, monkeypatch):
    save_flights(monkeypatch, root, at(15), {"BIG AIR": year_of(9000, 1), "SMALL AIR": year_of(1000, 1)})
    flights = Archive(root, FLIGHTS)
    big_air = company(flights.overview(at(23)), "MARUTI")
    assert (big_air["name"], big_air["value"], big_air["share"]) == ("Big Air Limited", 9000, 0.9)
    assert company(Archive(root).overview(at(23)), "MARUTI")["value"] == 212
    assert [len(Archive(root, feed).runs()) for feed in (FLIGHTS, FEEDS["vahan"])] == [1, 2]


def test_a_feed_can_hold_decimals(root, monkeypatch):
    sales = replace(FLIGHTS, decimals=True)
    tenth, fifth = Decimal("0.1"), Decimal("0.2")
    save_flights(monkeypatch, root, at(15), {"BIG AIR": [tenth] * 11, "SMALL AIR": [fifth] * 11}, sales)
    archive = Archive(root, sales)
    view = archive.overview(at(23))
    assert (company(view, "MARUTI")["value"], view["total"]) == (0.1, 0.3)
    assert archive.company("MARUTI", at(23))["months"][-1]["makers"][0]["value"] == 0.1
    assert archive.revisions("MARUTI", "2026-11", at(23))[0]["value"] == 0.1
    assert ",2026-11,0.1," in archive.export(at(23))
    assert archive.export(at(23)).startswith("nse_symbol,company,isin,nse_sector,month,passengers,")
    json.dumps(view)


def test_whole_numbers_in_a_decimal_feed_look_whole(root, monkeypatch):
    sales = replace(FLIGHTS, decimals=True)
    save_flights(monkeypatch, root, at(15), {"BIG AIR": [7] * 11}, sales)
    assert ",2026-11,7," in Archive(root, sales).export(at(23))


@pytest.mark.parametrize(("frequency", "word"), [("D", "daily"), ("Q", "quarterly")])
def test_days_and_quarters_are_never_shown_as_months(root, monkeypatch, frequency, word):
    """A month would silently show one of its days, or a quarter as its first month."""
    other = replace(FLIGHTS, frequency=frequency)
    save_flights(monkeypatch, root, at(15), {"BIG AIR": [5]}, other)
    archive = Archive(root, other)
    for question in (archive.overview, archive.export, lambda when: archive.revisions("MARUTI", "2026-01", when)):
        with pytest.raises(ArchiveError, match=f"holds {word} numbers, which the dashboard cannot show yet"):
            question(at(23))
    assert archive.runs()[0]["saved"] == 1


def test_numbers_that_do_not_add_up_are_never_added_up(root, monkeypatch):
    """Every view adds names together, which would turn two prices into a wrong one."""
    prices = replace(FLIGHTS, additive=False)
    save_flights(monkeypatch, root, at(15), {"BIG AIR": [5]}, prices)
    archive = Archive(root, prices)
    for question in (archive.overview, archive.export, lambda when: archive.revisions("MARUTI", "2026-01", when)):
        with pytest.raises(ArchiveError, match="holds numbers that cannot be added up"):
            question(at(23))
    assert archive.runs()[0]["saved"] == 1


def test_tables_saved_before_the_additive_mark_still_read_the_same(root):
    before = Archive(root).overview(at(23))
    for path in root.glob("table/**/*.parquet"):
        old = pq.ParquetFile(path).read()
        pq.write_table(old.drop_columns(["is_additive"]), path)
    assert Archive(root).overview(at(23)) == before


def test_a_feed_only_has_its_own_breakdowns(root, monkeypatch):
    save_flights(monkeypatch, root, at(15), {"BIG AIR": year_of(9000, 1)})
    with pytest.raises(LookupError, match="no breakdown"):
        Archive(root, FLIGHTS).breakdown("fuel", at(23))


def test_status_says_what_a_feed_holds(root):
    status = Archive(root).status()
    assert status["collections"] == 2
    assert (status["first_month"], status["last_month"]) == ("2025-01", "2026-11")
    assert status["latest"] == at(14).isoformat()
    assert {"symbol": "MARUTI", "name": "Maruti Suzuki India Limited"} in status["companies"]


def test_a_feed_not_collected_yet_has_no_status(root):
    assert Archive(root, FLIGHTS).status() is None


MONTHS = {"unit", "measure", "done", "market", "market_short", "market_about", "source_name", "festival", "breakdowns"}
TABLES = {"credit", "tables", "headlines", "companies", "items"}


def test_every_feed_describes_itself_in_full():
    """Every feed we collect is in Feeds. One that has no Workbench of its own says which one shows it."""
    for name, feed in FEEDS.items():
        wanted = {"name", "category", "source", "source_short", "cadence", "about", "caution"}
        if "part_of" in feed.page:
            assert "workbench" in FEEDS[feed.page["part_of"]["feed"]].page, name
        else:
            wanted |= {"months": MONTHS, "tables": TABLES}[feed.page["workbench"]]
        assert wanted <= set(feed.page), name


def test_a_feed_whose_list_comes_from_its_source_is_not_asked_what_is_missing(root):
    def asked(now):
        raise AssertionError("asked the source")
    assert Archive(root, replace(VAHAN, once=True, tables=asked)).runs()[0]["missing"] == []
