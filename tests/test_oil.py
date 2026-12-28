"""Oil and gas on the dashboard: the collector's figures, without a link, file name or fingerprint."""

import json
from datetime import datetime

import pytest

from archive_maker import at, save
from fake_hub import FakeHub
from live_server import running
from openbb_vahan import cloud
from openbb_vahan.archive import ArchiveError
from openbb_vahan.client import IST
from openbb_vahan.cloud import CloudCopy
from openbb_vahan.dashboard import create_app
from openbb_vahan.oil import CREDIT, OilGas

NOW = datetime(2026, 12, 29, 9, 0, tzinfo=IST)
FINGERPRINT = "0f" * 32
TONNES = "thousand tonnes"


def entry(dataset, item, period, value, unit=TONNES, **more):
    """One value as the collector writes it, with the links and fingerprint that must stay with us."""
    return {
        "source": "PPAC", "dataset": dataset, "company": None, "item": item, "source_item": item, "is_total": False,
        "period_type": "month", "period": period, "financial_year": "2026-27", "value": value, "unit": unit,
        "status": "provisional", "first_seen_at": "2026-12-28T16:16:59+05:30", "known_at": "2026-12-28T16:16:59+05:30",
        "source_modified": "2026-12-07", "known_on_basis": "our download", "source_report": None,
        "older_date_in_file_name": None, "version": 1, "previous_value": None, "difference": None,
        "only_digits_differ": None, "source_url": "https://source.example/table", "raw_sha256": FINGERPRINT, **more,
    }


def put(root, source, *entries):
    files = {}
    for one in entries:
        files.setdefault(f"exports/{source}/{one['dataset']}/{one['financial_year']}.json", []).append(one)
    for name, held in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(held), encoding="utf-8")


def filed(dataset, period, value, unit="million tonnes", company="CPCL", kind="quarter", **more):
    return entry(dataset, more.pop("item", company), period, value, unit, company=company, period_type=kind,
                 known_on_basis="from filing date", **more)


@pytest.fixture
def oil(tmp_path):
    return OilGas(tmp_path)


def everything(oil):
    names = [(d["id"], unit) for d in oil.overview(NOW)["datasets"] for unit in d["units"]]
    return [oil.overview(NOW), oil.changes(), oil.companies(), *(oil.figures(*name) for name in names)]


def test_nothing_that_leads_to_a_source_is_sent(oil, tmp_path):
    put(tmp_path, "ppac", entry("fuel_use", "TOTAL", "2026-11", 19752, is_total=True),
        entry("fuel_use", "HSD", "2026-10", 8, version=2, previous_value=7, difference=1, only_digits_differ=False),
        *(entry("crude_processed", "CPCL-MANALI", f"2026-{m:02}", 900, company="CPCL") for m in (7, 8, 9)),
        *(entry("fuel_use", "Lubricants & Greases", f"2026-{m:02}", 300) for m in (7, 8, 9)))
    put(tmp_path, "companies", filed("crude_processed", "2026-07 to 2026-09", 2.7),
        filed("revenue", "2026-07 to 2026-09", 500.5, "crore rupees", "Veedol"))
    sent = everything(oil)
    assert sent[2]["results"] and sent[2]["beside_ppac"] and sent[2]["beside_fuel_use"] and sent[1]["rows"]
    text = json.dumps(sent)
    for hidden in ("http", "source.example", FINGERPRINT, "sha256", "url", "link", "file", "raw_"):
        assert hidden not in text.lower().replace("company filings", "").replace("filing date", ""), hidden


def test_the_credit_is_sent_with_the_data(oil, tmp_path):
    put(tmp_path, "ppac", entry("fuel_use", "HSD", "2026-11", 1))
    assert oil.overview(NOW)["credit"] == CREDIT == "Source: PPAC, company filings. Compiled by AsOfData."


