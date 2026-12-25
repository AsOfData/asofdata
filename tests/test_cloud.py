"""The dashboard reading the archive from Hugging Face instead of this PC."""

import json
import shutil
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest
from fastapi.testclient import TestClient
from huggingface_hub.errors import RepositoryNotFoundError

from archive_maker import at, save
from fake_hub import FakeHub, http_error
from openbb_vahan import cloud, dashboard, hf_upload
from openbb_vahan.archive import ArchiveError
from openbb_vahan.cloud import CloudCopy
from openbb_vahan.dashboard import create_app, main
from openbb_vahan.insights import Archive
from openbb_vahan.record_index import update

DATASET = "someone/archive"
MARUTI = "MARUTI SUZUKI INDIA LTD"
START = "http://127.0.0.1"


@pytest.fixture
def hub(monkeypatch):
    fake = FakeHub()

    def api(token):
        assert token is True  # insist on the saved login
        return fake

    monkeypatch.setattr(cloud, "HfApi", api)
    monkeypatch.setattr(hf_upload, "HfApi", api)
    return fake


@pytest.fixture
def clock(monkeypatch):
    now = SimpleNamespace(time=1000.0)
    monkeypatch.setattr(cloud.time, "monotonic", lambda: now.time)
    return now


@pytest.fixture(params=["record by record", "with the index"])
def collect(tmp_path, monkeypatch, hub, request):
    """Collect one day on "this PC" with the real collector, then send it with the real uploader."""
    pc = tmp_path / "pc"

    def run(when, november):
        save(monkeypatch, pc, when, {
            ("maker", when.year): {MARUTI: [100] * 10 + [november, when.day], "HERO MOTOCORP LTD": [50] * 12},
            ("maker", when.year - 1): {MARUTI: [90] * 12},
            ("fuel", when.year): {"PETROL": [100] * 10 + [november, when.day]},
            ("norms", when.year): "page changed",
        })
        if request.param == "with the index":
            update(pc)
        hf_upload.upload(pc, DATASET, "vahan")
        return pc

    return run


@pytest.fixture
def copy(tmp_path, hub, clock):
    return CloudCopy(DATASET, tmp_path / "cache")


def november(archive, when=None):
    return archive.overview(when or at(28))["sectors"][0]["companies"][0]["value"]


def test_every_view_is_the_same_from_the_cloud_as_from_this_pc(collect, copy):
    """The whole chain: collector, uploader, Hugging Face, dashboard."""
    for day, count in ((13, 200), (14, 210), (15, 215)):
        pc = collect(at(day), count)
    here = TestClient(create_app(pc), base_url=START)
    there = TestClient(create_app(copy.folder, cloud=copy), base_url=START)
    snapshot = here.get("/api/company?symbol=MARUTI").json()["months"][-1]["snapshot"]["id"]
    views = ["feeds", "runs", "company?symbol=MARUTI", "revisions?symbol=MARUTI&month=2026-11",
             "revisions?symbol=MARUTI&month=2025-11", f"verify?snapshot_id={snapshot}"]
    for moment in (at(13), at(14), at(28)):
        when = moment.isoformat().replace("+", "%2B")
        views += [f"overview?as_of={when}", f"breakdown?dimension=fuel&as_of={when}", f"export.csv?as_of={when}"]
    views.append(f"compare?start={at(13):%Y-%m-%dT%H:%M}%2B05:30&end={at(15):%Y-%m-%dT%H:%M}%2B05:30")
    for view in views:
        local, remote = here.get(f"/api/{view}"), there.get(f"/api/{view}")
        assert local.status_code == remote.status_code == 200, view
        if view.startswith(("overview", "export")):
            assert local.text == remote.text
        else:
            assert local.json() == remote.json(), view


def test_dashboard_works_after_the_archive_leaves_this_pc(collect, copy):
    pc = collect(at(13), 200)
    shutil.rmtree(pc)
    assert november(Archive(copy.folder, cloud=copy)) == 200


def test_new_collection_shows_up_without_a_restart(collect, copy, clock):
    collect(at(13), 200)
    archive = Archive(copy.folder, cloud=copy)
    assert november(archive) == 200
    collect(at(14), 210)
    clock.time += 61
    assert november(archive) == 210
    assert november(archive, at(13)) == 200


