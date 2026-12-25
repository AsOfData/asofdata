"""Run the collector every evening by itself, with Windows Task Scheduler.

The task calls `run` at 8 pm IST and a few times after. `run` collects only if this
evening's tables are not all saved yet, so a late or failed start is made up for.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess  # nosec B404
import sys
import tempfile
import traceback
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from html import escape
from pathlib import Path

from huggingface_hub.utils import disable_progress_bars

from openbb_vahan import collector
from openbb_vahan.client import IST
from openbb_vahan.cloud import is_dataset_name
from openbb_vahan.vahan_feed import VAHAN

HOUR = 20  # 8 pm in India
TASK = "AsOfData collector"

# It runs as this user, while signed in, because that is who can read the saved email password
# and Hugging Face login. It starts at 8 pm and looks again hourly, the last time at 11 pm.
DEFINITION = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Saves the day's Vahan tables.</Description></RegistrationInfo>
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
    <ExecutionTimeLimit>PT2H</ExecutionTimeLimit>
  </Settings>
  <Actions Context="Author">
    <Exec><Command>{command}</Command><Arguments>{arguments}</Arguments></Exec>
  </Actions>
</Task>
"""


def _last_due(now: datetime) -> datetime:
    """The latest 8 pm that has passed."""
    due = now.replace(hour=HOUR, minute=0, second=0, microsecond=0)
    return due if due <= now else due - timedelta(days=1)


def _is_saved(root: Path, since: datetime, now: datetime) -> bool:
    """Whether every table the collector wants has been saved since then."""
    saved = set()
    for day in {since.date(), now.date()}:
        for path in (root / "captures" / day.isoformat()).glob("*.json"):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
                if record["error"] is None and datetime.fromisoformat(record["known_at"]) >= since:
                    saved.add((record["dimension"], record["year"]))
            except (ValueError, TypeError, KeyError):
                continue  # damaged, so it does not show that anything was saved
    return saved.issuperset(VAHAN.tables(now))


def _run(root: Path, dataset: str | None) -> int:
    """Collect if this evening still needs it. Everything printed goes to a monthly log."""
    now = datetime.now(IST)
    log = root / "logs" / f"collector-{now:%Y-%m}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as out, redirect_stdout(out), redirect_stderr(out):
        print(f"--- {now:%Y-%m-%d %H:%M:%S}")
        if _is_saved(root, _last_due(now), now):
            print("This evening's tables are already saved. Nothing to do.")
            return 0
        disable_progress_bars()
        try:
            code = collector.main(["--data-dir", str(root), *(["--hf-dataset", dataset] if dataset else [])])
        except Exception:
            traceback.print_exc()  # there is no window to show it in
            raise
        print(f"Finished with exit code {code}")
        return code


def _install(root: Path, dataset: str | None) -> int:
    """Give Windows the task, replacing an earlier one. It keeps using the Python that runs this."""
    arguments = ["-m", "openbb_vahan.schedule", "run", "--data-dir", str(root.resolve())]
    if dataset:
        arguments += ["--hf-dataset", dataset]
    values = {
        "start": datetime.now(IST).replace(hour=HOUR, minute=0, second=0, microsecond=0).isoformat(),
        "user": f"{os.environ['USERDOMAIN']}\\{os.environ['USERNAME']}",
        "command": str(Path(sys.executable).with_name("pythonw.exe")),  # python.exe would open a window
        "arguments": subprocess.list2cmdline(arguments),
    }
    definition = DEFINITION.format_map({k: escape(v, quote=False) for k, v in values.items()})
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "task.xml"
        path.write_text(definition, encoding="utf-16")
        done = subprocess.run(  # nosec B603 B607
            ["schtasks", "/Create", "/TN", TASK, "/XML", str(path), "/F"],
            check=False, capture_output=True, text=True, errors="replace",
        )
    if done.returncode:
        print(f"Windows did not accept the task: {done.stderr.strip()}", file=sys.stderr)
        return 1
    print(f"Windows will run '{TASK}' every day at 8 pm IST. Log: {root.resolve() / 'logs'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Set up the daily task, or do the task's work. Returns the collector's exit code from `run`."""
    parser = argparse.ArgumentParser(description="Run the collector every evening by itself.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, about in (("install", "set up the daily Windows task"),
                        ("run", "collect now, unless this evening is already saved")):
        command = commands.add_parser(name, help=about)
        command.add_argument("--data-dir", type=Path, required=True, help="folder that holds the archive")
        command.add_argument("--hf-dataset", metavar="OWNER/NAME",
                             help="private Hugging Face dataset to copy the archive to")
    args = parser.parse_args(argv)
    if args.command == "run":
        return _run(args.data_dir, args.hf_dataset)
    # A mistake here would otherwise show only when the task runs, with nobody watching.
    if sys.platform != "win32":
        parser.error("install needs Windows Task Scheduler")
    if not args.data_dir.is_dir():
        parser.error(f"--data-dir does not exist: {args.data_dir}")
    if args.hf_dataset and not is_dataset_name(args.hf_dataset):
        parser.error("--hf-dataset must look like OWNER/NAME")
    return _install(args.data_dir, args.hf_dataset)


if __name__ == "__main__":
    sys.exit(main())