def test_a_figure_is_sent_as_printed_with_the_day_we_first_saw_it(oil, tmp_path):
    put(tmp_path, "ppac", entry("lng_imports", "LNG imports", "2026-10", 2.2923131297, "million tonnes"))
    [row] = oil.figures("lng_imports", "million tonnes")["rows"]
    assert row == {
        "item": "LNG imports", "company": None, "is_total": False, "period_type": "month", "period": "2026-10",
        "financial_year": "2026-27", "value": 2.2923131297, "status": "provisional", "first_seen": "2026-12-28",
        "known_on": "2026-12-28", "known_from": "our download", "version": 1, "previous_value": None,
        "difference": None, "only_digits_differ": None,
    }


def test_only_the_latest_version_is_shown_whatever_the_order(oil, tmp_path):
    put(tmp_path, "ppac", entry("fuel_use", "HSD", "2026-10", 8, version=2, previous_value=7), entry("fuel_use", "HSD", "2026-10", 7))
    [row] = oil.figures("fuel_use", TONNES)["rows"]
    assert (row["value"], row["previous_value"]) == (8, 7)


def test_a_blank_stays_blank(oil, tmp_path):
    put(tmp_path, "ppac", entry("fuel_use", "TOTAL", "2026-11", None, is_total=True))
    assert oil.figures("fuel_use", TONNES)["rows"][0]["value"] is None
    assert oil.overview(NOW)["headlines"] == []


def test_a_date_taken_from_an_old_report_says_so(oil, tmp_path):
    put(tmp_path, "ppac", entry("fuel_use", "HSD", "2016-07", 0.2, "million tonnes (as printed)",
                                known_at="2022-12-06T12:27:01+05:30", known_on_basis="from file name"))
    [row] = oil.figures("fuel_use", "million tonnes (as printed)")["rows"]
    assert (row["first_seen"], row["known_on"], row["known_from"]) == ("2026-12-28", "2022-12-06", "PPAC's old monthly report")


def test_exact_units_come_before_those_with_fewer_digits(oil, tmp_path):
    put(tmp_path, "ppac", entry("fuel_use", "HSD", "2016-07", 0.2, "million tonnes (as printed)"), entry("fuel_use", "HSD", "2026-11", 8294))
    [dataset] = oil.overview(NOW)["datasets"]
    assert (dataset["id"], dataset["title"], dataset["units"]) == ("fuel_use", "Fuel used in India", [TONNES, "million tonnes (as printed)"])


def test_a_headline_is_the_latest_finished_month_against_last_year(oil, tmp_path):
    price = "US dollars a barrel"
    put(tmp_path, "ppac", entry("crude_price", "Indian basket", "2025-11", 50, price, financial_year="2025-26"),
        entry("crude_price", "Indian basket", "2026-11", 75, price), entry("crude_price", "Indian basket", "2026-12", 91.54, price))
    [headline] = oil.overview(NOW)["headlines"]
    assert (headline["period"], headline["value"], headline["unit"], headline["on_year"]) == ("2026-11", 75, price, 0.5)


def test_a_headline_without_last_year_has_no_growth(oil, tmp_path):
    put(tmp_path, "ppac", entry("crude_price", "Indian basket", "2026-11", 75, "US dollars a barrel"))
    assert oil.overview(NOW)["headlines"][0]["on_year"] is None


def test_a_company_is_added_up_from_its_refineries_not_from_ppacs_total(oil, tmp_path):
    put(tmp_path, "ppac", *(entry("crude_processed", name, "2026-11", value, company="BPCL") for name, value in
                            (("BPCL-BINA", 573), ("BPCL-KOCHI", 1524), ("BPCL-MUMBAI", 1123))),
        entry("crude_processed", "BPCL-TOTAL", "2026-11", 9999, is_total=True),
        entry("crude_processed", "BPCL-BINA", "2026-10", 1, company="BPCL"),
        entry("crude_processed", "NRL", "2026-11", None, company="NRL"))
    assert oil.overview(NOW)["crude_by_company"] == {
        "period": "2026-11", "unit": TONNES, "rows": [{"company": "BPCL", "value": 3220}]}


