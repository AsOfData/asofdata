"""Copying the archive to Hugging Face: only add, one commit, and check every file."""

import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest
from huggingface_hub.errors import HfHubHTTPError, LocalTokenNotFoundError, RepositoryNotFoundError
from huggingface_hub.hf_api import RepoFile, RepoFolder

from openbb_vahan import hf_upload
from openbb_vahan.archive import save_raw, write_once
from openbb_vahan.hf_upload import UploadError, upload

DATASET = "someone/archive"
BIG = b"PK" + b"x" * 5000
BIG_HASH = hashlib.sha256(BIG).hexdigest()
BIG_PATH = f"raw/{BIG_HASH[:2]}/{BIG_HASH}"


def http_error(status, kind=HfHubHTTPError):
    request = httpx2.Request("POST", "https://huggingface.co/api")
    return kind(f"{status} error", response=httpx2.Response(status, request=request))


class FakeHub:
    """A dataset that behaves like the real one, overwriting included."""

    LARGE = 1000  # files from this size get a SHA-256; smaller ones only a Git fingerprint

    def __init__(self):
        self.private = True
        self.files = {".gitattributes": b"* text", "_test/roundtrip.bin": b"r" * 2000}
        self.version = 1
        self.commits = []
        self.problems = []  # raised one by one, on each commit
        self.before_commit = lambda: None
        self.stored = lambda path, content: content  # what really gets kept
        self.git_hash = "sha1"

    @property
    def sha(self):
        return f"{self.version:040d}"

    def dataset_info(self, repo_id, timeout):
        assert repo_id == DATASET
        return SimpleNamespace(private=self.private, sha=self.sha)

    def list_repo_tree(self, repo_id, repo_type, revision, recursive):
        assert (repo_id, repo_type, recursive) == (DATASET, "dataset", True)
        assert revision == self.sha
        yield RepoFolder(path="raw", oid="0" * 40)
        for path, content in self.files.items():
            blob = b"blob %d\0" % len(content) + content
            large = {"size": len(content), "oid": hashlib.sha256(content).hexdigest(), "pointerSize": 130}
            yield RepoFile(path=path, size=len(content), oid=hashlib.new(self.git_hash, blob).hexdigest(),
                           lfs=large if len(content) >= self.LARGE else None)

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
        for path, content in added.items():
            kept = self.stored(path, content)
            if kept is not None:
                self.files[path] = kept
        self.version += 1
        return SimpleNamespace(oid=self.sha)


@pytest.fixture
def hub(monkeypatch):
    fake = FakeHub()

    def api(token):
        assert token is True  # insist on the saved login
        return fake

    monkeypatch.setattr(hf_upload, "HfApi", api)
    return fake


@pytest.fixture
def root(tmp_path):
    """An archive with one large file and two small ones."""
    save_raw(tmp_path, BIG)
    write_once(tmp_path / "table" / "source=vahan" / "a.parquet", b"small table")
    write_once(tmp_path / "captures" / "2026-12-23" / "a.json", b"{}\n")
    return tmp_path


def local(root):
    """The archive itself, without the uploader's own notes."""
    files = {p.relative_to(root).as_posix(): p for p in root.rglob("*") if p.is_file()}
    return {name: p.read_bytes() for name, p in files.items() if name != hf_upload.NOTES}


def no_wait(seconds):
    pytest.fail("tried again")


def test_new_files_go_up_in_one_commit_with_the_same_paths(hub, root):
    before = dict(hub.files)
    assert upload(root, DATASET) == "3 new files sent, all 3 checked"
    assert hub.commits == [sorted(local(root))]
    assert hub.files == before | local(root)


def test_second_run_sends_only_what_is_new(hub, root):
    upload(root, DATASET)
    write_once(root / "captures" / "2026-12-24" / "b.json", b"{ }\n")
    assert upload(root, DATASET) == "1 new files sent, all 4 checked"
    assert hub.commits[1] == ["captures/2026-12-24/b.json"]


def test_nothing_new_makes_no_commit_but_is_still_checked(hub, root):
    upload(root, DATASET)
    assert upload(root, DATASET) == "0 new files sent, all 3 checked"
    assert len(hub.commits) == 1


def test_small_files_are_checked_when_the_dataset_uses_sha256_git_ids(hub, root):
    hub.git_hash = "sha256"
    assert upload(root, DATASET) == "3 new files sent, all 3 checked"


def test_unfinished_and_other_files_stay_on_this_pc(hub, root):
    (root / "captures" / ".tmp-abc").write_bytes(b"half")
    (root / "notes.txt").write_bytes(b"mine")
    assert upload(root, DATASET) == "3 new files sent, all 3 checked"


@pytest.mark.parametrize("private", [False, None])
def test_dataset_that_is_not_clearly_private_gets_nothing(hub, root, private):
    hub.private = private
    with pytest.raises(UploadError, match="not private"):
        upload(root, DATASET, sleep=no_wait)
    assert hub.commits == []


