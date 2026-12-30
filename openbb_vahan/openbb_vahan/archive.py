"""Append-only archive: files are added, never changed."""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path


class ArchiveError(RuntimeError):
    """The archive would have been changed, or no longer holds what it should."""


def raw_name(digest: str) -> str:
    """Where a raw file belongs, as a path inside the archive."""
    return f"raw/{digest[:2]}/{digest}"


def table_name(source: str, known_month: str, snapshot_id: str) -> str:
    """Where a table belongs, as a path inside the archive. known_month looks like 2026-12."""
    return f"table/source={source}/known_month={known_month}/{snapshot_id}.parquet"


def is_wrong_half(kind: str, period: str) -> bool:
    """Half years end in September. Until 29 Dec 2026 some scans' headings were misread, and gave others."""
    return kind == "half year" and period[5:7] != "04"


def exports_folder(source: str) -> str:
    """Where a feed's JSON and Excel files belong, as a path inside the archive."""
    return f"exports/{source}"


def write_once(path: Path, content: bytes) -> None:
    """Write a new file, complete or not at all. An existing file is never replaced."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(handle, "wb") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        # A hard link, unlike a rename, fails on every system when the target exists.
        os.link(temp_name, path)
    except FileExistsError as e:
        raise ArchiveError(f"{path} already exists") from e
    finally:
        os.unlink(temp_name)


def replace_file(path: Path, content: bytes) -> None:
    """Write a file that is made from the archive, in place of its earlier version, in one step."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(handle, "wb") as f:
            f.write(content)
        os.replace(temp_name, path)
    except OSError:
        os.unlink(temp_name)
        raise


def save_raw(root: Path, content: bytes) -> str:
    """Keep the exact bytes in a file named by their SHA-256, and return that name."""
    digest = hashlib.sha256(content).hexdigest()
    path = root / raw_name(digest)
    if not path.exists():
        write_once(path, content)
    elif path.read_bytes() != content:
        raise ArchiveError(f"{path} does not match its name; the file is damaged")
    return digest
