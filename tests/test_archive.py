"""The archive keeps exact bytes and never changes a file once it is written."""

import hashlib

import pytest

from openbb_vahan import archive
from openbb_vahan.archive import ArchiveError, replace_file, save_raw, write_once


def files(root):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def test_write_once_creates_the_folder_and_file(tmp_path):
    write_once(tmp_path / "a" / "b.txt", b"hello")
    assert (tmp_path / "a" / "b.txt").read_bytes() == b"hello"


def test_write_once_refuses_to_replace_a_file(tmp_path):
    write_once(tmp_path / "a.txt", b"first")
    with pytest.raises(ArchiveError, match="already exists"):
        write_once(tmp_path / "a.txt", b"second")
    assert (tmp_path / "a.txt").read_bytes() == b"first"


@pytest.mark.parametrize("already_there", [False, True])
def test_write_once_leaves_no_temporary_files(tmp_path, already_there):
    if already_there:
        (tmp_path / "a.txt").write_bytes(b"first")
        with pytest.raises(ArchiveError):
            write_once(tmp_path / "a.txt", b"second")
    else:
        write_once(tmp_path / "a.txt", b"first")
    assert files(tmp_path) == ["a.txt"]


def test_raw_file_is_named_by_its_sha256(tmp_path):
    digest = save_raw(tmp_path, b"PK data")
    assert digest == hashlib.sha256(b"PK data").hexdigest()
    assert files(tmp_path) == [f"raw/{digest[:2]}/{digest}"]
    assert (tmp_path / "raw" / digest[:2] / digest).read_bytes() == b"PK data"


def test_saving_the_same_bytes_twice_keeps_one_file(tmp_path):
    assert save_raw(tmp_path, b"same") == save_raw(tmp_path, b"same")
    assert len(files(tmp_path)) == 1


def test_a_damaged_raw_file_is_reported_not_trusted(tmp_path):
    digest = save_raw(tmp_path, b"good")
    (tmp_path / "raw" / digest[:2] / digest).write_bytes(b"bad")
    with pytest.raises(ArchiveError, match="does not match its name"):
        save_raw(tmp_path, b"good")


def test_a_file_made_from_the_archive_is_replaced_whole(tmp_path):
    path = tmp_path / "exports" / "ppac" / "ppac.xlsx"
    replace_file(path, b"first")
    replace_file(path, b"second")
    assert path.read_bytes() == b"second"
    assert [p.name for p in path.parent.iterdir()] == ["ppac.xlsx"]


def test_a_replacement_that_fails_keeps_the_old_file(tmp_path, monkeypatch):
    path = tmp_path / "ppac.xlsx"
    replace_file(path, b"first")

    def locked(old, new):
        raise PermissionError("open in Excel")

    monkeypatch.setattr(archive.os, "replace", locked)
    with pytest.raises(PermissionError):
        replace_file(path, b"second")
    assert [(p.name, p.read_bytes()) for p in tmp_path.iterdir()] == [("ppac.xlsx", b"first")]
