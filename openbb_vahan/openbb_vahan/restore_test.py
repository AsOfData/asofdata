"""Prove that the second copy works: bring all of it back from Hugging Face, and check every file.

Everything goes to a temporary folder, which is deleted afterwards. The archive and the dataset are
only read. The result goes to restores/ in the data folder, and by email.

Run it with: python -m openbb_vahan.restore_test --data-dir PATH --hf-dataset OWNER/NAME
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.compute as pc  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
from keyring.errors import KeyringError

from openbb_vahan import notify
from openbb_vahan.archive import ArchiveError, table_name, write_once
from openbb_vahan.client import IST
from openbb_vahan.cloud import CloudCopy, is_dataset_name
from openbb_vahan.hf_upload import FOLDERS, UploadError, _files_of, _read


def is_due(root: Path, now: datetime) -> bool:
    """Whether no restore test has passed yet this month."""
    for path in (root / "restores").glob(f"{now:%Y-%m}-*.json"):
        try:
            if json.loads(path.read_text(encoding="utf-8"))["problems"] == []:
                return False
        except (OSError, ValueError, KeyError, TypeError):
            continue  # damaged, so it does not show that anything passed
    return True


def _check_record(copy: Path, record_name: str) -> None:
    """Every file of one record is there, and its table came from its original file."""
    for name in _files_of(copy, record_name):
        _read(copy, name)
    record = json.loads((copy / record_name).read_bytes())
    if record["error"] is not None:
        return
    name = table_name(record["source"], record["known_at"][:7], record["snapshot_id"])
    table = pq.ParquetFile(copy / name).read()
    named = {column: set(pc.unique(table[column]).to_pylist()) for column in ("source_hash", "snapshot_id")}
    expected = {"source_hash": {record["sha256"]}, "snapshot_id": {record["snapshot_id"]}}
    if table.num_rows != record["rows"] or (table.num_rows and named != expected):
        raise ArchiveError(f"{name} does not match its record")


def _problems(copy: Path, names: list[str], root: Path) -> list[str]:
    """What is wrong with a restored copy, by itself and compared with this PC."""
    problems = []
    for name in names:
        ours = root / name
        if ours.is_file() and ours.read_bytes() != (copy / name).read_bytes():
            problems.append(f"{name} is not the same as on this PC")
    restored = set(names)
    for folder in FOLDERS:
        here = (path.relative_to(root).as_posix() for path in sorted((root / folder).rglob("*"))
                if path.is_file() and not path.name.startswith(".tmp-"))
        problems += [f"{name} is on this PC but not in the copy" for name in here if name not in restored]
    for name in names:
        if name.startswith("captures/"):
            try:
                _check_record(copy, name)
            except (ArchiveError, UploadError) as e:
                problems.append(str(e).replace(" on this PC", " in the copy"))
            except (pa.ArrowException, OSError, KeyError, ValueError) as e:
                problems.append(f"the table of {name} is damaged: {type(e).__name__}")
    return problems


def _report(result: dict[str, Any]) -> EmailMessage:
    problems = result["problems"]
    message = EmailMessage()
    message["Subject"] = (f"Restore test {'FAILED' if problems else 'OK'}: {result['files']} files brought back, "
                          f"{result['started'][:10]}")
    message["From"] = message["To"] = notify.ADDRESS
    shown = [f"- {problem}" for problem in problems[:20]]
    if len(problems) > 20:
        shown.append(f"- and {len(problems) - 20} more")
    message.set_content("\n".join([
        f"Dataset: {result['dataset']}, version {result['version']}",
        f"Files brought back: {result['files']} ({result['bytes'] / 1e6:.1f} MB)",
        *(["Problems:", *shown] if problems else ["Every file is intact and the same as on this PC."]),
    ]) + "\n")
    return message


def main(argv: list[str] | None = None) -> int:
    """Restore and check the whole copy. Returns 1 if anything is missing, different or unchecked."""
    parser = argparse.ArgumentParser(description="Bring the whole Hugging Face copy back and check it.")
    parser.add_argument("--data-dir", type=Path, required=True, help="folder that holds the archive")
    parser.add_argument("--hf-dataset", metavar="OWNER/NAME", required=True, help="dataset that holds the copy")
    args = parser.parse_args(argv)
    if not is_dataset_name(args.hf_dataset):
        parser.error("--hf-dataset must look like OWNER/NAME")

    started = datetime.now(IST)
    result: dict[str, Any] = {"dataset": args.hf_dataset, "version": None, "started": started.isoformat(),
                              "files": 0, "bytes": 0, "problems": []}
    with tempfile.TemporaryDirectory(prefix="asofdata-restore-") as folder:
        copy = Path(folder)
        try:
            result["version"], names = CloudCopy(args.hf_dataset, copy).restore()
            result["files"] = len(names)
            result["bytes"] = sum((copy / name).stat().st_size for name in names)
            result["problems"] = _problems(copy, names, args.data_dir)
        except ArchiveError as e:
            result["problems"] = [str(e)]
    result["finished"] = datetime.now(IST).isoformat()
    text = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    write_once(args.data_dir / "restores" / f"{started:%Y-%m-%dT%H%M%S%f}.json", text.encode())

    message = _report(result)
    print(message["Subject"])
    for problem in result["problems"]:
        print(f"RESTORE PROBLEM: {problem}", file=sys.stderr)
    try:
        notify.send(message)
    except (OSError, ValueError, KeyringError, notify.EmailNotSet) as e:  # SMTP errors are OSErrors
        print(f"EMAIL NOT SENT: {type(e).__name__}: {e}", file=sys.stderr)
    return 1 if result["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
