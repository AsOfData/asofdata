"""One file for each finished month, made from the exact tables and never in place of them."""

import json
from datetime import timedelta

import pyarrow.parquet as pq
import pytest

from archive_maker import at, save
from fake_hub import FakeHub
from openbb_vahan import cloud, collector, hf_upload
from openbb_vahan.archive import ArchiveError
from openbb_vahan.cloud import CloudCopy
from openbb_vahan.hf_upload import upload
from openbb_vahan.insights import Archive
from openbb_vahan.joined import join_months, joined_name
from openbb_vahan.record_index import update

DATASET = "someone/archive"
MARUTI = "MARUTI SUZUKI INDIA LTD"
NOVEMBER = joined_name("vahan", "2026-11")
DECEMBER = joined_name("vahan", "2026-12")


@pytest.fixture
def root(tmp_path, monkeypatch):
    """Five evenings in November and two in December."""
    pc = tmp_path / "pc"
    for when in [at(day, month=11) for day in range(1, 6)] + [at(1), at(2)]:
        save(monkeypatch, pc, when, {
            ("maker", 2026): {MARUTI: [100] * 9 + [200 + when.day + 50 * (when.month == 12), 0, 0], "OTHER": [7] * 12},
            ("maker", 2025): {MARUTI: [90] * 12},
            ("fuel", 2026): "page changed" if when.day == 2 else {"PETROL": [100] * 12},
        })
    update(pc)
    return pc


@pytest.fixture
def hub(monkeypatch):
    fake = FakeHub()
    for module in (cloud, hf_upload):
        monkeypatch.setattr(module, "HfApi", lambda token: fake)
    return fake


def small_tables(root, month):
    return sorted(root.glob(f"table/source=vahan/known_month={month}/*.parquet"))


def views(archive):
    return [archive.overview(at(3, month=11)), archive.overview(at(28)), archive.revisions("MARUTI", "2026-10", at(28)),
            archive.breakdown("fuel", at(28)), archive.export(at(4, month=11))]


def test_a_finished_month_becomes_one_file_with_every_row(root):
    exact = {p: p.read_bytes() for p in root.glob("*/**/*") if p.is_file()}
    assert join_months(root, "vahan", at(2)) == [NOVEMBER]
    rows = pq.ParquetFile(root / NOVEMBER).read().to_pylist()
    assert rows == [row for path in small_tables(root, "2026-11") for row in pq.ParquetFile(path).read().to_pylist()]
    assert {p: p.read_bytes() for p in exact} == exact  # the exact files are untouched


def test_an_unfinished_month_is_not_joined(root):
    join_months(root, "vahan", at(31, hour=23))
    assert not (root / DECEMBER).exists()
    assert join_months(root, "vahan", at(1, month=1, year=2027)) == [DECEMBER]


def test_a_month_is_joined_once(root):
    join_months(root, "vahan", at(2))
    before = (root / NOVEMBER).read_bytes()
    assert join_months(root, "vahan", at(3)) == []
    assert (root / NOVEMBER).read_bytes() == before


def test_a_lost_file_is_made_again_the_same(root):
    join_months(root, "vahan", at(2))
    before = (root / NOVEMBER).read_bytes()
    (root / NOVEMBER).unlink()
    join_months(root, "vahan", at(2))
    assert (root / NOVEMBER).read_bytes() == before


def test_a_month_whose_tables_are_not_all_on_this_pc_is_left_alone(root):
    small_tables(root, "2026-11")[0].unlink()
    assert join_months(root, "vahan", at(2)) == []
    assert not (root / NOVEMBER).exists()


def test_a_table_that_does_not_match_its_record_is_not_joined(root):
    first, second = small_tables(root, "2026-11")[:2]
    first.write_bytes(second.read_bytes())
    with pytest.raises(ArchiveError, match="came from a different original file"):
        join_months(root, "vahan", at(2))
    assert not (root / NOVEMBER).exists()


def test_a_damaged_table_is_not_joined(root):
    small_tables(root, "2026-11")[0].write_bytes(b"half a file")
    with pytest.raises(ArchiveError, match="is damaged"):
        join_months(root, "vahan", at(2))


def test_tables_with_different_columns_can_share_a_month(root):
    """The table version was raised in the middle of December 2026."""
    path = small_tables(root, "2026-11")[0]
    pq.write_table(pq.ParquetFile(path).read().drop_columns(["unit"]), path)
    join_months(root, "vahan", at(2))
    units = pq.ParquetFile(root / NOVEMBER).read(columns=["unit"])["unit"].to_pylist()
    assert {None, "vehicles"} == set(units)


