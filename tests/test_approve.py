"""From a draft to an approved row: only a person's decision makes one count."""

import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import count

import openpyxl
import pytest

from openbb_vahan import approve, collector
from openbb_vahan.client import IST
from openbb_vahan.collector import collect
from openbb_vahan.exports import export
from openbb_vahan.feed import Count, Draft, Reading, Recovered
from openbb_vahan.feeds import FEEDS
from openbb_vahan.hf_upload import _loses_values
from openbb_vahan.record_index import update

SAID = "Government has paid to the OMCs a compensation of Rs. 22,000 crore."
STATEMENT = Draft("statement", SAID, about="Before it.", said_on=date(2026, 12, 24), said_by="Government", document="LPG SUPPLY",
                  topics=["compensation"], companies=["public sector oil marketing companies"])
LATE = Draft("promise", "=The anticipated completion will be end of September 2026.", about="A pipeline of 22 km.", said_by="CPCL",
             document="Annual report 2025-26", page=152, companies=["CPCL"], due="end of September 2026", due_by=date(2026, 9, 30))
AHEAD = replace(LATE, said="The anticipated completion will be end of May 2028.", due="end of May 2028", due_by=date(2028, 5, 31))
SHEET = {"promise": "Promises", "statement": "Government statements", "figure": "Scanned figures"}


@pytest.fixture
def archive(tmp_path, monkeypatch):
    """Two documents that were collected on 28 December 2026."""

    seconds = count()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 28, 20, tzinfo=IST) + timedelta(seconds=next(seconds))

    monkeypatch.setattr(collector, "datetime", Clock)
    monkeypatch.setattr(approve, "datetime", Clock)
    for name, table, drafts in (("government", ("PIB release", 11), [STATEMENT]),
                                ("companies", ("CPCL yearly report", 20251), [LATE, AHEAD])):
        def fetch(dimension, year, keep, drafts=drafts):
            keep(repr(drafts).encode())
            return Reading([], drafts=drafts, address=f"https://example.com/{year}")
        collect(tmp_path, replace(FEEDS[name], fetch=fetch), [table], attempts=1)
    update(tmp_path)
    return tmp_path


def rows(root, kind):
    export(root, FEEDS["ppac"])
    book = openpyxl.load_workbook(root / "exports" / "ppac" / "ppac.xlsx")
    head, *lines = book[SHEET[kind]].iter_rows(values_only=True)
    return [dict(zip(head, line, strict=True)) for line in lines]


def decide(root, kind, **filled):
    """Fill in the first row of a sheet of the review file, as a person does, and hand it in."""
    approve.main(["--data-dir", str(root)])
    path = root / "review" / "to-approve.xlsx"
    book = openpyxl.load_workbook(path)
    sheet = book[SHEET[kind]]
    head = [cell.value for cell in sheet[1]]
    for name, value in filled.items():
        sheet.cell(2, head.index(name.replace("_", " ")) + 1, value)
    book.save(path)
    return approve.main(["--data-dir", str(root)])


def waiting(root, kind):
    book = openpyxl.load_workbook(root / "review" / "to-approve.xlsx")
    head, *lines = book[SHEET[kind]].iter_rows(values_only=True)
    return [dict(zip(head, line, strict=True)) for line in lines]


def test_a_new_row_is_a_draft_with_the_exact_words_and_its_source(archive):
    [row] = rows(archive, "statement")
    assert (row["Review"], row["What was said"], row["Said on"], row["Companies"], row["Topics"], row["Source link"]) == (
        "draft", SAID, datetime(2026, 12, 24), "public sector oil marketing companies", "compensation", "https://example.com/11")


def test_a_promise_that_is_not_due_says_so_and_one_that_is_due_is_blank(archive):
    """Whether it was kept is for a person to say."""
    late, ahead = rows(archive, "promise")
    assert (late["Due by"], late["Status"], late["What happened"], late["Page"]) == (datetime(2026, 9, 30), None, None, 152)
    assert ahead["Status"] == "not due yet"
    assert late["Words before it"] == "A pipeline of 22 km."


