"""Check the company map and the saved source data. Uses only the standard library."""

import csv
import hashlib
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAKER_MAP = ROOT / "openbb_vahan" / "openbb_vahan" / "maker_map.csv"
NSE_LIST = ROOT / "nse_equity_list.csv"
FINGERPRINTS = ROOT / "ci" / "saved_data.sha256"
MUST_BE_LISTED = {"probe_export.xlsx"}

COLUMNS = ["vahan_maker", "nse_symbol", "isin", "listed_parent", "relation", "valid_from", "valid_to",
           "verified", "note"]
RELATIONS = {"self", "division", "subsidiary", "former_name"}
VERIFIED = {"yes", "partial", "no"}


def period_of(row: dict[str, str]) -> tuple[date, date]:
    """The first and last day a row holds for. An empty date means no limit."""
    first, last = row["valid_from"] or "0001-01-01", row["valid_to"] or "9999-12-31"
    try:
        period = date.fromisoformat(first), date.fromisoformat(last)
    except ValueError as e:
        raise ValueError(f"{e}; it is not a date like 2025-10-01") from e
    if period[0] > period[1]:
        raise ValueError("it ends before it starts")
    return period


def check_maker_map() -> list[str]:
    with NSE_LIST.open(encoding="utf-8", newline="") as f:
        symbols = {row["SYMBOL"].strip(): row[" ISIN NUMBER"].strip() for row in csv.DictReader(f)}
    with MAKER_MAP.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != COLUMNS:
            return [f"maker_map.csv: columns are {reader.fieldnames}, expected {COLUMNS}"]
        rows = list(reader)
    if not rows:
        return ["maker_map.csv: no rows"]

    errors = []
    seen: dict[str, list[tuple[int, date, date]]] = {}
    for line, row in enumerate(rows, start=2):
        where = f"maker_map.csv line {line}"
        if None in row or None in row.values():
            errors.append(f"{where}: wrong number of columns")
            continue
        # The plugin matches names with runs of spaces collapsed, so compare them the same way.
        maker = " ".join(row["vahan_maker"].split())
        if not maker or not row["listed_parent"].strip():
            errors.append(f"{where}: vahan_maker and listed_parent must be filled in")
        try:
            first, last = period_of(row)
            errors += [f"{where}: the dates of {maker!r} overlap with line {other}"
                       for other, start, end in seen.get(maker, []) if first <= end and start <= last]
            seen.setdefault(maker, []).append((line, first, last))
        except ValueError as e:
            errors.append(f"{where}: {e}")
        if row["relation"] not in RELATIONS:
            errors.append(f"{where}: relation {row['relation']!r} is not one of {sorted(RELATIONS)}")
        if row["verified"] not in VERIFIED:
            errors.append(f"{where}: verified {row['verified']!r} is not one of {sorted(VERIFIED)}")
        if row["nse_symbol"] not in symbols:
            errors.append(f"{where}: {row['nse_symbol']!r} is not in nse_equity_list.csv")
        elif row["isin"] != symbols[row["nse_symbol"]]:
            errors.append(f"{where}: ISIN {row['isin']!r} is not the one NSE lists for {row['nse_symbol']}")
    print(f"maker_map.csv: {len(seen)} makers checked against {len(symbols)} NSE symbols")
    return errors


def check_fingerprints() -> list[str]:
    errors = []
    listed = set()
    for line in FINGERPRINTS.read_text(encoding="utf-8").splitlines():
        want, name = line.split(maxsplit=1)
        listed.add(name)
        path = ROOT / name
        if not path.is_file():
            errors.append(f"{name}: file is missing")
            continue
        got = hashlib.sha256(path.read_bytes()).hexdigest()
        if got != want:
            errors.append(f"{name}: SHA-256 is {got}, recorded {want}. Saved source data must not change.")
        else:
            print(f"{name}: matches its recorded SHA-256")
    errors += [f"{name}: no recorded SHA-256" for name in sorted(MUST_BE_LISTED - listed)]
    return errors


if __name__ == "__main__":
    problems = check_maker_map() + check_fingerprints()
    for p in problems:
        print(f"FAIL {p}")
    sys.exit(1 if problems else 0)
