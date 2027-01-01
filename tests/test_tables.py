"""A feed of many tables in the Workbench, such as PPAC's, without a link, file name or fingerprint."""

import json
from dataclasses import replace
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
from openbb_vahan.feeds import FEEDS
from openbb_vahan.tables import Tables

NOW = datetime(2026, 12, 29, 9, 0, tzinfo=IST)
PPAC = FEEDS["ppac"]
CREDIT = PPAC.page["credit"]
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
    (tmp_path / "captures").mkdir()
    return Tables(tmp_path, PPAC)


def everything(oil):
    names = [(d["id"], unit) for d in oil.overview(NOW)["datasets"] for unit in d["units"]]
    return [oil.overview(NOW), oil.changes(NOW), oil.companies(NOW), *(oil.figures(*name, NOW) for name in names)]


def test_nothing_that_leads_to_a_source_is_sent(oil, tmp_path):
    put(tmp_path, "ppac", entry("fuel_use", "TOTAL", "2026-11", 19752, is_total=True),
        entry("fuel_use", "HSD", "2026-10", 8, version=2, previous_value=7, difference=1, only_digits_differ=False),
        *(entry("crude_processed", "CPCL-MANALI", f"2026-{m:02}", 900, company="CPCL") for m in (7, 8, 9)),
        *(entry("fuel_use", "Lubricants & Greases", f"2026-{m:02}", 300) for m in (7, 8, 9)))
    put(tmp_path, "companies", filed("crude_processed", "2026-07 to 2026-09", 2.7),
        filed("revenue", "2026-07 to 2026-09", 500.5, "crore rupees", "Veedol"))
    sent = everything(oil)
    assert sent[2]["results"] and sent[2]["beside_official"] and sent[2]["beside_fuel_use"] and sent[1]["rows"]
    text = json.dumps(sent)
    for hidden in ("http", "source.example", FINGERPRINT, "sha256", "url", "link", "file", "raw_"):
        assert hidden not in text.lower().replace("company filings", "").replace("filing date", ""), hidden


def test_a_figure_is_sent_as_printed_with_the_day_we_first_saw_it(oil, tmp_path):
    put(tmp_path, "ppac", entry("lng_imports", "LNG imports", "2026-10", 2.2923131297, "million tonnes"))
    [row] = oil.figures("lng_imports", "million tonnes", NOW)["rows"]
    assert row == {
        "item": "LNG imports", "company": None, "is_total": False, "period_type": "month", "period": "2026-10",
        "financial_year": "2026-27", "value": 2.2923131297, "status": "provisional", "first_seen": "2026-12-28",
        "known_on": "2026-12-28", "known_from": "our download", "version": 1, "previous_value": None,
        "difference": None, "only_digits_differ": None,
    }


def test_only_the_latest_version_is_shown_whatever_the_order(oil, tmp_path):
    put(tmp_path, "ppac", entry("fuel_use", "HSD", "2026-10", 8, version=2, previous_value=7), entry("fuel_use", "HSD", "2026-10", 7))
    [row] = oil.figures("fuel_use", TONNES, NOW)["rows"]
    assert (row["value"], row["previous_value"]) == (8, 7)


def test_a_blank_stays_blank(oil, tmp_path):
    put(tmp_path, "ppac", entry("fuel_use", "TOTAL", "2026-11", None, is_total=True))
    assert oil.figures("fuel_use", TONNES, NOW)["rows"][0]["value"] is None
    assert oil.overview(NOW)["headlines"] == []


def test_a_date_taken_from_an_old_report_says_so(oil, tmp_path):
    put(tmp_path, "ppac", entry("fuel_use", "HSD", "2016-07", 0.2, "million tonnes (as printed)",
                                known_at="2022-12-06T12:27:01+05:30", known_on_basis="from file name"))
    [row] = oil.figures("fuel_use", "million tonnes (as printed)", NOW)["rows"]
    assert (row["first_seen"], row["known_on"], row["known_from"]) == ("2026-12-28", "2022-12-06", "an old report of the source")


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
    by_company = oil.figures("crude_processed", TONNES, NOW)["by_company"]
    assert by_company["months"]["2026-11"] == [{"company": "BPCL", "value": 3220}]
    assert "refineries" in by_company["note"]


def test_a_table_is_added_up_by_company_only_if_the_feed_says_it_may(oil, tmp_path):
    put(tmp_path, "ppac", entry("crude_produced", "ONGC: Crude oil", "2026-11", 1, company="ONGC"))
    assert oil.figures("crude_produced", TONNES, NOW)["by_company"] is None


