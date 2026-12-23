"""Copy the archive to a private Hugging Face dataset, and check that it arrived intact.

Files are only added. Every run compares the whole archive, so it also sends anything an
earlier run could not. Uses the login saved by "hf auth login"; no token is handled here.
"""

from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Callable
from pathlib import Path

from huggingface_hub import CommitOperationAdd, HfApi
from huggingface_hub.errors import HfHubHTTPError, LocalTokenNotFoundError
from huggingface_hub.hf_api import RepoFile

FOLDERS = ("raw", "table", "captures")
TIMEOUT_SECONDS = 30


class UploadError(RuntimeError):
    """The archive is not fully and provably on Hugging Face."""


def _local_files(root: Path) -> dict[str, Path]:
    """Finished archive files by their path in the archive. Leaves out half-written ones."""
    files = {
        path.relative_to(root).as_posix(): path
        for folder in FOLDERS
        for path in sorted((root / folder).rglob("*"))
        if path.is_file() and not path.name.startswith(".tmp-")
    }
    if not files:
        raise UploadError(f"no archive files in {root}")
    for name, path in files.items():
        if name.startswith("raw/") and hashlib.sha256(path.read_bytes()).hexdigest() != path.name:
            raise UploadError(f"{name} on this PC does not match its name; the file is damaged")
    return files


def _remote_files(api: HfApi, dataset: str, version: str) -> dict[str, RepoFile]:
    tree = api.list_repo_tree(dataset, repo_type="dataset", revision=version, recursive=True)
    return {item.path: item for item in tree if isinstance(item, RepoFile)}


def _is_same(path: Path, remote: RepoFile) -> bool:
    """Compare fingerprints of the whole content.

    Hugging Face gives a SHA-256 for large files. For small ones it gives only the Git id,
    which is a hash of the size and the content.
    """
    content = path.read_bytes()
    if remote.lfs is not None:
        return hashlib.sha256(content).hexdigest() == remote.lfs.sha256
    git_hash = "sha256" if len(remote.blob_id) == 64 else "sha1"
    blob = b"blob %d\0" % len(content) + content
    return hashlib.new(git_hash, blob, usedforsecurity=False).hexdigest() == remote.blob_id


def _listed(names: list[str]) -> str:
    more = f" and {len(names) - 3} more" if len(names) > 3 else ""
    return ", ".join(names[:3]) + more


def _upload_once(api: HfApi, root: Path, dataset: str) -> str:
    info = api.dataset_info(dataset, timeout=TIMEOUT_SECONDS)
    if info.private is not True or info.sha is None:
        raise UploadError(f"{dataset} is not private, so nothing was sent")

    files = _local_files(root)
    remote = _remote_files(api, dataset, info.sha)
    different = [name for name, path in files.items() if name in remote and not _is_same(path, remote[name])]
    if different:
        raise UploadError(f"Hugging Face has different content, so nothing was sent: {_listed(different)}")

    new = [name for name in files if name not in remote]
    if new:
        commit = api.create_commit(
            repo_id=dataset,
            repo_type="dataset",
            operations=[CommitOperationAdd(path_in_repo=name, path_or_fileobj=files[name]) for name in new],
            commit_message=f"Add {len(new)} archive files",
            # Refused if anything changed since we compared, so nothing can be overwritten.
            parent_commit=info.sha,
        )
        remote = _remote_files(api, dataset, commit.oid)
        bad = [name for name, path in files.items() if name not in remote or not _is_same(path, remote[name])]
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

    Raises UploadError if anything is missing, different or unchecked. Only reads local files.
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