def test_words_from_a_document_are_never_a_formula(archive):
    rows(archive, "promise")
    approve.main(["--data-dir", str(archive)])
    for path in (archive / "exports" / "ppac" / "ppac.xlsx", archive / "review" / "to-approve.xlsx"):
        cells = [cell for line in openpyxl.load_workbook(path)["Promises"].iter_rows(min_row=2) for cell in line]
        assert any(str(cell.value).startswith("=The") for cell in cells)
        assert not any(cell.data_type == "f" for cell in cells)


def test_an_approved_row_is_final(archive, capsys):
    assert decide(archive, "statement", Decision="approve", Companies="IOCL; BPCL; HPCL") == 0
    assert "1 decision saved" in capsys.readouterr().out
    [row] = rows(archive, "statement")
    assert (row["Review"], row["Companies"]) == ("approved", "IOCL; BPCL; HPCL")
    assert waiting(archive, "statement") == []


def test_a_rejected_row_leaves_the_sheet_and_stays_in_the_json(archive):
    decide(archive, "statement", Decision="reject")
    assert rows(archive, "statement") == []
    export(archive, FEEDS["government"])
    [entry] = json.loads((archive / "exports/government/government_statements/2026-27.json").read_text(encoding="utf-8"))
    assert (entry["review"], entry["said"]) == ("rejected", SAID)


def test_the_result_of_a_promise_has_its_own_link(archive):
    decide(archive, "promise", Decision="approve", Status="date moved", What_happened="Now due in March 2027.",
           Link_to_the_result="https://example.com/later")
    row = rows(archive, "promise")[0]
    assert (row["Review"], row["Status"], row["What happened"], row["Link to the result"]) == (
        "approved", "date moved", "Now due in March 2027.", "https://example.com/later")


@pytest.mark.parametrize(("filled", "problem"), [
    ({"Decision": "maybe"}, "approve or reject"),
    ({"Decision": "approve", "Status": "done"}, "met, below target, date moved or not due yet"),
    ({"Decision": "approve", "Status": "met"}, "what happened"),
    ({"Decision": "approve", "Status": "met", "What_happened": "Ready.", "Link_to_the_result": "see mail"}, "link"),
    ({"Decision": "approve", "Status": "not due yet"}, "was due"),
])
def test_a_decision_that_is_not_clear_stays_in_the_file_with_the_reason(archive, filled, problem):
    assert decide(archive, "promise", **filled) == 1
    row = waiting(archive, "promise")[0]
    assert problem in row["Problem"]
    assert row["Decision"] == filled["Decision"]
    assert rows(archive, "promise")[0]["Review"] == "draft"


def test_an_approved_promise_comes_back_when_it_is_due(archive, monkeypatch):
    decide(archive, "promise", Decision="reject")
    decide(archive, "promise", Decision="approve")
    assert waiting(archive, "promise") == []

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2028, 6, 1, 20, tzinfo=IST)

    monkeypatch.setattr(approve, "datetime", Later)
    approve.main(["--data-dir", str(archive)])
    assert [row["What was said"] for row in waiting(archive, "promise")] == [AHEAD.said]


def test_the_last_decision_counts_and_every_one_is_kept(archive, monkeypatch):
    decide(archive, "statement", Decision="reject")
    [first] = [json.loads(p.read_text(encoding="utf-8")) for p in archive.glob("captures/*/government-*decision*.json")]
    approve.save(archive, [{**first["decision"], "review": "approved"}])
    assert rows(archive, "statement")[0]["Review"] == "approved"
    assert len(list(archive.glob("captures/*/government-*decision*.json"))) == 2


def test_a_decision_does_not_look_like_a_loss_to_the_upload(archive):
    path = archive / "exports/government/government_statements/2026-27.json"
    export(archive, FEEDS["government"])
    before = path.read_bytes()
    decide(archive, "statement", Decision="approve")
    export(archive, FEEDS["government"])
    assert path.read_bytes() != before
    assert not _loses_values(before, path.read_bytes())
    assert _loses_values(before, b"[]")


