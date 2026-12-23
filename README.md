# AsOfData

Point-in-time alternative data on NSE/BSE-listed companies. Every number is stored with the date it was known, so you can ask what a figure looked like on a past day.

Built so far: a client for Vahan (India's public vehicle-registration dashboard), an OpenBB plugin that maps vehicle makers to listed companies, and a local dashboard.

Team members: the project plan is not in this public repo. Ask the founder for `HANDOFF.md` and `ARCHITECTURE.md`, and put them in the repo folder. Git ignores them there.

## What is in here

| Path | What it is |
|---|---|
| `CLAUDE.md` | Rules Claude Code follows in this repo. They apply to us too |
| `openbb_vahan/` | The plugin: Vahan client, API endpoint, maker-to-company map |
| `dashboard/` | One-page dashboard. Needs the plugin's API running |
| `.githooks/` | Checks on commit email and push address |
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

```sh
git switch main
git pull
git switch -c short-task-name
# work, then:
git add <files>
git commit -m "What changed"
git push -u origin short-task-name
```

To finish a task, merge it on your PC. Never force-push.

```sh
git switch main
git pull
git merge short-task-name
git push
```

Avoid GitHub's web Merge button: commits made there can carry a different email.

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

## Run the dashboard

Start the API on port 6900 as above (the page expects that port), then open `dashboard/index.html` in a browser.

## Tested and not tested

Tested on the founder's Windows 10 PC on 23 Dec 2026: a clean install with the commands above, the build, and live Vahan queries through the API, including the two the dashboard makes. The API ran on a spare port, not 6900.

Not tested:
- Any other PC, macOS or Linux.
- Vahan from outside India or on another network.
- The dashboard in a browser against this clean install. It was last checked in a browser on 13 Dec 2026, with a larger OpenBB install.
- The MCP server, and the dashboard's Python and Excel examples, with this install. The Python example needs the full `openbb` package.
- Newer package versions. This was tested with `openbb-core`, `openbb-platform-api` and `openbb-mcp-server` 2.0.1.
