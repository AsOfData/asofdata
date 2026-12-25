"""Copying the archive to Hugging Face: only add, check every file, and never slow down as it grows."""

import hashlib
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest
from huggingface_hub.errors import (
    HfHubHTTPError,
    LocalTokenNotFoundError,
    RepositoryNotFoundError,
    RevisionNotFoundError,
)
from huggingface_hub.hf_api import RepoFile, RepoFolder

from openbb_vahan import hf_upload
from openbb_vahan.archive import save_raw, write_once
from openbb_vahan.hf_upload import UploadError, upload

DATASET = "someone/archive"
DAY = "2026-12-23"
BIG = b"PK" + b"x" * 5000
BIG_HASH = hashlib.sha256(BIG).hexdigest()
RAW = f"raw/{BIG_HASH[:2]}/{BIG_HASH}"
TABLE = f"table/source=vahan/known_month=2026-12/vahan-{DAY}-1.parquet"
RECORD = f"captures/{DAY}/vahan-{DAY}-1.json"


def http_error(status, kind=HfHubHTTPError):
    request = httpx2.Request("POST", "https://huggingface.co/api")
    return kind(f"{status} error", response=httpx2.Response(status, request=request))


class FakeHub:
    """A dataset that behaves like the real one: overwriting included, and every version kept."""

    LARGE = 1000  # files from this size get a SHA-256; smaller ones only a Git fingerprint

    def __init__(self):
        self.private = True
        self.versions = [{".gitattributes": b"* text", "_test/roundtrip.bin": b"r" * 2000}]
        self.commits = []
        self.problems = []  # raised one by one, on each commit
        self.before_commit = lambda: None
        self.stored = lambda path, content: content  # what really gets kept
        self.git_hash = "sha1"
        self.asked = []  # how many files each question covered

    @property
    def files(self):
        return self.versions[-1]

    @property
    def sha(self):
        return f"{len(self.versions):040d}"

    def change(self, path, content):
        """Someone else adds, changes or (with None) deletes a file."""
        files = {**self.files, path: content}
        self.versions.append({p: c for p, c in files.items() if c is not None})

    def at(self, revision):
        if not 1 <= int(revision) <= len(self.versions):
            raise http_error(404, RevisionNotFoundError)
        return self.versions[int(revision) - 1]

    def describe(self, path, content):
        blob = b"blob %d\0" % len(content) + content
        large = {"size": len(content), "oid": hashlib.sha256(content).hexdigest(), "pointerSize": 130}
        return RepoFile(path=path, size=len(content), oid=hashlib.new(self.git_hash, blob).hexdigest(),
                        lfs=large if len(content) >= self.LARGE else None)

    def dataset_info(self, repo_id, timeout):
        assert repo_id == DATASET
        return SimpleNamespace(private=self.private, sha=self.sha)

    def list_repo_tree(self, repo_id, repo_type, revision, recursive):
        assert (repo_id, repo_type, recursive) == (DATASET, "dataset", True)
        files = self.at(revision)
        self.asked.append(len(files))
        yield RepoFolder(path="raw", oid="0" * 40)
        for path, content in files.items():
            yield self.describe(path, content)

    def get_paths_info(self, repo_id, paths, repo_type, revision):
        assert (repo_id, repo_type) == (DATASET, "dataset")
        assert 0 < len(paths) <= hf_upload.BATCH
        self.asked.append(len(paths))
        files = self.at(revision)
        return [self.describe(path, files[path]) for path in paths if path in files]

    def create_commit(self, repo_id, operations, commit_message, repo_type, parent_commit):
        assert (repo_id, repo_type) == (DATASET, "dataset")
        self.before_commit()
        if self.problems:
            raise self.problems.pop(0)
        if parent_commit != self.sha:
            raise http_error(412)
        added = {}
        for op in operations:
            with op.as_file() as f:
                added[op.path_in_repo] = f.read()
        self.commits.append(sorted(added))
        kept = {path: self.stored(path, content) for path, content in added.items()}
        self.versions.append(self.files | {p: c for p, c in kept.items() if c is not None})
        return SimpleNamespace(oid=self.sha)


