"""Copy the archive to a private Hugging Face dataset, and check that it arrived intact.

Files are only added, except the index, the catalogue and the JSON and Excel files, which are replaced as they grow. A run looks only at
days that are not finished, so it stays as quick
however much has been collected, and finished days are not needed on this PC. Every version of
a dataset has its own id: if the id is still the one we last confirmed, nothing in it changed.
Uses the login saved by "hf auth login"; no token is handled here.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from huggingface_hub import CommitOperationAdd, HfApi
from huggingface_hub.errors import HfHubHTTPError, LocalTokenNotFoundError, RevisionNotFoundError
from huggingface_hub.hf_api import RepoFile

from openbb_vahan.archive import exports_folder, is_wrong_half, raw_name, table_name
from openbb_vahan.record_index import INDEX, load, store

FOLDERS = ("raw/", "table/", "captures/", "joined/")
CATALOGUE = "catalogue.json"  # made again after each run by catalogue.py
NOTE = ".uploaded.json"  # what is confirmed on Hugging Face; kept in the data folder, never uploaded
TIMEOUT_SECONDS = 30
BATCH = 100  # files to ask about at once


class UploadError(RuntimeError):
    """The archive is not fully and provably on Hugging Face."""


@dataclass(frozen=True)
class Confirmed:
    """What earlier runs sent and checked."""

    dataset: str
    commit: str | None = None  # the version in which we last confirmed everything
    # Each feed's days, written vahan/2026-12-23, and a fingerprint of each one's list of records
    days: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Fingerprint:
    """A file's content in short, in each form Hugging Face may give."""

    sha256: str
    git_ids: tuple[str, str]