def test_hugging_face_is_asked_at_most_once_a_minute(collect, copy, clock, hub):
    collect(at(13), 200)
    archive = Archive(copy.folder, cloud=copy)
    november(archive)
    hub.problem = RuntimeError("asked again")
    clock.time += 59
    assert november(archive) == 200


def test_files_are_downloaded_once_even_after_a_restart(collect, copy, hub):
    collect(at(13), 200)
    november(Archive(copy.folder, cloud=copy))
    assert len(hub.downloads) == len(set(hub.downloads))
    hub.downloads.clear()
    hub.lists.clear()
    again = CloudCopy(DATASET, copy.folder)
    assert november(Archive(again.folder, cloud=again)) == 200
    assert hub.downloads == []
    assert hub.lists == ["captures/2026-12-13"]


@pytest.mark.parametrize("collect", ["record by record"], indirect=True)
def test_interrupted_first_load_carries_on_where_it_stopped(collect, copy, hub):
    collect(at(13), 200)
    collect(at(14), 210)
    hub.served = lambda path, content: b"cut" if "2026-12-14" in path else content
    with pytest.raises(ArchiveError):
        copy.refresh()
    hub.served = lambda path, content: content
    hub.lists.clear()
    copy.refresh()
    assert not any(name.startswith("captures/2026-12-13/") for name in hub.lists)


def test_only_tables_that_are_shown_are_downloaded(collect, copy, hub):
    collect(at(13), 200)
    november(Archive(copy.folder, cloud=copy))
    tables = [name for name in hub.downloads if name.startswith("table/")]
    assert len(tables) == 2
    assert all("-maker-" in name for name in tables)
    assert not any(name.startswith("raw/") for name in hub.downloads)


def test_a_new_day_costs_the_same_however_many_came_before(collect, copy, clock, hub):
    archive = None
    costs = []
    for day in range(30):
        collect(at(1) + timedelta(days=day), 200 + day)
        clock.time += 61
        hub.downloads.clear()
        hub.lists.clear()
        archive = archive or Archive(copy.folder, cloud=copy)
        assert november(archive) == 200 + day if day < 28 else True
        files_listed = [name for name in hub.lists if name.endswith(".json")]
        costs.append((len(hub.downloads) - 2 * (day >= 28), len(files_listed)))
    assert set(costs[1:28]) == {costs[1]}


def test_verify_downloads_the_original_again(collect, copy, hub):
    collect(at(13), 200)
    archive = Archive(copy.folder, cloud=copy)
    snapshot = archive.company("MARUTI", at(28))["months"][-1]["snapshot"]
    assert archive.verify(snapshot["id"])["matches"] is True
    hub.downloads.clear()
    hub.served = lambda path, content: b"damaged" if path.startswith("raw/") else content
    result = archive.verify(snapshot["id"])
    assert result["matches"] is False
    assert len(hub.downloads) == 1


def test_verify_says_when_the_original_is_not_there(collect, copy, hub, clock):
    collect(at(13), 200)
    archive = Archive(copy.folder, cloud=copy)
    snapshot = archive.company("MARUTI", at(28))["months"][-1]["snapshot"]
    hub.change(f"raw/{snapshot['sha256'][:2]}/{snapshot['sha256']}", None)
    clock.time += 61
    result = archive.verify(snapshot["id"])
    assert (result["computed"], result["matches"]) == (None, False)


@pytest.mark.parametrize(("collect", "target"), [("record by record", "captures/"), ("record by record", "table/"),
                                                 ("with the index", "table/")], indirect=["collect"])
def test_download_that_did_not_arrive_intact_is_not_used(collect, copy, hub, target):
    collect(at(13), 200)
    hub.served = lambda path, content: content[:-1] if path.startswith(target) else content
    with pytest.raises(ArchiveError, match="did not arrive intact"):
        november(Archive(copy.folder, cloud=copy))
    hub.served = lambda path, content: content
    assert november(Archive(copy.folder, cloud=copy)) == 200


