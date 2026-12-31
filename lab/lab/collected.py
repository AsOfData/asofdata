"""What the daily collector saved, read from our private Hugging Face dataset. The lab can only read it.

The dataset is asked for its newest version at each start, and that version is used until the page is started again.
If it cannot be read, the lab says so and stops; it never goes on with what an earlier start had downloaded.
"""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import Any, NamedTuple

import keyring
import pandas as pd
from huggingface_hub import HfApi

DATASET = "AsofData/asofdata-raw"
CATALOGUE = "catalogue.json"  # the collector makes it after each run
KEYRING = ("asofdata-lab", "hugging-face")  # where this PC keeps the token: service and name
COPY = re.compile(r"-(\d{8}T\d{12})-(.+)-(\d+)-ALL-try\d+\.parquet$")
TIMEOUT_SECONDS = 30


class CollectedError(RuntimeError):
    """The collected data cannot be read, or is not what it should be."""


class Copy(NamedTuple):
    """One table as it was collected at one time."""

    name: str
    known_at: pd.Timestamp
    year: int


def _is_intact(content: bytes, remote: Any) -> bool:
    """Compare with the SHA-256 Hugging Face gives for a large file, or the Git id of a small one."""
    if remote.lfs is not None:
        return hashlib.sha256(content).hexdigest() == remote.lfs.sha256
    blob = b"blob %d\0" % len(content) + content
    return remote.blob_id in (hashlib.sha1(blob, usedforsecurity=False).hexdigest(), hashlib.sha256(blob).hexdigest())


class Collected:
    """The newest version of the dataset."""

    def __init__(self, hub: Any, folder: Path, dataset: str = DATASET):
        self._hub, self._folder, self._dataset = hub, folder, dataset
        info = self._ask("dataset_info", timeout=TIMEOUT_SECONDS)
        if info.private is not True:
            raise CollectedError(f"{dataset} is not private, so it is not used")
        self._version = info.sha
        found = self._ask("get_paths_info", [CATALOGUE], repo_type="dataset", revision=self._version)
        if not found:
            raise CollectedError(f"{dataset} has no {CATALOGUE} yet; the next run of the collector makes it")
        self.feeds: list[dict[str, Any]] = json.loads(self._content(found[0]))["feeds"]

    def _ask(self, question: str, *args: Any, **more: Any) -> Any:
        try:
            answer = getattr(self._hub, question)(self._dataset, *args, **more)
            return list(answer) if question == "list_repo_tree" else answer
        except Exception as e:  # whatever went wrong, there is no new data to show
            reason = re.sub(r"hf_\w+", "hf_***", f"{type(e).__name__}: {e}")
            raise CollectedError(f"{self._dataset} on Hugging Face could not be read ({reason})") from e

    def _content(self, remote: Any) -> bytes:
        """A file of this version. A copy here is named by its content, so an older one can never pass for it."""
        here = self._folder / remote.blob_id
        if here.is_file() and _is_intact(content := here.read_bytes(), remote):
            return content
        self._folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self._folder) as temp:
            path = Path(self._ask("hf_hub_download", remote.path, repo_type="dataset", revision=self._version, local_dir=temp))
            content = path.read_bytes()
            if not _is_intact(content, remote):
                raise CollectedError(f"{remote.path} did not arrive intact from Hugging Face")
            path.replace(here)
        return content

    def _files(self, folder: str) -> list[Any]:
        found = self._ask("list_repo_tree", folder, repo_type="dataset", revision=self._version, recursive=True)
        return sorted((item for item in found if hasattr(item, "lfs")), key=lambda item: item.path)

    def _feed(self, feed_id: str) -> dict[str, Any]:
        for feed in self.feeds:
            if feed["id"] == feed_id:
                return feed
        raise CollectedError(f"there is no feed called {feed_id}")

    def copies(self, feed_id: str, table: str | None = None) -> list[Copy]:
        """Every copy of a feed's tables, or of one of them, oldest first."""
        found = []
        for file in self._files(self._feed(feed_id)["files"]["tables"]):
            about = COPY.search(file.path)
            if about and table in (None, about[2]):
                known_at = pd.to_datetime(about[1], format="%Y%m%dT%H%M%S%f").tz_localize("Asia/Kolkata")
                found.append(Copy(file.path, known_at, int(about[3])))
        return sorted(found, key=lambda copy: copy.known_at)

    def table(self, copy: Copy) -> pd.DataFrame:
        """The rows of one copy."""
        found = self._ask("get_paths_info", [copy.name], repo_type="dataset", revision=self._version)
        if not found:
            raise CollectedError(f"{copy.name} is not in {self._dataset}")
        self._content(found[0])
        return pd.read_parquet(self._folder / found[0].blob_id, partitioning=None)

    def values(self, feed_id: str, table: str | None = None) -> pd.DataFrame:
        """What a feed holds, each row with the time it was known. Use a row only from after that time.

        A feed with value files gives every version of each number. Of its sentences, only those that a person approved.
        Any other feed gives the newest copy of each table.
        """
        folder = self._feed(feed_id)["files"]["values"]
        if folder is None:
            newest = {(COPY.search(copy.name)[2], copy.year): copy for copy in self.copies(feed_id, table)}  # type: ignore[index]
            parts = [self.table(copy) for copy in newest.values()]
            found = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["known_at"])
        else:
            files = [file for file in self._files(folder) if file.path.endswith(".json")]
            if table is not None:
                files = [file for file in files if file.path.removeprefix(f"{folder}/").split("/")[0] == table]
            rows = [row for file in files for row in json.loads(self._content(file)) if row.get("review", "approved") == "approved"]
            found = pd.DataFrame([{**row, "known_at": row.get("known_at", row.get("first_seen_at"))} for row in rows])
            if found.empty:
                found = pd.DataFrame(columns=["known_at"])
        found["known_at"] = pd.to_datetime(found["known_at"], format="ISO8601", utc=True).dt.tz_convert("Asia/Kolkata")
        if found["known_at"].isna().any():
            raise CollectedError(f"a value of {feed_id} does not say when it was known, so it is not used")
        return found


def connect(folder: Path) -> Collected:
    """Open the dataset with the token this PC keeps for the lab."""
    token = keyring.get_password(*KEYRING)
    if not token:
        raise CollectedError(f"this PC has no Hugging Face token for the lab. Run: python -m keyring set {' '.join(KEYRING)}")
    return Collected(HfApi(token=token.strip()), folder)
