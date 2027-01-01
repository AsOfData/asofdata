"""Run the collector every evening and every morning by itself, with Windows Task Scheduler.

Each task calls `run` at its hour and a few times after. `run` collects only the feeds of that run whose
tables are not all saved yet, so a late or failed start is made up for. The two never work at the same time.
Once a month the evening also brings the Hugging Face copy back and checks it.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess  # nosec B404
import sys
import tempfile
import time
import traceback
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from datetime import datetime, timedelta
from html import escape
from pathlib import Path

from huggingface_hub.utils import disable_progress_bars

from openbb_vahan import collector, restore_test
from openbb_vahan.archive import raw_name
from openbb_vahan.client import IST
from openbb_vahan.cloud import is_dataset_name
from openbb_vahan.feed import Feed, Table
from openbb_vahan.feeds import FEEDS
from openbb_vahan.record_index import saved_records
from openbb_vahan.turns import only_one

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Run:
    """One of the two daily runs."""

    id: str  # as feeds name it
    hour: int  # in India
    said: str  # the hour, as people say it
    task: str  # its name in Windows
    log: str
    limit: str  # after which Windows stops it. The feeds of each run have 100 minutes together


EVENING = Run("evening", 20, "8 pm", "AsOfData collector", "collector", "PT2H")
# Its longer limit is only for waiting: a late one lets the evening run go first.
MORNING = Run("morning", 6, "6 am", "AsOfData morning collector", "morning", "PT6H")
RUNS = {run.id: run for run in (EVENING, MORNING)}
TASK = EVENING.task

LAST_START = 18  # a morning run that starts after 6 pm could still be going at 8 pm
HEAD_START = timedelta(minutes=5)  # for the evening run to begin, if Windows starts both at once

# It runs as this user, while signed in, because that is who can read the saved email password
# and Hugging Face login. It starts at its hour and looks again hourly, three times.
DEFINITION = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Saves the day's tables.</Description></RegistrationInfo>
  <Triggers>
    <CalendarTrigger>
      <Repetition><Interval>PT1H</Interval><Duration>PT3H30M</Duration></Repetition>
      <StartBoundary>{start}</StartBoundary>
      <ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>
    </CalendarTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{user}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>{limit}</ExecutionTimeLimit>
  </Settings>
  <Actions Context="Author">
    <Exec><Command>{command}</Command><Arguments>{arguments}</Arguments></Exec>
  </Actions>
</Task>
"""


def _last_due(run: Run, now: datetime) -> datetime:
    """The latest start of this run that has passed."""
    due = now.replace(hour=run.hour, minute=0, second=0, microsecond=0)
    return due if due <= now else due - timedelta(days=1)


def _is_due(root: Path, run: Run, feed: Feed, now: datetime) -> bool:
    """Whether a feed still has to be collected in this run."""
    try:
        return not _is_saved(root, feed, _last_due(run, now), now)
    except Exception:
        log.exception("%s: could not tell what is saved", feed.name)
        return True  # the collector then meets the same problem, and reports it by email


def _is_saved(root: Path, feed: Feed, since: datetime, now: datetime) -> bool:
    """Whether every table of a feed has been saved since then, or ever if its files never change."""
    if feed.once:
        tables = feed.tables_from(now, _saved_since(root, feed, since)) if feed.tables_from else None
        return not collector.not_saved(root, feed, feed.tables(now) if tables is None else tables, since)
    saved = set()
    for day in {since.date(), now.date()}:
        for path in (root / "captures" / day.isoformat()).glob(f"{feed.id}-*.json"):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
                if record["error"] is None and datetime.fromisoformat(record["known_at"]) >= since:
                    saved.add((record["dimension"], record["year"]))
            except (ValueError, TypeError, KeyError):
                continue  # damaged, so it does not show that anything was saved
    return saved.issuperset(feed.tables(now))


def _saved_since(root: Path, feed: Feed, since: datetime) -> Callable[[Table], bytes | None]:
    """Gives the original of a table that was saved after a time."""
    found = {}
    for text in saved_records(root, feed.id).values():
        record = json.loads(text)
        if record["error"] is None and datetime.fromisoformat(record["known_at"]) >= since:
            found[record["dimension"], record["year"]] = root / raw_name(record["sha256"])
    return lambda table: found[table].read_bytes() if table in found else None


def _wait_for_the_evening(run: Run) -> None:
    """Let the evening run go first, if a late morning run could be in its way. The PC was off until now."""
    now = datetime.now(IST)
    if run is not MORNING or MORNING.hour <= now.hour < LAST_START:
        return
    begins = now.replace(hour=EVENING.hour, minute=0, second=0, microsecond=0)
    begins = (begins if LAST_START <= now.hour < EVENING.hour else now) + HEAD_START
    print(f"The evening run goes first. Waiting until {begins:%H:%M}", flush=True)
    time.sleep((begins - now).total_seconds())


