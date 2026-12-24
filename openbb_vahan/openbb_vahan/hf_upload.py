"""Copy the archive to a private Hugging Face dataset, and check that it arrived intact.

Files are only added. Every run compares the whole archive, so it also sends anything an
earlier run could not. Uses the login saved by "hf auth login"; no token is handled here.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from huggingface_hub import CommitOperationAdd, HfApi
from huggingface_hub.errors import HfHubHTTPError, LocalTokenNotFoundError
from huggingface_hub.hf_api import RepoFile

FOLDERS = ("raw", "table", "captures")
TIMEOUT_SECONDS = 30
NOTES = ".fingerprints.json"  # what we know about each file; safe to delete, and never uploaded
READ_AGAIN_SECONDS = 30 * 24 * 60 * 60  # so damage that leaves the size and date alone is still found


class UploadError(RuntimeError):
    """The archive is not fully and provably on Hugging Face."""


@dataclass(frozen=True)
class Fingerprint:
    """A file's content in short, and the size, date and time it had when we read it."""

    size: int
    mtime_ns: int
    read_at: float
    sha256: str
    git_sha1: str
    git_sha256: str

    def is_current(self, now: os.stat_result) -> bool:
        """Whether the file can be taken as unchanged without reading it again."""
        return (
            (self.size, self.mtime_ns) == (now.st_size, now.st_mtime_ns)
            and 0 <= time.time() - self.read_at < READ_AGAIN_SECONDS
        )


def _read(path: Path) -> Fingerprint:
    before = path.stat()
    content = path.read_bytes()
    blob = b"blob %d\0" % len(content) + content
    return Fingerprint(
        size=before.st_size,
        mtime_ns=before.st_mtime_ns,
        read_at=time.time(),
        sha256=hashlib.sha256(content).hexdigest(),
        git_sha1=hashlib.sha1(blob, usedforsecurity=False).hexdigest(),
        git_sha256=hashlib.sha256(blob).hexdigest(),
    )


def _load_notes(root: Path) -> dict[str, Fingerprint]:
    try:
        notes = json.loads((root / NOTES).read_text(encoding="utf-8"))
        return {name: Fingerprint(**values) for name, values in notes.items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}  # missing or damaged: every file is read again


def _save_notes(root: Path, files: dict[str, Fingerprint]) -> None:
    """Replace the notes in one step. Without them the next run is slower, not wrong."""
    try:
        handle, temp_name = tempfile.mkstemp(dir=root, prefix=".tmp-")
    except OSError:
        return
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            json.dump({name: asdict(file) for name, file in files.items()}, f)
        os.replace(temp_name, root / NOTES)
    except OSError:
        os.unlink(temp_name)


def _local_files(root: Path) -> dict[str, Fingerprint]:
    """Finished archive files by their path in the archive. Leaves out half-written ones.

    Reads a file only if it is new, looks changed, or was last read 30 days ago.
    """
    paths = {
        path.relative_to(root).as_posix(): path
        for folder in FOLDERS
        for path in sorted((root / folder).rglob("*"))
        if path.is_file() and not path.name.startswith(".tmp-")
    }
    if not paths:
        raise UploadError(f"no archive files in {root}")
    notes = _load_notes(root)
    files = {}
    for name, path in paths.items():
        known = notes.get(name)
        files[name] = known if known and known.is_current(path.stat()) else _read(path)
        if name.startswith("raw/") and files[name].sha256 != path.name:
            raise UploadError(f"{name} on this PC does not match its name; the file is damaged")
    _save_notes(root, files)
    return files


def _remote_files(api: HfApi, dataset: str, version: str) -> dict[str, RepoFile]:
    tree = api.list_repo_tree(dataset, repo_type="dataset", revision=version, recursive=True)
    return {item.path: item for item in tree if isinstance(item, RepoFile)}


def _is_same(local: Fingerprint, remote: RepoFile) -> bool:
    """Compare fingerprints of the whole content.

    Hugging Face gives a SHA-256 for large files. For small ones it gives only the Git id,
    which is a hash of the size and the content.
    """
    if remote.lfs is not None:
        return local.sha256 == remote.lfs.sha256
    return remote.blob_id in (local.git_sha1, local.git_sha256)


def _listed(names: list[str]) -> str:
    more = f" and {len(names) - 3} more" if len(names) > 3 else ""
    return ", ".join(names[:3]) + more


def _upload_once(api: HfApi, root: Path, dataset: str) -> str:
    info = api.dataset_info(dataset, timeout=TIMEOUT_SECONDS)
    if info.private is not True or info.sha is None:
        raise UploadError(f"{dataset} is not private, so nothing was sent")

    files = _local_files(root)
    remote = _remote_files(api, dataset, info.sha)
    different = [name for name, file in files.items() if name in remote and not _is_same(file, remote[name])]
    if different:
        raise UploadError(f"Hugging Face has different content, so nothing was sent: {_listed(different)}")

    new = [name for name in files if name not in remote]
    if new:
        commit = api.create_commit(
            repo_id=dataset,
            repo_type="dataset",
            operations=[CommitOperationAdd(path_in_repo=name, path_or_fileobj=root / name) for name in new],
            commit_message=f"Add {len(new)} archive files",
            # Refused if anything changed since we compared, so nothing can be overwritten.
            parent_commit=info.sha,
        )
        remote = _remote_files(api, dataset, commit.oid)
        bad = [name for name, file in files.items() if name not in remote or not _is_same(file, remote[name])]
        if bad:
            raise UploadError(f"missing or different on Hugging Face after the upload: {_listed(bad)}")
    return f"{len(new)} new files sent, all {len(files)} checked"


def _describe(error: Exception) -> str:
    """The reason, without any token a library may have put in it."""
    return re.sub(r"hf_\w+", "hf_***", f"{type(error).__name__}: {error}")


def _is_refused(error: Exception) -> bool:
    if isinstance(error, HfHubHTTPError):
        return error.response.status_code in (401, 403, 404)
    return isinstance(error, LocalTokenNotFoundError)


def upload(root: Path, dataset: str, attempts: int = 3, wait: float = 30,
           sleep: Callable[[float], None] = time.sleep) -> str:
    """Send every archive file the dataset does not have, then check them all. Returns a summary.

    Raises UploadError if anything is missing, different or unchecked. Never changes the archive;
    only its own notes about it, in NOTES.
    """
    for attempt in range(1, attempts + 1):
        try:
            return _upload_once(HfApi(token=True), root, dataset)
        except UploadError:
            raise  # trying again would not help
        except Exception as e:
            if _is_refused(e):
                raise UploadError(f"no access to {dataset}; run: hf auth login ({_describe(e)})") from e
            if attempt == attempts:
                raise UploadError(_describe(e)) from e
            sleep(wait)
    raise UploadError("no attempt was made")
