"""JSON and Excel made from the archive: every version of every number, and when we first saw it."""

import io
import json
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import openpyxl
import pytest

from archive_maker import FLIGHTS
from fake_hub import FakeHub
from openbb_vahan import collector, hf_upload, notify
from openbb_vahan.archive import ArchiveError
from openbb_vahan.client import IST
from openbb_vahan.collector import collect, main
from openbb_vahan.exports import export
from openbb_vahan.feed import Count, Item, Measure, Reading
from openbb_vahan.feeds import FEEDS
from openbb_vahan.hf_upload import UploadError, upload
from openbb_vahan.ppac_feed import PPAC
from openbb_vahan.record_index import update

NOVEMBER = date(2026, 11, 1)
DATASET = "someone/archive"


def describe(table, name):
    return Item(table.removesuffix("_past"), name.replace("OLD NAME", "BIG AIR"), "BIG", name == "TOTAL")


BOATS = replace(
    FLIGHTS, id="boats", name="Boats", decimals=True, describe=describe, tables=lambda now: [("sailed", 2026)],
    measures={"sailed": Measure("boats sailed", "boats", url="https://boats.example/sailed"),
              "berths": Measure("berths", "berths", additive=False, frequency="D")})


@pytest.fixture
def day(monkeypatch, tmp_path):
    """Collect one table on a day of December 2026 and make the files. Returns what changed."""

    def on(number, *counts, table=("sailed", 2026), content=None, make=True, fails=None, hour=20, minute=0, **said):
        when = datetime(2026, 12, number, hour, minute, tzinfo=IST)

        def fetch(dimension, year, keep):
            keep(content or repr((counts, said)).encode())
            if fails:
                raise RuntimeError(fails)
            return Reading(list(counts), **said)

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return when

        with monkeypatch.context() as patch:
            patch.setattr(collector, "datetime", Clock)
            collect(tmp_path, replace(BOATS, fetch=fetch), [table], attempts=1)
        update(tmp_path)
        return export(tmp_path, BOATS) if make else None

    return on


def entries(root, dataset="sailed"):
    return [entry for path in sorted((root / "exports" / "boats" / dataset).glob("*.json"))
            for entry in json.loads(path.read_text(encoding="utf-8"))]


def sheet(root, name):
    """A sheet's rows, each as {heading: cell}."""
    book = openpyxl.load_workbook(root / "exports" / "boats" / "boats.xlsx")
    head, *rows = book[name].iter_rows(values_only=True)
    return [dict(zip(head, row, strict=True)) for row in rows]


def test_an_entry_says_what_where_and_when(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 1524), modified=date(2026, 12, 15), status="provisional")
    [entry] = entries(tmp_path)
    fingerprint = entry.pop("raw_sha256")
    assert (tmp_path / "raw" / fingerprint[:2] / fingerprint).is_file()
    assert entry == {
        "source": "Boats", "dataset": "sailed", "company": "BIG", "item": "BIG AIR", "source_item": "BIG AIR",
        "is_total": False, "period_type": "month", "period": "2026-11", "financial_year": "2026-27", "value": 1524,
        "unit": "boats", "status": "provisional", "first_seen_at": "2026-12-20T20:00:00+05:30",
        "source_modified": "2026-12-15", "known_on_basis": "our download", "version": 1, "previous_value": None,
        "difference": None, "source_url": "https://boats.example/sailed",
    }


def test_the_same_number_again_adds_nothing(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    before = (tmp_path / "exports" / "boats" / "sailed" / "2026-27.json").read_bytes()
    summary = day(20, Count("BIG AIR", NOVEMBER, 5), hour=21, content=b"another reply with the same number")
    assert (tmp_path / "exports" / "boats" / "sailed" / "2026-27.json").read_bytes() == before
    assert (summary.new, summary.changes) == (0, [])


def test_a_changed_number_keeps_both_with_their_dates(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, Decimal("1.37")))
    summary = day(21, Count("BIG AIR", NOVEMBER, Decimal("1.4")))
    old, new = entries(tmp_path)
    assert (old["version"], old["value"], old["first_seen_at"][:10]) == (1, 1.37, "2026-12-20")
    assert (new["version"], new["value"], new["first_seen_at"][:10]) == (2, 1.4, "2026-12-21")
    assert (new["previous_value"], new["difference"]) == (1.37, 0.03)
    assert summary.new == 0
    assert summary.changes == ["BIG AIR, sailed, 2026-11: 1.37 to 1.4 boats"]