def _collect(root: Path, dataset: str | None, run: Run, now: datetime) -> int:
    """Collect each feed this run still needs."""
    feeds = {name: feed for name, feed in FEEDS.items() if feed.run == run.id}
    if not feeds:
        print(f"There are no feeds in the {run.id} run yet.")
        return 0
    due = [name for name, feed in feeds.items() if _is_due(root, run, feed, now)]
    if not due:
        print(f"This {run.id}'s tables are already saved. Nothing to do.")
        return 0
    code = collector.main(["--data-dir", str(root), *(word for name in due for word in ("--feed", name)),
                           *(["--one-email"] if run is MORNING else []),
                           *(["--hf-dataset", dataset] if dataset else [])])
    print(f"Finished with exit code {code}")
    return code


def _run(root: Path, dataset: str | None, run: Run) -> int:
    """Collect, then in the evening test the second copy if that is due. Everything printed goes to a monthly log.

    Returns the collector's exit code, or 4 if only the restore test failed.
    """
    now = datetime.now(IST)
    log = root / "logs" / f"{run.log}-{now:%Y-%m}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as out, redirect_stdout(out), redirect_stderr(out):
        print(f"--- {now:%Y-%m-%d %H:%M:%S}")
        disable_progress_bars()
        try:
            _wait_for_the_evening(run)
            with only_one(root, lambda seconds: time.sleep(seconds)):
                now = datetime.now(IST)
                code = _collect(root, dataset, run, now)
                if run is EVENING and dataset and restore_test.is_due(root, now):
                    failed = restore_test.main(["--data-dir", str(root), "--hf-dataset", dataset])
                    code = code or (4 if failed else 0)
        except Exception:
            traceback.print_exc()  # there is no window to show it in
            raise
        return code


def _install(root: Path, dataset: str | None, run: Run) -> int:
    """Give Windows the task of one run, replacing an earlier one. It keeps using the Python that runs this."""
    named = [] if run is EVENING else ["--run", run.id]
    arguments = ["-m", "openbb_vahan.schedule", "run", *named, "--data-dir", str(root.resolve())]
    if dataset:
        arguments += ["--hf-dataset", dataset]
    values = {
        "start": datetime.now(IST).replace(hour=run.hour, minute=0, second=0, microsecond=0).isoformat(),
        "user": f"{os.environ['USERDOMAIN']}\\{os.environ['USERNAME']}",
        "command": str(Path(sys.executable).with_name("pythonw.exe")),  # python.exe would open a window
        "arguments": subprocess.list2cmdline(arguments),
        "limit": run.limit,
    }
    definition = DEFINITION.format_map({k: escape(v, quote=False) for k, v in values.items()})
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "task.xml"
        path.write_text(definition, encoding="utf-16")
        done = subprocess.run(  # nosec B603 B607
            ["schtasks", "/Create", "/TN", run.task, "/XML", str(path), "/F"],
            check=False, capture_output=True, text=True, errors="replace",
        )
    if done.returncode:
        print(f"Windows did not accept the task: {done.stderr.strip()}", file=sys.stderr)
        return 1
    print(f"Windows will run '{run.task}' every day at {run.said} IST. Log: {root.resolve() / 'logs'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Set up the daily task, or do the task's work. Returns the exit code of `run`."""
    parser = argparse.ArgumentParser(description="Run the collector every day by itself.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, about in (("install", "set up the daily Windows task"),
                        ("run", "collect now, unless this run is already saved")):
        command = commands.add_parser(name, help=about)
        command.add_argument("--run", choices=sorted(RUNS), default=EVENING.id, help="which run (default: evening)")
        command.add_argument("--data-dir", type=Path, required=True, help="folder that holds the archive")
        command.add_argument("--hf-dataset", metavar="OWNER/NAME",
                             help="private Hugging Face dataset to copy the archive to")
    args = parser.parse_args(argv)
    if args.command == "run":
        return _run(args.data_dir, args.hf_dataset, RUNS[args.run])
    # A mistake here would otherwise show only when the task runs, with nobody watching.
    if sys.platform != "win32":
        parser.error("install needs Windows Task Scheduler")
    if not args.data_dir.is_dir():
        parser.error(f"--data-dir does not exist: {args.data_dir}")
    if args.hf_dataset and not is_dataset_name(args.hf_dataset):
        parser.error("--hf-dataset must look like OWNER/NAME")
    return _install(args.data_dir, args.hf_dataset, RUNS[args.run])


if __name__ == "__main__":
    sys.exit(main())
