"""Read saved files again, after the reader has learned something. It asks no site: the originals are in the archive.

Run it with: python -m openbb_vahan.reread --data-dir PATH --feed companies "CPCL 202207"

A second reading may only add figures. One that loses or changes any is refused, because the file is the same, so one
of the two readings is wrong and a person must look. What it adds has today as the day we first had it.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

from openbb_vahan.archive import ArchiveError, raw_name
from openbb_vahan.collector import collect
from openbb_vahan.exports import Record, export, records_of, rows_of
from openbb_vahan.feed import Feed, Keep, Reading, Table
from openbb_vahan.feeds import FEEDS
from openbb_vahan.record_index import update


def _saved(root: Path, feed: Feed, names: list[str]) -> dict[Table, Record]:
    """The last good record of each table whose name and number begin with one of these."""
    return {(r["dimension"], r["year"]): r for r in records_of(root, feed.id)
            if r["error"] is None and any(f"{r['dimension']} {r['year']}".startswith(name) for name in names)}


def _original(root: Path, record: Record) -> bytes:
    content = (root / raw_name(record["sha256"])).read_bytes()
    if hashlib.sha256(content).hexdigest() != record["sha256"]:
        raise ArchiveError(f"the original of {record['dimension']} {record['year']} is damaged")
    return content


def _figures(root: Path, record: Record) -> set[tuple[Any, ...]]:
    """What the last reading found, without half years that were named wrongly until 29 Dec 2026."""
    return {(row["entity"], row["unit"], row["frequency"], row["period_start"], row["value"]) for row in rows_of(root, record)
            if row["frequency"] != "H" or row["period_start"].month == 4}


def read_again(root: Path, feed: Feed, names: list[str]) -> list[Record]:
    """Returns a record for each file. Its error says why a reading was refused."""
    if feed.reread is None:
        raise ValueError(f"{feed.name} cannot read its saved files again")
    read, saved = feed.reread, _saved(root, feed, names)

    def fetch(name: str, number: int, keep: Keep) -> Reading:
        record = saved[name, number]
        content = _original(root, record)
        keep(content)
        reading = read(name, number, content)
        measure = feed.measure(name)
        found = {(c.name, c.unit or measure.unit, c.frequency or measure.frequency, c.period_start, c.value) for c in reading.counts}
        if lost := _figures(root, record) - found:
            raise ValueError(f"it no longer finds {len(lost)} of the figures we have, such as {min(map(str, lost))}")
        return replace(reading, address=record["source_url"], again=True)

    return collect(root, replace(feed, fetch=fetch), list(saved), attempts=1)


def main(argv: list[str] | None = None) -> int:
    """Returns 1 if there was nothing to read or a reading was refused."""
    parser = argparse.ArgumentParser(description="Read saved files again with today's reader.")
    parser.add_argument("--data-dir", type=Path, required=True, help="folder that holds the archive")
    parser.add_argument("--feed", required=True, choices=sorted(name for name, feed in FEEDS.items() if feed.reread))
    parser.add_argument("names", nargs="+", metavar="TABLE", help='how the table\'s name and number begin, such as "CPCL 202207"')
    args = parser.parse_args(argv)
    feed = FEEDS[args.feed]
    records = read_again(args.data_dir, feed, args.names)
    if not records:
        print(f"no saved file of {feed.name} begins with {' or '.join(args.names)}", file=sys.stderr)
        return 1
    update(args.data_dir)
    for other in (feed, *(f for f in FEEDS.values() if f.beside and f.beside.id == feed.id)):
        export(args.data_dir, other)
    for record in records:
        said = f"REFUSED: {record['error']}" if record["error"] else f"{record['rows']} figures"
        print(f"{record['dimension']} {record['year']}: {said}", file=sys.stderr if record["error"] else sys.stdout)
    return 1 if any(record["error"] for record in records) else 0


if __name__ == "__main__":
    sys.exit(main())