def test_a_number_that_goes_back_is_a_third_version(day, tmp_path):
    for number, value in ((20, 5), (21, 6), (22, 5)):
        day(number, Count("BIG AIR", NOVEMBER, value))
    assert [(e["version"], e["value"]) for e in entries(tmp_path)] == [(1, 5), (2, 6), (3, 5)]


def test_a_number_the_source_takes_back_is_recorded_as_blank_not_zero(day, tmp_path):
    october = Count("BIG AIR", date(2026, 10, 1), 4)
    day(20, october, Count("BIG AIR", NOVEMBER, 5))
    day(21, october)
    blank = entries(tmp_path)[-1]
    assert (blank["period"], blank["value"], blank["previous_value"], blank["difference"]) == ("2026-11", None, 5, None)


def test_an_empty_table_takes_nothing_back(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    day(21)
    assert [e["value"] for e in entries(tmp_path)] == [5]


def test_a_file_that_moves_on_to_a_new_year_takes_nothing_back(day, tmp_path):
    day(20, Count("BIG AIR", date(2026, 3, 1), 5))
    day(21, Count("BIG AIR", date(2026, 4, 1), 6))
    assert [(e["financial_year"], e["value"]) for e in entries(tmp_path)] == [("2025-26", 5), ("2026-27", 6)]


def test_a_failed_table_changes_nothing(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    day(21, Count("BIG AIR", NOVEMBER, 9), fails="layout changed")
    assert [e["value"] for e in entries(tmp_path)] == [5]


def test_an_item_that_was_renamed_is_one_item(day, tmp_path):
    day(20, Count("OLD NAME", NOVEMBER, 5))
    day(21, Count("BIG AIR", NOVEMBER, 6))
    assert [(e["item"], e["source_item"], e["version"]) for e in entries(tmp_path)] == [
        ("BIG AIR", "OLD NAME", 1), ("BIG AIR", "BIG AIR", 2)]


def test_two_tables_can_fill_one_dataset(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    day(20, Count("BIG AIR", date(2025, 11, 1), 4), table=("sailed_past", 2026), hour=21)
    assert [(e["financial_year"], e["value"]) for e in entries(tmp_path)] == [("2025-26", 4), ("2026-27", 5)]


def test_the_same_item_in_two_units_is_two_numbers(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 5, unit="tonnes"), Count("BIG AIR", NOVEMBER, 9, unit="rupees"))
    assert [(e["unit"], e["value"], e["version"]) for e in entries(tmp_path)] == [("rupees", 9, 1), ("tonnes", 5, 1)]


def test_a_dated_number_has_its_whole_date(day, tmp_path):
    day(20, Count("BIG AIR", date(2026, 4, 1), 5), table=("berths", 2026))
    [entry] = entries(tmp_path, "berths")
    assert (entry["period_type"], entry["period"], entry["financial_year"]) == ("date", "2026-04-01", "2026-27")


def test_a_table_missing_from_this_pc_leaves_the_files_alone(day, tmp_path):
    """Files made without it would lose old values."""
    day(20, Count("BIG AIR", NOVEMBER, 5))
    before = (tmp_path / "exports" / "boats" / "sailed" / "2026-27.json").read_bytes()
    day(21, Count("BIG AIR", NOVEMBER, 6), make=False)
    next(tmp_path.glob("table/**/boats-20261220*.parquet")).unlink()
    with pytest.raises(ArchiveError, match="missing"):
        export(tmp_path, BOATS)
    assert (tmp_path / "exports" / "boats" / "sailed" / "2026-27.json").read_bytes() == before


# Excel


def test_the_workbook_has_its_sheets_in_order(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    book = openpyxl.load_workbook(tmp_path / "exports" / "boats" / "boats.xlsx")
    assert book.sheetnames == ["Latest values", "Changes", "PPAC monthly", "Company results", "Promises",
                               "Government statements", "PPAC against company", "Sources", "Run log"]


def test_json_and_excel_hold_the_same_values(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, Decimal("1.37")), Count("TOTAL", NOVEMBER, 0))
    day(21, Count("BIG AIR", NOVEMBER, Decimal("1.4")), Count("TOTAL", NOVEMBER, 0))
    all_entries = entries(tmp_path)
    latest = {(e["item"], e["period"]): e["value"] for e in all_entries}
    assert {(r["Item"], f"{r['Period']:%Y-%m}"): r["Value"] for r in sheet(tmp_path, "Latest values")} == latest
    assert {(r["Item"], f"{r['Month']:%Y-%m}"): r["Value"] for r in sheet(tmp_path, "PPAC monthly")} == latest
    assert [(r["Item"], r["Old value"], r["New value"], r["Difference"]) for r in sheet(tmp_path, "Changes")] == [
        (e["item"], e["previous_value"], e["value"], e["difference"]) for e in all_entries if e["version"] > 1]


def test_every_value_row_has_a_link_and_a_real_date(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 5), modified=date(2026, 12, 15))
    day(21, Count("BIG AIR", NOVEMBER, 6), modified=date(2026, 12, 21))
    for name in ("Latest values", "Changes", "PPAC monthly", "Sources"):
        for row in sheet(tmp_path, name):
            assert row["Source link"] == "https://boats.example/sailed"
            assert isinstance(row["First seen (IST)"], datetime), name
    assert sheet(tmp_path, "Latest values")[0]["Source changed on"] == datetime(2026, 12, 21)


def test_text_from_a_source_is_never_a_formula(day, tmp_path):
    day(20, Count("=1+1", NOVEMBER, 5))
    book = openpyxl.load_workbook(io.BytesIO((tmp_path / "exports" / "boats" / "boats.xlsx").read_bytes()))
    [cell] = [c for row in book["Latest values"].iter_rows() for c in row if c.value == "=1+1"][:1]
    assert cell.data_type == "s"


def test_each_run_is_one_line_in_the_log(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    day(21, Count("BIG AIR", NOVEMBER, 5))
    day(22, Count("BIG AIR", NOVEMBER, 6))
    day(23, Count("BIG AIR", NOVEMBER, 6), fails="layout changed")
    assert [(r["Tables saved"], r["New values"], r["Changed values"], r["Result"]) for r in sheet(tmp_path, "Run log")] == [
        (1, 1, 0, "1 new, 0 changed"), (1, 0, 0, "Nothing changed"), (1, 0, 1, "0 new, 1 changed"),
        (0, 0, 0, "Failed: sailed 2026: RuntimeError: layout changed")]


def test_two_runs_soon_after_each_other_are_two_lines(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    summary = day(20, Count("BIG AIR", NOVEMBER, 5), minute=5)
    assert (summary.new, summary.changes) == (0, [])
    assert [r["Result"] for r in sheet(tmp_path, "Run log")] == ["1 new, 0 changed", "Nothing changed"]


# In a run of the collector


@pytest.fixture
def boats(monkeypatch):
    def fetch(dimension, year, keep):
        keep(b"original")
        return [Count("BIG AIR", NOVEMBER, 5)]

    mails = []
    monkeypatch.setitem(FEEDS, "boats", replace(BOATS, fetch=fetch))
    monkeypatch.setattr(notify, "send", mails.append)
    return mails


def test_a_run_makes_the_files_and_the_email_says_what_changed(tmp_path, boats):
    assert main(["--data-dir", str(tmp_path), "--feed", "boats"]) == 0
    assert entries(tmp_path)[0]["value"] == 5
    assert "Values: 1 new, 0 changed" in boats[0].get_content()


def test_files_that_cannot_be_made_do_not_cost_the_data(tmp_path, boats, monkeypatch, capsys):
    def full(root, feed):
        raise OSError("disk full")

    monkeypatch.setattr(collector, "export", full)
    assert main(["--data-dir", str(tmp_path), "--feed", "boats"]) == 5
    assert "JSON AND EXCEL NOT MADE: OSError: disk full" in capsys.readouterr().err
    assert "Values: FAILED" in boats[0].get_content()
    assert boats[0]["Subject"].startswith("Boats collector JSON AND EXCEL FAILED")
    assert list(tmp_path.glob("table/**/*.parquet"))


def test_a_feed_without_descriptions_makes_no_files(tmp_path, monkeypatch):
    def fetch(dimension, year, keep):
        keep(b"original")
        return [Count("BIG AIR", NOVEMBER, 5)]

    mails = []
    monkeypatch.setitem(FEEDS, "flights", replace(FLIGHTS, fetch=fetch))
    monkeypatch.setattr(notify, "send", mails.append)
    assert main(["--data-dir", str(tmp_path), "--feed", "flights"]) == 0
    assert not (tmp_path / "exports").exists()
    assert "Values:" not in mails[0].get_content()


# The copy on Hugging Face


@pytest.fixture
def hub(monkeypatch):
    fake = FakeHub()
    monkeypatch.setattr(hf_upload, "HfApi", lambda token: fake)
    return fake


JSON = "exports/boats/sailed/2026-27.json"
EXCEL = "exports/boats/boats.xlsx"


def test_both_files_are_uploaded_and_replaced_as_they_grow(day, tmp_path, hub):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    upload(tmp_path, DATASET, "boats")
    assert {JSON, EXCEL} <= hub.files.keys()
    day(21, Count("BIG AIR", NOVEMBER, 6))
    upload(tmp_path, DATASET, "boats")
    for name in (JSON, EXCEL):
        assert hub.files[name] == (tmp_path / name).read_bytes()


def test_another_feeds_files_are_left_to_that_feed(day, tmp_path, hub):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    other = tmp_path / "exports" / "cars" / "cars.xlsx"
    other.parent.mkdir()
    other.write_bytes(b"PK")
    upload(tmp_path, DATASET, "boats")
    assert "exports/cars/cars.xlsx" not in hub.files


def test_values_only_the_copy_has_are_never_overwritten(day, tmp_path, hub):
    """This PC may have lost its old files. The archive files still go up."""
    day(20, Count("BIG AIR", NOVEMBER, 5))
    upload(tmp_path, DATASET, "boats")
    held = json.loads(hub.files[JSON])
    older = json.dumps([{**held[0], "value": 4, "first_seen_at": "2026-12-01T20:00:00+05:30"}, *held]).encode()
    hub.change(JSON, older)
    day(21, Count("BIG AIR", NOVEMBER, 6))
    with pytest.raises(UploadError, match="has values this PC does not"):
        upload(tmp_path, DATASET, "boats")
    assert hub.files[JSON] == older
    assert any("boats-20261221" in name for name in hub.files)


# PPAC


def test_bina_is_one_refinery_under_both_names():
    assert PPAC.describe("crude_processed", "BORL-BINA") == Item("crude_processed", "BPCL-BINA", "BPCL", False)
    assert PPAC.describe("lng_imports_past", "LNG imports").dataset == "lng_imports"


@pytest.mark.parametrize("damaged", [b"{not json", b'["text"]', b"5"])
def test_a_damaged_file_in_the_copy_does_not_hold_back_the_archive(day, tmp_path, hub, damaged):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    upload(tmp_path, DATASET, "boats")
    hub.change(JSON, damaged)
    day(21, Count("BIG AIR", NOVEMBER, 6))
    with pytest.raises(UploadError, match="on Hugging Face is damaged"):
        upload(tmp_path, DATASET, "boats", wait=0)
    assert any("boats-20261221" in name for name in hub.files)
