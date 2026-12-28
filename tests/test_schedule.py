"""The daily run on a schedule: when it collects, when it has nothing to do, and what it logs."""

import json
import subprocess
import sys
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree

import pytest

from archive_maker import FLIGHTS
from openbb_vahan import collector, restore_test, schedule
from openbb_vahan.client import IST
from openbb_vahan.feeds import FEEDS
from openbb_vahan.vahan_feed import VAHAN, daily_tables

EIGHT = datetime(2026, 12, 24, 20, 0, tzinfo=IST)
DATASET = "owner/name"


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """Stop the clock at 8 pm. Tests can move it with clock.now_is."""

    class Clock(datetime):
        now_is = EIGHT

        @classmethod
        def now(cls, tz=None):
            return cls.now_is

    monkeypatch.setattr(schedule, "datetime", Clock)
    return Clock


@pytest.fixture(autouse=True)
def only_vahan(monkeypatch):
    """The schedule treats every feed alike, so one is enough. Tests about several add their own."""
    for name in set(FEEDS) - {"vahan"}:
        monkeypatch.delitem(FEEDS, name)


@pytest.fixture(autouse=True)
def collections(monkeypatch):
    """Catch every start of the collector, so no test can run it."""
    calls = []

    def main(argv):
        calls.append(argv)
        print("10 of 10 tables saved")
        print("a warning", file=sys.stderr)
        return 0

    monkeypatch.setattr(collector, "main", main)
    return calls


@pytest.fixture(autouse=True)
def restores(monkeypatch):
    """Catch every restore test. Each one passes until a test says otherwise."""
    calls = []

    def main(argv):
        calls.append(argv)
        return 0

    monkeypatch.setattr(restore_test, "main", main)
    return calls


def save(root, when, tables=None, error=None, feed="vahan"):
    """Leave the records a collector run leaves."""
    folder = root / "captures" / f"{when:%Y-%m-%d}"
    folder.mkdir(parents=True, exist_ok=True)
    for dimension, year in tables or daily_tables(when):
        record = {"dimension": dimension, "year": year, "known_at": when.isoformat(), "error": error,
                  "sha256": None if error else "0" * 64}
        name = f"{feed}-{when:%Y%m%dT%H%M%S%f}-{dimension}-{year}-ALL-try1.json"
        (folder / name).write_text(json.dumps(record), encoding="utf-8")


def run(root):
    return schedule.main(["run", "--data-dir", str(root), "--hf-dataset", DATASET])


def log(root):
    return "".join(p.read_text(encoding="utf-8") for p in sorted(root.glob("logs/*.log")))


def test_collects_into_the_archive_and_uploads(tmp_path, collections):
    assert run(tmp_path) == 0
    assert collections == [["--data-dir", str(tmp_path), "--feed", "vahan", "--hf-dataset", DATASET]]


def test_uploads_only_if_asked(tmp_path, collections):
    schedule.main(["run", "--data-dir", str(tmp_path)])
    assert collections == [["--data-dir", str(tmp_path), "--feed", "vahan"]]


@pytest.mark.parametrize("now", [EIGHT + timedelta(hours=1), EIGHT + timedelta(hours=13)])
def test_does_nothing_once_this_evening_is_saved(tmp_path, collections, clock, now):
    save(tmp_path, EIGHT + timedelta(minutes=1))
    clock.now_is = now
    assert run(tmp_path) == 0
    assert collections == []


def test_a_morning_run_does_not_replace_the_evening_one(tmp_path, collections):
    save(tmp_path, EIGHT - timedelta(hours=10))
    run(tmp_path)
    assert len(collections) == 1


def test_tries_again_if_every_table_failed(tmp_path, collections, clock):
    save(tmp_path, EIGHT, error="VahanError: no answer")
    clock.now_is = EIGHT + timedelta(hours=1)
    run(tmp_path)
    assert len(collections) == 1


