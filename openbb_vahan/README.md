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

## Known gaps (next work)

- **M&M mixes products.** M&M's rollup combines tractors, SUVs and three-wheelers. It needs a split by vehicle category before it is comparable to reported segment volumes.
- **TATA MOTORS LTD history.** Before the October 2025 demerger, this maker's rows include passenger vehicles. Its mapping is marked `partial`.
- **Fuel labels are raw.** Battery EVs appear as both `PURE EV` and `ELECTRIC(BOV)`. A cleaned fuel grouping is still to do.
- **No point-in-time archive yet.** `as_of` is stamped on every row, but nothing stores the snapshots yet. A daily job should write each read to Parquet so month-to-date revisions are kept.
- **Not yet checked against reported figures.** The next proof is predicted vs. reported volumes per listed company.
- **Unverified mappings.** Rows with `verified` set to `no` or `partial` in `maker_map.csv` need checking.
- **Deliberately unmapped.** `EICHER TRACTORS` is not mapped: that business was sold years ago and is not Eicher Motors.