@pytest.fixture
def hub(monkeypatch):
    fake = FakeHub()

    def api(token):
        assert token is True  # insist on the saved login
        return fake

    monkeypatch.setattr(hf_upload, "HfApi", api)
    return fake


def add_capture(root, day, number=1, content=None, error=None, source="vahan"):
    """What the collector leaves after one try: the export, its table and its record."""
    name = f"{source}-{day}-{number}"
    content = content or f"export {name}".encode()
    sha256 = None if error == "offline" else save_raw(root, content)
    if error is None:
        write_once(root / "table" / f"source={source}" / f"known_month={day[:7]}" / f"{name}.parquet", b"table")
    record = {"snapshot_id": name, "source": source, "known_at": f"{day}T20:00:00+05:30",
              "sha256": sha256, "error": error}
    write_once(root / "captures" / day / f"{name}.json", json.dumps(record).encode())


@pytest.fixture
def root(tmp_path):
    """An archive with one capture: a large export, a small table and a small record."""
    add_capture(tmp_path, DAY, content=BIG)
    return tmp_path


@pytest.fixture
def reads(root, monkeypatch):
    """The archive files that were read, by path in the archive."""
    seen = []
    real = Path.read_bytes

    def read_bytes(path):
        if path.is_relative_to(root):
            seen.append(path.relative_to(root).as_posix())
        return real(path)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    return seen


def local(root):
    """The archive itself, without the uploader's own note."""
    files = {p.relative_to(root).as_posix(): p for p in root.rglob("*") if p.is_file()}
    return {name: p.read_bytes() for name, p in files.items() if name != hf_upload.NOTE}


def no_wait(seconds):
    pytest.fail("tried again")


def test_new_files_go_up_in_one_commit_with_the_same_paths(hub, root):
    before = dict(hub.files)
    assert upload(root, DATASET, "vahan") == "3 new files sent and checked"
    assert hub.commits == [sorted([RAW, TABLE, RECORD])]
    assert hub.files == before | local(root)


def test_second_run_sends_only_what_is_new(hub, root):
    upload(root, DATASET, "vahan")
    add_capture(root, "2026-12-24")
    assert upload(root, DATASET, "vahan") == "3 new files sent and checked, earlier files unchanged"
    assert len(hub.commits[1]) == 3
    assert "captures/2026-12-24/vahan-2026-12-24-1.json" in hub.commits[1]


def test_second_run_on_the_same_day_is_sent_too(hub, root):
    upload(root, DATASET, "vahan")
    add_capture(root, DAY, number=2)
    assert upload(root, DATASET, "vahan") == "3 new files sent and checked, earlier files unchanged"
    assert hub.files.keys() >= local(root).keys()


def test_nothing_new_makes_no_commit(hub, root, reads):
    upload(root, DATASET, "vahan")
    reads.clear()
    assert upload(root, DATASET, "vahan") == "0 new files sent and checked, earlier files unchanged"
    assert len(hub.commits) == 1
    assert reads == []


def test_a_run_does_the_same_work_however_big_the_archive_is(hub, root, reads):
    """The point of the design: nothing here may grow with the days already collected."""
    work = []
    for day in [f"2027-{month:02d}-{day:02d}" for month in (1, 2, 3) for day in range(1, 21)]:
        reads.clear()
        hub.asked.clear()
        add_capture(root, day)
        upload(root, DATASET, "vahan")
        work.append((len(reads), sum(hub.asked)))
    assert len(work) == 60
    assert set(work[1:]) == {work[1]}


def test_finished_days_are_not_needed_on_this_pc(hub, root):
    upload(root, DATASET, "vahan")
    for folder in ("raw", "table", "captures"):
        shutil.rmtree(root / folder)
    add_capture(root, "2026-12-24")
    assert upload(root, DATASET, "vahan") == "3 new files sent and checked, earlier files unchanged"
    assert {RAW, TABLE, RECORD} <= hub.files.keys()


