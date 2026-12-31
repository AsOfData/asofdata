"""The morning run beside the evening run: which feeds, when, and never both at once."""

from dataclasses import replace
from datetime import datetime, timedelta
from itertools import pairwise

import pytest

from archive_maker import FLIGHTS
from openbb_vahan import restore_test, schedule
from openbb_vahan.client import IST
from openbb_vahan.feeds import FEEDS
from openbb_vahan.turns import only_one
from test_schedule import (  # noqa: F401
    DATASET,
    EIGHT,
    clock,
    collections,
    install,
    log,
    only_vahan,
    restores,
    save,
    value,
    windows,
)

SIX = datetime(2026, 12, 24, 6, 0, tzinfo=IST)
BOATS = replace(FLIGHTS, id="boats", name="Boats", number=91, run="morning", tables=lambda now: [("port", 1)])


@pytest.fixture(autouse=True)
def boats(monkeypatch, clock, only_vahan):  # noqa: F811
    monkeypatch.setitem(FEEDS, "boats", BOATS)
    clock.now_is = SIX


@pytest.fixture(autouse=True)
def waits(monkeypatch, clock):  # noqa: F811
    """Waiting moves the clock instead of taking time."""
    slept = []

    def sleep(seconds):
        slept.append(seconds)
        clock.now_is += timedelta(seconds=seconds)

    monkeypatch.setattr(schedule.time, "sleep", sleep)
    return slept


def morning(root):
    return schedule.main(["run", "--run", "morning", "--data-dir", str(root), "--hf-dataset", DATASET])


def evening(root):
    return schedule.main(["run", "--data-dir", str(root), "--hf-dataset", DATASET])


def feeds_in(argv):
    return [after for word, after in pairwise(argv) if word == "--feed"]


def test_each_run_collects_only_its_own_feeds(tmp_path, collections, clock):  # noqa: F811
    morning(tmp_path)
    clock.now_is = EIGHT
    evening(tmp_path)
    assert [feeds_in(argv) for argv in collections] == [["boats"], ["vahan"]]


def test_only_the_morning_asks_for_one_email(tmp_path, collections, clock):  # noqa: F811
    morning(tmp_path)
    clock.now_is = EIGHT
    evening(tmp_path)
    assert ["--one-email" in argv for argv in collections] == [True, False]


def test_the_morning_is_judged_from_6_am(tmp_path, collections, clock):  # noqa: F811
    save(tmp_path, SIX - timedelta(hours=1), tables=[("port", 1)], feed="boats")
    morning(tmp_path)
    assert len(collections) == 1
    save(tmp_path, SIX + timedelta(minutes=1), tables=[("port", 1)], feed="boats")
    clock.now_is = SIX + timedelta(hours=1)
    assert morning(tmp_path) == 0
    assert len(collections) == 1
    assert "This morning's tables are already saved" in log(tmp_path)


def test_a_morning_without_feeds_says_so(tmp_path, collections, monkeypatch):  # noqa: F811
    monkeypatch.delitem(FEEDS, "boats")
    assert morning(tmp_path) == 0
    assert collections == []
    assert "no feeds" in log(tmp_path)


def test_the_second_copy_is_tested_in_the_evening_only(tmp_path, restores, clock):  # noqa: F811
    morning(tmp_path)
    assert restores == []
    clock.now_is = EIGHT
    evening(tmp_path)
    assert len(restores) == 1


def test_each_run_has_its_own_log(tmp_path):
    morning(tmp_path)
    evening(tmp_path)
    assert sorted(p.name for p in tmp_path.glob("logs/*")) == ["collector-2026-12.log", "morning-2026-12.log"]


@pytest.mark.parametrize("run", [morning, evening])
def test_a_run_waits_for_the_other_one(tmp_path, monkeypatch, collections, run):  # noqa: F811
    other = only_one(tmp_path)
    other.__enter__()

    def sleep(seconds):
        assert collections == []
        other.__exit__(None, None, None)

    monkeypatch.setattr(schedule.time, "sleep", sleep)
    assert run(tmp_path) == 0
    assert len(collections) == 1


def test_the_restore_test_is_part_of_the_evenings_turn(tmp_path, monkeypatch, clock):  # noqa: F811
    held = []

    def test(argv):
        with pytest.raises(BlockingIOError), only_one(tmp_path, lambda seconds: (_ for _ in ()).throw(BlockingIOError())):
            pass
        held.append(True)
        return 0

    clock.now_is = EIGHT
    monkeypatch.setattr(restore_test, "main", test)
    evening(tmp_path)
    assert held == [True]


@pytest.mark.parametrize(("start", "begins"), [
    (SIX, SIX),
    (SIX.replace(hour=17, minute=59), SIX.replace(hour=17, minute=59)),
    (SIX.replace(hour=18, minute=30), EIGHT + timedelta(minutes=5)),  # it could still be going at 8 pm
    (EIGHT + timedelta(hours=1), EIGHT + timedelta(hours=1, minutes=5)),
    (SIX.replace(hour=1), SIX.replace(hour=1, minute=5)),
])
def test_a_late_morning_run_lets_the_evening_go_first(tmp_path, monkeypatch, clock, start, begins):  # noqa: F811
    began = []
    monkeypatch.setattr(schedule.collector, "main", lambda argv: began.append(clock.now_is) or 0)
    clock.now_is = start
    morning(tmp_path)
    assert began == [begins]


def test_a_daytime_run_does_not_replace_the_evenings_look_at_a_list(tmp_path, collections, monkeypatch, clock):  # noqa: F811
    """On 30 Dec 2026 a run at 2 pm saved the day's lists, and the 8 pm run then left the companies out."""
    monkeypatch.setitem(FEEDS, "vahan", replace(
        FLIGHTS, id="vahan", once=True, looks="list", tables=lambda now: [("list", 20261224), ("filing", 1)]))
    save(tmp_path, EIGHT - timedelta(hours=6), tables=[("list", 20261224), ("filing", 1)])
    clock.now_is = EIGHT
    evening(tmp_path)
    assert len(collections) == 1
    save(tmp_path, EIGHT + timedelta(minutes=1), tables=[("list", 20261224)])
    clock.now_is = EIGHT + timedelta(hours=1)
    evening(tmp_path)
    assert len(collections) == 1


# Setting up the task

def install_morning(root):
    return install(root, "--run", "morning", "--hf-dataset", DATASET)


def test_the_morning_has_a_task_of_its_own(tmp_path, windows, capsys):  # noqa: F811
    assert install_morning(tmp_path) == 0
    [command] = windows.calls
    assert command[1:4] == ["/Create", "/TN", "AsOfData morning collector"]
    assert value(windows.task, "Triggers/CalendarTrigger/StartBoundary") == "2026-12-24T06:00:00+05:30"
    assert value(windows.task, "Triggers/CalendarTrigger/Repetition/Duration") == "PT3H30M"  # 7, 8 and 9 am
    assert value(windows.task, "Settings/StartWhenAvailable") == "true"
    assert value(windows.task, "Actions/Exec/Arguments") == (
        f"-m openbb_vahan.schedule run --run morning --data-dir {tmp_path} --hf-dataset {DATASET}")
    assert "6 am" in capsys.readouterr().out


def test_only_the_morning_may_take_longer_because_it_waits(tmp_path, windows):  # noqa: F811
    install_morning(tmp_path)
    assert value(windows.task, "Settings/ExecutionTimeLimit") == "PT6H"
    install(tmp_path)
    assert value(windows.task, "Settings/ExecutionTimeLimit") == "PT2H"


