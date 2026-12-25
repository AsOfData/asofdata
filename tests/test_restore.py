"""Bringing the whole second copy back, and comparing it with this PC."""

import json
from datetime import timedelta

import pytest

from archive_maker import at, save
from fake_hub import FakeHub, http_error
from openbb_vahan import cloud, hf_upload, restore_test
from openbb_vahan.notify import EmailNotSet
from openbb_vahan.record_index import update

DATASET = "someone/archive"
MARUTI = "MARUTI SUZUKI INDIA LTD"


@pytest.fixture
def hub(monkeypatch):
    fake = FakeHub()
    for module in (cloud, hf_upload):
        monkeypatch.setattr(module, "HfApi", lambda token: fake)
    return fake


@pytest.fixture
def pc(tmp_path, monkeypatch, hub):
    """Two evenings on this PC, both sent to Hugging Face."""
    root = tmp_path / "pc"
    for day in (13, 14):
        save(monkeypatch, root, at(day), {("maker", 2026): {MARUTI: [100 + day] * 12}, ("fuel", 2026): "page changed"})
        update(root)
        hf_upload.upload(root, DATASET, "vahan")
    return root


@pytest.fixture(autouse=True)
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(restore_test.notify, "send", sent.append)
    return sent


def run(pc):
    return restore_test.main(["--data-dir", str(pc), "--hf-dataset", DATASET])


def results(pc):
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(pc.glob("restores/*.json"))]


def one(pc, pattern):
    return min(pc.glob(pattern))


def test_a_good_copy_passes_and_is_written_down(pc, hub, outbox, capsys):
    before = {p: p.read_bytes() for p in pc.rglob("*") if p.is_file()}
    assert run(pc) == 0
    [result] = results(pc)
    assert (result["dataset"], result["version"], result["files"], result["problems"]) == (DATASET, hub.sha, 8, [])
    assert outbox[0]["Subject"].startswith("Restore test OK: 8 files brought back")
    assert "Restore test OK" in capsys.readouterr().out
    assert {p: p.read_bytes() for p in before} == before  # the archive is only read


def test_every_archive_file_is_really_downloaded(pc, hub):
    hub.downloads.clear()
    run(pc)
    assert sorted(hub.downloads) == sorted(n for n in hub.files if n.startswith(("raw/", "table/", "captures/")))


@pytest.mark.parametrize("pattern", ["raw/*/*", "table/**/*.parquet", "captures/*/*maker*.json"])
def test_a_file_missing_from_the_copy_is_found(pc, hub, outbox, pattern):
    name = one(pc, pattern).relative_to(pc).as_posix()
    hub.change(name, None)
    assert run(pc) == 1
    assert any(name in problem for problem in results(pc)[0]["problems"])
    assert outbox[0]["Subject"].startswith("Restore test FAILED")
    assert name in outbox[0].get_content()


@pytest.mark.parametrize("pattern", ["raw/*/*", "table/**/*.parquet", "captures/*/*maker*.json"])
def test_a_file_that_differs_from_this_pc_is_found(pc, hub, pattern):
    name = one(pc, pattern).relative_to(pc).as_posix()
    hub.change(name, hub.files[name] + b" ")
    assert run(pc) == 1
    assert any(name in problem for problem in results(pc)[0]["problems"])


def test_a_table_that_does_not_belong_to_its_record_is_found_without_this_pcs_copy(pc, hub):
    """Old days need not stay on the PC, so the copy must also prove itself."""
    first, second = sorted(pc.glob("table/**/*.parquet"))
    hub.change(first.relative_to(pc).as_posix(), second.read_bytes())
    first.unlink()
    assert run(pc) == 1
    assert "does not match its record" in results(pc)[0]["problems"][0]


def test_files_only_the_copy_has_are_fine(pc):
    for path in pc.glob("*/2026-12-13/*"):
        path.unlink()
    assert run(pc) == 0


def test_a_download_that_arrives_damaged_fails(pc, hub):
    hub.served = lambda path, content: content[:-1]
    assert run(pc) == 1
    assert "did not arrive intact" in results(pc)[0]["problems"][0]


def test_no_connection_is_a_failure_that_is_reported(pc, hub, outbox):
    hub.problem = http_error(500)
    assert run(pc) == 1
    assert "could not be read" in outbox[0].get_content()


def test_an_empty_copy_fails(tmp_path, hub):
    assert run(tmp_path) == 1
    assert "no archive files" in results(tmp_path)[0]["problems"][0]


def test_an_email_problem_does_not_hide_the_result(pc, monkeypatch, capsys):
    def refuse(message):
        raise EmailNotSet("no password saved")

    monkeypatch.setattr(restore_test.notify, "send", refuse)
    assert run(pc) == 0
    assert "EMAIL NOT SENT" in capsys.readouterr().err
    assert len(results(pc)) == 1


def test_it_is_due_once_a_month_until_it_passes(tmp_path):
    folder = tmp_path / "restores"
    assert restore_test.is_due(tmp_path, at(26))
    folder.mkdir()
    (folder / "2026-12-26T200000.json").write_text('{"problems": ["lost"]}', encoding="utf-8")
    assert restore_test.is_due(tmp_path, at(26) + timedelta(hours=1))
    (folder / "2026-12-26T210000.json").write_text('{"problems": []}', encoding="utf-8")
    assert not restore_test.is_due(tmp_path, at(31))
    assert restore_test.is_due(tmp_path, at(1, month=1, year=2027))


@pytest.mark.parametrize("damage", ["", "[]", "{}"])
def test_a_damaged_result_does_not_count_as_a_pass(tmp_path, damage):
    (tmp_path / "restores").mkdir()
    (tmp_path / "restores" / "2026-12-26T200000.json").write_text(damage, encoding="utf-8")
    assert restore_test.is_due(tmp_path, at(26))
