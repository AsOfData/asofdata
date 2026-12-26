"""The gold paper trading results: read from their private dataset, checked and added up."""

from datetime import datetime, timedelta
from types import SimpleNamespace

import keyring
import pytest
from fastapi.testclient import TestClient

from fake_hub import FakeHub, http_error
from openbb_vahan import dashboard, gold
from openbb_vahan.client import IST
from openbb_vahan.dashboard import create_app, main
from openbb_vahan.gold import GoldResults

DATASET = "someone/gold"
NOW = datetime(2026, 12, 28, 12, 2, tzinfo=IST)
A, B, C, D = (f"2026-12-28 {t}:00|{side}" for t, side in
              (("09:00", "long"), ("10:00", "short"), ("11:00", "long"), ("11:30", "long")))
RESULTS = ("trade_id,setup,side,status,entry_time_ist,exit_time_ist,qty,avg_entry,avg_exit,gross_pnl,fees,net_pnl,"
           "funding_est,net_after_funding,exit_type,fills,reason,profile_version,recorded_at_ist")
ROWS = [
    f"{A},Elephant,long,filled,2026-12-28 09:05:00,2026-12-28 09:30:00,0.2,3600,3620,4,0.8,3.2,0.01,3.19,program,2,,1.1,x",
    f"{B},,short,filled,2026-12-28 10:05:00,2026-12-28 10:40:00,0.2,3600,3610,-2,0.8,-2.8,,,bybit_stop,2,,1.1,x",
    f"{C},,long,not_filled,,,,,,,,,,,,0,daily loss limit reached,1.1,x",
    f"{D},F3 Flag,long,incomplete,2026-12-28 11:35:00,,0.2,3600,,,0.4,,,,,1,quantities do not match,1.1,x",
]
ACCOUNT = "time_ist,account_equity_usd,usdt_equity,side,qty,avg_entry,price,stop,open_pnl,today_pnl,status"
SIGNALS = ("recorded_at_ist,profile,profile_version,settings_sha,strategy_commit,event,candle_ist,side,price,stop,lots,"
           "reason,setup,trade_key,delay_s,detail")
FILES = {
    "gold/demo_results.csv": "\n".join([RESULTS, *ROWS]),
    "gold/account.csv": f"{ACCOUNT}\n2026-12-28 11:55:20,12000,5000,flat,0,,3611,,,-0.4,ok\n"
                        "2026-12-28 12:00:20,12000,5000,long,0.2,3600,3610,3590,2,1.6,ok\n",
    "gold/trades.csv": f"trade_id,setup,initial_stop,exit_reason\n{B},Colour Change,3608,stop\n",
    "gold/trade_details.csv": f"trade_id,setup_grade,setup_score\n{A},f,41.5\n",
    "gold/signals.csv": f"{SIGNALS}\n"
                        "2026-12-26 22:52:29,gold,0.2-S22-signals,s,c,ERROR,,,,,,,,,,early test\n"
                        "2026-12-28 09:05:02,gold,1.1-demo-orders,s,c,ENTRY,2026-12-28 09:00:00,long,3600,3590,2,,Elephant,k,2,\n"
                        "2026-12-28 09:30:02,gold,1.10-next,s,c,EXIT,2026-12-28 09:25:00,long,3620,,2,ma8,Elephant,k,,\n",
    "gold/timing.csv": "2026-12-28 11:55:00,15.2,17.2,3\n2026-12-28 12:00:00,15.2,17.2,3\n",
    "backtest/gold_backtest_usdt_2026-08-01_to_08.csv":
        "trade_id,setup,side,entry_candle_ist,exit_candle_ist,gross_usdt,fees_usdt,net_usdt\n"
        "x,Elephant,long,2026-08-01 01:55:00,2026-08-01 02:55:00,1,0.9,0.1\n"
        "y,F3 Flag,short,2026-08-02 01:55:00,2026-08-02 02:55:00,-1,0.9,-1.9\n",
}


@pytest.fixture
def hub(monkeypatch):
    fake = FakeHub()
    for name, text in FILES.items():
        fake.change(name, text.encode())

    def api(token):
        assert token == "read-only-token"  # never the login that can write to the archive
        return fake

    monkeypatch.setattr(gold, "HfApi", api)
    monkeypatch.setattr(keyring, "get_password", lambda service, user: "read-only-token")
    return fake


@pytest.fixture
def clock(monkeypatch):
    now = SimpleNamespace(time=1000.0)
    monkeypatch.setattr(gold.time, "monotonic", lambda: now.time)
    return now


@pytest.fixture
def results(hub, clock, tmp_path):
    return GoldResults(DATASET, tmp_path)


def change(hub, name, old, new):
    hub.change(name, FILES[name].replace(old, new).encode())


def test_only_filled_trades_are_counted(results):
    view = results.view(NOW)
    assert [t["trade_id"] for t in view["trades"]] == [B, A]
    assert [t["status"] for t in view["not_counted"]] == ["incomplete", "not_filled"]
    assert view["not_counted"][1]["reason"] == "daily loss limit reached"