def test_changes_are_newest_first_without_those_of_fewer_digits(oil, tmp_path):
    def changed(item, day, digits=False):
        return entry("fuel_use", item, "2026-10", 8, version=2, previous_value=7, difference=1, only_digits_differ=digits,
                     known_at=f"2026-12-{day}T20:00:00+05:30")

    put(tmp_path, "ppac", changed("HSD", 20), changed("MS", 22), changed("ATF", 23, digits=True))
    answer = oil.changes()
    assert [(r["item"], r["title"], r["previous_value"], r["value"], r["difference"], r["unit"]) for r in answer["rows"]] == [
        ("MS", "Fuel used in India", 7, 8, 1, TONNES), ("HSD", "Fuel used in India", 7, 8, 1, TONNES)]
    assert answer["total"] == 2


def test_company_results_say_whether_the_quarters_add_up_and_need_review(oil, tmp_path):
    quarters = ["2025-04 to 2025-06", "2025-07 to 2025-09", "2025-10 to 2025-12", "2026-01 to 2026-03"]
    put(tmp_path, "companies", *(filed("net_profit", q, 10.5, "crore rupees", item="CPCL, group") for q in quarters),
        filed("net_profit", "2025-26", 42, "crore rupees", kind="financial year", item="CPCL, group", status="needs review"))
    year = next(r for r in oil.companies()["results"] if r["period"] == "2025-26")
    assert (year["company"], year["item"], year["measure"], year["value"], year["unit"], year["quarters_add_up"], year["status"]) == (
        "CPCL", "CPCL, group", "net profit", 42, "crore rupees", "yes", "needs review")
    assert year["known_from"] == "the company's filing"


def test_ppacs_figure_stands_beside_the_companys_own(oil, tmp_path):
    put(tmp_path, "ppac", *(entry("crude_processed", "CPCL-MANALI", f"2026-{m:02}", 900, company="CPCL") for m in (7, 8, 9)))
    put(tmp_path, "companies", filed("crude_processed", "2026-07 to 2026-09", 2.701))
    [row] = oil.companies()["beside_ppac"]
    assert (row["company"], row["period"], row["ppac"], row["own"], row["difference"], row["unit"]) == (
        "CPCL", "2026-07 to 2026-09", 2700, 2701, -1, TONNES)


def test_fuel_use_beside_a_small_company_is_labelled_all_india(oil, tmp_path):
    put(tmp_path, "ppac", *(entry("fuel_use", "Lubricants & Greases", f"2026-{m:02}", 300) for m in (7, 8, 9)))
    put(tmp_path, "companies", filed("revenue", "2026-07 to 2026-09", 500.5, "crore rupees", "Veedol"))
    [row] = oil.companies()["beside_fuel_use"]
    assert (row["company"], row["revenue"], row["net_profit"], row["product"], row["fuel_use"], row["fuel_use_is_for"]) == (
        "Veedol", 500.5, None, "Lubricants & Greases", 900, "All India")


def said(text, kind="promise", review="approved", **more):
    """One row made of a sentence, as the collector writes it."""
    promise = kind == "promise"
    return {
        "id": "row", "item": "row", "source": "CPCL" if promise else "PIB", "kind": kind,
        "companies": ["CPCL"] if promise else [], "topics": [] if promise else ["prices"], "said": text,
        "words_before": "Desalination line.", "document": "Annual report 2025-26" if promise else "LPG supply", "page": 152,
        "said_on": None if promise else "2026-12-24", "said_by": "CPCL" if promise else "Government",
        "due": "by May 2027" if promise else None, "due_by": "2027-05-31" if promise else None,
        "status": "not due yet" if promise else None, "what_happened": None, "review": review, "decided_at": None,
        "first_seen_at": "2026-12-29T02:16:59+05:30", "source_url": "https://source.example/report.pdf",
        "result_url": "https://source.example/result.pdf", "raw_sha256": FINGERPRINT, **more,
    }


def put_said(root, source, *rows):
    for kind, folder in (("promise", "promises"), ("statement", "government_statements")):
        path = root / "exports" / source / folder / "2026-27.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps([row for row in rows if row["kind"] == kind]), encoding="utf-8")