def test_tries_again_if_one_table_is_missing(tmp_path, collections, clock):
    save(tmp_path, EIGHT, tables=daily_tables(EIGHT)[:-1])
    clock.now_is = EIGHT + timedelta(hours=1)
    run(tmp_path)
    assert len(collections) == 1


def test_catches_up_the_next_morning(tmp_path, collections, clock):
    save(tmp_path, EIGHT - timedelta(days=1))
    clock.now_is = EIGHT + timedelta(hours=13)
    run(tmp_path)
    assert len(collections) == 1


def test_a_catch_up_does_not_replace_the_next_evening(tmp_path, collections, clock):
    save(tmp_path, EIGHT + timedelta(hours=13))
    clock.now_is = EIGHT + timedelta(days=1)
    run(tmp_path)
    assert len(collections) == 1


@pytest.mark.parametrize("damage", ["", "[]", "{}", '{"error": null, "known_at": 5}'])
def test_a_damaged_record_does_not_count_as_saved(tmp_path, collections, clock, damage):
    save(tmp_path, EIGHT)
    next(tmp_path.glob("captures/*/*.json")).write_text(damage, encoding="utf-8")
    clock.now_is = EIGHT + timedelta(hours=1)
    run(tmp_path)
    assert len(collections) == 1


def test_a_note_left_in_the_captures_folder_is_ignored(tmp_path, collections):
    (tmp_path / "captures" / "old notes").mkdir(parents=True)
    assert run(tmp_path) == 0
    assert len(collections) == 1


def test_passes_on_the_collectors_exit_code(tmp_path, monkeypatch):
    monkeypatch.setattr(collector, "main", lambda argv: 3)
    assert run(tmp_path) == 3
    assert "exit code 3" in log(tmp_path)


def test_the_second_copy_is_restored_once_a_month_after_collecting(tmp_path, collections, restores, monkeypatch):
    monkeypatch.setattr(restore_test, "main", lambda argv: restores.append((argv, len(collections))) or 0)
    assert run(tmp_path) == 0
    assert restores == [(["--data-dir", str(tmp_path), "--hf-dataset", DATASET], 1)]
    (tmp_path / "restores").mkdir()
    (tmp_path / "restores" / "2026-12-24T200500.json").write_text('{"problems": []}', encoding="utf-8")
    run(tmp_path)
    assert len(restores) == 1


def test_a_restore_test_still_due_runs_when_there_is_nothing_to_collect(tmp_path, collections, restores, clock):
    save(tmp_path, EIGHT)
    clock.now_is = EIGHT + timedelta(hours=1)
    assert run(tmp_path) == 0
    assert (len(collections), len(restores)) == (0, 1)


def test_there_is_nothing_to_restore_without_a_second_copy(tmp_path, restores):
    schedule.main(["run", "--data-dir", str(tmp_path)])
    assert restores == []


@pytest.mark.parametrize(("collected", "code"), [(0, 4), (1, 1)])
def test_a_failed_restore_test_gives_its_own_exit_code(tmp_path, monkeypatch, collected, code):
    monkeypatch.setattr(collector, "main", lambda argv: collected)
    monkeypatch.setattr(restore_test, "main", lambda argv: 1)
    assert run(tmp_path) == code


def test_logs_what_the_collector_says(tmp_path):
    run(tmp_path)
    assert "2026-12-24 20:00:00" in log(tmp_path)
    assert "10 of 10 tables saved" in log(tmp_path)
    assert "a warning" in log(tmp_path)


def test_logs_that_there_was_nothing_to_do(tmp_path):
    save(tmp_path, EIGHT)
    run(tmp_path)
    assert "already saved" in log(tmp_path)


def test_each_run_adds_to_the_log(tmp_path):
    run(tmp_path)
    run(tmp_path)
    assert log(tmp_path).count("10 of 10 tables saved") == 2