def test_totals(results):
    total = results.view(NOW)["total"]
    assert total == {"trades": 2, "wins": 1, "win_rate": 0.5, "gross": 2.0, "fees": 1.6, "net": pytest.approx(0.4),
                     "average": pytest.approx(0.2), "best": 3.2, "worst": -2.8,
                     "profit_factor": pytest.approx(3.2 / 2.8), "max_drawdown": pytest.approx(2.8)}


def test_a_first_loss_is_a_fall_from_zero(results, hub):
    change(hub, "gold/demo_results.csv", ROWS[0] + "\n", "")
    total = results.view(NOW)["total"]
    assert total["max_drawdown"] == 2.8
    assert total["profit_factor"] == 0


def test_profit_factor_is_unknown_without_a_loss(results, hub):
    change(hub, "gold/demo_results.csv", ROWS[1] + "\n", "")
    assert results.view(NOW)["total"]["profit_factor"] is None


def test_a_blank_setup_comes_from_the_strategys_own_record(results):
    first, second = reversed(results.view(NOW)["trades"])
    assert (first["setup"], first["grade"], first["initial_stop"]) == ("Elephant", "F", None)
    assert (second["setup"], second["grade"], second["initial_stop"], second["exit_reason"]) == ("Colour Change", None, 3608, "stop")


def test_blank_is_unknown_not_zero(results):
    assert results.view(NOW)["trades"][0]["funding"] is None
    assert results.view(NOW)["trades"][1]["funding"] == 0.01


def test_profit_builds_up_in_order_of_exit(results, hub):
    hub.change("gold/demo_results.csv", "\n".join([RESULTS, ROWS[1], ROWS[0]]).encode())
    assert [(p["time"][11:16], round(p["net"], 6), round(p["drawdown"], 6)) for p in results.view(NOW)["curve"]] == [
        ("09:30", 3.2, 0), ("10:40", 0.4, -2.8)]


def test_each_setup_has_its_own_totals(results):
    assert {s["setup"]: s["net"] for s in results.view(NOW)["by_setup"]} == {"Elephant": 3.2, "Colour Change": -2.8}


def test_backtest_is_added_up_the_same_way(results):
    backtest = results.view(NOW)["backtest"]
    assert (backtest["trades"], backtest["net"], backtest["average"]) == (2, pytest.approx(-1.8), pytest.approx(-0.9))
    assert (backtest["first"], backtest["last"]) == ("2026-08-01", "2026-08-02")


def test_the_newest_account_row_is_shown(results):
    account = results.view(NOW)["account"]
    assert (account["side"], account["qty"], account["price"], account["open_pnl"], account["today_pnl"]) == ("long", 0.2, 3610, 2, 1.6)
    assert account["at_stop"] == pytest.approx(-2)
    assert account["equity"] == 12000


def test_a_short_loses_when_its_stop_is_above(results, hub):
    change(hub, "gold/account.csv", "long,0.2,3600,3610,3590", "short,0.2,3600,3610,3615")
    assert results.view(NOW)["account"]["at_stop"] == pytest.approx(-3)


def test_signals_from_before_demo_orders_are_left_out(results):
    assert [s["event"] for s in results.view(NOW)["signals"]] == ["EXIT", "ENTRY"]


@pytest.mark.parametrize(("minutes", "stale"), [(15, False), (16, True)])
def test_old_candles_are_flagged(results, minutes, stale):
    view = results.view(datetime(2026, 12, 28, 12, 0, tzinfo=IST) + timedelta(minutes=minutes))
    assert (view["last_candle"], view["stale"]) == ("2026-12-28 12:00:00", stale)


def test_account_time_stands_in_for_a_missing_candle_log(results, hub):
    hub.change("gold/timing.csv", None)
    assert results.view(NOW)["last_candle"] == "2026-12-28 12:00:20"


def test_an_empty_dataset_is_normal(results, hub):
    for name in FILES:
        hub.change(name, None)
    view = results.view(NOW)
    assert (view["trades"], view["account"], view["backtest"], view["problem"]) == ([], None, None, None)
    assert view["total"]["trades"] == 0 and view["total"]["net"] is None
    assert view["stale"] is True
    assert sorted(view["missing"]) == sorted(FILES)


def test_files_with_only_a_header_or_nothing_are_normal(results, hub):
    for name, text in FILES.items():
        hub.change(name, b"" if name == "gold/timing.csv" else text.split("\n")[0].encode())
    view = results.view(NOW)
    assert (view["trades"], view["signals"], view["backtest"], view["problem"], view["missing"]) == ([], [], None, None, [])


def test_all_files_come_from_one_version(results, hub, monkeypatch):
    asked = []
    for name in ("get_paths_info", "hf_hub_download"):
        real = getattr(hub, name)
        monkeypatch.setattr(hub, name, lambda *a, real=real, **k: (asked.append(k["revision"]), real(*a, **k))[1])
    assert results.view(NOW)["version"] == hub.sha
    assert set(asked) == {hub.sha}