def test_changes_are_newest_first_without_those_of_fewer_digits(oil, tmp_path):
    def changed(item, day, digits=False):
        return entry("fuel_use", item, "2026-10", 8, version=2, previous_value=7, difference=1, only_digits_differ=digits,
                     known_at=f"2026-12-{day}T20:00:00+05:30")

    put(tmp_path, "ppac", changed("HSD", 20), changed("MS", 22), changed("ATF", 23, digits=True))
    answer = oil.changes(NOW)
    assert [(r["item"], r["title"], r["previous_value"], r["value"], r["difference"], r["unit"]) for r in answer["rows"]] == [
        ("MS", "Fuel used in India", 7, 8, 1, TONNES), ("HSD", "Fuel used in India", 7, 8, 1, TONNES)]
    assert answer["total"] == 2


def test_company_results_say_whether_the_quarters_add_up_and_need_review(oil, tmp_path):
    quarters = ["2025-04 to 2025-06", "2025-07 to 2025-09", "2025-10 to 2025-12", "2026-01 to 2026-03"]
    put(tmp_path, "companies", *(filed("net_profit", q, 10.5, "crore rupees", item="CPCL, group") for q in quarters),
        filed("net_profit", "2025-26", 42, "crore rupees", kind="financial year", item="CPCL, group", status="needs review"))
    year = next(r for r in oil.companies(NOW)["results"] if r["period"] == "2025-26")
    assert (year["company"], year["item"], year["measure"], year["value"], year["unit"], year["quarters_add_up"], year["status"]) == (
        "CPCL", "CPCL, group", "net profit", 42, "crore rupees", "yes", "needs review")
    assert year["known_from"] == "the company's filing"


def test_it_says_what_a_collection_brought(oil, tmp_path):
    before, now = "2026-12-27T20:00:00+05:30", "2026-12-28T16:16:59+05:30"
    old = entry("fuel_use", "MS", "2026-09", 5, first_seen_at=before, known_at=before)
    put(tmp_path, "ppac", old, entry("fuel_use", "MS", "2026-09", 6, version=2, previous_value=5, difference=1), entry("fuel_use", "MS", "2026-10", 7),
        entry("fuel_use", "HSD", "2026-09", 8.1, version=2, previous_value=8.12, difference=-0.02, only_digits_differ=True))
    moved = oil.figures("fuel_use", TONNES, NOW, since=datetime.fromisoformat(before))["moved"]
    assert [(row["item"], row["period"], row["version"], row["difference"]) for row in moved] == [("MS", "2026-10", 1, None), ("MS", "2026-09", 2, 1)]
    assert oil.figures("fuel_use", TONNES, NOW)["moved"] is None
    with pytest.raises(ValueError, match="time zone"):
        oil.figures("fuel_use", TONNES, NOW, since=datetime(2026, 12, 27))
    assert oil.figures("fuel_use", TONNES, NOW, since=datetime.fromisoformat(now))["moved"] == []


def test_ppacs_figure_stands_beside_the_companys_own(oil, tmp_path):
    put(tmp_path, "ppac", *(entry("crude_processed", "CPCL-MANALI", f"2026-{m:02}", 900, company="CPCL") for m in (7, 8, 9)))
    put(tmp_path, "companies", filed("crude_processed", "2026-07 to 2026-09", 2.701))
    [row] = oil.companies(NOW)["beside_official"]
    assert (row["company"], row["period"], row["official"], row["own"], row["difference"], row["unit"]) == (
        "CPCL", "2026-07 to 2026-09", 2700, 2701, -1, TONNES)


def test_fuel_use_beside_a_small_company_is_labelled_all_india(oil, tmp_path):
    put(tmp_path, "ppac", *(entry("fuel_use", "Lubricants & Greases", f"2026-{m:02}", 300) for m in (7, 8, 9)))
    put(tmp_path, "companies", filed("revenue", "2026-07 to 2026-09", 500.5, "crore rupees", "Veedol"))
    [row] = oil.companies(NOW)["beside_fuel_use"]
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
    assert oil.said(NOW)["promises"] == [{
        "companies": ["CPCL"], "topics": [], "said": "It will be ready by May 2027.", "words_before": "Desalination line.",
        "document": "Annual report 2025-26", "said_on": None, "said_by": "CPCL", "due": "by May 2027", "due_by": "2027-05-31",
        "status": "not due yet", "what_happened": None, "first_seen": "2026-12-29"}]


