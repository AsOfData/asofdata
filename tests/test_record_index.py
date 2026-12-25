"""The one index file: a copy of every record, so the dashboard need not open them one by one."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from archive_maker import at, save
from fake_hub import FakeHub
from openbb_vahan import cloud, collector, hf_upload, notify
from openbb_vahan.archive import ArchiveError
from openbb_vahan.cloud import CloudCopy
from openbb_vahan.insights import Archive
from openbb_vahan.record_index import INDEX, folder_id, load, store, update

DATASET = "someone/archive"
MARUTI = "MARUTI SUZUKI INDIA LTD"


def collect(monkeypatch, root, day, november=200, index=True):
    save(monkeypatch, root, at(day), {("maker", 2026): {MARUTI: [100] * 10 + [november, 1]}, ("norms", 2026): "changed"})
    if index:
        update(root)


def records(root):
    return {p.relative_to(root).as_posix(): p.read_bytes().decode() for p in root.glob("captures/*/*.json")}


def november(archive):
    return archive.overview(at(28))["sectors"][0]["companies"][0]["value"]


@pytest.fixture
def opened(monkeypatch):
    """Which records were opened one by one."""
    seen = []
    for method in ("read_bytes", "read_text"):
        real = getattr(Path, method)

        def spy(path, *args, real=real, **kwargs):
            if path.suffix == ".json" and "captures" in path.parts:
                seen.append(path.name)
            return real(path, *args, **kwargs)

        monkeypatch.setattr(Path, method, spy)
    return seen


# ---- The file ----


@pytest.mark.parametrize("kind", ["sha1", "sha256"])
def test_folder_id_is_the_one_git_gives(tmp_path, kind):
    def git(*args):
        command = ["git", "-c", "core.autocrlf=false", *args]
        return subprocess.run(command, cwd=tmp_path, check=True, capture_output=True, text=True).stdout.strip()

    git("init", "-q", f"--object-format={kind}")
    (tmp_path / "b.json").write_bytes(b"one\n")
    (tmp_path / "a.json").write_bytes("two é\n".encode())
    git("add", ".")
    git_id = git("write-tree")
    assert folder_id({"captures/d/b.json": "one\n", "captures/d/a.json": "two é\n"}, like=git_id) == git_id


def test_what_is_stored_comes_back_unchanged(tmp_path):
    texts = {"captures/d/a.json": '{"a": "é\r\n"}\n', "captures/d/b.json": ""}
    store(tmp_path, texts)
    assert load(tmp_path / INDEX) == texts
    assert [p.name for p in tmp_path.iterdir()] == [INDEX]


@pytest.mark.parametrize("content", [b"", b"not parquet"])
def test_a_damaged_index_counts_as_none(tmp_path, content):
    (tmp_path / INDEX).write_bytes(content)
    assert load(tmp_path / INDEX) == {}


def test_a_parquet_file_that_is_not_an_index_counts_as_none(tmp_path, monkeypatch):
    collect(monkeypatch, tmp_path, 13, index=False)
    next(tmp_path.glob("table/**/*.parquet")).replace(tmp_path / INDEX)
    assert load(tmp_path / INDEX) == {}


def test_no_index_counts_as_empty(tmp_path):
    assert load(tmp_path / INDEX) == {}


def test_update_adds_every_record_and_opens_only_new_ones(tmp_path, monkeypatch, opened):
    collect(monkeypatch, tmp_path, 13)
    assert load(tmp_path / INDEX) == records(tmp_path)
    collect(monkeypatch, tmp_path, 14, index=False)
    opened.clear()
    update(tmp_path)
    assert len(opened) == 2
    assert all("20261214" in name for name in opened)
    assert load(tmp_path / INDEX) == records(tmp_path)


def test_update_keeps_days_that_have_left_this_pc(tmp_path, monkeypatch):
    collect(monkeypatch, tmp_path, 13)
    before = records(tmp_path)
    for name in before:
        (tmp_path / name).unlink()
    collect(monkeypatch, tmp_path, 14)
    assert load(tmp_path / INDEX) == before | records(tmp_path)


def test_update_skips_unfinished_and_unreadable_files(tmp_path, monkeypatch):
    collect(monkeypatch, tmp_path, 13, index=False)
    day = tmp_path / "captures" / "2026-12-13"
    (day / ".tmp-abc").write_bytes(b"half")
    (day / "vahan-x.json").write_bytes(b"\xff")
    (tmp_path / "captures" / "desktop.ini").write_bytes(b"windows")
    update(tmp_path)
    assert len(load(tmp_path / INDEX)) == 2


# ---- The dashboard, on this PC ----


def test_the_dashboard_opens_from_the_index_alone(tmp_path, monkeypatch, opened):
    for day in (13, 14, 15):
        collect(monkeypatch, tmp_path, day, day)
    opened.clear()
    archive = Archive(tmp_path)
    assert (november(archive), len(archive.runs())) == (15, 3)
    assert opened == []


def test_records_newer_than_the_index_are_read_one_by_one(tmp_path, monkeypatch, opened):
    collect(monkeypatch, tmp_path, 13, 200)
    collect(monkeypatch, tmp_path, 14, 210, index=False)
    opened.clear()
    assert november(Archive(tmp_path)) == 210
    assert len(opened) == 2


@pytest.mark.parametrize("damage", [lambda path: path.unlink(), lambda path: path.write_bytes(b"damaged")])
def test_the_dashboard_works_without_a_good_index(tmp_path, monkeypatch, damage):
    collect(monkeypatch, tmp_path, 13, 200)
    damage(tmp_path / INDEX)
    assert november(Archive(tmp_path)) == 200


def test_the_dashboard_never_writes_to_the_archive(tmp_path, monkeypatch):
    collect(monkeypatch, tmp_path, 13, index=False)
    november(Archive(tmp_path))
    assert not (tmp_path / INDEX).exists()


def test_records_that_left_this_pc_are_not_offered(tmp_path, monkeypatch):
    """Their tables are gone too, so replaying them could only fail."""
    collect(monkeypatch, tmp_path, 13)
    collect(monkeypatch, tmp_path, 14)
    for path in tmp_path.glob("captures/2026-12-13/*"):
        path.unlink()
    assert len(Archive(tmp_path).runs()) == 1


# ---- The collector ----


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Finish a run of the collector. Returns its exit code."""
    monkeypatch.setattr(notify, "send", lambda mail: None)
    collect(monkeypatch, tmp_path, 13, index=False)
    monkeypatch.setitem(collector.FEEDS, "vahan", collector.FEEDS["vahan"])
    monkeypatch.setattr(collector, "collect", lambda *args, **kwargs: [])
    return lambda: collector.main(["--data-dir", str(tmp_path), "--hf-dataset", DATASET, "--feed", "vahan"])