def test_privacy_is_checked_again_before_each_attempt(hub, root):
    hub.problems = [http_error(503)]

    def sleep(seconds):
        hub.private = False

    with pytest.raises(UploadError, match="not private"):
        upload(root, DATASET, sleep=sleep)
    assert hub.commits == []


@pytest.mark.parametrize("path", ["captures/2026-12-23/a.json", BIG_PATH])
@pytest.mark.parametrize("same_size", [True, False])
def test_different_content_at_a_path_stops_everything(hub, root, path, same_size):
    ours = local(root)[path]
    theirs = b"?" * (len(ours) if same_size else len(ours) + 1)
    hub.files[path] = theirs
    with pytest.raises(UploadError, match=f"different content.*{path}"):
        upload(root, DATASET, sleep=no_wait)
    assert hub.commits == []
    assert hub.files[path] == theirs


def test_file_that_appears_while_uploading_is_not_overwritten(hub, root):
    def someone_else():
        hub.files["captures/2026-12-23/a.json"] = b"theirs"
        hub.version += 1
        hub.before_commit = lambda: None

    hub.before_commit = someone_else
    with pytest.raises(UploadError, match="different content"):
        upload(root, DATASET, sleep=lambda s: None)
    assert hub.files["captures/2026-12-23/a.json"] == b"theirs"


@pytest.mark.parametrize("damage", [lambda content: content[:-1] + b"!", lambda content: None])
@pytest.mark.parametrize("target", ["raw/", "captures/"])
def test_file_that_did_not_arrive_intact_is_never_a_success(hub, root, target, damage):
    hub.stored = lambda path, content: damage(content) if path.startswith(target) else content
    with pytest.raises(UploadError, match=f"after the upload.*{target}"):
        upload(root, DATASET, sleep=no_wait)


def test_damaged_raw_file_on_this_pc_is_not_sent(hub, root):
    [raw] = root.glob("raw/*/*")
    raw.write_bytes(b"damaged")
    with pytest.raises(UploadError, match="does not match its name"):
        upload(root, DATASET, sleep=no_wait)
    assert hub.commits == []


@pytest.mark.parametrize("problem", [httpx2.ConnectError("offline"), http_error(503), RuntimeError("xet failed")])
def test_passing_problem_is_tried_again_after_a_wait(hub, root, problem):
    hub.problems = [problem]
    waits = []
    assert upload(root, DATASET, wait=30, sleep=waits.append) == "3 new files sent, all 3 checked"
    assert waits == [30]


def test_gives_up_after_the_last_attempt_and_the_next_run_catches_up(hub, root):
    before = local(root)
    hub.problems = [http_error(503)] * 3
    waits = []
    with pytest.raises(UploadError, match="503 error"):
        upload(root, DATASET, sleep=waits.append)
    assert len(waits) == 2
    assert local(root) == before
    assert upload(root, DATASET) == "3 new files sent, all 3 checked"


def test_commit_that_worked_but_lost_its_reply_is_not_repeated(hub, root):
    real = hub.create_commit

    def lost_reply(**kwargs):
        real(**kwargs)
        hub.create_commit = real
        raise httpx2.ReadTimeout("no reply")

    hub.create_commit = lost_reply
    assert upload(root, DATASET, sleep=lambda s: None) == "0 new files sent, all 3 checked"
    assert len(hub.commits) == 1


@pytest.mark.parametrize(
    "problem", [http_error(401), http_error(403), http_error(404, RepositoryNotFoundError)]
)
def test_refused_access_is_not_tried_again(hub, root, problem):
    hub.problems = [problem]
    with pytest.raises(UploadError, match="hf auth login"):
        upload(root, DATASET, sleep=no_wait)


def test_missing_login_says_what_to_run(hub, root, monkeypatch):
    def refuse(**kwargs):
        raise LocalTokenNotFoundError("Token is required")

    monkeypatch.setattr(hub, "dataset_info", lambda *a, **k: refuse())
    with pytest.raises(UploadError, match="hf auth login"):
        upload(root, DATASET, sleep=no_wait)


def test_token_never_shows_in_an_error(hub, root):
    fake_token = "hf_" + "a1B2" * 8
    hub.problems = [RuntimeError(f"Illegal header value b'Bearer {fake_token}'")]
    with pytest.raises(UploadError) as caught:
        upload(root, DATASET, attempts=1)
    assert fake_token not in str(caught.value)
    assert "Illegal header value" in str(caught.value)


def test_empty_archive_is_not_a_success(hub, tmp_path):
    """Most likely the wrong folder."""
    with pytest.raises(UploadError, match="no archive files"):
        upload(tmp_path, DATASET, sleep=no_wait)


DAY = 24 * 60 * 60


@pytest.fixture
def clock(monkeypatch):
    """A clock the test can move."""
    now = SimpleNamespace(time=1_800_000_000.0)
    monkeypatch.setattr(hf_upload.time, "time", lambda: now.time)
    return now


