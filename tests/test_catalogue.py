"""The list of every feed that the lab starts from."""

import json
from dataclasses import replace

import pytest

from archive_maker import FLIGHTS, at, save, save_flights
from fake_hub import FakeHub
from openbb_vahan import catalogue, collector, hf_upload, notify
from openbb_vahan.exports import export
from openbb_vahan.feed import Item
from openbb_vahan.feeds import FEEDS
from openbb_vahan.record_index import update

DATASET = "someone/archive"
MARUTI = "MARUTI SUZUKI INDIA LTD"
BOATS = replace(FLIGHTS, id="boats", name="Boats", number=92, unit="tonnes", run="morning",
                describe=lambda table, name: Item("cargo", name, company="ACME"),
                page={"name": "Boats", "category": "Travel", "credit": "Source: Ports.", "tables": {"cargo": "Cargo moved"},
                      "companies": {"ACME": {"symbol": "ACME", "name": "Acme Limited"}}})


@pytest.fixture
def root(tmp_path, monkeypatch):
    for name in set(FEEDS) - {"vahan"}:
        monkeypatch.delitem(FEEDS, name)
    monkeypatch.setitem(FEEDS, "boats", BOATS)
    save(monkeypatch, tmp_path, at(1), {("maker", 2026): {MARUTI: [100] * 11}, ("maker", 2025): {MARUTI: [90] * 12}})
    return tmp_path


def listed(root):
    return {feed["id"]: feed for feed in json.loads((root / catalogue.NAME).read_text(encoding="utf-8"))["feeds"]}


def test_a_feed_of_months(root):
    catalogue.write(root, FEEDS["vahan"])
    vahan = listed(root)["vahan"]
    assert (vahan["number"], vahan["name"], vahan["run"]) == (1, "Vehicle registrations", "evening")
    assert vahan["tables"] == [{"id": "maker", "title": "maker", "units": ["vehicles"], "first": "2025-01-01", "last": "2026-11-30"}]
    assert vahan["companies"] == [{"symbol": "MARUTI", "name": "Maruti Suzuki India Limited"}]
    assert (vahan["first"], vahan["last"]) == ("2025-01-01", "2026-11-30")
    assert vahan["last_collected"] == at(1).isoformat()
    assert vahan["files"] == {"tables": "table/source=vahan", "values": None}


def test_a_feed_of_many_tables(root, monkeypatch):
    save_flights(monkeypatch, root, at(2), {"RICE": [4, 5]}, feed=BOATS)
    export(root, BOATS)
    catalogue.write(root, BOATS)
    boats = listed(root)["boats"]
    assert boats["tables"] == [{"id": "cargo", "title": "Cargo moved", "units": ["tonnes"], "first": "2026-01-01", "last": "2026-02-28"}]
    assert boats["companies"] == [{"symbol": "ACME", "name": "Acme Limited"}]
    assert boats["credit"] == "Source: Ports."
    assert boats["files"] == {"tables": "table/source=boats", "values": "exports/boats"}


def test_every_feed_is_listed_by_number_also_one_without_data(root):
    catalogue.write(root, FEEDS["vahan"])
    assert list(listed(root)) == ["vahan", "boats"]
    boats = listed(root)["boats"]
    assert (boats["number"], boats["tables"], boats["first"], boats["last_collected"]) == (92, [], None, None)


def test_the_other_feeds_keep_what_was_known_of_them(root, monkeypatch):
    catalogue.write(root, FEEDS["vahan"])
    before = listed(root)["vahan"]
    monkeypatch.setattr(catalogue, "_months", lambda *args: pytest.fail("read Vahan again"))
    catalogue.write(root, BOATS)
    assert listed(root)["vahan"] == before


def test_a_damaged_catalogue_is_made_again(root):
    (root / catalogue.NAME).write_text("{", encoding="utf-8")
    catalogue.write(root, BOATS)
    assert listed(root)["vahan"]["first"] == "2025-01-01"


def test_sentences_have_the_day_they_were_said(root, monkeypatch):
    folder = root / "exports" / "boats" / "promises"
    folder.mkdir(parents=True)
    said = {"said_on": "2026-05-04", "first_seen_at": at(2).isoformat(), "review": "approved", "companies": ["ACME"]}
    (folder / "2026-27.json").write_text(json.dumps([said, {**said, "said_on": "2020-01-01", "review": "draft"}]), encoding="utf-8")
    catalogue.write(root, BOATS)
    assert listed(root)["boats"]["tables"] == [
        {"id": "promises", "title": "promises", "units": [], "first": "2026-05-04", "last": "2026-05-04"}]


@pytest.fixture
def hub(monkeypatch):
    fake = FakeHub()
    monkeypatch.setattr(hf_upload, "HfApi", lambda token: fake)
    return fake


def test_it_goes_up_with_the_data_and_again_only_if_it_changed(root, hub, monkeypatch):
    update(root)
    catalogue.write(root, FEEDS["vahan"])
    hf_upload.upload(root, DATASET, "vahan")
    assert json.loads(hub.files[catalogue.NAME]) == json.loads((root / catalogue.NAME).read_text(encoding="utf-8"))
    versions = len(hub.versions)
    hf_upload.upload(root, DATASET, "vahan")
    assert len(hub.versions) == versions
    (root / catalogue.NAME).write_text('{"feeds": []}', encoding="utf-8")
    hf_upload.upload(root, DATASET, "vahan")
    assert hub.files[catalogue.NAME] == b'{"feeds": []}'


def test_each_run_makes_it(root, hub, monkeypatch):
    monkeypatch.setattr(notify, "send", lambda message: None)
    monkeypatch.setitem(FEEDS, "boats", replace(BOATS, fetch=lambda table, year, keep: keep(b"x") or []))
    assert collector.main(["--data-dir", str(root), "--feed", "boats", "--hf-dataset", DATASET]) == 0
    assert catalogue.NAME in hub.files


def test_a_catalogue_that_cannot_be_made_does_not_cost_the_data(root, hub, monkeypatch, capsys):
    def broken(root, feed):
        raise OSError("disk full")

    monkeypatch.setattr(notify, "send", lambda message: None)
    monkeypatch.setattr(collector.catalogue, "write", broken)
    monkeypatch.setitem(FEEDS, "boats", replace(BOATS, fetch=lambda table, year, keep: keep(b"x") or []))
    assert collector.main(["--data-dir", str(root), "--feed", "boats", "--hf-dataset", DATASET]) == 5
    assert "CATALOGUE NOT MADE: OSError: disk full" in capsys.readouterr().err
    assert any(name.startswith("raw/") for name in hub.files)