def test_a_file_that_is_open_in_excel_is_not_lost(archive, monkeypatch, capsys):
    def busy(path, content):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(approve, "replace_file", busy)
    assert approve.main(["--data-dir", str(archive)]) == 1
    assert "close" in capsys.readouterr().err.lower()


# Figures from scanned pages


@pytest.fixture
def scans(archive):
    """Two scanned figures of one filing that nothing else backs."""
    def fetch(dimension, year, keep):
        keep(b"%PDF scan")
        return Reading([Count(f"{measure}: CPCL, group", date(2025, 7, 1), value, unit="crore rupees", frequency="Q")
                        for measure, value in (("revenue", Decimal("1234.56")), ("net_profit", Decimal("78.9")))],
                       address="https://example.com/q2.pdf", from_scans=["revenue: CPCL, group", "net_profit: CPCL, group"],
                       recovered=Recovered(datetime(2025, 10, 27, tzinfo=IST), date(2025, 9, 1), basis="filing date"))
    collect(archive, replace(FEEDS["companies"], fetch=fetch), [("CPCL", 2025071234)], attempts=1)
    update(archive)
    return archive


def figure(root, measure):
    export(root, FEEDS["companies"])
    [entry] = json.loads((root / f"exports/companies/{measure}/2025-26.json").read_text(encoding="utf-8"))
    return entry


def test_scanned_figures_wait_in_the_review_file_with_their_filing(scans):
    approve.main(["--data-dir", str(scans)])
    assert {(row["Measure"], row["Item"], row["Period"], row["Value"], row["Unit"], row["Source link"])
            for row in waiting(scans, "figure")} == {
        ("revenue", "CPCL, group", "2025-07 to 2025-09", 1234.56, "crore rupees", "https://example.com/q2.pdf"),
        ("net profit", "CPCL, group", "2025-07 to 2025-09", 78.9, "crore rupees", "https://example.com/q2.pdf")}


def test_only_the_figure_a_person_checked_says_so(scans, capsys):
    decide(scans, "figure", Decision="approve")
    assert "1 decision saved" in capsys.readouterr().out
    [left] = waiting(scans, "figure")
    checked, other = ("revenue", "net_profit") if left["Measure"] == "net profit" else ("net_profit", "revenue")
    assert (figure(scans, checked)["status"], figure(scans, other)["status"]) == ("checked against the filing", "needs review")
    assert _loses_values((scans / f"exports/companies/{checked}/2025-26.json").read_bytes(), b"[]")


def test_a_check_is_kept_with_its_day_who_did_it_and_the_filing(scans):
    decide(scans, "figure", Decision="approve")
    [record] = [json.loads(p.read_text(encoding="utf-8")) for p in scans.glob("captures/*/government-*decision*.json")]
    [checked] = record["decision"]["checked"]
    assert record["known_at"].startswith("2026-12-28")
    assert record["decision"]["by"] == "a person"
    assert checked["raw_sha256"] == figure(scans, checked["dataset"])["raw_sha256"]


def test_a_check_is_of_one_number_and_not_of_the_next(scans):
    """If a later scan gives another number, that one needs a check of its own."""
    held = figure(scans, "revenue")
    approve.save_checks(scans, [{**held, "value": 1234.57}], by="a person")
    assert figure(scans, "revenue")["status"] == "needs review"


def test_a_figure_cannot_be_rejected_here(scans):
    assert decide(scans, "figure", Decision="reject") == 1
    [problem] = [row["Problem"] for row in waiting(scans, "figure") if row["Decision"]]
    assert "cannot be corrected here" in problem
    assert figure(scans, "revenue")["status"] == "needs review"


def test_a_review_file_from_before_figures_were_in_it_still_works(scans):
    approve.main(["--data-dir", str(scans)])
    path = scans / "review" / "to-approve.xlsx"
    book = openpyxl.load_workbook(path)
    del book["Scanned figures"]
    book.save(path)
    assert approve.main(["--data-dir", str(scans)]) == 0
    assert len(waiting(scans, "figure")) == 2