def test_days_dated_before_a_finished_day_are_still_sent(hub, root):
    """The PC's clock was wrong once, then corrected."""
    add_capture(root, "2031-01-01")
    upload(root, DATASET, "vahan")
    add_capture(root, "2026-12-24")
    assert upload(root, DATASET, "vahan").startswith("3 new files sent")


def test_failed_tries_send_only_what_they_saved(hub, tmp_path):
    add_capture(tmp_path, DAY, 1, error="offline")
    add_capture(tmp_path, DAY, 2, error="page changed")
    assert upload(tmp_path, DATASET, "vahan") == "3 new files sent and checked"
    assert not any(name.startswith("table/") for name in hub.files)


def test_same_export_on_two_days_is_sent_once(hub, root):
    upload(root, DATASET, "vahan")
    add_capture(root, "2026-12-24", content=BIG)
    assert upload(root, DATASET, "vahan") == "2 new files sent and checked, earlier files unchanged"


def test_many_files_are_looked_up_in_batches(hub, root, monkeypatch):
    monkeypatch.setattr(hf_upload, "BATCH", 2)
    assert upload(root, DATASET, "vahan") == "3 new files sent and checked"


def test_small_files_are_checked_when_the_dataset_uses_sha256_git_ids(hub, root):
    hub.git_hash = "sha256"
    assert upload(root, DATASET, "vahan") == "3 new files sent and checked"


def test_unfinished_and_other_files_stay_on_this_pc(hub, root):
    (root / "captures" / DAY / ".tmp-abc").write_bytes(b"half")
    (root / "captures" / "desktop.ini").write_bytes(b"windows")
    (root / "notes.txt").write_bytes(b"mine")
    assert upload(root, DATASET, "vahan") == "3 new files sent and checked"


@pytest.mark.parametrize("private", [False, None])
def test_dataset_that_is_not_clearly_private_gets_nothing(hub, root, private):
    hub.private = private
    with pytest.raises(UploadError, match="not private"):
        upload(root, DATASET, "vahan", sleep=no_wait)
    assert hub.commits == []


def test_privacy_is_checked_again_before_each_attempt(hub, root):
    hub.problems = [http_error(503)]

    def sleep(seconds):
        hub.private = False

    with pytest.raises(UploadError, match="not private"):
        upload(root, DATASET, "vahan", sleep=sleep)
    assert hub.commits == []


@pytest.mark.parametrize("path", [RECORD, RAW])
@pytest.mark.parametrize("same_size", [True, False])
def test_different_content_at_a_path_stops_everything(hub, root, path, same_size):
    ours = local(root)[path]
    theirs = b"?" * (len(ours) if same_size else len(ours) + 1)
    hub.change(path, theirs)
    with pytest.raises(UploadError, match=f"different content.*{path}"):
        upload(root, DATASET, "vahan", sleep=no_wait)
    assert hub.commits == []
    assert hub.files[path] == theirs


def test_file_that_appears_while_uploading_is_not_overwritten(hub, root):
    def someone_else():
        hub.before_commit = lambda: None
        hub.change(RECORD, b"theirs")

    hub.before_commit = someone_else
    with pytest.raises(UploadError, match="different content"):
        upload(root, DATASET, "vahan", sleep=lambda s: None)
    assert hub.files[RECORD] == b"theirs"


@pytest.mark.parametrize("path", [RECORD, RAW])
@pytest.mark.parametrize("content", [b"?", None])
def test_earlier_file_changed_or_deleted_by_someone_is_found(hub, root, path, content):
    upload(root, DATASET, "vahan")
    hub.change(path, content)
    add_capture(root, "2026-12-24")
    with pytest.raises(UploadError, match=f"changed or deleted.*{path}"):
        upload(root, DATASET, "vahan", sleep=no_wait)
    assert len(hub.commits) == 1


