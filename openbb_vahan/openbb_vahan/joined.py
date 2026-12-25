"""One file for each feed and finished month, so a long history needs few files.

The small tables stay the truth. A joined file is made from them once their month is over, holds
the same rows, and is safe to delete: it is made again from the tables on this PC.
"""

from __future__ import annotations

import io
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.compute as pc  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]

from openbb_vahan.archive import ArchiveError, table_name, write_once
from openbb_vahan.record_index import INDEX, load

PLACES = b"asofdata.snapshots"  # in the file: which row group holds each snapshot, or null if it had no rows


def joined_name(source: str, known_month: str) -> str:
    """Where a joined file belongs, as a path inside the archive. known_month looks like 2026-12."""
    return f"joined/source={source}/known_month={known_month}.parquet"


def _saved_by_month(root: Path, source: str) -> dict[str, dict[str, str]]:
    """For each month, every table saved in it and the SHA-256 of its original file."""
    months: dict[str, dict[str, str]] = defaultdict(dict)
    for name, text in load(root / INDEX).items():
        if not name.split("/")[-1].startswith(f"{source}-"):
            continue
        try:
            record: dict[str, Any] = json.loads(text)
            if record["error"] is None:
                months[record["known_at"][:7]][record["snapshot_id"]] = record["sha256"]
        except (ValueError, KeyError, TypeError) as e:
            raise ArchiveError(f"{name} is damaged: {type(e).__name__}") from e
    return months


def _read_table(path: Path, sha256: str) -> pa.Table:
    try:
        table = pq.ParquetFile(path).read()
        hashes = set(pc.unique(table["source_hash"]).to_pylist())
    except (pa.ArrowException, OSError, KeyError) as e:
        raise ArchiveError(f"{path.name} is damaged: {type(e).__name__}") from e
    if hashes - {sha256}:
        raise ArchiveError(f"{path.name} came from a different original file than its record says")
    return table


def _join(paths: dict[str, Path], hashes: dict[str, str]) -> bytes:
    """The tables one after another, each in a row group of its own so that one can be read alone."""
    tables = {snapshot: _read_table(paths[snapshot], hashes[snapshot]) for snapshot in sorted(paths)}
    places: dict[str, int | None] = {}
    for snapshot, table in tables.items():
        places[snapshot] = sum(place is not None for place in places.values()) if table.num_rows else None
    # A month can hold tables from before and after a column was added.
    schema = pa.unify_schemas([table.schema.remove_metadata() for table in tables.values()])
    out = io.BytesIO()
    with pq.ParquetWriter(out, schema.with_metadata({PLACES: json.dumps(places)}), compression="zstd") as writer:
        for table in tables.values():
            if table.num_rows:
                whole = pa.concat_tables([schema.empty_table(), table], promote_options="default")
                writer.write_table(whole, row_group_size=table.num_rows)
    return out.getvalue()


def join_months(root: Path, source: str, now: datetime) -> list[str]:
    """Make the joined file of each finished month that has none yet. Returns the new names.

    A month whose tables are not all on this PC is left alone.
    """
    made = []
    for month, hashes in sorted(_saved_by_month(root, source).items()):
        name = joined_name(source, month)
        if month >= f"{now:%Y-%m}" or (root / name).exists():
            continue
        paths = {snapshot: root / table_name(source, month, snapshot) for snapshot in hashes}
        if all(path.is_file() for path in paths.values()):
            write_once(root / name, _join(paths, hashes))
            made.append(name)
    return made


class JoinedFile:
    """Reads single tables out of a joined file."""

    def __init__(self, path: Path):
        self._path = path
        self._about = pq.read_metadata(path)
        self._places: dict[str, int | None] = json.loads(self._about.metadata[PLACES])

    def __contains__(self, snapshot: str) -> bool:
        return snapshot in self._places

    def read(self, snapshot: str, columns: list[str]) -> pa.Table:
        file = pq.ParquetFile(self._path, metadata=self._about)  # opened each time, so it is never held open
        place = self._places[snapshot]
        return file.read_row_groups([] if place is None else [place], columns=columns)


def open_joined(path: Path) -> JoinedFile | None:
    """A joined file, or None if there is none or it is damaged. The small tables then do."""
    try:
        return JoinedFile(path)
    except (pa.ArrowException, OSError, KeyError, TypeError, ValueError):
        return None
