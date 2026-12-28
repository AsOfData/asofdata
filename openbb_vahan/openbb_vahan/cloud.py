"""Read the archive from its private Hugging Face dataset, for the dashboard.

A file is downloaded the first time it is needed, checked, and kept in a folder laid out like the
archive. Archive files never change, so none is needed twice. The folder is only a cache: it is
safe to delete.

Records come from the dataset's index file where it can be proved right, so a first start takes one
download, not thousands. Any day it does not cover is read record by record.

Uses the login saved by "hf auth login"; no token is handled here.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from functools import wraps
from pathlib import Path
from typing import Concatenate, ParamSpec, TypeVar

from huggingface_hub import HfApi
from huggingface_hub.errors import EntryNotFoundError
from huggingface_hub.hf_api import RepoFile, RepoFolder

from openbb_vahan.archive import ArchiveError, exports_folder, replace_file, write_once
from openbb_vahan.hf_upload import FOLDERS, _describe, _is_refused
from openbb_vahan.record_index import INDEX, by_day, folder_id, load, parse, store

DAYS = ".days.json"  # each day folder we hold in full, and its id on Hugging Face
LOOK_AGAIN_SECONDS = 60  # how soon a new collection shows up
TIMEOUT_SECONDS = 30
AT_ONCE = 8  # downloads side by side
BATCH = 100  # files to ask about at once

P = ParamSpec("P")
T = TypeVar("T")


def cache_folder(dataset: str) -> Path:
    """Where this PC keeps what it has downloaded from a dataset."""
    return Path.home() / ".cache" / "asofdata" / dataset.replace("/", "--")


def _is_intact(content: bytes, remote: RepoFile) -> bool:
    """Compare with the SHA-256 Hugging Face gives for a large file, or the Git id of a small one."""
    if remote.lfs is not None:
        return hashlib.sha256(content).hexdigest() == remote.lfs.sha256
    blob = b"blob %d\0" % len(content) + content
    return remote.blob_id in (hashlib.sha1(blob, usedforsecurity=False).hexdigest(), hashlib.sha256(blob).hexdigest())


def _asks_hugging_face(
    method: Callable[Concatenate[CloudCopy, P], T],
) -> Callable[Concatenate[CloudCopy, P], T]:
    """One question at a time, with any failure told as a problem with the archive."""

    @wraps(method)
    def wrapped(self: CloudCopy, *args: P.args, **kwargs: P.kwargs) -> T:
        with self.lock:
            try:
                return method(self, *args, **kwargs)
            except ArchiveError:
                raise
            except Exception as e:
                advice = "; run: hf auth login" if _is_refused(e) else ""
                raise ArchiveError(f"Hugging Face could not be read{advice} ({_describe(e)})") from e

    return wrapped


class CloudCopy:
    """The part of a dataset's archive that has been needed so far."""

    def __init__(self, dataset: str, folder: Path):
        self.dataset = dataset
        self.folder = folder
        self.lock = threading.RLock()
        self.records: dict[str, str] = {}  # those that came from the index; the others are files in the folder
        self._exports: dict[str, tuple[str | None, list[str]]] = {}  # for each feed, the version we looked at and its files
        self._version: str | None = None
        self._looked_at: float | None = None

    @_asks_hugging_face
    def refresh(self) -> None:
        """Bring every record up to date. Asks at most once a minute, and lists only days that changed."""
        if self._looked_at is not None and time.monotonic() - self._looked_at < LOOK_AGAIN_SECONDS:
            return
        info = HfApi(token=True).dataset_info(self.dataset, timeout=TIMEOUT_SECONDS)
        if info.sha is None:
            raise ArchiveError(f"no archive in {self.dataset}")
        if info.sha != self._version:
            self._load_records(info.sha)
            self._version = info.sha
        self._looked_at = time.monotonic()

    @_asks_hugging_face
    def fetch(self, names: Iterable[str]) -> None:
        """Make sure these files are here. One the dataset does not have is left out."""
        self._save(self._find([name for name in names if not self._path(name).exists()]))

    @_asks_hugging_face
    def original(self, name: str) -> bytes | None:
        """The bytes Hugging Face has right now, not the ones kept here. None if it has no such file."""
        return self._download(name) if self._find([name]) else None

    @_asks_hugging_face
    def restore(self) -> tuple[str, list[str]]:
        """Bring back every archive file, each checked. Returns the dataset's version, and the files' names."""
        version = HfApi(token=True).dataset_info(self.dataset, timeout=TIMEOUT_SECONDS).sha
        if version is None:
            raise ArchiveError(f"no archive in {self.dataset}")
        tree = HfApi(token=True).list_repo_tree(self.dataset, repo_type="dataset", revision=version, recursive=True)
        files = [item for item in tree if isinstance(item, RepoFile) and item.path.startswith(FOLDERS)]
        if not files:
            raise ArchiveError(f"no archive files in {self.dataset}")
        self._save(files, version)
        return version, [file.path for file in files]

    @_asks_hugging_face
    def exports(self, source: str) -> list[str]:
        """Bring a feed's JSON files up to date, and name them. Unlike the archive's, these are replaced as they grow."""
        self.refresh()
        looked_at, names = self._exports.get(source, (None, []))
        if looked_at is None or looked_at != self._version:
            version = str(self._version)
            try:
                tree = list(HfApi(token=True).list_repo_tree(
                    self.dataset, exports_folder(source), repo_type="dataset", revision=version, recursive=True))
            except EntryNotFoundError:
                tree = []  # nothing made yet
            files = [item for item in tree if isinstance(item, RepoFile) and item.path.endswith(".json")]
            self._save([file for file in files if not self._is_held(file)], version, replace_file)
            names = [file.path for file in files]
            self._exports[source] = version, names
        return names

    def _is_held(self, file: RepoFile) -> bool:
        path = self._path(file.path)
        return path.is_file() and _is_intact(path.read_bytes(), file)

    def _path(self, name: str) -> Path:
        if ".." in name.split("/") or re.search(r"^/|[\\:]", name):
            raise ArchiveError(f"{name} points outside the archive")
        return self.folder / name

    def _find(self, names: list[str], version: str | None = None) -> list[RepoFile]:
        found: list[RepoFile | RepoFolder] = []
        for start in range(0, len(names), BATCH):
            found += HfApi(token=True).get_paths_info(
                self.dataset, names[start:start + BATCH], repo_type="dataset", revision=version or self._version)
        return [item for item in found if isinstance(item, RepoFile)]

    def _list(self, folder: str, version: str) -> list[RepoFile | RepoFolder]:
        return list(HfApi(token=True).list_repo_tree(self.dataset, folder, repo_type="dataset", revision=version))

    def _download(self, name: str, version: str | None = None) -> bytes:
        with tempfile.TemporaryDirectory(prefix="asofdata-") as temp:
            path = HfApi(token=True).hf_hub_download(
                self.dataset, name, repo_type="dataset", revision=version or self._version, local_dir=temp)
            return Path(path).read_bytes()

    def _save(self, files: list[RepoFile], version: str | None = None,
              write: Callable[[Path, bytes], None] = write_once) -> None:
        def save(file: RepoFile) -> None:
            content = self._download(file.path, version)
            if not _is_intact(content, file):
                raise ArchiveError(f"{file.path} did not arrive intact from Hugging Face")
            write(self._path(file.path), content)

        with ThreadPoolExecutor(AT_ONCE) as pool:
            list(pool.map(save, files))

    def _load_records(self, version: str) -> None:
        try:
            folders = self._list("captures", version)
        except EntryNotFoundError as e:
            raise ArchiveError(f"no archive in {self.dataset}; run the collector with --hf-dataset first") from e
        days = {Path(item.path).name: item.tree_id for item in folders if isinstance(item, RepoFolder)}
        held = self._load_days()
        if self._version is None:
            held = self._load_cached_records(held)
        self._refuse_changed(sorted(held.keys() - days.keys()))
        changed = {day: tree_id for day, tree_id in days.items() if held.get(day) != tree_id}
        if not changed:
            return
        indexed = self._load_indexed_days(changed, version)
        if indexed:
            held |= {day: changed.pop(day) for day in indexed}
            self._save_days(held)
        for day, tree_id in changed.items():
            self._load_day(day, version)
            held[day] = tree_id
            self._save_days(held)

    def _load_cached_records(self, held: dict[str, str]) -> dict[str, str]:
        """Take the records from the cached index. Returns the days we really hold, each in full."""
        cached = by_day(load(self.folder / INDEX))
        good = {}
        for day, tree_id in held.items():
            texts = cached.get(day, {})
            known = self._on_disk(day)
            if texts:
                together = texts | {name: content.decode(errors="replace") for name, content in known.items()}
                if folder_id(together, tree_id) != tree_id:
                    continue
                self.records |= texts
            if texts or known:
                good[day] = tree_id
        return good

    def _load_indexed_days(self, days: dict[str, str], version: str) -> list[str]:
        """Take from the dataset's index each day it has exactly right, by Hugging Face's own id of the folder."""
        index = by_day(self._download_index(version))
        proved = {day: index[day] for day, tree_id in days.items()
                  if day in index and folder_id(index[day], tree_id) == tree_id}
        records = dict(self.records)
        for day, texts in proved.items():
            self._refuse_changed(sorted(name for name, content in self._known(day).items()
                                        if name not in texts or texts[name].encode() != content))
            records |= texts
        if proved:
            store(self.folder, records)
            self.records = records
        return list(proved)

    def _download_index(self, version: str) -> dict[str, str]:
        """The dataset's index, or nothing if it has none or it is damaged. It only saves time."""
        for file in self._find([INDEX], version):
            content = self._download(INDEX, version)
            if _is_intact(content, file):
                return parse(content)
        return {}

    def _on_disk(self, day: str) -> dict[str, bytes]:
        return {f"captures/{day}/{path.name}": path.read_bytes()
                for path in (self.folder / "captures" / day).glob("*.json")}

    def _known(self, day: str) -> dict[str, bytes]:
        """Every record of a day that we hold, wherever it came from."""
        start = f"captures/{day}/"
        return self._on_disk(day) | {name: text.encode() for name, text in self.records.items() if name.startswith(start)}

    def _load_day(self, day: str, version: str) -> None:
        files = {f.path: f for f in self._list(f"captures/{day}", version) if isinstance(f, RepoFile)}
        known = self._known(day)
        self._refuse_changed(sorted(
            name for name, content in known.items() if name not in files or not _is_intact(content, files[name])))
        self._save([file for name, file in files.items() if name not in known], version)

    def _refuse_changed(self, names: list[str]) -> None:
        if names:
            raise ArchiveError(f"changed or deleted on Hugging Face, which should never happen: {names[0]}. "
                               f"To accept it, delete {self.folder}")

    def _load_days(self) -> dict[str, str]:
        try:
            return dict(json.loads((self.folder / DAYS).read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return {}  # missing or damaged: every day is listed again

    def _save_days(self, days: dict[str, str]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        handle, temp_name = tempfile.mkstemp(dir=self.folder, prefix=".tmp-")
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            json.dump(days, f)
        os.replace(temp_name, self.folder / DAYS)


def is_dataset_name(text: str) -> bool:
    """Whether it looks like OWNER/NAME."""
    return re.fullmatch(r"[\w.-]+/[\w.-]+", text) is not None