def test_harmless_change_by_someone_else_is_accepted(hub, root):
    upload(root, DATASET, "vahan")
    hub.change("README.md", b"hello")
    add_capture(root, "2026-12-24")
    assert upload(root, DATASET, "vahan") == "3 new files sent and checked, earlier files unchanged"
    hub.asked.clear()
    upload(root, DATASET, "vahan")
    assert hub.asked == []  # the full comparison happened once


def test_files_that_are_not_ours_may_change(hub, root):
    """Hugging Face itself edits .gitattributes when large files arrive."""
    upload(root, DATASET, "vahan")
    hub.change(".gitattributes", b"* text\nraw/a filter=lfs")
    assert upload(root, DATASET, "vahan") == "0 new files sent and checked, earlier files unchanged"


def test_rewritten_history_is_not_reported_as_good(hub, root):
    upload(root, DATASET, "vahan")
    hub.versions = [hub.files]
    with pytest.raises(UploadError, match="history"):
        upload(root, DATASET, "vahan", sleep=no_wait)


@pytest.mark.parametrize("damage", [lambda content: content[:-1] + b"!", lambda content: None])
@pytest.mark.parametrize("target", ["raw/", "captures/"])
def test_file_that_did_not_arrive_intact_is_never_a_success(hub, root, target, damage):
    hub.stored = lambda path, content: damage(content) if path.startswith(target) else content
    with pytest.raises(UploadError, match=f"after the upload.*{target}"):
        upload(root, DATASET, "vahan", sleep=no_wait)
    assert not (root / hf_upload.NOTE).exists()


def test_damaged_raw_file_on_this_pc_is_not_sent(hub, root):
    (root / RAW).write_bytes(b"damaged")
    with pytest.raises(UploadError, match="does not match its name"):
        upload(root, DATASET, "vahan", sleep=no_wait)
    assert hub.commits == []


def test_file_missing_on_this_pc_is_reported(hub, root):
    (root / TABLE).unlink()
    with pytest.raises(UploadError, match=f"{TABLE}.*missing"):
        upload(root, DATASET, "vahan", sleep=no_wait)
    assert hub.commits == []


@pytest.mark.parametrize("text", ["{half", "[]", "{}"])
def test_damaged_record_is_reported(hub, root, text):
    (root / RECORD).write_text(text)
    with pytest.raises(UploadError, match=f"{RECORD}.*damaged"):
        upload(root, DATASET, "vahan", sleep=no_wait)
    assert hub.commits == []


@pytest.mark.parametrize("problem", [httpx2.ConnectError("offline"), http_error(503), RuntimeError("xet failed")])
def test_passing_problem_is_tried_again_after_a_wait(hub, root, problem):
    hub.problems = [problem]
    waits = []
    assert upload(root, DATASET, "vahan", wait=30, sleep=waits.append) == "3 new files sent and checked"
    assert waits == [30]


def test_gives_up_after_the_last_attempt_and_a_later_run_catches_up(hub, root):
    upload(root, DATASET, "vahan")
    add_capture(root, "2026-12-24")
    before = local(root)
    hub.problems = [http_error(503)] * 3
    waits = []
    with pytest.raises(UploadError, match="503 error"):
        upload(root, DATASET, "vahan", sleep=waits.append)
    assert len(waits) == 2
    assert local(root) == before
    add_capture(root, "2026-12-25")
    assert upload(root, DATASET, "vahan") == "6 new files sent and checked, earlier files unchanged"


def test_commit_that_worked_but_lost_its_reply_is_not_repeated(hub, root):
    upload(root, DATASET, "vahan")
    add_capture(root, "2026-12-24")
    real = hub.create_commit

    def lost_reply(**kwargs):
        real(**kwargs)
        hub.create_commit = real
        raise httpx2.ReadTimeout("no reply")

    hub.create_commit = lost_reply
    assert upload(root, DATASET, "vahan", sleep=lambda s: None) == "0 new files sent and checked, earlier files unchanged"
    assert len(hub.commits) == 2