def test_what_the_government_said_and_promised_is_kept_apart(oil, tmp_path):
    put_said(tmp_path, "government", said("The price is Rs. 942.", "statement"), said("The government will act by May 2027."))
    shown = oil.said(NOW)
    assert [row["said"] for row in shown["statements"]] == ["The price is Rs. 942."]
    assert [row["said"] for row in shown["promises"]] == ["The government will act by May 2027."]


def test_the_newest_statement_and_the_nearest_due_day_come_first(oil, tmp_path):
    put_said(tmp_path, "government", said("old", "statement", said_on="2026-11-01"), said("new", "statement"))
    put_said(tmp_path, "companies", said("later", due_by="2028-05-31"), said("sooner"))
    shown = oil.said(NOW)
    assert [row["said"] for row in shown["statements"]] == ["new", "old"]
    assert [row["said"] for row in shown["promises"]] == ["sooner", "later"]


@pytest.mark.parametrize("review", ["draft", "rejected", "something new"])
def test_only_approved_sentences_are_sent(oil, tmp_path, review):
    put_said(tmp_path, "companies", said("not for the page", review=review))
    put_said(tmp_path, "government", said("not for the page", "statement", review=review))
    assert "not for the page" not in json.dumps([oil.said(NOW), *everything(oil)])


def test_it_says_how_many_drafts_wait_for_a_person(oil, tmp_path):
    put_said(tmp_path, "companies", said("a", review="draft"), said("b"), said("c", review="rejected"))
    put_said(tmp_path, "government", said("d", "statement", review="draft"))
    assert oil.said(NOW)["waiting"] == 2


@pytest.mark.parametrize("address", ["https://a.example/x.pdf", "www.cpcl.co.in/investors", "cpcl.co.in", "help@cpcl.co.in"])
def test_a_web_address_inside_a_sentence_is_left_out(oil, tmp_path, address):
    put_said(tmp_path, "companies", said(f"See {address} for 28.5 km by May 2027.", what_happened=f"Done, {address}"))
    [row] = oil.said(NOW)["promises"]
    assert row["said"] == "See [address left out] for 28.5 km by May 2027."
    assert row["what_happened"] == "Done, [address left out]"


def test_damaged_sentences_are_reported(oil, tmp_path):
    put_said(tmp_path, "companies", said("x"))
    (tmp_path / "exports/companies/promises/2026-27.json").write_text('[{"said": "x"}]', encoding="utf-8")
    with pytest.raises(ArchiveError, match="damaged"):
        oil.said(NOW)


def test_new_files_show_without_a_restart(oil, tmp_path):
    put(tmp_path, "ppac", entry("fuel_use", "HSD", "2026-11", 1))
    assert oil.figures("fuel_use", TONNES, NOW)["rows"][0]["value"] == 1
    put(tmp_path, "ppac", entry("fuel_use", "HSD", "2026-11", 12345))
    assert oil.figures("fuel_use", TONNES, NOW)["rows"][0]["value"] == 12345


@pytest.mark.parametrize("name", [("nosuch", TONNES), ("fuel_use", "nosuch"), ("../captures", TONNES)])
def test_an_unknown_table_is_refused(oil, tmp_path, name):
    put(tmp_path, "ppac", entry("fuel_use", "HSD", "2026-11", 1))
    with pytest.raises(LookupError):
        oil.figures(*name, NOW)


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
    oil = Tables(copy.folder, PPAC, copy)
    assert oil.overview(NOW)["datasets"] == []
    publish(hub, tmp_path / "pc", entry("fuel_use", "HSD", "2026-11", 1), entry("gas_use", "Power: Total", "2026-10", 5))
    hub.change("exports/ppac/ppac.xlsx", b"not needed")
    assert oil.figures("fuel_use", TONNES, NOW)["rows"][0]["value"] == 1
    hub.downloads.clear()
    publish(hub, tmp_path / "pc", entry("fuel_use", "HSD", "2026-11", 2))
    assert oil.figures("fuel_use", TONNES, NOW)["rows"][0]["value"] == 2
    assert [name for name in hub.downloads if name.startswith("exports/")] == ["exports/ppac/fuel_use/2026-27.json"]