def test_it_asks_at_most_once_a_minute_and_downloads_only_what_changed(results, hub, clock):
    results.view(NOW)
    hub.downloads.clear()
    change(hub, "gold/account.csv", "3610,", "3612,")
    assert results.view(NOW)["account"]["price"] == 3610
    clock.time += 61
    assert results.view(NOW)["account"]["price"] == 3612
    assert hub.downloads == ["gold/account.csv"]


def test_the_last_data_is_kept_when_hugging_face_cannot_be_read(results, hub, clock):
    before = results.view(NOW)
    clock.time += 61
    hub.problem = http_error(503)
    after = results.view(NOW + timedelta(minutes=5))
    assert "503" in after["problem"]
    assert (after["trades"], after["read_at"]) == (before["trades"], "2026-12-28 12:02:00")
    clock.time += 61
    hub.problem = None
    assert results.view(NOW)["problem"] is None


def test_the_last_data_survives_a_restart(results, hub, clock, tmp_path):
    results.view(NOW)
    hub.problem = http_error(503)
    again = GoldResults(DATASET, tmp_path).view(NOW + timedelta(hours=1))
    assert len(again["trades"]) == 2 and again["read_at"] == "2026-12-28 12:02:00"


def test_a_damaged_cache_is_ignored(hub, clock, tmp_path):
    (tmp_path / "latest.json").write_text('{"version": 1')
    assert len(GoldResults(DATASET, tmp_path).view(NOW)["trades"]) == 2


def test_nothing_read_yet_and_no_connection(results, hub):
    hub.problem = http_error(503)
    view = results.view(NOW)
    assert (view["read_at"], view["trades"]) == (None, [])
    assert "503" in view["problem"]


def test_a_refused_token_says_what_to_do(results, hub):
    hub.problem = http_error(401)
    assert "keyring set asofdata-gold-results read-only" in results.view(NOW)["problem"]


def test_no_saved_token_says_what_to_do(results, monkeypatch):
    monkeypatch.setattr(keyring, "get_password", lambda service, user: None)
    assert "keyring set asofdata-gold-results read-only" in results.view(NOW)["problem"]


def test_a_public_dataset_is_refused(results, hub, monkeypatch):
    monkeypatch.setattr(hub, "dataset_info", lambda *a, **k: SimpleNamespace(private=False, sha=hub.sha))
    view = results.view(NOW)
    assert "is public" in view["problem"] and view["trades"] == []


def test_a_damaged_download_is_not_used(results, hub):
    hub.served = lambda path, content: content[:-3]
    view = results.view(NOW)
    assert "did not arrive intact" in view["problem"] and view["trades"] == []


@pytest.mark.parametrize(("name", "old", "new", "says"), [
    ("gold/demo_results.csv", "net_pnl,", "profit,", "demo_results.csv has no column net_pnl"),
    ("gold/demo_results.csv", ",3.2,", ",lots,", "demo_results.csv: net_pnl is not a number"),
    ("gold/demo_results.csv", ",3.2,", ",nan,", "demo_results.csv: net_pnl is not a number"),
    ("gold/demo_results.csv", ",3.2,", ",,", f"demo_results.csv: {A} is filled but has no net_pnl"),
    ("gold/timing.csv", "2026-12-28 12:00:00", "noon", "timing.csv: noon is not a time"),
])
def test_wrong_files_are_reported_and_the_last_good_data_stays(results, hub, clock, name, old, new, says):
    results.view(NOW)
    clock.time += 61
    change(hub, name, old, new)
    view = results.view(NOW)
    assert says in view["problem"]
    assert view["total"]["net"] == pytest.approx(0.4)


def test_the_server_gives_the_results(results, tmp_path, monkeypatch):
    app = client(tmp_path, monkeypatch, results)
    view = app.get("/api/gold").json()
    assert view["dataset"] == DATASET and len(view["trades"]) == 2


def test_the_server_says_when_no_dataset_is_set(tmp_path, monkeypatch):
    assert client(tmp_path, monkeypatch, None).get("/api/gold").json() == {"dataset": None}


def client(tmp_path, monkeypatch, results):
    return TestClient(create_app(tmp_path, {}, gold=results), base_url="http://127.0.0.1")


def test_the_command_takes_the_dataset(tmp_path, monkeypatch):
    apps = []
    monkeypatch.setattr(dashboard, "FEEDS", {})
    monkeypatch.setattr(dashboard, "create_app", lambda root, **kwargs: apps.append(kwargs))
    monkeypatch.setattr(dashboard.uvicorn, "run", lambda app, **kwargs: None)
    assert main(["--data-dir", str(tmp_path), "--gold-dataset", DATASET]) == 0
    assert apps[0]["gold"].dataset == DATASET


def test_the_command_refuses_a_wrong_name(tmp_path, capsys):
    with pytest.raises(SystemExit):
        main(["--data-dir", str(tmp_path), "--gold-dataset", "gold"])
    assert "--gold-dataset must look like OWNER/NAME" in capsys.readouterr().err