def test_the_index_is_up_to_date_before_the_upload(tmp_path, monkeypatch, run):
    seen = []
    monkeypatch.setattr(collector, "upload", lambda *args: seen.append(load(tmp_path / INDEX)) or "sent")
    assert run() == 0
    assert seen == [records(tmp_path)]


def test_an_index_that_cannot_be_written_loses_nothing(tmp_path, monkeypatch, run, capsys):
    def full(root):
        raise OSError("disk full")

    uploads = []
    monkeypatch.setattr(collector, "update", full)
    monkeypatch.setattr(collector, "upload", lambda *args: uploads.append(args) or "sent")
    assert run() == 0
    assert len(uploads) == 1
    assert "INDEX NOT UPDATED: OSError: disk full" in capsys.readouterr().err


# ---- Hugging Face ----


@pytest.fixture
def hub(monkeypatch):
    fake = FakeHub()
    for module in (cloud, hf_upload):
        monkeypatch.setattr(module, "HfApi", lambda token: fake)
    return fake


@pytest.fixture
def clock(monkeypatch):
    now = SimpleNamespace(time=1000.0)
    monkeypatch.setattr(cloud.time, "monotonic", lambda: now.time)
    return now


@pytest.fixture
def pc(tmp_path, hub, monkeypatch):
    """The PC that collects. Call it with a day to collect and upload."""
    root = tmp_path / "pc"

    def day(number, november=200, index=True):
        collect(monkeypatch, root, number, november, index)
        return hf_upload.upload(root, DATASET, "vahan")

    day.root = root
    return day


def remote_index(hub, tmp_path):
    path = tmp_path / "remote.parquet"
    path.write_bytes(hub.files[INDEX])
    return load(path)


def cloud_copy(tmp_path, name="cache"):
    copy = CloudCopy(DATASET, tmp_path / name)
    return copy, Archive(copy.folder, cloud=copy)


def test_the_index_goes_up_with_its_records_in_one_commit(hub, pc, tmp_path):
    assert pc(13) == "4 new files sent and checked"  # the index is not one of the archive's own files
    assert len(hub.versions) == 2
    assert remote_index(hub, tmp_path) == records(pc.root)


def test_each_run_replaces_the_index(hub, pc, tmp_path):
    pc(13)
    assert pc(14) == "4 new files sent and checked, earlier files unchanged"
    assert remote_index(hub, tmp_path) == records(pc.root)


def test_an_index_that_is_already_there_is_not_sent_again(hub, pc):
    pc(13)
    hf_upload.upload(pc.root, DATASET, "vahan")
    assert len(hub.versions) == 2


def test_an_archive_from_before_the_index_gets_one(hub, pc, tmp_path):
    pc(13, index=False)
    assert INDEX not in hub.files
    update(pc.root)
    assert hf_upload.upload(pc.root, DATASET, "vahan") == "0 new files sent and checked, earlier files unchanged"
    assert remote_index(hub, tmp_path) == records(pc.root)