def test_a_file_that_did_not_arrive_intact_is_refused(hub, tmp_path):
    copy = CloudCopy("someone/archive", tmp_path / "copy")
    publish(hub, tmp_path / "pc", entry("fuel_use", "HSD", "2026-11", 1))
    hub.served = lambda path, content: b"[]" if path.startswith("exports/") else content
    with pytest.raises(ArchiveError, match="intact"):
        Tables(copy.folder, PPAC, copy).overview(NOW)


# The page


@pytest.fixture
def site(monkeypatch, tmp_path):
    save(monkeypatch, tmp_path, at(13), {("maker", 2026): {"A": [1] * 12}})
    put(tmp_path, "ppac", entry("fuel_use", "TOTAL", "2026-10", 19752, is_total=True))
    with running(create_app(tmp_path)) as get:
        yield get


def ask(site, path, **params):
    return site(f"/api/{path}", params={"feed": "ppac", **params})


def test_the_server_answers_each_part_of_the_workbench(site):
    assert ask(site, "tables").json()["datasets"][0]["id"] == "fuel_use"
    assert ask(site, "figures", dataset="fuel_use", unit=TONNES).json()["rows"][0]["value"] == 19752
    assert ask(site, "figures", dataset="fuel_use", unit=TONNES, since="2026-12-01T00:00:00+05:30").json()["moved"][0]["value"] == 19752
    assert ask(site, "changes").json()["rows"] == []
    assert ask(site, "companies").json()["results"] == []
    assert ask(site, "said").json() == {"promises": [], "statements": [], "waiting": 0}
    assert ask(site, "figures", dataset="nosuch", unit=TONNES).status_code == 404


def test_a_question_for_another_kind_of_feed_gets_a_clear_answer(site):
    for reply in (ask(site, "overview"), site("/api/tables", params={"feed": "vahan"})):
        assert reply.status_code == 404
        assert "does not have this view" in reply.json()["detail"]


def test_the_feed_list_has_the_credit_and_no_address_of_a_source(site):
    feeds = {feed["id"]: feed for feed in site("/api/feeds").json()}
    assert feeds["ppac"]["credit"] == CREDIT
    assert {name: feed["said"] for name, feed in feeds.items()} == {"vahan": False, "companies": False, "government": False, "ppac": True, "sec": False}
    for name in ("ppac", "companies", "government"):
        assert "http" not in json.dumps(feeds[name]) and "ppac.gov" not in json.dumps(feeds[name])


def test_a_problem_is_reported_without_a_file_name(site, tmp_path, capsys):
    record(tmp_path, "ppac", at(28), "fuel_use", 2026)
    (tmp_path / "exports/ppac/fuel_use/2026-27.json").write_text("{", encoding="utf-8")
    reply = ask(site, "tables")
    assert reply.status_code == 500
    assert reply.json()["detail"] == "Oil and gas (PPAC) could not be read; the dashboard's own window says why"
    assert "2026-27.json of fuel_use is damaged" in capsys.readouterr().err
    feeds = {feed["id"]: feed for feed in site("/api/feeds").json()}
    assert feeds["ppac"]["problem"] == reply.json()["detail"]
    assert feeds["vahan"]["problem"] is None


# Replay


def test_replay_shows_the_value_known_then(oil, tmp_path):
    put(tmp_path, "ppac", entry("fuel_use", "HSD", "2026-10", 7),
        entry("fuel_use", "HSD", "2026-10", 8, version=2, previous_value=7, difference=1, only_digits_differ=False,
              known_at="2026-12-29T08:00:00+05:30"))
    before = datetime(2026, 12, 28, 20, tzinfo=IST)
    assert oil.figures("fuel_use", TONNES, before)["rows"][0]["value"] == 7
    assert oil.figures("fuel_use", TONNES, NOW)["rows"][0]["value"] == 8
    assert (oil.changes(before)["total"], oil.changes(NOW)["total"]) == (0, 1)


def test_nothing_is_shown_before_it_was_known(oil, tmp_path):
    put(tmp_path, "ppac", entry("fuel_use", "HSD", "2026-10", 7))
    put(tmp_path, "companies", filed("revenue", "2026-07 to 2026-09", 5, "crore rupees"))
    early = datetime(2026, 12, 1, tzinfo=IST)
    assert oil.overview(early)["datasets"] == []
    assert oil.companies(early)["results"] == []


def test_a_time_without_a_zone_is_refused(oil):
    with pytest.raises(ValueError, match="time zone"):
        oil.overview(datetime(2026, 12, 29))