def test_an_approved_promise_is_shown_without_its_source(oil, tmp_path):
    put_said(tmp_path, "companies", said("It will be ready by May 2027."))
    assert oil.said()["promises"] == [{
        "companies": ["CPCL"], "topics": [], "said": "It will be ready by May 2027.", "words_before": "Desalination line.",
        "document": "Annual report 2025-26", "said_on": None, "said_by": "CPCL", "due": "by May 2027", "due_by": "2027-05-31",
        "status": "not due yet", "what_happened": None, "first_seen": "2026-12-29"}]


def test_what_the_government_said_and_promised_is_kept_apart(oil, tmp_path):
    put_said(tmp_path, "government", said("The price is Rs. 942.", "statement"), said("The government will act by May 2027."))
    shown = oil.said()
    assert [row["said"] for row in shown["statements"]] == ["The price is Rs. 942."]
    assert [row["said"] for row in shown["promises"]] == ["The government will act by May 2027."]


def test_the_newest_statement_and_the_nearest_due_day_come_first(oil, tmp_path):
    put_said(tmp_path, "government", said("old", "statement", said_on="2026-11-01"), said("new", "statement"))
    put_said(tmp_path, "companies", said("later", due_by="2028-05-31"), said("sooner"))
    shown = oil.said()
    assert [row["said"] for row in shown["statements"]] == ["new", "old"]
    assert [row["said"] for row in shown["promises"]] == ["sooner", "later"]


@pytest.mark.parametrize("review", ["draft", "rejected", "something new"])
def test_only_approved_sentences_are_sent(oil, tmp_path, review):
    put_said(tmp_path, "companies", said("not for the page", review=review))
    put_said(tmp_path, "government", said("not for the page", "statement", review=review))
    assert "not for the page" not in json.dumps([oil.said(), *everything(oil)])


def test_it_says_how_many_drafts_wait_for_a_person(oil, tmp_path):
    put_said(tmp_path, "companies", said("a", review="draft"), said("b"), said("c", review="rejected"))
    put_said(tmp_path, "government", said("d", "statement", review="draft"))
    assert oil.said()["waiting"] == 2


@pytest.mark.parametrize("address", ["https://a.example/x.pdf", "www.cpcl.co.in/investors", "cpcl.co.in", "help@cpcl.co.in"])
def test_a_web_address_inside_a_sentence_is_left_out(oil, tmp_path, address):
    put_said(tmp_path, "companies", said(f"See {address} for 28.5 km by May 2027.", what_happened=f"Done, {address}"))
    [row] = oil.said()["promises"]
    assert row["said"] == "See [address left out] for 28.5 km by May 2027."
    assert row["what_happened"] == "Done, [address left out]"


def test_damaged_sentences_are_reported(oil, tmp_path):
    put_said(tmp_path, "companies", said("x"))
    (tmp_path / "exports/companies/promises/2026-27.json").write_text('[{"said": "x"}]', encoding="utf-8")
    with pytest.raises(ArchiveError, match="damaged"):
        oil.said()


def test_new_files_show_without_a_restart(oil, tmp_path):
    put(tmp_path, "ppac", entry("fuel_use", "HSD", "2026-11", 1))
    assert oil.figures("fuel_use", TONNES)["rows"][0]["value"] == 1
    put(tmp_path, "ppac", entry("fuel_use", "HSD", "2026-11", 12345))
    assert oil.figures("fuel_use", TONNES)["rows"][0]["value"] == 12345


@pytest.mark.parametrize("name", [("nosuch", TONNES), ("fuel_use", "nosuch"), ("../captures", TONNES)])
def test_an_unknown_table_is_refused(oil, tmp_path, name):
    put(tmp_path, "ppac", entry("fuel_use", "HSD", "2026-11", 1))
    with pytest.raises(LookupError):
        oil.figures(*name)


@pytest.mark.parametrize("text", ["{", '[{"item": "HSD"}]', "[1]"])
def test_a_damaged_file_is_reported(oil, tmp_path, text):
    put(tmp_path, "ppac", entry("fuel_use", "HSD", "2026-11", 1))
    (tmp_path / "exports/ppac/fuel_use/2026-27.json").write_text(text, encoding="utf-8")
    with pytest.raises(ArchiveError, match="damaged"):
        oil.overview(NOW)


# The copy on Hugging Face