def test_an_empty_table_can_be_joined(tmp_path, monkeypatch):
    """Normal on 1 January, before anyone has registered a vehicle."""
    save(monkeypatch, tmp_path, at(1, month=1), {("maker", 2026): {}, ("maker", 2025): {MARUTI: [90] * 12}})
    update(tmp_path)
    before = Archive(tmp_path).overview(at(2, month=1))
    join_months(tmp_path, "vahan", at(1, month=2))
    for path in small_tables(tmp_path, "2026-01"):
        path.unlink()
    assert Archive(tmp_path).overview(at(2, month=1)) == before


def test_the_dashboard_shows_the_same_from_the_joined_file(root):
    before = views(Archive(root))
    join_months(root, "vahan", at(2))
    for path in small_tables(root, "2026-11"):
        path.unlink()  # proves that they are not needed
    assert views(Archive(root)) == before


def test_a_damaged_joined_file_costs_time_not_numbers(root):
    before = views(Archive(root))
    join_months(root, "vahan", at(2))
    (root / NOVEMBER).write_bytes(b"half a file")
    assert views(Archive(root)) == before


def test_a_joined_table_from_another_original_file_is_refused(root):
    join_months(root, "vahan", at(2))
    for path in (root / "captures").glob("2026-11-0*/*maker-2026*.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({**record, "sha256": "0" * 64}), encoding="utf-8")
    (root / "index.parquet").unlink()
    with pytest.raises(ArchiveError, match="different original file"):
        Archive(root).overview(at(3, month=11))


def test_the_collector_joins_and_uploads_a_finished_month(root, monkeypatch, hub):
    monkeypatch.setattr(collector.notify, "send", lambda message: None)
    monkeypatch.setattr(collector, "_run_feed", lambda args, feed: collector._finish(args, feed, at(2), [], []))
    assert collector.main(["--data-dir", str(root), "--hf-dataset", DATASET]) == 0
    assert hub.files[NOVEMBER] == (root / NOVEMBER).read_bytes()


def test_a_month_that_cannot_be_joined_does_not_fail_the_run(root, monkeypatch, capsys):
    small_tables(root, "2026-11")[0].write_bytes(b"half a file")
    monkeypatch.setattr(collector.notify, "send", lambda message: None)
    monkeypatch.setattr(collector, "_run_feed", lambda args, feed: collector._finish(args, feed, at(2), [], []))
    assert collector.main(["--data-dir", str(root)]) == 0
    assert "MONTH NOT JOINED" in capsys.readouterr().err


def test_a_joined_file_already_on_hugging_face_is_never_replaced(root, hub):
    join_months(root, "vahan", at(2))
    upload(root, DATASET, "vahan")
    sent = hub.files[NOVEMBER]
    (root / NOVEMBER).write_bytes(b"made again by a newer version")
    assert upload(root, DATASET, "vahan").startswith("0 new files")
    assert hub.files[NOVEMBER] == sent


def test_a_joined_file_changed_on_hugging_face_is_noticed(root, hub):
    join_months(root, "vahan", at(2))
    upload(root, DATASET, "vahan")
    hub.change(NOVEMBER, b"tampered")
    with pytest.raises(hf_upload.UploadError, match="changed or deleted on Hugging Face"):
        upload(root, DATASET, "vahan")


def test_the_cloud_dashboard_takes_one_file_for_a_month_of_revisions(root, hub, tmp_path):
    before = views(Archive(root))
    join_months(root, "vahan", at(2))
    upload(root, DATASET, "vahan")
    copy = CloudCopy(DATASET, tmp_path / "cache")
    archive = Archive(copy.folder, cloud=copy)
    assert archive.revisions("MARUTI", "2026-10", at(28)) == before[2]
    tables = [name for name in hub.downloads if name.startswith(("table/", "joined/"))]
    assert [name for name in tables if "2026-11" in name] == [NOVEMBER]
    assert views(archive) == before


def test_one_old_evening_does_not_cost_a_whole_month(root, hub, tmp_path):
    join_months(root, "vahan", at(2))
    upload(root, DATASET, "vahan")
    copy = CloudCopy(DATASET, tmp_path / "cache")
    Archive(copy.folder, cloud=copy).overview(at(3, month=11) + timedelta(hours=1))
    assert NOVEMBER not in hub.downloads