# What the Workbench shows of a table


def test_the_changes_of_one_table_can_be_asked_for(oil, tmp_path):
    changed = {"version": 2, "previous_value": 1, "difference": 1, "only_digits_differ": False}
    put(tmp_path, "ppac", entry("fuel_use", "HSD", "2026-10", 2, **changed), entry("lpg_use", "LPG", "2026-10", 2, **changed))
    assert oil.changes(NOW)["total"] == 2
    assert [row["item"] for row in oil.changes(NOW, "lpg_use")["rows"]] == ["LPG"]


def test_the_export_has_every_latest_figure_with_when_it_was_known(oil, tmp_path):
    put(tmp_path, "ppac", entry("fuel_use", "HSD", "2026-10", 7), entry("fuel_use", "HSD", "2026-10", 8.25, version=2, previous_value=7))
    head, row = oil.export(NOW).splitlines()
    assert head == "table,item,company,period_type,period,value,unit,status,known_on,first_seen,known_from,source"
    assert row == f'Fuel used in India,HSD,,month,2026-10,8.25,{TONNES},provisional,2026-12-28,2026-12-28,our download,"{CREDIT}"'


# Its place in the list of feeds


def record(root, feed, when, dimension, year, error=None):
    folder = root / "captures" / f"{when:%Y-%m-%d}"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{feed}-{dimension}-{when:%H%M%S}"
    (folder / f"{name}.json").write_text(json.dumps({
        "snapshot_id": name, "source": feed, "dimension": dimension, "year": year, "known_at": when.isoformat(),
        "sha256": None if error else FINGERPRINT, "error": error}), encoding="utf-8")


def test_status_says_what_the_feed_holds(oil, tmp_path):
    record(tmp_path, "ppac", at(28), "fuel_use", 2026)
    put(tmp_path, "ppac", entry("fuel_use", "HSD", "2016-07", 1), entry("crude_processed", "CPCL-MANALI", "2026-11", 1, company="CPCL"),
        entry("crude_processed", "HMEL", "2026-10", 1, company="HMEL"), entry("crude_price", "Indian basket", "2026-12", 91))
    status = oil.status(NOW)
    assert (status["collections"], status["latest"]) == (1, at(28).isoformat())
    assert (status["first_month"], status["last_month"]) == ("2016-07", "2026-11")  # December is not over
    assert status["companies"] == [{"symbol": "CHENNPETRO", "name": "Chennai Petroleum Corporation Limited"}]


def test_a_quarter_counts_until_its_last_month(tmp_path, oil):
    record(tmp_path, "companies", at(28), "CPCL", 2026)
    put(tmp_path, "companies", filed("revenue", "2026-04 to 2026-06", 5), filed("revenue", "2025-26", 5, kind="financial year"))
    status = Tables(tmp_path, FEEDS["companies"]).status(NOW)
    assert (status["first_month"], status["last_month"]) == ("2026-04", "2026-06")


def test_a_feed_without_numbers_still_has_a_status(tmp_path, oil):
    record(tmp_path, "government", at(28), "release", 2026)
    status = Tables(tmp_path, FEEDS["government"]).status(NOW)
    assert (status["first_month"], status["companies"], status["complete"]) == (None, [], True)


def test_a_feed_never_collected_has_no_status(oil):
    assert oil.status(NOW) is None


def test_the_reason_a_table_failed_is_not_sent(oil, tmp_path):
    for number in (1, 2):
        record(tmp_path, "ppac", at(28).replace(minute=number), "snapshot", number, error="PpacError: https://source.example/a.pdf")
    record(tmp_path, "ppac", at(28).replace(minute=3), "fuel_use", 2026, error="PpacError: a.pdf")
    [run] = Tables(tmp_path, replace(PPAC, tables=lambda now: [])).runs()
    assert sorted(run["failures"]) == ["2 other files: could not be read", "Fuel used in India: could not be read"]
    assert (run["saved"], run["tried"]) == (0, 3)


@pytest.mark.parametrize("name", ["companies", "government"])
def test_looking_at_a_feed_never_asks_its_source(tmp_path, oil, monkeypatch, name):
    """Their lists of files come from the sources' own sites."""
    def asked(now):
        raise AssertionError("asked the source")
    record(tmp_path, name, at(28), "x", 1)
    [run] = Tables(tmp_path, replace(FEEDS[name], tables=asked)).runs()
    assert (run["saved"], run["missing"]) == (1, [])