@pytest.fixture
def hub(monkeypatch, tmp_path):
    fake = FakeHub()
    monkeypatch.setattr(cloud, "HfApi", lambda token: fake)
    monkeypatch.setattr(cloud, "LOOK_AGAIN_SECONDS", 0)
    save(monkeypatch, tmp_path / "pc", at(13), {("maker", 2026): {"A": [1] * 12}})
    for path in (tmp_path / "pc" / "captures").rglob("*.json"):
        fake.change(path.relative_to(tmp_path / "pc").as_posix(), path.read_bytes())
    return fake


def publish(hub, root, *entries):
    put(root, "ppac", *entries)
    for path in (root / "exports").rglob("*.json"):
        hub.change(path.relative_to(root).as_posix(), path.read_bytes())


def test_it_reads_the_copy_on_hugging_face_and_takes_only_what_changed(hub, tmp_path):
    copy = CloudCopy("someone/archive", tmp_path / "copy")
    oil = OilGas(copy.folder, copy)
    assert oil.overview(NOW)["datasets"] == []
    publish(hub, tmp_path / "pc", entry("fuel_use", "HSD", "2026-11", 1), entry("gas_use", "Power: Total", "2026-10", 5))
    hub.change("exports/ppac/ppac.xlsx", b"not needed")
    assert oil.figures("fuel_use", TONNES)["rows"][0]["value"] == 1
    hub.downloads.clear()
    publish(hub, tmp_path / "pc", entry("fuel_use", "HSD", "2026-11", 2))
    assert oil.figures("fuel_use", TONNES)["rows"][0]["value"] == 2
    assert [name for name in hub.downloads if name.startswith("exports/")] == ["exports/ppac/fuel_use/2026-27.json"]


def test_a_file_that_did_not_arrive_intact_is_refused(hub, tmp_path):
    copy = CloudCopy("someone/archive", tmp_path / "copy")
    publish(hub, tmp_path / "pc", entry("fuel_use", "HSD", "2026-11", 1))
    hub.served = lambda path, content: b"[]" if path.startswith("exports/") else content
    with pytest.raises(ArchiveError, match="intact"):
        OilGas(copy.folder, copy).overview(NOW)


# The page


@pytest.fixture
def site(monkeypatch, tmp_path):
    save(monkeypatch, tmp_path, at(13), {("maker", 2026): {"A": [1] * 12}})
    put(tmp_path, "ppac", entry("fuel_use", "TOTAL", "2026-10", 19752, is_total=True))
    with running(create_app(tmp_path)) as get:
        yield get


def test_the_server_answers_each_part_of_the_page(site):
    assert site("/api/oil").json()["datasets"][0]["id"] == "fuel_use"
    assert site("/api/oil/figures", params={"dataset": "fuel_use", "unit": TONNES}).json()["rows"][0]["value"] == 19752
    assert site("/api/oil/changes").json()["rows"] == []
    assert site("/api/oil/companies").json()["results"] == []
    assert site("/api/oil/said").json() == {"promises": [], "statements": [], "waiting": 0}
    assert site("/api/oil/figures", params={"dataset": "nosuch", "unit": TONNES}).status_code == 404


def test_oil_and_gas_has_a_tab(site):
    tabs = site("/").text.split('<nav id="tabs"')[1].split("</nav>")[0]
    assert 'href="oil/"' in tabs
    assert "<title>AsOfData · Oil and gas</title>" in site("/oil/").text


def test_the_page_has_the_credit_and_no_address_of_a_source(site):
    page = site("/oil/").text
    assert CREDIT in page
    for text in (page, site("/oil/app.js").text, site("/oil/figures.js").text):
        assert "http" not in text and "ppac.gov" not in text


def test_a_problem_is_reported_without_a_file_name(site, tmp_path, capsys):
    (tmp_path / "exports/ppac/fuel_use/2026-27.json").write_text("{", encoding="utf-8")
    reply = site("/api/oil")
    assert reply.status_code == 500
    assert reply.json()["detail"] == "the oil and gas figures could not be read; the dashboard's own window says why"
    assert "2026-27.json of fuel_use is damaged" in capsys.readouterr().err
