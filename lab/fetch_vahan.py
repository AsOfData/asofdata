"""Save Vahan's maker tables for past years, once. This year and last come from our daily archive.

These are today's revised numbers, not what was known then.
"""
import importlib.util
import sys
import time
from datetime import date
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
CLIENT = HERE.parent / "openbb_vahan" / "openbb_vahan" / "client.py"
spec = importlib.util.spec_from_file_location("vahan_client", CLIENT)
client = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = client
spec.loader.exec_module(client)

folder = HERE / "data" / "vahan"
folder.mkdir(parents=True, exist_ok=True)
for year in range(2015, 2025):
    path = folder / f"maker-{year}.parquet"
    if path.exists():
        continue
    table = client.fetch_month_wise("maker", year, on_export=(folder / f"maker-{year}.original").write_bytes)
    if str(year) not in table.title or not table.rows:
        raise SystemExit(f"asked for {year}, got {table.title!r}")
    rows = pd.DataFrame(table.rows)
    rows["month"] = [date(year, client.MONTHS.index(m) + 1, 1) for m in rows["month"]]
    rows.to_parquet(path, index=False)
    print(year, len(rows), "rows, total", rows["value"].sum(), flush=True)
    time.sleep(5)