def _load_note(root: Path, dataset: str) -> Confirmed:
    try:
        note = Confirmed(**json.loads((root / NOTE).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return Confirmed(dataset)  # missing or damaged: every day on this PC is checked again
    usable = note.dataset == dataset and isinstance(note.commit, str) and isinstance(note.days, dict)
    return note if usable else Confirmed(dataset)


def _save_note(root: Path, note: Confirmed) -> None:
    """Replace the note in one step. Without it the next run is slower, not wrong."""
    try:
        handle, temp_name = tempfile.mkstemp(dir=root, prefix=".tmp-")
    except OSError:
        return
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            json.dump(asdict(note), f)
        os.replace(temp_name, root / NOTE)
    except OSError:
        os.unlink(temp_name)


def _records_by_day(root: Path, source: str) -> dict[str, list[str]]:
    """The names of one feed's records on this PC, for each day."""
    folders = [folder for folder in sorted(root.glob("captures/*")) if folder.is_dir()]
    return {folder.name: sorted(path.name for path in folder.glob(f"{source}-*.json")) for folder in folders}


def _files_of(root: Path, record_name: str) -> list[str]:
    """A record, and the files it says were saved with it."""
    try:
        record = json.loads((root / record_name).read_bytes())
        names = [record_name]
        if record["sha256"] is not None:
            names.append(raw_name(record["sha256"]))
        if record["error"] is None:
            names.append(table_name(record["source"], record["known_at"][:7], record["snapshot_id"]))
    except (ValueError, KeyError, TypeError) as e:
        raise UploadError(f"{record_name} on this PC is damaged") from e
    return names


def _read(root: Path, name: str) -> Fingerprint:
    try:
        content = (root / name).read_bytes()
    except FileNotFoundError as e:
        raise UploadError(f"{name} is missing on this PC") from e
    sha256 = hashlib.sha256(content).hexdigest()
    if name.startswith("raw/") and name != raw_name(sha256):
        raise UploadError(f"{name} on this PC does not match its name; the file is damaged")
    blob = b"blob %d\0" % len(content) + content
    git_ids = (hashlib.sha1(blob, usedforsecurity=False).hexdigest(), hashlib.sha256(blob).hexdigest())
    return Fingerprint(sha256, git_ids)


def _look_up(api: HfApi, dataset: str, version: str, names: list[str]) -> dict[str, RepoFile]:
    """Those of the named files that the dataset has."""
    found = []
    for start in range(0, len(names), BATCH):
        found += api.get_paths_info(dataset, names[start:start + BATCH], repo_type="dataset", revision=version)
    return {item.path: item for item in found if isinstance(item, RepoFile)}


def _is_same(local: Fingerprint, remote: RepoFile) -> bool:
    """Compare fingerprints of the whole content.

    Hugging Face gives a SHA-256 for large files. For small ones it gives only the Git id,
    which is a hash of the size and the content.
    """
    if remote.lfs is not None:
        return local.sha256 == remote.lfs.sha256
    return remote.blob_id in local.git_ids


def _listed(names: list[str]) -> str:
    more = f" and {len(names) - 3} more" if len(names) > 3 else ""
    return ", ".join(names[:3]) + more


def _check_earlier_files(api: HfApi, dataset: str, confirmed: str, now: str) -> None:
    """Someone else changed the dataset: make sure every file we had confirmed is still the same."""
    def ids(version: str) -> dict[str, str]:
        tree = api.list_repo_tree(dataset, repo_type="dataset", revision=version, recursive=True)
        return {item.path: item.blob_id for item in tree if isinstance(item, RepoFile)}

    try:
        before = ids(confirmed)
    except RevisionNotFoundError as e:
        raise UploadError(
            f"the history of {dataset} was rewritten, so earlier files cannot be confirmed. "
            f"Check it, then delete {NOTE} in the data folder to start again"
        ) from e
    after = ids(now)
    lost = [name for name, blob_id in before.items()
            if name.startswith(FOLDERS) and after.get(name) != blob_id]
    if lost:
        raise UploadError(f"changed or deleted on Hugging Face by someone else: {_listed(lost)}")


def _index_to_send(api: HfApi, root: Path, dataset: str, version: str) -> Fingerprint | None:
    """The index on this PC, if the dataset needs it. First adds any records that only the one there has."""
    if not (root / INDEX).is_file():
        return None
    there = _look_up(api, dataset, version, [INDEX]).get(INDEX)
    if there is None:
        return _read(root, INDEX)
    if _is_same(_read(root, INDEX), there):
        return None
    with tempfile.TemporaryDirectory(prefix="asofdata-") as temp:
        theirs = load(Path(api.hf_hub_download(dataset, INDEX, repo_type="dataset", revision=version, local_dir=temp)))
    ours = load(root / INDEX)
    if theirs.keys() - ours.keys():
        ours = theirs | ours
        store(root, ours)
    return None if ours == theirs else _read(root, INDEX)


def _joined_to_send(api: HfApi, root: Path, dataset: str, version: str, source: str) -> dict[str, Fingerprint]:
    """The joined months the dataset does not have. One it has is left as it is, even if made again here."""
    names = [path.relative_to(root).as_posix() for path in sorted(root.glob(f"joined/source={source}/*.parquet"))]
    there = _look_up(api, dataset, version, names)
    return {name: _read(root, name) for name in names if name not in there}


def _values(content: bytes) -> dict[tuple[object, ...], list[datetime]]:
    """When each value a JSON file has was known. A number can have the same value more than once."""
    times = defaultdict(list)
    for entry in json.loads(content):
        if is_wrong_half(entry.get("period_type", ""), entry.get("period", "")):
            continue  # we leave these out on purpose, so they are not lost
        about = tuple(entry.get(name) for name in ("item", "unit", "period_type", "period", "value"))
        times[about].append(datetime.fromisoformat(entry.get("known_at") or entry["first_seen_at"]))
    return {about: sorted(known) for about, known in times.items()}


def _loses_values(theirs: bytes, ours: bytes) -> bool:
    """Whether a value, or how early it was known, is only in their file.

    Version numbers may change when older history is found, and a value may then be known from an earlier day.
    """
    held = _values(ours)
    return any(len(held.get(about, [])) < len(times)
               or any(our > their for our, their in zip(held[about], times, strict=False))
               for about, times in _values(theirs).items())


def _exports_to_send(api: HfApi, root: Path, dataset: str, version: str, source: str) -> dict[str, Fingerprint]:
    """The JSON and Excel files that are new or have grown. They are made again after each run, so these replace theirs."""
    names = [path.relative_to(root).as_posix() for path in sorted((root / exports_folder(source)).rglob("*"))
             if path.suffix in (".json", ".xlsx")]
    there = _look_up(api, dataset, version, names)
    sending = {name: _read(root, name) for name in names}
    sending = {name: file for name, file in sending.items() if name not in there or not _is_same(file, there[name])}
    for name in sending:
        if name in there and name.endswith(".json"):
            with tempfile.TemporaryDirectory(prefix="asofdata-") as temp:
                path = api.hf_hub_download(dataset, name, repo_type="dataset", revision=version, local_dir=temp)
                theirs = Path(path).read_bytes()
            try:
                lost = _loses_values(theirs, (root / name).read_bytes())
            except (ValueError, TypeError, AttributeError, KeyError) as e:
                raise UploadError(f"{name} on Hugging Face is damaged, so it was not replaced") from e
            if lost:
                raise UploadError(f"{name} on Hugging Face has values this PC does not, so it was not replaced")
    return sending


def _upload_once(api: HfApi, root: Path, dataset: str, source: str) -> str:
    info = api.dataset_info(dataset, timeout=TIMEOUT_SECONDS)
    if info.private is not True or info.sha is None:
        raise UploadError(f"{dataset} is not private, so nothing was sent")

    done = _load_note(root, dataset)
    if done.commit is not None and done.commit != info.sha:
        _check_earlier_files(api, dataset, done.commit, info.sha)

    records = {day: names for day, names in _records_by_day(root, source).items() if names}
    days = {f"{source}/{day}": hashlib.sha256("\n".join(names).encode()).hexdigest()[:16] for day, names in records.items()}
    unfinished = [f"captures/{day}/{name}" for day, names in records.items()
                  if done.days.get(f"{source}/{day}") != days[f"{source}/{day}"] for name in names]
    if not unfinished and done.commit is None:
        raise UploadError(f"no archive files of {source} in {root}")
    files = {name: _read(root, name) for record in unfinished for name in _files_of(root, record)}

    remote = _look_up(api, dataset, info.sha, list(files))
    different = [name for name, file in files.items() if name in remote and not _is_same(file, remote[name])]
    if different:
        raise UploadError(f"Hugging Face has different content, so nothing was sent: {_listed(different)}")

    version = info.sha
    new = [name for name in files if name not in remote]
    joined = _joined_to_send(api, root, dataset, info.sha, source)
    files |= joined
    new += joined
    index = _index_to_send(api, root, dataset, info.sha)
    sending = new if index is None else [*new, INDEX]
    refused = None
    try:
        made = _exports_to_send(api, root, dataset, info.sha, source)
        files |= made
        sending = [*sending, *made]
    except UploadError as e:
        refused = e  # the archive itself still goes up
    if index is not None:
        files[INDEX] = index
    if (root / CATALOGUE).is_file():
        ours, there = _read(root, CATALOGUE), _look_up(api, dataset, info.sha, [CATALOGUE])
        if CATALOGUE not in there or not _is_same(ours, there[CATALOGUE]):
            files[CATALOGUE] = ours
            sending = [*sending, CATALOGUE]
    if sending:
        version = api.create_commit(
            repo_id=dataset,
            repo_type="dataset",
            operations=[CommitOperationAdd(path_in_repo=name, path_or_fileobj=root / name) for name in sending],
            commit_message=f"Add {len(new)} archive files",
            # Refused if anything changed since we compared, so nothing can be overwritten.
            parent_commit=info.sha,
        ).oid
        remote = _look_up(api, dataset, version, sending)
        bad = [name for name in sending if name not in remote or not _is_same(files[name], remote[name])]
        if bad:
            raise UploadError(f"missing or different on Hugging Face after the upload: {_listed(bad)}")
    _save_note(root, Confirmed(dataset, version, done.days | days))
    if refused:
        raise refused
    earlier = ", earlier files unchanged" if done.commit is not None else ""
    return f"{len(new)} new files sent and checked{earlier}"


def _describe(error: Exception) -> str:
    """The reason, without any token a library may have put in it."""
    return re.sub(r"hf_\w+", "hf_***", f"{type(error).__name__}: {error}")


def _is_refused(error: Exception) -> bool:
    if isinstance(error, HfHubHTTPError):
        return error.response.status_code in (401, 403, 404)
    return isinstance(error, LocalTokenNotFoundError)


def upload(root: Path, dataset: str, source: str, attempts: int = 3, wait: float = 30,
           sleep: Callable[[float], None] = time.sleep) -> str:
    """Send what the dataset does not have yet of one feed, and check it. Returns a summary.

    Raises UploadError if anything is missing, different or unchecked. Never changes the archive,
    only its own note in the data folder.
    """
    for attempt in range(1, attempts + 1):
        try:
            return _upload_once(HfApi(token=True), root, dataset, source)
        except UploadError:
            raise  # trying again would not help
        except Exception as e:
            if _is_refused(e):
                raise UploadError(f"no access to {dataset}; run: hf auth login ({_describe(e)})") from e
            if attempt == attempts:
                raise UploadError(_describe(e)) from e
            sleep(wait)
    raise UploadError("no attempt was made")