def test_losing_the_index_on_this_pc_does_not_shorten_the_one_there(hub, pc, tmp_path):
    pc(13)
    first = records(pc.root)
    (pc.root / INDEX).unlink()
    for name in first:
        (pc.root / name).unlink()
    pc(14)
    assert remote_index(hub, tmp_path) == first | records(pc.root)
    assert load(pc.root / INDEX) == first | records(pc.root)


def test_a_damaged_index_there_is_replaced(hub, pc, tmp_path):
    pc(13)
    hub.change(INDEX, b"damaged")
    pc(14)
    assert remote_index(hub, tmp_path) == records(pc.root)


def test_first_opening_from_the_cloud_takes_one_file_however_many_days(hub, pc, tmp_path):
    for day in range(1, 11):
        pc(day, day)
    _, archive = cloud_copy(tmp_path)
    assert (november(archive), len(archive.runs())) == (10, 10)
    assert [name for name in hub.downloads if not name.startswith("table/")][-1:] == [INDEX]
    assert not any(name.startswith("captures/") for name in hub.downloads)
    assert not any(name.endswith(".json") for name in hub.lists)


def test_a_restart_needs_no_download(hub, pc, tmp_path):
    pc(13)
    november(cloud_copy(tmp_path)[1])
    hub.downloads.clear()
    assert november(cloud_copy(tmp_path)[1]) == 200
    assert hub.downloads == []


def test_an_index_that_does_not_match_its_records_is_not_believed(hub, pc, tmp_path):
    """Anyone who can write to the dataset could otherwise change what the dashboard says was known."""
    pc(13)
    texts = remote_index(hub, tmp_path)
    name = next(name for name, text in texts.items() if json.loads(text)["error"] is None)
    texts[name] = texts[name].replace("20:00:00", "09:00:00")
    store(tmp_path, texts)
    hub.change(INDEX, (tmp_path / INDEX).read_bytes())
    _, archive = cloud_copy(tmp_path)
    assert archive.runs()[0]["as_of"] == at(13).isoformat()


def test_a_record_missing_from_the_index_is_still_found(hub, pc, tmp_path):
    pc(13)
    pc(14, 210, index=False)
    assert november(cloud_copy(tmp_path)[1]) == 210


def test_a_damaged_index_there_only_makes_it_slower(hub, pc, tmp_path):
    pc(13)
    hub.change(INDEX, b"damaged")
    assert november(cloud_copy(tmp_path)[1]) == 200


def test_an_index_that_did_not_arrive_intact_only_makes_it_slower(hub, pc, tmp_path):
    pc(13)
    hub.served = lambda path, content: content[:-9] if path == INDEX else content
    assert november(cloud_copy(tmp_path)[1]) == 200


@pytest.mark.parametrize("damage", [lambda path: path.unlink(), lambda path: path.write_bytes(b"damaged")])
def test_a_lost_index_in_the_cache_is_fetched_again(hub, pc, tmp_path, damage):
    """The note about finished days alone must not make their records vanish."""
    pc(13)
    copy, archive = cloud_copy(tmp_path)
    november(archive)
    damage(copy.folder / INDEX)
    assert november(cloud_copy(tmp_path)[1]) == 200


def test_a_changed_index_in_the_cache_is_not_believed(hub, pc, tmp_path):
    pc(13)
    copy, _ = cloud_copy(tmp_path)
    store(copy.folder, {name: text.replace("20:00:00", "09:00:00") for name, text in load(copy.folder / INDEX).items()})
    assert cloud_copy(tmp_path)[1].runs()[0]["as_of"] == at(13).isoformat()


def test_a_record_and_the_index_changed_together_are_still_caught(hub, pc, tmp_path, clock):
    pc(13)
    _, archive = cloud_copy(tmp_path)
    texts = remote_index(hub, tmp_path)
    name = next(iter(texts))
    texts[name] = texts[name].replace("20:00:00", "09:00:00")
    store(tmp_path, texts)
    hub.change(name, texts[name].encode())
    hub.change(INDEX, (tmp_path / INDEX).read_bytes())
    clock.time += 61
    with pytest.raises(ArchiveError, match="changed or deleted on Hugging Face"):
        november(archive)


@pytest.mark.parametrize("name", ["no-folder.json", "captures/a.json", "../a/b.json", "captures/a/b/c.json"])
def test_an_index_with_a_name_that_is_no_record_only_makes_it_slower(hub, pc, tmp_path, name):
    pc(13)
    store(tmp_path, remote_index(hub, tmp_path) | {name: "{}"})
    hub.change(INDEX, (tmp_path / INDEX).read_bytes())
    assert november(cloud_copy(tmp_path)[1]) == 200
    assert name not in load(tmp_path / INDEX)
