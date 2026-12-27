"""One file with a copy of every record, so the dashboard need not open thousands of small ones.

The records in captures/ stay the truth. The index is made from them, so unlike the rest of the
archive it is replaced as it grows, and it is safe to delete.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import tempfile
from collections import defaultdict
from collections.abc import Mapping
from pathlib import Path

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]

INDEX = "index.parquet"
RECORD_NAME = re.compile(r"captures/[^/]+/[^/]+")
SCHEMA = pa.schema([("name", pa.string()), ("record", pa.string())])


def parse(content: bytes) -> dict[str, str]:
    """Each record's path in the archive, and its exact text. A damaged index counts as empty."""
    try:
        table = pq.ParquetFile(io.BytesIO(content)).read()
        rows = zip(table["name"].to_pylist(), table["record"].to_pylist(), strict=True)
        return {name: text for name, text in rows if name and text is not None and RECORD_NAME.fullmatch(name)}
    except (pa.ArrowException, OSError, KeyError):
        return {}


def load(path: Path) -> dict[str, str]:
    """Read an index file. Without one, nothing is indexed."""
    try:
        return parse(path.read_bytes())
    except OSError:
        return {}


def store(root: Path, texts: Mapping[str, str]) -> None:
    """Replace the index in one step."""
    names = sorted(texts)
    out = io.BytesIO()
    table = pa.table({"name": names, "record": [texts[name] for name in names]}, schema=SCHEMA)
    pq.write_table(table, out, compression="zstd")
    root.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(dir=root, prefix=".tmp-")
    try:
        with os.fdopen(handle, "wb") as f:
            f.write(out.getvalue())
        os.replace(temp_name, root / INDEX)
    except OSError:
        os.unlink(temp_name)
        raise


def record_names(root: Path, source: str = "") -> list[str]:
    """The paths of the records on this PC, of one feed if given."""
    names: list[str] = []
    if not (root / "captures").is_dir():
        return names
    for day in os.scandir(root / "captures"):
        if day.is_dir():
            names += [f"captures/{day.name}/{file}" for file in os.listdir(day.path)
                      if file.endswith(".json") and file.startswith(f"{source}-" if source else "")]
    return names


def saved_records(root: Path, source: str) -> dict[str, str]:
    """Every record of a feed, from the index and from this PC."""
    texts = {name: text for name, text in load(root / INDEX).items() if name.split("/")[-1].startswith(f"{source}-")}
    return texts | {name: (root / name).read_text(encoding="utf-8")
                    for name in record_names(root, source) if name not in texts}


def update(root: Path) -> None:
    """Add the records that are not in the index yet. Only those are opened."""
    texts = load(root / INDEX)
    held = len(texts)
    for name in record_names(root):
        if name not in texts:
            try:
                texts[name] = (root / name).read_bytes().decode()
            except UnicodeDecodeError:
                continue  # damaged, which the uploader and the dashboard report
    if len(texts) > held:
        store(root, texts)


def by_day(texts: Mapping[str, str]) -> dict[str, dict[str, str]]:
    """The same records, grouped by their day's folder."""
    days: dict[str, dict[str, str]] = defaultdict(dict)
    for name, text in texts.items():
        days[name.split("/")[1]][name] = text
    return dict(days)


def folder_id(texts: Mapping[str, str], like: str) -> str:
    """The id Git, and so Hugging Face, gives a folder that holds exactly these records.

    like: an id from the same dataset, which shows whether it uses SHA-1 or SHA-256.
    """
    def git_hash(kind: str, body: bytes) -> bytes:
        content = f"{kind} {len(body)}\0".encode() + body
        if len(like) == 64:
            return hashlib.sha256(content).digest()
        return hashlib.sha1(content, usedforsecurity=False).digest()

    files = sorted((name.rsplit("/", 1)[-1].encode(), text.encode()) for name, text in texts.items())
    return git_hash("tree", b"".join(b"100644 " + name + b"\0" + git_hash("blob", text) for name, text in files)).hex()