@pytest.mark.parametrize(
    "problem", [http_error(401), http_error(403), http_error(404, RepositoryNotFoundError)]
)
def test_refused_access_is_not_tried_again(hub, root, problem):
    hub.problems = [problem]
    with pytest.raises(UploadError, match="hf auth login"):
        upload(root, DATASET, "vahan", sleep=no_wait)


def test_missing_login_says_what_to_run(hub, root, monkeypatch):
    def refuse(**kwargs):
        raise LocalTokenNotFoundError("Token is required")

    monkeypatch.setattr(hub, "dataset_info", lambda *a, **k: refuse())
    with pytest.raises(UploadError, match="hf auth login"):
        upload(root, DATASET, "vahan", sleep=no_wait)


def test_token_never_shows_in_an_error(hub, root):
    fake_token = "hf_" + "a1B2" * 8
    hub.problems = [RuntimeError(f"Illegal header value b'Bearer {fake_token}'")]
    with pytest.raises(UploadError) as caught:
        upload(root, DATASET, "vahan", attempts=1)
    assert fake_token not in str(caught.value)
    assert "Illegal header value" in str(caught.value)


def test_empty_archive_is_not_a_success(hub, tmp_path):
    """Most likely the wrong folder."""
    with pytest.raises(UploadError, match="no archive files"):
        upload(tmp_path, DATASET, "vahan", sleep=no_wait)


@pytest.mark.parametrize("text", ["", "{half", "[]", "{}", '{"dataset": "someone/archive", "commit": 5, "days": 6}'])
def test_unreadable_note_means_everything_here_is_checked_again(hub, root, reads, text):
    upload(root, DATASET, "vahan")
    (root / hf_upload.NOTE).write_text(text)
    reads.clear()
    assert upload(root, DATASET, "vahan") == "0 new files sent and checked"
    assert {RAW, TABLE, RECORD} <= set(reads)


def test_note_about_another_dataset_is_not_used(hub, root):
    note = {"dataset": "someone/else", "commit": hub.sha, "days": {DAY: 1}}
    (root / hf_upload.NOTE).write_text(json.dumps(note))
    assert upload(root, DATASET, "vahan") == "3 new files sent and checked"


def test_note_that_cannot_be_saved_does_not_stop_the_upload(hub, root):
    (root / hf_upload.NOTE).mkdir()
    assert upload(root, DATASET, "vahan") == "3 new files sent and checked"
    assert sorted(p.name for p in root.iterdir()) == sorted([hf_upload.NOTE, "captures", "raw", "table"])


def test_folder_that_takes_no_new_files_does_not_stop_the_upload(hub, root, monkeypatch):
    def refuse(**kwargs):
        raise PermissionError("read-only")

    monkeypatch.setattr(hf_upload.tempfile, "mkstemp", refuse)
    assert upload(root, DATASET, "vahan", sleep=no_wait) == "3 new files sent and checked"


def test_note_stays_on_this_pc(hub, root):
    upload(root, DATASET, "vahan")
    upload(root, DATASET, "vahan")
    assert (root / hf_upload.NOTE).is_file()
    assert hf_upload.NOTE not in hub.files


def test_a_damaged_feed_does_not_stop_another_feeds_upload(hub, root):
    add_capture(root, DAY, source="flights")
    next(root.glob("table/source=flights/*/*.parquet")).unlink()
    assert upload(root, DATASET, "vahan") == "3 new files sent and checked"
    with pytest.raises(UploadError, match="source=flights.*missing"):
        upload(root, DATASET, "flights", sleep=no_wait)


def test_each_feed_has_its_own_finished_days(hub, root):
    upload(root, DATASET, "vahan")
    add_capture(root, DAY, source="flights")
    assert upload(root, DATASET, "vahan").startswith("0 new files")
    assert upload(root, DATASET, "flights").startswith("3 new files")
    assert upload(root, DATASET, "flights").startswith("0 new files")
