# openbb-vahan (proof of concept)

This is an OpenBB plugin that serves monthly vehicle registrations from India's public VAHAN dashboard. Each maker is mapped to its NSE-listed parent.

It reads aggregate counts only: no vehicle-level or personal data.

## Endpoint

`GET /api/v1/vahan/registrations`

| Parameter | Default | Meaning |
|---|---|---|
| `dimension` | `maker` | Break down by `maker`, `fuel`, `vehicle_category`, `vehicle_class` or `norms` |
| `year` | current year | Calendar year, back to 2003 |
| `state` | `ALL` | Two-letter state code (`MH`, `KA`, ...) |
| `symbol` | — | NSE symbol(s), comma-separated, e.g. `MARUTI,M&M` |
| `listed_only` | `false` | Keep only makers mapped to a listed parent |
| `rollup` | `false` | Sum a parent's makers (subsidiaries, divisions, old names) into one row per month |

Every row carries:
- `as_of`: when it was read, in IST.
- `is_month_complete`: the current month is month-to-date and keeps rising as late entries arrive.
- `mapping_verified`: whether the maker-to-parent mapping is confirmed.
- `source`: where the value came from.

## Run it

Set-up and run steps for any PC are in the [main README](../README.md#run-the-plugin). In short, from the repo folder:

```sh
uv venv --python 3.11
uv pip install openbb-core openbb-platform-api openbb-mcp-server -e ./openbb_vahan
```

Then run `openbb-build`, and `openbb-api --host 127.0.0.1 --port 6900`, from `.venv\Scripts` (Windows) or `.venv/bin` (macOS, Linux).

Open http://127.0.0.1:6900/docs and find **vahan**. The same command is also exposed through OpenBB's Python library (`obb.vahan.registrations(...)`) and its MCP server (`openbb-mcp`).

## How it reads VAHAN

The dashboard is a JSF/PrimeFaces page. `client.py` replays the dropdown events, presses Refresh, then downloads the dashboard's own Excel export. The on-page table serves only 25 rows at a time and rejects bigger pages.

A full maker table (about 2,100 makers) takes about 9 seconds. Results are cached for 1 hour.

A read stops with a clear error, instead of returning partial data, if the page shows no row count, the export has a different number of rows, a month so far is missing, or a cell is not a plain count.

## Daily collector

`python -m openbb_vahan.collector --data-dir PATH` saves all five breakdowns, all India, for this year and last. Last year is included because its months still rise as late entries arrive.

| Folder | What it holds |
|---|---|
| `raw/` | The exact Excel export, in a file named by its SHA-256. Saved before it is read, so a layout change does not lose the day |
| `table/` | One Parquet file per saved table: `source`, `metric`, `dimension`, `state`, `entity`, `period`, `value`, `known_at`, `source_hash` |
| `captures/` | One JSON record per attempt, failures included |

- Files are only added. The code never changes or replaces one.
- `known_at` is when the export arrived, in IST.
- A failed table is tried three times, 30 seconds apart. The others still run, and the command exits with 1.
- Each Parquet file is a full copy of its table. To see the data as of a time, take the latest file at or before that time for each `dimension` and year. Do not pick the latest row per `entity`: that would bring back names Vahan has since removed.

## Known gaps (next work)

- **M&M mixes products.** M&M's rollup combines tractors, SUVs and three-wheelers. It needs a split by vehicle category before it is comparable to reported segment volumes.
- **TATA MOTORS LTD history.** Before the October 2025 demerger, this maker's rows include passenger vehicles. Its mapping is marked `partial`.
- **Fuel labels are raw.** Battery EVs appear as both `PURE EV` and `ELECTRIC(BOV)`. A cleaned fuel grouping is still to do.
- **The archive is not used yet.** The endpoint and dashboard still read Vahan live, not the collector's saved copies.
- **The archive is not tamper-proof yet.** SHA-256 names show when a raw file has changed, but nothing yet signs or timestamps each day.
- **Not yet checked against reported figures.** The next proof is predicted vs. reported volumes per listed company.
- **Unverified mappings.** Rows with `verified` set to `no` or `partial` in `maker_map.csv` need checking.
- **Deliberately unmapped.** `EICHER TRACTORS` is not mapped: that business was sold years ago and is not Eicher Motors.