def test_logs_a_crash(tmp_path, monkeypatch):
    def crash(argv):
        raise OSError("disk full")

    monkeypatch.setattr(collector, "main", crash)
    with pytest.raises(OSError):  # so that Windows also shows the run as failed
        run(tmp_path)
    assert "OSError: disk full" in log(tmp_path)


def test_works_with_no_window_to_print_to(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    assert run(tmp_path) == 0


def test_only_a_feed_that_is_not_saved_yet_runs_again(tmp_path, collections, monkeypatch):
    monkeypatch.setitem(FEEDS, "flights", FLIGHTS)
    save(tmp_path, EIGHT)
    run(tmp_path)
    assert collections == [["--data-dir", str(tmp_path), "--feed", "flights", "--hf-dataset", DATASET]]


def test_one_feeds_tables_do_not_count_for_another(tmp_path, collections, monkeypatch):
    monkeypatch.setitem(FEEDS, "flights", replace(FLIGHTS, tables=VAHAN.tables))
    save(tmp_path, EIGHT)
    run(tmp_path)
    assert "flights" in collections[0]


@pytest.fixture
def filings(monkeypatch):
    """A feed that saves each file once, beside Vahan. It has two old filings and the list it saves every day."""
    monkeypatch.setitem(FEEDS, "flights", replace(
        FLIGHTS, once=True, tables=lambda now: [("list", int(f"{now:%Y%m%d}")), ("filing", 1), ("filing", 2)]))


def test_a_file_saved_on_an_earlier_day_is_not_waited_for_again(tmp_path, collections, clock, filings):
    save(tmp_path, EIGHT - timedelta(days=30), tables=[("filing", 1), ("filing", 2)], feed="flights")
    save(tmp_path, EIGHT, tables=[("list", 20261224)], feed="flights")
    save(tmp_path, EIGHT)
    clock.now_is = EIGHT + timedelta(hours=1)
    assert run(tmp_path) == 0
    assert collections == []


@pytest.mark.parametrize("missing", [("list", 20261224), ("filing", 2)])
def test_a_file_not_saved_yet_is_still_collected(tmp_path, collections, clock, filings, missing):
    tables = {("list", 20261224), ("filing", 1), ("filing", 2)} - {missing}
    save(tmp_path, EIGHT, tables=sorted(tables), feed="flights")
    save(tmp_path, EIGHT, tables=[missing], error="FilingError: no answer", feed="flights")
    save(tmp_path, EIGHT)
    clock.now_is = EIGHT + timedelta(hours=1)
    run(tmp_path)
    assert collections == [["--data-dir", str(tmp_path), "--feed", "flights", "--hf-dataset", DATASET]]


def test_a_feed_whose_tables_cannot_be_listed_does_not_stop_the_others(tmp_path, collections, monkeypatch):
    def crash(now):
        raise KeyError("a mistake in the feed")

    monkeypatch.setitem(FEEDS, "flights", replace(FLIGHTS, tables=crash))
    run(tmp_path)
    [argv] = collections
    assert {"vahan", "flights"} <= set(argv)


# Setting up the task

T = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"


@pytest.fixture
def windows(monkeypatch, tmp_path):
    """A stand-in for Windows' own task command. Keeps the definition it was given."""

    class Windows:
        exit_code = 0
        task = None

        def run(self, command, **kwargs):
            self.calls.append(command)
            if "/XML" in command:
                self.task = ElementTree.fromstring(Path(command[command.index("/XML") + 1]).read_bytes())
            return subprocess.CompletedProcess(command, self.exit_code, "", "ERROR: Access is denied.")

    fake = Windows()
    fake.calls = []
    python = tmp_path / "my venv" / "python.exe"
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", str(python))
    monkeypatch.setenv("USERDOMAIN", "PC")
    monkeypatch.setenv("USERNAME", "Me & Co")
    monkeypatch.setattr(schedule.subprocess, "run", fake.run)
    return fake


def install(root, *more):
    return schedule.main(["install", "--data-dir", str(root), *more])


def value(task, path):
    return task.find("/".join(T + part for part in path.split("/"))).text


def test_the_task_starts_every_day_at_8_pm_in_india(tmp_path, windows):
    assert install(tmp_path) == 0
    assert value(windows.task, "Triggers/CalendarTrigger/StartBoundary") == "2026-12-24T20:00:00+05:30"
    assert value(windows.task, "Triggers/CalendarTrigger/ScheduleByDay/DaysInterval") == "1"


def test_the_task_looks_again_every_hour_until_11_pm(tmp_path, windows):
    install(tmp_path)
    assert value(windows.task, "Triggers/CalendarTrigger/Repetition/Interval") == "PT1H"
    assert value(windows.task, "Triggers/CalendarTrigger/Repetition/Duration") == "PT3H30M"  # past 11, so 11 is included


def test_a_missed_start_runs_when_the_pc_is_next_on(tmp_path, windows):
    install(tmp_path)
    assert value(windows.task, "Settings/StartWhenAvailable") == "true"


def test_the_task_runs_on_battery(tmp_path, windows):
    install(tmp_path)
    assert value(windows.task, "Settings/DisallowStartIfOnBatteries") == "false"
    assert value(windows.task, "Settings/StopIfGoingOnBatteries") == "false"


def test_two_runs_never_overlap(tmp_path, windows):
    install(tmp_path)
    assert value(windows.task, "Settings/MultipleInstancesPolicy") == "IgnoreNew"


def test_the_task_runs_as_this_user_who_holds_the_logins(tmp_path, windows):
    install(tmp_path)
    assert value(windows.task, "Principals/Principal/UserId") == r"PC\Me & Co"
    assert value(windows.task, "Principals/Principal/LogonType") == "InteractiveToken"
    assert value(windows.task, "Principals/Principal/RunLevel") == "LeastPrivilege"


def test_the_task_runs_this_python_without_a_window(tmp_path, windows):
    install(tmp_path)
    assert value(windows.task, "Actions/Exec/Command") == str(tmp_path / "my venv" / "pythonw.exe")


def test_the_task_gets_the_same_folder_and_dataset(tmp_path, windows):
    root = tmp_path / "my archive"
    root.mkdir()
    install(root, "--hf-dataset", DATASET)
    assert value(windows.task, "Actions/Exec/Arguments") == (
        f'-m openbb_vahan.schedule run --data-dir "{root}" --hf-dataset {DATASET}'
    )


def test_a_relative_folder_is_made_full(tmp_path, windows, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "archive").mkdir()
    install("archive")
    assert str(tmp_path / "archive") in value(windows.task, "Actions/Exec/Arguments")


def test_installing_again_replaces_the_task(tmp_path, windows):
    install(tmp_path)
    [command] = windows.calls
    assert command[1:4] == ["/Create", "/TN", schedule.TASK]
    assert "/F" in command


def test_the_definition_is_not_left_behind(tmp_path, windows):
    install(tmp_path)
    [command] = windows.calls
    assert not Path(command[command.index("/XML") + 1]).exists()


def test_says_why_windows_refused_the_task(tmp_path, windows, capsys):
    windows.exit_code = 1
    assert install(tmp_path) == 1
    assert "Access is denied" in capsys.readouterr().err


def test_refuses_a_folder_that_does_not_exist(tmp_path, windows, capsys):
    with pytest.raises(SystemExit):
        install(tmp_path / "typo")
    assert "does not exist" in capsys.readouterr().err
    assert windows.calls == []


def test_refuses_a_bad_dataset_name(tmp_path, windows, capsys):
    with pytest.raises(SystemExit):
        install(tmp_path, "--hf-dataset", "not a name")
    assert "OWNER/NAME" in capsys.readouterr().err
    assert windows.calls == []


def test_refuses_other_systems(tmp_path, windows, monkeypatch, capsys):
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(SystemExit):
        install(tmp_path)
    assert "Windows" in capsys.readouterr().err
    assert windows.calls == []