@pytest.fixture
def reads(root, monkeypatch):
    """The archive files that were opened and read, by path in the archive."""
    seen = []
    real = Path.read_bytes

    def read_bytes(path):
        if path.is_relative_to(root):
            seen.append(path.relative_to(root).as_posix())
        return real(path)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    return seen


def damage_silently(path):
    """Change the content but not the size or date, as a failing disk would."""
    before = path.stat()
    path.write_bytes(b"?" * before.st_size)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))


def test_each_file_is_read_once_to_compare_it(hub, root, reads):
    upload(root, DATASET)
    assert sorted(reads) == sorted({BIG_PATH, "captures/2026-12-23/a.json", "table/source=vahan/a.parquet"})


def test_next_run_reads_only_the_new_file(hub, root, reads):
    upload(root, DATASET)
    write_once(root / "captures" / "2026-12-24" / "b.json", b"{ }\n")
    reads.clear()
    assert upload(root, DATASET) == "1 new files sent, all 4 checked"
    assert reads == ["captures/2026-12-24/b.json"]


@pytest.mark.parametrize("path", ["captures/2026-12-23/a.json", BIG_PATH])
def test_file_changed_on_hugging_face_is_found_without_reading_ours(hub, root, reads, path):
    upload(root, DATASET)
    hub.files[path] = b"?" * len(hub.files[path])
    reads.clear()
    with pytest.raises(UploadError, match=f"different content.*{path}"):
        upload(root, DATASET, sleep=no_wait)
    assert reads == []


def test_file_with_a_new_date_is_read_again(hub, root):
    upload(root, DATASET)
    path = root / "captures" / "2026-12-23" / "a.json"
    before = path.stat()
    path.write_bytes(b"?" * before.st_size)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
    with pytest.raises(UploadError, match="different content"):
        upload(root, DATASET, sleep=no_wait)


def test_file_with_a_new_size_is_read_again(hub, root):
    upload(root, DATASET)
    path = root / "captures" / "2026-12-23" / "a.json"
    before = path.stat()
    path.write_bytes(b"longer than before")
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    with pytest.raises(UploadError, match="different content"):
        upload(root, DATASET, sleep=no_wait)


@pytest.mark.parametrize("pattern", ["raw/*/*", "captures/*/*"])
def test_silent_damage_is_found_within_30_days(hub, root, clock, pattern):
    upload(root, DATASET)
    [path] = root.glob(pattern)
    damage_silently(path)
    clock.time += 30 * DAY
    with pytest.raises(UploadError, match="damaged|different content"):
        upload(root, DATASET, sleep=no_wait)


def test_the_30_days_count_from_the_last_read_not_the_last_run(hub, root, clock, reads):
    upload(root, DATASET)
    clock.time += 20 * DAY
    upload(root, DATASET)
    reads.clear()
    clock.time += 10 * DAY
    upload(root, DATASET)
    assert len(reads) == 3


def test_read_dates_in_the_future_are_not_trusted(hub, root, clock, reads):
    """The PC's clock was wrong once, then corrected."""
    upload(root, DATASET)
    reads.clear()
    clock.time -= 400 * DAY
    upload(root, DATASET)
    assert len(reads) == 3


@pytest.mark.parametrize("notes", ["", "{half", "[]", '{"captures/2026-12-23/a.json": 5}',
                                   '{"captures/2026-12-23/a.json": {"size": 3}}'])
def test_unreadable_notes_are_made_again(hub, root, reads, notes):
    upload(root, DATASET)
    (root / hf_upload.NOTES).write_text(notes)
    reads.clear()
    assert upload(root, DATASET) == "0 new files sent, all 3 checked"
    assert len(reads) == 3
    assert len(json.loads((root / hf_upload.NOTES).read_text())) == 3


def test_notes_that_cannot_be_saved_do_not_stop_the_upload(hub, root):
    (root / hf_upload.NOTES).mkdir()
    assert upload(root, DATASET) == "3 new files sent, all 3 checked"
    assert sorted(p.name for p in root.iterdir()) == sorted([hf_upload.NOTES, "captures", "raw", "table"])


def test_folder_that_takes_no_new_files_does_not_stop_the_upload(hub, root, monkeypatch):
    def refuse(**kwargs):
        raise PermissionError("read-only")

    monkeypatch.setattr(hf_upload.tempfile, "mkstemp", refuse)
    assert upload(root, DATASET, sleep=no_wait) == "3 new files sent, all 3 checked"


def test_failed_upload_keeps_the_notes(hub, root, reads):
    hub.problems = [http_error(503)]
    with pytest.raises(UploadError):
        upload(root, DATASET, attempts=1)
    reads.clear()
    assert upload(root, DATASET) == "3 new files sent, all 3 checked"
    assert reads == []


def test_notes_stay_on_this_pc(hub, root):
    upload(root, DATASET)
    upload(root, DATASET)
    assert (root / hf_upload.NOTES).is_file()
    assert hf_upload.NOTES not in hub.files
