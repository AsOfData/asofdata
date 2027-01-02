# AsOfData

Point-in-time alternative data on NSE/BSE-listed companies. Every number is stored with the date it was known, so you can ask what a figure looked like on a past day.

Built so far: a client for Vahan (India's public vehicle-registration dashboard), an OpenBB plugin that maps vehicle makers to listed companies, a daily collector, and a sector dashboard on the collected data.

Team members: the project plan is not in this public repo. Ask the founder for `HANDOFF.md` and `ARCHITECTURE.md`, and put them in the repo folder. Git ignores them there.

## What is in here

| Path | What it is |
|---|---|
| `CLAUDE.md` | Rules Claude Code follows in this repo. They apply to us too |
| `openbb_vahan/` | The plugin: Vahan client, API endpoint, maker-to-company map, daily collector and its schedule, sector dashboard |
| `dashboard/` | The first one-page dashboard. Reads Vahan live, and needs the plugin's API running |
| [`lab/`](lab/README.md) | A page for testing ideas on our data and share prices, in plain English, with Microsoft Qlib. It has its own setup |
| `tests/` | Tests for the plugin, on saved data |
| `ci/`, `.github/`, `pyproject.toml` | The checks that run on GitHub, and their settings |
| `.githooks/` | Checks on commit email and push address, on your PC |
| `nse_equity_list.csv` | NSE list of listed companies |
| `probe_export.xlsx`, `test_*.json` | Vahan data saved on 13 Dec 2026. Keep: that day's figures cannot be fetched again |

## Set up a new PC

You need [Git](https://git-scm.com/downloads), [uv](https://docs.astral.sh/uv/getting-started/installation/). To push, you also need a GitHub login with write access to this repo.

```sh
git clone https://github.com/AsOfData/asofdata.git
cd asofdata
git config user.name "AsOfData Bishu"
git config user.email asofdata@gmail.com
git config core.hooksPath .githooks
```

These settings apply to this repo only. The last line turns on the checks; a clone does not do it for you. Check the result:

```sh
git config user.name
git config user.email
git config core.hooksPath
git remote -v
```

## Daily work

`main` changes only through pull requests. Start each task on a new branch:

```sh
git switch main
git pull
git switch -c short-task-name
# work, then:
git add <files>
git commit -m "What changed"
git push -u origin short-task-name
```

Then open a pull request on GitHub. The checks run by themselves. **Merge only when `ready-to-merge` is green**, using **Create a merge commit**. Never force-push.

### Merging on GitHub with the right email

GitHub writes the merge commit, so its settings decide the email. Merge while signed in as **AsOfData**, with these set once:

- Your **Settings > Emails**: primary email is `asofdata@gmail.com`, and **Keep my email addresses private** is off. When it is on, GitHub uses a no-reply address instead.
- If the merge box offers a choice of email, pick `asofdata@gmail.com`.
- Repo **Settings > General > Pull Requests**: allow merge commits only. Turn off squash and rebase merging, because those rewrite our commits with GitHub's details and the email check then fails on `main`.

If the wrong email gets into a merge, the check fails on `main` after the merge. It cannot stop it beforehand.

## Checks (CI)

`.github/workflows/ci.yml` runs on every pull request to `main`, every push to `main`, and from the **Run workflow** button in the Actions tab.

| Job | What it checks |
|---|---|
| `lint` | Code style, with ruff, and the dashboard page's tests |
| `test` | Types (mypy), security (bandit), tests with coverage, and that OpenBB builds with our command. On Ubuntu and Windows |
| `lab` | The test lab: its tests on made-up data, types and security |
| `data-checks` | The company map is valid, and `probe_export.xlsx` has not changed |
| `repo-checks` | Commit emails, and no secrets in any commit |
| `ready-to-merge` | Passes only if all of the above passed |

The tests use saved data only and fail if they touch the network, so CI never calls Vahan.

Run them on your PC, from the repo folder (Windows PowerShell):

```powershell
uv venv --python 3.11 .venv-ci
uv pip install --python .venv-ci --require-hashes -r ci/requirements.txt
uv pip install --python .venv-ci --no-deps -e ./openbb_vahan
.venv-ci\Scripts\activate
ruff check .
node --test tests/dashboard.test.mjs
mypy openbb_vahan/openbb_vahan ci
bandit -q -r openbb_vahan/openbb_vahan ci
pytest --cov
openbb-build
python ci/check_plugin.py
python ci/check_data.py
python ci/check_commit_emails.py origin/main HEAD
python ci/scan_secrets.py
```

On macOS or Linux, activate with `source .venv-ci/bin/activate`. The last two look at commits, so commit first. The `node` line tests the dashboard page and needs Node.js 20.19 or later.

## Run the plugin

From the repo folder, once:

```sh
uv venv --python 3.11
uv pip install openbb-core openbb-platform-api openbb-mcp-server -e ./openbb_vahan
```

Then build and start the API. Windows PowerShell:

```powershell
.venv\Scripts\openbb-build.exe
.venv\Scripts\openbb-api.exe --host 127.0.0.1 --port 6900
```

macOS or Linux:

```sh
.venv/bin/openbb-build
.venv/bin/openbb-api --host 127.0.0.1 --port 6900
```

Leave it running and open http://127.0.0.1:6900/docs. To try it: http://127.0.0.1:6900/api/v1/vahan/registrations?provider=vahan&symbol=MARUTI&rollup=true

The first read of a table takes about 10 seconds. A warning about `numpy` and `pandas` is harmless here.

## Run the daily collector

It collects every feed in `feeds.py`: Vahan, [companies' own results](#companies-own-results), [government statements](#promises-and-government-statements), [PPAC's oil and gas figures](#oil-and-gas-figures-from-ppac), and [US filings of Indian companies](#us-filings-of-indian-companies). Vahan overwrites old counts, so a day that is not saved cannot be fetched again. Once a day, run:

```powershell
.venv\Scripts\python.exe -m openbb_vahan.collector --data-dir D:\asofdata-archive
```

If you set up `.venv` before the collector was added, repeat the `uv pip install` line above first: it needs `pyarrow`, `keyring` and `huggingface_hub`.

Each feed runs from start to finish by itself: collect, upload, email. If one fails, crashes or hangs, the others still run: a feed that is not done within its time limit (30 minutes unless it sets its own) is stopped, and its email says which tables were left out. To run only one, add `--feed vahan`.

Use a data folder outside this repo, on a disk that is backed up. What it saves is described in [openbb_vahan/README.md](openbb_vahan/README.md#daily-collector).

| Exit code | Meaning |
|---|---|
| 0 | All good |
| 1 | A table could not be saved, or a feed crashed. If several things failed, this one is given |
| 2 | Only an email failed |
| 3 | Saved on this PC, but the upload failed |
| 5 | Saved, but the JSON and Excel files could not be made |

### Oil and gas figures from PPAC

The `ppac` feed collects India's official oil and gas figures from the [Petroleum Planning & Analysis Cell](https://ppac.gov.in): crude processed by refinery, fuel used and produced, crude and gas produced, imports and exports, the crude price, LNG imports, gas use by sector, fuel outlets and refining capacity.

- **When:** this financial year and the last every day. The older years PPAC offers are checked on Sundays.
- **First run:** collect every year once with `--feed ppac --history` added to the command above.
- **Old figures:** add `--feed ppac --recover` to the command above, once, to read history from PPAC's old [monthly Snapshot reports](#old-figures-from-ppacs-snapshot-reports). It does not collect today's tables.
- **If a table changes shape**, that table stops and the email says why. That means a new or missing name, a cell that is not a number, or parts that no longer add up. The original is still saved, and the other tables go on.
- **If PPAC refuses us**, the feed stops for that run and does not ask again until the next look.
- **On the dashboard** it is under [Oil and gas](#oil-and-gas-in-the-workbench). Source: PPAC, which allows free reproduction if the source is prominently acknowledged.

After each run it makes these in `exports/ppac` in the data folder, and uploads them:

| File | What it holds |
|---|---|
| `<dataset>/<financial year>.json` | One entry for each version of each value, with the day we first saw it, the change, its link and the fingerprint of its original |
| `ppac.xlsx` | The same values as sheets, with the changes, the sources and a run log |

They are made from the archive each time, so never edit them by hand. If company filings arrive in a later run than PPAC's tables, that run makes and uploads `ppac.xlsx` again too. A value PPAC takes back becomes a new version with an empty value. Company totals are marked `is_total`: add up the refinery rows instead, because what PPAC puts in a total changes. Its HPCL total included the HMEL joint venture until 2025-26.

#### Old figures from PPAC's Snapshot reports

PPAC replaces old figures on its site, but its [old monthly reports](https://ppac.gov.in/archives/reports) still show them. `--recover` saves each report once and adds its figures as older versions.

- **It can take hours**, because the reports are large and it waits 10 seconds before each. It stops after 6 hours, or when PPAC gives no answer three times in a row. Run it again and it goes on with the reports it does not have. Do not run it while the daily run is due.
- **`known_on_basis` is `from file name`** for these, and `known_at` is the date in the file name. PPAC put some reports up again later, so a figure may have been public before that date. Versions are in the order of the months the reports are about. `first_seen_at` is still when we downloaded the file.
- **Every number is kept as PPAC printed it.** We round nothing. PPAC prints most of these in million tonnes with one decimal, so they have the unit `million tonnes (as printed)` and are never compared with the longer figures on the site. Where one report says 0.28 and the next 0.3, both are kept, and `only_digits_differ` marks that this is no revision. Fuel used (from the 2026 reports) and gas produced are exact, and continue as one history with the site.
- **Rows that meant something else have another name**, such as `Others, with petroleum coke`, so a new definition does not look like a new figure.
- **What cannot be read safely is left out**, and the Sources sheet and the run log say why. Some reports are only pictures, those before July 2016 have broken tables, and a few pages have the wrong month in their heading. The original is kept, for a person to look at.
- Targets, growth rates and totals for part of a year are not collected.

### Companies' own results

The `companies` feed saves what oil and gas companies file on their own sites, and reads revenue and net profit from their results, for each quarter, half year and year. From Chennai Petroleum it also takes crude oil processed, refining margin and annual reports.

| Company | Product at PPAC | Results it can find |
|---|---|---|
| Chennai Petroleum (CPCL) | Crude oil processed | From April 2015 |
| Veedol | Lubricants & Greases | The current financial year. Its `robots.txt` asks automated visitors to leave its older years alone |
| Gandhar Oil | Lubricants & Greases | From July 2023 |
| Agarwal Industrial | Bitumen | From October 2025. Its older results are on Google Drive, which we leave alone |

- **A company is added only after somebody has read what its site says about copying**, and found no rule against it. We do not use NSE.
- **It needs one more install**, because many filings are scanned: `uv pip install --python .venv --require-hashes -r ci/scans.txt`. It reads the words in a picture on this PC, and sends nothing anywhere.
- **A table counts only if its sums hold** in every column: revenue and other income make total income, and profit before tax less tax makes profit. Otherwise it gives no numbers, and the Sources sheet says why.
- **Figures from a scanned page have the status `needs review`** until something backs them. The status then says what:

  | Status | What was found | Who |
  |---|---|---|
  | `confirmed by a later filing` | A later filing has the same figure as real text | The collector |
  | `checked: another filing agrees` | The scan of another filing gives the same figure for the same months | The collector |
  | `checked: sums agree` | The quarters make the half year or year, to the last digit | The collector |
  | `checked against the filing` | Somebody compared the figure with the page | See [below](#promises-and-government-statements) |

  A refining margin is an average, so no sum can check it. If a later filing gives another number, that one starts as `needs review`.
- **Company-only and group figures are separate.** Periods are named by their months, because companies' years differ.
- **Units are kept as printed**: crore, lakh or million rupees. A company that changes its unit has a row in each.
- **Each file is asked for once.** The lists of filings are saved every day. Reading the scans of the first run takes over an hour. A run stops after 30 minutes like every feed, and the next one goes on from there; `--history` adds the older annual reports.
- **A site that refuses us is left alone** for the rest of the run, and the other companies go on. If it keeps refusing, we take it out: Panama Petrochem was dropped on 29 Dec 2026, because it answered 406 every time. So was CPCL's presentation, which only ever answered 500.
- **`known_on_basis` is `from filing date`**: the date on the company's letter to the exchange, or the day the results were signed. `first_seen_at` is when we downloaded it.
- **Sales volumes are not collected.**
- **A saved filing can be read again** once the reader has learned something, without asking the company's site. Give how its table's name and number begin, such as the company, and the year and month in which the quarter began:

  ```powershell
  .venv\Scripts\python.exe -m openbb_vahan.reread --data-dir D:\asofdata-archive --feed companies "CPCL 202207"
  ```

  It may only add figures. If a figure we have would be lost or changed, nothing is saved and it says so, because one of the two readings must be wrong. A figure it adds is known from the filing's date, and first seen on the day of the new reading.

Its JSON files are in `exports/companies`. In `ppac.xlsx`:

- **Company results** has the figures, and whether the quarters add up to the year.
- **PPAC against company** has PPAC's crude processed, added up from its refineries, next to the company's own figure for the same months.
- **Company beside fuel use** has a company's revenue and profit next to PPAC's fuel use for its product in the same months. That figure is for **All India**. It is not the company's own sales, and PPAC does not name these companies.

### US filings of Indian companies

The `sec` feed (number 5) reads what companies file with the [US Securities and Exchange Commission](https://www.sec.gov) (SEC). It belongs to the 6 am run.

| Companies | Forms | Ready-made figures |
|---|---|---|
| Infosys, Wipro, Dr. Reddy's | 6-K, 20-F | Yearly, IFRS. Infosys also has quarterly results from Form 6-K |
| HDFC Bank | 6-K, 20-F | Yearly, US rules |
| Novelis, which belongs to Hindalco | 8-K, 10-Q, 10-K | Quarterly and yearly, US rules. Never shown as Hindalco's own |
| Tata Motors and Vedanta, which left the US | 6-K, 20-F | Yearly, IFRS. Asked for once |
| Accenture, Cognizant, EPAM, Genpact | 8-K, 10-Q, 10-K | Quarterly and yearly, US rules. Labelled "Overseas peer" |

It asks at most twice a second. A morning takes one question for each company that still files, and one more for new figures. Once all is saved, the looks at 7, 8 and 9 am ask nothing.

**Add `--feed sec --history` once** to save the older files of filings too.

**Save a contact line first.** The SEC asks every program to say whose it is. Run this in the folder the collector runs in, and type a name, a space and an email address:

```powershell
.venv\Scripts\python.exe -m keyring set asofdata-collector sec-contact
```

It stays in this PC's password store, and goes only to the SEC. Without it the feed sends nothing, fails, and gives this command.

- **Every run** saves the list of filings. **Ready-made figures** are asked for after a new report and every Sunday, because they can come later than the filing.
- **The newest yearly report (20-F)**, and any correction of it, is read from its own pages as well, because the ready-made figures can lack it for months. The filing's list of contents and three pages are asked for once: balance sheet, income statement and cash flow. Each page is chosen by its title, and a figure counts only if its row has the SEC's exact name for it. A page with another title, period, currency or layout stops that table and says why.
- **Form 6-K, for Infosys so far:** each filing of the last year is saved once, as one file with all its papers: press release, fact sheet, call transcript and accounts. The **Filings** sheet names them. Of the older ones, those of each results day since July 2018 are saved too (36 MB), so that every quarter has the day the public first knew it. `--history` adds the rest, which are over 2 GB. From those about results we read revenue, net profit and basic earnings per share, kept apart as group (Ind AS, crore rupees), company only (Ind AS) and group (IFRS, dollars). Infosys prints no company-only earnings per share there. Nine-month figures are left out. A table counts only if the words above it give the company, the standard and the unit.
- **The day the board approved results** is saved if the paper prints it. None prints the time as text, so that stays blank.
- **To add a company's 6-K results,** describe its tables in `RESULTS` in `sec_results.py`.
- **Saved figures:** revenue, net profit (owners' share), basic earnings per share, total assets, equity, cash flow from operations, and deposits for HDFC Bank. They stay in the filing's currency. The SEC gives whole dollars and rupees, saved as millions with every digit. Where an Indian company also prints dollars, the unit says it is the company's own conversion.
- **`known_at` is when the public could first read the filing**, in India's time. `first_seen_at` is when we did. If the SEC gives only a date, the end of that day in New York counts. If a filing came too late in the day, 6 am in New York on its filing date does.
- **Every filing's version stays**, with its filing number, form and accounting standard. A share split, for example, changes earlier earnings per share.
- **A company's own year is kept.** One that starts in April is a `financial year`; any other is a `year`, such as `2025-09 to 2026-08`.
- **Nothing is swapped in.** If a filing does not use the name we look for, the figure stays blank and the **Sources** sheet says so. Periods other than quarters, half years and years are left out, and the run log counts them.
- **Forms about named people** (3, 4 and 144) and letters with the SEC are left out of our files.

`exports/sec/sec.xlsx` has the latest values, changes, quarterly and yearly results, filings, sources and a run log.

### Promises and government statements

Two sheets of `ppac.xlsx` hold sentences instead of numbers. The collector copies each one exactly and drafts a row. **A row counts only once a person has approved it.**

- **Government statements** come from the petroleum ministry's press releases at the [Press Information Bureau](https://www.pib.gov.in) (PIB): sentences about fuel losses, compensation, prices or capacity that have a number or name a company. Many releases are ministers' written replies in Parliament, and the row says so. PIB allows free reproduction if it is acknowledged. Parliament's own site does not allow it without permission, so we do not collect from it.
- **Promises** are sentences that commit to something by a date, from Chennai Petroleum's annual reports, and from press releases that name a company.
- **Companies** are only those the sentence names. "Public sector oil marketing companies" stays as it is, until a person says which ones it means.
- **Status** is `not due yet` until the due date has passed. After that it is blank, until a person says `met`, `below target` or `date moved`, what happened, and which document shows it.
- The first run takes this month's and last month's releases. `--feed government --history` adds those since April 2023. A run stops after 10 minutes, so repeat it until it has them all.

To approve rows:

```powershell
.venv\Scripts\python.exe -m openbb_vahan.approve --data-dir D:\asofdata-archive
```

1. It makes `review\to-approve.xlsx` in the data folder, with every row that waits.
2. Write `approve` or `reject` under **Decision**. You can correct **Companies**, separated by `;`. Rows without a decision stay for another day.
3. Save and close the file, and run the command again. It archives your decisions, updates the sheets, and leaves what is not clear in the file, with the reason. A later decision about a row replaces an earlier one, and both are kept.

The sheet **Scanned figures** has those that still need review, with a link to the filing. Compare the number, the months and company or group with the page, and write `approve` if all are right. The archive keeps the day, who checked, and the fingerprint of the filing. A wrong figure cannot be corrected here: leave it and tell the team.

An approved promise comes back to the file when it is due. The JSON files are `exports/government/government_statements`, `exports/government/promises` and `exports/companies/promises`. Rejected rows are only there.

### The copy on Hugging Face

Add `--hf-dataset OWNER/NAME` to copy the archive to a **private** Hugging Face dataset after each run. Without it, nothing is uploaded.

Log in once on each PC that uploads, in your own PowerShell window. Use a fine-grained token that can only read and write that one dataset:

```powershell
uvx --from huggingface_hub hf auth login
```

The token is then kept in a plain file in your user folder, so keep it limited to that dataset. Never put it in this repo, a command or a chat.

#### Testing the copy

A copy nobody has restored is only a hope. This brings the whole archive back from Hugging Face into a temporary folder and compares every file's fingerprint and content with its record and with this PC:

```powershell
.venv\Scripts\python.exe -m openbb_vahan.restore_test --data-dir D:\asofdata-archive --hf-dataset OWNER/NAME
```

It changes nothing in the archive or the dataset. The result is saved in `restores` in the data folder and emailed. The evening task below runs it by itself once a month, and tries again at its next look if it fails.

There is no third copy yet. Add one with another provider before the first customer.

### The email after each run

Every feed's run ends by emailing `asofdata@gmail.com` the collection time, the number of tables saved, the reason for any failure, where the data is stored, and how the upload went. Hugging Face is listed as a place only if every file sent was checked and no earlier one has changed. The email goes out after the data is saved and the upload has been tried, so an email problem never loses a day. If the PC is off or the run is killed, no email comes, so a missing email also means something is wrong.

Set it up once on each PC that runs the collector:

1. Sign in to the Google account as `asofdata@gmail.com` and turn on 2-Step Verification.
2. Create an app password at https://myaccount.google.com/apppasswords. Do not use the account's normal password.
3. Save it in Windows Credential Manager, as the same Windows user that will run the collector. It asks for the password and does not show it:

```powershell
.venv\Scripts\python.exe -m keyring set asofdata-collector asofdata@gmail.com
```

Never put the password in a file, a command or a chat. To cancel it, delete the app password in the Google account.

### Run it every evening by itself (Windows)

Vahan data for the main archive is collected by one PC only. On that PC, set up the email and Hugging Face login above first. Then make a separate copy of `main` with its own Python, so that work in your usual folder cannot break the daily run:

```powershell
git clone https://github.com/AsOfData/asofdata.git $HOME\asofdata-collector
cd $HOME\asofdata-collector
uv venv --python 3.11 .venv
uv pip install --require-hashes -r ci/requirements.txt
uv pip install --no-deps --reinstall-package openbb-vahan ./openbb_vahan
.venv\Scripts\python.exe -m openbb_vahan.schedule install --data-dir D:\asofdata-archive --hf-dataset OWNER/NAME
```

- **When:** every day at 8 pm IST. It looks again at 9, 10 and 11 pm, and collects only the feeds whose tables for that evening are not all saved yet. A company's filing is saved once, so one saved on an earlier day counts. The list of its filings is looked at again every evening. A run you started by hand after 8 pm counts.
- **If the PC was off or asleep at 8 pm:** it runs soon after the PC is next on. Those figures are saved with the time they were really collected.
- **You must be signed in to Windows.** A locked screen is fine. The email password and Hugging Face login are readable only while you are signed in.
- **No window opens.** What each run printed is in `logs` in the data folder, one file per month. Logs are not uploaded.
- **Keep a VPN off in the evening.** Vahan may not answer through one. Each try that fails sends its own email, so a bad evening can send up to four.
- **Once a month** it also [tests the copy on Hugging Face](#testing-the-copy). Exit code 4 means only that test failed.
- A failed upload alone is not tried again the same evening. The next collection sends what is missing.

**The morning run.** Feeds with `run="morning"` are collected at 6 am IST, with more looks at 7, 8 and 9 am, by a Windows task of their own. Set it up with the same command and `--run morning`:

```powershell
.venv\Scripts\python.exe -m openbb_vahan.schedule install --run morning --data-dir D:\asofdata-archive --hf-dataset OWNER/NAME
```

- It sends one email for all its feeds, by number: saved, nothing new, or failed and why. Its log is `morning-YYYY-MM.log`.
- The two runs never work at the same time. If one is still going, the other waits.
- If the PC was off until after 6 pm, the evening run goes first. Windows gives the morning's task six hours only so that it can wait; its feeds together still have 100 minutes.

**The catalogue.** Each run also makes `catalogue.json`: every feed's number, tables, units, companies, dates, and where its files are. It is uploaded with the data, and the [lab](lab/README.md) starts from it.

Check it, start it now, or remove it:

```powershell
Get-ScheduledTaskInfo "AsOfData collector"
Start-ScheduledTask "AsOfData collector"
Unregister-ScheduledTask "AsOfData collector"
```

After a merge that changes the collector, update the copy: `git pull` there, then repeat the two `uv pip install` lines. The task itself stays as it is.

## Run the sector dashboard

It shows the collector's archive by NSE sector. Run the collector at least once first, then:

```powershell
.venv\Scripts\python.exe -m openbb_vahan.dashboard --data-dir D:\asofdata-archive
```

To read the copy on Hugging Face instead, so the archive does not have to be on this PC, log in as described [above](#the-copy-on-hugging-face) and run:

```powershell
.venv\Scripts\python.exe -m openbb_vahan.dashboard --hf-dataset OWNER/NAME
```

Open http://127.0.0.1:7300. If you set up `.venv` before the dashboard was added, repeat the `uv pip install` line above first.

- **Feeds:** every feed we collect, with its source, history, last collection and status. Search by name, category, source, table or company. One set in under another is shown inside it.
- **Workbench:** one screen for every feed. The frame, the menu, Replay, saved views and export stay the same; the panels change with the feed. For Vahan they follow the sector, company, month and period you pick, and you can compare any two on one scale. Oil and gas and SEC filings have the same layout, and follow the table, unit, item and period; see [below](#oil-and-gas-in-the-workbench). **How to read this** explains each panel and lists the keys.
- **Market mix:** the source's exact names. The Workbench joins them into plain families.
- **Replay:** move the slider to see only what was known at an earlier collection.
- **What changed:** compares two collections, including late changes to finished months.
- **Proof:** for Vahan, each number shows when we knew it and the fingerprint of its original file, and can check that file again.
- **Export CSV:** every row says when it was known. Vahan's also carry the fingerprint, and oil and gas the credit.
- **Strategy Analytics:** our gold paper trading on a Bybit demo account. It is our results and not a feed, so it has a page of its own. See [below](#strategy-analytics).

It only reads the archive and only answers on this PC. The page itself loads nothing from the internet, and the server contacts only Hugging Face, and only with `--hf-dataset` or `--gold-dataset`. It has no login, so do not put it on a network.

### Oil and gas in the Workbench

Pick **Oil and gas (PPAC)** under Feeds. It reads the JSON files the collector makes in `exports/ppac`, `exports/companies` and `exports/government`. **Workbench** shows any of PPAC's tables; **Company** shows companies' results beside PPAC's figures; **Promises and statements** and **What changed** do what they say. The company filings and government statements are feeds too, listed under it.

The panels are those of the vehicle Workbench, with three differences, so that no number is made up:

- **What makes up the total**, **Who is winning** and every share appear only if the parts add up to the total the source printed. Imports and exports, or companies in the SEC feed, have no such total, so **Who is growing** shows each one's own growth instead.
- **Only things that compare are set beside each other:** the same table, unit and accounting standard. The list of companies shows all of them, in a group for each.
- **Every period** and **What the source changed** are extra panels at the bottom, because these figures go back years.

- **It shows no links, file names or fingerprints**, and does not send them to the browser. `tables.py` names every field the page may have, so a new one in the files stays out. We keep the sources in the JSON and Excel files.
- **Numbers are as printed.** Nothing is rounded, a missing month is a gap, and a blank is a dash. A company's crude processed is added up from its refineries, not taken from PPAC's company totals.
- **Figures from scanned pages say `needs review`**, or how they were checked.
- **Promises and government statements show only once a person has approved them** with `python -m openbb_vahan.approve`. The page says how many wait. A web address inside a sentence is left out.
- **Replay** shows each figure as it was known then. A figure from an old report counts as known from that report's own date.

### Strategy Analytics

It shows the gold paper trading results from their own **private** Hugging Face dataset. The trading server writes that dataset; the dashboard only reads it and never contacts the server. The results are not in this repo and must never be.

Once on each PC, save a fine-grained token that can only **read** that one dataset. It asks for the token and does not show it:

```powershell
.venv\Scripts\python.exe -m keyring set asofdata-gold-results read-only
```

Then add `--gold-dataset OWNER/NAME` to either command above.

- Only trades that Bybit really filled are counted. The strategy’s own estimates are not.
- Every page reads all its files from one version of the dataset, and looks for a newer one once a minute.
- If the dataset cannot be read or a file is wrong, the last good data stays, with its time and the reason.
- It warns if there has been no new candle for more than 15 minutes.

### Adding a feed

**The rule: every feed is listed under Feeds and opens in the one Workbench. No feed gets a page, tab or menu of its own.** The tests fail if one does, or if a feed in `feeds.py` does not describe itself.

1. **Collect it.** Write `openbb_vahan/openbb_vahan/<id>_feed.py`, with `vahan_feed.py` as the example. Its `fetch` reads one table: it hands over the exact original file, checks it, and returns names, periods and numbers. If its tables differ in unit or frequency, describe each in `measures`. With `describe`, it also gets JSON and Excel files. It can also set its own `time_limit`, `attempts` and `wait` in seconds; keep all the limits of one run together under 100 minutes, because Windows stops the evening's task after two hours. The shared collector does the rest: time limit, retries, fingerprints, times, unfinished periods, records, upload and email.
2. **Describe it** in `openbb_vahan/openbb_vahan/feed_pages/<id>.json`: its name, category, source, cadence and wording, and which kind of Workbench it needs:

| Its data | In the page file | Example | Also needs |
|---|---|---|---|
| One number a month for each company, which adds up | `"workbench": "months"` | `vahan.json` | Its companies in `sector_map.csv` |
| Many tables in different units, or prices and levels, which do not add up | `"workbench": "tables"` | `ppac.json` | `describe` in the feed, because it reads the JSON files. In the page file, `item_word` names what the rows are, and `lists_all_units` lists companies that report in other units too |
| Filings of an official register, each with versions of its own | `"workbench": "tables"` | `sec.json` | `filing_of` and `list_of` in the feed |
| Something that belongs beside another feed's figures | `"part_of": {"feed": ..., "view": ...}` | `companies.json` | The other feed to name it in `beside` or `quotes` |

3. **Add it** to `FEEDS` in `feeds.py`, with the next free `number`, and add that number to `tests/test_feed_numbers.py`. A number is permanent: never change it or use it again. With `run="morning"` the 6 am run collects it, otherwise the 8 pm run does. It is now in Feeds, the Workbench, Replay, Data health, Export and the lab's list of feeds.
4. **Look at it** on localhost before the pull request: Feeds, the Workbench, and one step of Replay.

If none of these kinds fits, add a kind instead of a page: a reader in `WORKBENCHES` (`dashboard.py`), and what it loads, its tools and its views in `KINDS` (`static/app.js`). The frame stays the same.

The archive can hold whole numbers or decimals (`decimals=True`), by day, month or quarter (`frequency="D"`, `"M"` or `"Q"`). A number that would not be kept exactly is refused, and that table counts as failed. If the source says when it published a number, give that too, as `published_at` with a time zone.

The `months` Workbench shows only monthly amounts that add up, such as registrations or passengers, and refuses anything else instead of adding it up wrongly. For prices, rates and levels, such as stock at the end of a month, set `additive=False` and use `tables`. A dated event fits as a daily number.

## Run the first dashboard

Start the API on port 6900 as above (the page expects that port), then open `dashboard/index.html` in a browser.

## Tested and not tested

Tested on the founder's Windows 10 PC on 23 Dec 2026: a clean install with the commands above, the build, and live Vahan queries through the API, including the two the dashboard makes. The API ran on a spare port, not 6900.

Not tested:
- Any other PC, macOS or Linux.
- Vahan from outside India or on another network.
- The dashboard in a browser against this clean install. It was last checked in a browser on 13 Dec 2026, with a larger OpenBB install.
- The MCP server, and the dashboard's Python and Excel examples, with this install. The Python example needs the full `openbb` package.
- Newer package versions. This was tested with `openbb-core`, `openbb-platform-api` and `openbb-mcp-server` 2.0.1.