@pytest.mark.parametrize("content", [b"{}", None])
def test_record_changed_or_deleted_on_hugging_face_is_reported(collect, copy, clock, hub, content):
    collect(at(13), 200)
    archive = Archive(copy.folder, cloud=copy)
    record = next(name for name in hub.files if name.startswith("captures/"))
    hub.change(record, content)
    clock.time += 61
    with pytest.raises(ArchiveError, match="changed or deleted on Hugging Face"):
        november(archive)


def test_whole_day_deleted_on_hugging_face_is_reported(collect, copy, clock, hub):
    collect(at(13), 200)
    collect(at(14), 210)
    archive = Archive(copy.folder, cloud=copy)
    for name in [name for name in hub.files if name.startswith("captures/2026-12-13/")]:
        hub.change(name, None)
    clock.time += 61
    with pytest.raises(ArchiveError, match="changed or deleted on Hugging Face.*2026-12-13"):
        november(archive)


def test_table_missing_on_hugging_face_is_reported(collect, copy, hub):
    collect(at(13), 200)
    for name in [name for name in hub.files if name.startswith("table/")]:
        hub.change(name, None)
    with pytest.raises(ArchiveError, match="missing from the archive"):
        november(Archive(copy.folder, cloud=copy))


def test_lost_connection_is_an_error_not_old_numbers(collect, copy, clock, hub):
    collect(at(13), 200)
    archive = Archive(copy.folder, cloud=copy)
    hub.problem = httpx2.ConnectError("offline")
    clock.time += 61
    with pytest.raises(ArchiveError, match="Hugging Face could not be read.*offline"):
        november(archive)
    hub.problem = None
    assert november(archive) == 200


def test_refused_access_says_what_to_run(copy, hub):
    hub.problem = http_error(401, RepositoryNotFoundError)
    with pytest.raises(ArchiveError, match="hf auth login"):
        copy.refresh()


def test_token_never_shows_in_an_error(copy, hub):
    fake_token = "hf_" + "a1B2" * 8
    hub.problem = RuntimeError(f"Bearer {fake_token}")
    with pytest.raises(ArchiveError) as caught:
        copy.refresh()
    assert fake_token not in str(caught.value)


def test_dataset_without_an_archive_is_explained(copy):
    with pytest.raises(ArchiveError, match="no archive in someone/archive"):
        Archive(copy.folder, cloud=copy)


@pytest.mark.parametrize("text", ["", "{half", "[]"])
def test_damaged_note_about_days_is_made_again(collect, copy, hub, text):
    collect(at(13), 200)
    copy.refresh()
    (copy.folder / cloud.DAYS).write_text(text)
    hub.downloads.clear()
    again = CloudCopy(DATASET, copy.folder)
    assert november(Archive(again.folder, cloud=again)) == 200
    assert not any(name.startswith("captures/") for name in hub.downloads)
    assert json.loads((copy.folder / cloud.DAYS).read_text()).keys() == {"2026-12-13"}


@pytest.mark.parametrize("name", ["table/../../evil.parquet", "/evil", "C:/evil", "table\\..\\..\\evil"])
def test_names_that_point_outside_the_cache_are_refused(copy, name):
    with pytest.raises(ArchiveError, match="outside"):
        copy.fetch([name])


def test_command_reads_from_hugging_face(collect, monkeypatch, tmp_path):
    collect(at(13), 200)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    apps = []
    monkeypatch.setattr(dashboard.uvicorn, "run", lambda app, **kwargs: apps.append((app, kwargs["host"])))
    assert main(["--hf-dataset", DATASET]) == 0
    [(app, host)] = apps
    assert host == "127.0.0.1"
    assert TestClient(app, base_url=START).get("/api/runs").json()[0]["saved"] == 3
    assert (tmp_path / "home" / ".cache" / "asofdata" / "someone--archive").is_dir()


def test_command_explains_when_hugging_face_cannot_be_read(hub, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    hub.problem = httpx2.ConnectError("offline")
    assert main(["--hf-dataset", DATASET]) == 1
    assert "Hugging Face could not be read" in capsys.readouterr().err


@pytest.mark.parametrize("args", [[], ["--data-dir", "x", "--hf-dataset", DATASET], ["--hf-dataset", "no-owner"]])
def test_command_needs_exactly_one_good_source(args):
    with pytest.raises(SystemExit):
        main(args)
