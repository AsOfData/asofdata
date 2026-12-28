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
| `table/` | One Parquet file per saved table. Columns are listed below |
| `captures/` | One JSON record per attempt, failures included |
| `exports/` | JSON and Excel files of the feeds that have them, such as PPAC. Made from the rest after each run |
| `index.parquet` | A copy of every record in one file, so the dashboard opens fast. Made from `captures/` |

- Files are only added. The code never changes or replaces one, except the files in `exports/`, which are made from the others, and `index.parquet`, which is replaced as it grows. It is safe to delete: the dashboard then reads the records one by one, and the next run makes it again.
- A failed table is tried three times, 30 seconds apart. The others still run, and the command exits with 1.
- Every run ends with an email report. The [main README](../README.md#the-email-after-each-run) has the set-up.
- Each Parquet file is a full copy of its table. To see the data as of a time, take the latest `snapshot_id` with `known_at` at or before that time, for each `dimension` and year. Do not pick the latest row per `entity`: that would bring back names Vahan has since removed.

### Joined months

Once a month is over, the next run puts all of a feed's tables from that month in one file, `joined/source=<id>/known_month=<month>.parquet`, with each table in a row group of its own.

- **The exact files stay.** `raw/`, `table/` and `captures/` are not touched, so this alone does not lower the number of files. It means a dashboard needs about 12 table files for a year of a feed, not about 3,650.
- It is made only if every table of the month is on this PC and matches its record.
- It can be deleted: the next run makes it again. Without it, or if it cannot be opened, the dashboard reads the small tables.
- On Hugging Face it is added once and never replaced.

### Copy on Hugging Face

With `--hf-dataset OWNER/NAME`, each run then copies `raw/`, `table/`, `captures/` and `joined/` to that dataset, with the same paths:

- It stops unless Hugging Face says the dataset is private.
- It only adds files, apart from replacing `index.parquet` and the files in `exports/`. A JSON file there is not replaced if it has values this PC does not. If a path there has different content, it stops and sends nothing.
- All new files go in one commit. The commit is refused if the dataset changed after we compared, so nothing can be overwritten.
- Each feed is sent by itself, so a damaged file in one does not hold back another.
- It looks only at days that are not finished: new ones, and any an earlier run could not send. So a run stays quick however much has been collected, and uploading does not need finished days to stay on the PC. A dashboard opened with `--data-dir` still needs them.
- It checks every file it sends, and reports success only if all match. Hugging Face gives a SHA-256 for large files. For small ones it gives only a Git id, usually SHA-1, which is reliable for spotting damage but weaker against deliberate forgery.
- `.uploaded.json` in the data folder notes the finished days and the dataset version in which they were confirmed. If the dataset is still at that version, nothing in it has changed. If someone else changed it, every earlier file is compared between the two versions, and the run stops if one was changed or deleted. If the note is lost, every day on the PC is checked again.
- It finds files through the records in `captures/`. A file with no record, which only a crash in the middle of saving can leave, stays on the PC.
- A passing problem is tried three times, 30 seconds apart. The next run sends anything still missing.

### Reading from Hugging Face

With `--hf-dataset OWNER/NAME`, the dashboard shows the dataset instead of a folder on the PC:

- It downloads a file the first time it is needed, checks it against Hugging Face's fingerprint, and keeps it in `.cache/asofdata` in your user folder. That is only a cache, so it is safe to delete.
- It keeps every record there, but only the tables you have looked at. A new day costs one short list and that day's records, however many days came before. The first start on a PC takes every record from the dataset's `index.parquet`, one download however many days there are. A day in the index is used only if it reproduces the id Hugging Face itself gives that day's folder, so a wrong index cannot change what you see. Any other day is loaded record by record. If interrupted, that carries on where it stopped.
- It looks for new collections at most once a minute.
- If Hugging Face cannot be read, it says so instead of showing old numbers. If an earlier record was changed or deleted there, it says that too.
- **Verify** downloads the original file again each time.

### Columns

| Column | Meaning |
|---|---|
| `source`, `metric` | `vahan`, `registrations` |
| `dimension`, `entity` | The breakdown, and the name exactly as Vahan gives it (extra spaces removed) |
| `state` | `ALL` for all India |
| `period_start`, `period_end` | First and last day of the period, both included |
| `frequency` | `D` for daily, `M` for monthly, `Q` for quarterly. Vahan is monthly |
| `is_period_complete` | Whether the period was over when we asked. Not a promise that the number is final: late entries still raise finished months |
| `value`, `unit` | The number, and what it counts. Whole numbers for Vahan, in `vehicles`. In a feed with decimals, an exact decimal with up to 10 places |
| `known_at` | When the original file arrived, as an exact time in IST |
| `source_hash` | SHA-256 of the raw export, which is also its file name in `raw/` |
| `snapshot_id` | One attempt at one table. Its Parquet file and its record in `captures/` have the same name |
| `schema_version` | Raised whenever the columns or their meaning change. 1 until December 2026; 2 added `is_additive`, 3 added `published_at`. Files already saved keep their version |
| `is_additive` | Whether the number may be added to others, across names and periods. True for registrations. False for prices, rates and levels. Version 1 files do not have it, and all hold registrations, which add up |
| `published_at` | When the source says it published the number, as an exact time in IST. Empty when the source does not say, as with Vahan. Replays never use it: they go by `known_at`, the time we really had the number |

The design follows [FRED/ALFRED](https://fred.stlouisfed.org/docs/api/fred/realtime_period.html), which keeps each value with the dates it was current. The frequency codes are FRED's too. `is_additive` settles what FRED leaves to the reader, who must choose sum, average or end of period. Like FRED, which sends each value as text, we keep decimals exactly as published and never as rounded floats. It differs in five ways: `known_at` is an exact time, not a date; `published_at` keeps the source's own time apart from ours, as market-data vendors do; the period has an explicit end; unfinished months are marked; and each row leads back to its source file.

Rows carry no stock symbols or ISINs. Those change with mergers and renames, so they are kept apart, in `maker_map.csv`. Each row there has the company's ISIN, and `valid_from` and `valid_to`, the first and last day it holds for. An empty date means no limit is known. When a name moves to another company, end its row and add a new one: old numbers then stay with the right company. The checks refuse overlapping dates, and an ISIN that is not in NSE's list.

## Known gaps (next work)

- **M&M mixes products.** M&M's rollup combines tractors, SUVs and three-wheelers. It needs a split by vehicle category before it is comparable to reported segment volumes.
- **TATA MOTORS LTD changes company.** Until the demerger of 1 October 2025 this name was the company now listed as TMPV, so its earlier months count for TMPV and later ones for TMCV. [Tata's filing](https://tata.cars/content/dam/tml/pv/investors/2025/governance-regulatory-information/intimation-to-stock-exchanges/NSEBSENAMECHANGE-new.pdf) and NSE's list confirm this. In 2025 the name counts trucks and buses; cars have their own two names. We infer that from the totals, as we do not save makers by vehicle type, and have not checked earlier years. So TMPV's drop in October 2025 is the demerger, not weaker car sales. For a truck trend across it, follow the maker name, not TMCV.
- **Fuel labels are raw.** Battery EVs appear as both `PURE EV` and `ELECTRIC(BOV)`. A cleaned fuel grouping is still to do.
- **The endpoint still reads Vahan live.** Only the sector dashboard reads the collector's saved copies.
- **Sectors have no history yet.** `sector_map.csv` holds each company's NSE sector and ISIN from NSE's published index list on the `checked_on` date. Replaying an earlier day still shows today's sector. NSE's terms for commercial use of these labels are not confirmed.
- **The archive is not tamper-proof yet.** SHA-256 names show when a raw file has changed, but nothing yet signs or timestamps each day.
- **Not yet checked against reported figures.** The next proof is predicted vs. reported volumes per listed company.
- **Unverified mappings.** Rows with `verified` set to `no` or `partial` in `maker_map.csv` need checking.
- **Deliberately unmapped.** `EICHER TRACTORS` is not mapped: that business was sold years ago and is not Eicher Motors.
