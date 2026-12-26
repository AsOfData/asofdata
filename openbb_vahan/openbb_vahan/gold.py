"""Results of our gold paper trading (Bybit demo), read from their private Hugging Face dataset.

It only reads. The dataset is written by the trading server, which this code never contacts.
Money is USDT and times are IST. Only trades that Bybit really filled are counted.

The token is kept in Windows Credential Manager, apart from the login used for the archive:
python -m keyring set asofdata-gold-results read-only
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import tempfile
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import keyring
from huggingface_hub import HfApi
from huggingface_hub.hf_api import RepoFile

from openbb_vahan.archive import ArchiveError
from openbb_vahan.client import IST
from openbb_vahan.cloud import LOOK_AGAIN_SECONDS, TIMEOUT_SECONDS, _is_intact
from openbb_vahan.hf_upload import _describe, _is_refused

KEYRING = ("asofdata-gold-results", "read-only")
SAVE_TOKEN = f"run: python -m keyring set {' '.join(KEYRING)}"
KEPT = "latest.json"  # the last good copy, so a restart without internet still shows something
STALE = timedelta(minutes=15)
FIRST_WITH_ORDERS = (1, 1)  # earlier profile versions were tests without demo orders
SIGNALS_SHOWN = 200
TIME = "%Y-%m-%d %H:%M:%S"

RESULTS, ACCOUNT, TRADES = "gold/demo_results.csv", "gold/account.csv", "gold/trades.csv"
DETAILS, SIGNALS, TIMING = "gold/trade_details.csv", "gold/signals.csv", "gold/timing.csv"
BACKTEST = "backtest/gold_backtest_usdt_2026-08-01_to_08.csv"
COLUMNS = {
    RESULTS: ("trade_id", "setup", "side", "status", "entry_time_ist", "exit_time_ist", "qty", "avg_entry", "avg_exit",
              "gross_pnl", "fees", "net_pnl", "funding_est", "exit_type", "reason"),
    ACCOUNT: ("time_ist", "account_equity_usd", "side", "qty", "avg_entry", "price", "stop", "open_pnl", "today_pnl", "status"),
    TRADES: ("trade_id", "setup", "initial_stop", "exit_reason"),
    DETAILS: ("trade_id", "setup_grade"),
    SIGNALS: ("recorded_at_ist", "profile_version", "event", "side", "price", "stop", "reason", "setup", "detail"),
    BACKTEST: ("setup", "exit_candle_ist", "gross_usdt", "fees_usdt", "net_usdt"),
}
FILES = (*COLUMNS, TIMING)

Row = dict[str, str]


def _table(files: dict[str, str], name: str) -> list[Row]:
    reader = csv.DictReader(io.StringIO(files.get(name, "")), restval="")
    rows = list(reader)
    absent = [column for column in COLUMNS[name] if column not in (reader.fieldnames or COLUMNS[name])]
    if absent:
        raise ArchiveError(f"{name} has no column {absent[0]}")
    return rows


def _number(name: str, row: Row, column: str) -> float | None:
    """The number in a cell. Blank means unknown, never zero."""
    text = row[column].strip()
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        raise ArchiveError(f"{name}: {column} is not a number: {text[:40]}")
    return value


def _moment(name: str, text: str) -> str:
    try:
        return datetime.strptime(text, TIME).strftime(TIME)
    except ValueError as e:
        raise ArchiveError(f"{name}: {text[:40]} is not a time") from e


def _curve(trades: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Profit built up trade by trade, and how far it is below its best so far. It starts from zero."""
    net = best = 0.0
    points = []
    for trade in trades:
        net += trade["net"]
        best = max(best, net)
        points.append({"time": trade["exit_time"], "net": net, "drawdown": net - best})
    return points


def _totals(trades: list[dict[str, Any]]) -> dict[str, Any]:
    """Adds up trades given in order of exit. With no trades, every figure but the counts is unknown."""
    nets = [trade["net"] for trade in trades]
    count, wins, lost = len(nets), sum(net > 0 for net in nets), -sum(net for net in nets if net < 0)

    def known(work: Callable[[], float]) -> float | None:
        return work() if count else None

    return {
        "trades": count, "wins": wins, "win_rate": known(lambda: wins / count),
        "gross": known(lambda: sum(trade["gross"] for trade in trades)),
        "fees": known(lambda: sum(trade["fees"] for trade in trades)),
        "net": known(lambda: sum(nets)), "average": known(lambda: sum(nets) / count),
        "best": known(lambda: max(nets)), "worst": known(lambda: min(nets)),
        "profit_factor": sum(net for net in nets if net > 0) / lost if lost else None,
        "max_drawdown": known(lambda: -min(point["drawdown"] for point in _curve(trades))),
    }


def _by_setup(trades: list[dict[str, Any]]) -> list[dict[str, Any]]:
    names = sorted({trade["setup"] for trade in trades})
    return [{"setup": name, **_totals([t for t in trades if t["setup"] == name])} for name in names]


def _money(name: str, row: Row, who: str, **columns: str) -> dict[str, float]:
    """The amounts a counted trade must have."""
    found = {key: _number(name, row, column) for key, column in columns.items()}
    for key, value in found.items():
        if value is None:
            raise ArchiveError(f"{name}: {who} but has no {columns[key]}")
    return {key: value for key, value in found.items() if value is not None}


def _demo_trades(files: dict[str, str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Trades Bybit filled, in order of exit, and entries that are not counted, newest first."""
    paper = {row["trade_id"]: row for row in _table(files, TRADES)}
    details = {row["trade_id"]: row for row in _table(files, DETAILS)}
    filled, others = [], []
    for row in _table(files, RESULTS):
        key = row["trade_id"]
        own = paper.get(key, dict.fromkeys(COLUMNS[TRADES], ""))
        trade = {
            "trade_id": key, "setup": row["setup"] or own["setup"] or "Unknown", "side": row["side"], "status": row["status"],
            "grade": details[key]["setup_grade"].upper() or None if key in details else None,
            "entry_time": row["entry_time_ist"], "exit_time": row["exit_time_ist"],
            "initial_stop": _number(TRADES, own, "initial_stop"),
            "exit_reason": own["exit_reason"] or row["exit_type"], "reason": row["reason"],
            **{out: _number(RESULTS, row, column) for out, column in (
                ("qty", "qty"), ("entry", "avg_entry"), ("exit", "avg_exit"), ("funding", "funding_est"))},
        }
        if row["status"] == "filled":
            _moment(RESULTS, row["exit_time_ist"])
            filled.append(trade | _money(RESULTS, row, f"{key} is filled", gross="gross_pnl", fees="fees", net="net_pnl"))
        else:
            others.append(trade)
    return sorted(filled, key=lambda t: t["exit_time"]), sorted(others, key=lambda t: t["trade_id"], reverse=True)


def _account(files: dict[str, str]) -> dict[str, Any] | None:
    rows = _table(files, ACCOUNT)
    if not rows:
        return None
    last = rows[-1]
    values: dict[str, Any] = {key: _number(ACCOUNT, last, key)
                              for key in ("qty", "avg_entry", "price", "stop", "open_pnl", "today_pnl")}
    direction = {"long": 1, "short": -1}.get(last["side"])
    at_stop = None  # profit or loss before fees if the stop is hit at its own price
    if direction and None not in (values["qty"], values["avg_entry"], values["stop"]):
        at_stop = direction * (values["stop"] - values["avg_entry"]) * values["qty"]
    return {"time": _moment(ACCOUNT, last["time_ist"]), "side": last["side"] or None, "status": last["status"],
            "at_stop": at_stop, "equity": _number(ACCOUNT, last, "account_equity_usd"), **values}


def _signals(files: dict[str, str]) -> list[dict[str, Any]]:
    def had_orders(row: Row) -> bool:
        version = re.match(r"(\d+)\.(\d+)", row["profile_version"])
        return version is not None and (int(version[1]), int(version[2])) >= FIRST_WITH_ORDERS

    kept = [row for row in _table(files, SIGNALS) if had_orders(row)][-SIGNALS_SHOWN:]
    return [{"time": row["recorded_at_ist"], **{key: row[key] for key in ("event", "side", "setup", "reason", "detail")},
             "price": _number(SIGNALS, row, "price"), "stop": _number(SIGNALS, row, "stop")} for row in reversed(kept)]


def _backtest(files: dict[str, str]) -> dict[str, Any] | None:
    trades: list[dict[str, Any]] = [
        {"setup": row["setup"], "exit_time": _moment(BACKTEST, row["exit_candle_ist"]),
         **_money(BACKTEST, row, "a trade is there", gross="gross_usdt", fees="fees_usdt", net="net_usdt")}
        for row in _table(files, BACKTEST)]
    if not trades:
        return None
    trades.sort(key=lambda t: t["exit_time"])
    return {"first": trades[0]["exit_time"][:10], "last": trades[-1]["exit_time"][:10],
            **_totals(trades), "by_setup": _by_setup(trades)}


def _summary(files: dict[str, str]) -> dict[str, Any]:
    trades, others = _demo_trades(files)
    account = _account(files)
    candles = [line.split(",")[0] for line in files.get(TIMING, "").splitlines() if line]  # this file has no header
    return {
        "last_candle": _moment(TIMING, candles[-1]) if candles else account["time"] if account else None,
        "account": account, "trades": trades[::-1], "not_counted": others, "signals": _signals(files),
        "total": _totals(trades), "by_setup": _by_setup(trades), "curve": _curve(trades), "backtest": _backtest(files),
        "missing": [name for name in FILES if name not in files],
    }


class GoldResults:
    """The newest version of the dataset that could be read and made sense."""

    def __init__(self, dataset: str, folder: Path):
        self.dataset = dataset
        self.folder = folder
        self.lock = threading.Lock()
        self.problem: str | None = None
        self.version: str | None = None
        self.read_at: str | None = None
        self.files: dict[str, str] = {}
        self.ids: dict[str, str] = {}
        self.summary = _summary({})
        self._looked_at: float | None = None
        self._load_kept()

    def view(self, now: datetime) -> dict[str, Any]:
        """Everything the page shows. If the dataset cannot be read, the last good data and the reason."""
        with self.lock:
            if self._looked_at is None or time.monotonic() - self._looked_at >= LOOK_AGAIN_SECONDS:
                self._refresh(now)
                self._looked_at = time.monotonic()
            last = self.summary["last_candle"]
            stale = last is None or now - datetime.strptime(last, TIME).replace(tzinfo=IST) > STALE
            return {"dataset": self.dataset, "version": self.version, "read_at": self.read_at,
                    "problem": self.problem, "stale": stale, **self.summary}

    def _refresh(self, now: datetime) -> None:
        try:
            self._ask(now)
            self.problem = None
        except ArchiveError as e:
            self.problem = str(e)

    def _ask(self, now: datetime) -> None:
        """Read the dataset, with any failure told as a problem with it."""
        try:
            token = keyring.get_password(*KEYRING)
            if not token:
                raise ArchiveError(f"no token saved for the gold results; {SAVE_TOKEN}")
            self._read(HfApi(token=token), now)
        except ArchiveError:
            raise
        except Exception as e:
            advice = f"; check the token, or {SAVE_TOKEN}" if _is_refused(e) else ""
            raise ArchiveError(f"Hugging Face could not be read{advice} ({_describe(e)})") from e

    def _read(self, api: HfApi, now: datetime) -> None:
        info = api.dataset_info(self.dataset, timeout=TIMEOUT_SECONDS)
        if not info.private:
            raise ArchiveError(f"{self.dataset} is public; make it private on Hugging Face")
        if info.sha is None:
            raise ArchiveError(f"{self.dataset} is empty")
        if info.sha != self.version:
            found = api.get_paths_info(self.dataset, list(FILES), repo_type="dataset", revision=info.sha)
            remote = {item.path: item for item in found if isinstance(item, RepoFile)}
            files = {name: self.files[name] if self.ids.get(name) == item.blob_id else self._download(api, item, info.sha)
                     for name, item in remote.items()}
            self.summary = _summary(files)  # refuses files that make no sense, before anything is replaced
            self.files, self.version = files, info.sha
            self.ids = {name: item.blob_id for name, item in remote.items()}
        self.read_at = now.astimezone(IST).strftime(TIME)
        self._keep()

    def _download(self, api: HfApi, item: RepoFile, version: str) -> str:
        with tempfile.TemporaryDirectory(prefix="asofdata-") as temp:
            content = Path(api.hf_hub_download(self.dataset, item.path, repo_type="dataset", revision=version,
                                               local_dir=temp)).read_bytes()
        if not _is_intact(content, item):
            raise ArchiveError(f"{item.path} did not arrive intact from Hugging Face")
        return content.decode("utf-8-sig")

    def _keep(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        handle, temp_name = tempfile.mkstemp(dir=self.folder, prefix=".tmp-")
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            json.dump({"version": self.version, "read_at": self.read_at, "files": self.files, "ids": self.ids}, f)
        os.replace(temp_name, self.folder / KEPT)

    def _load_kept(self) -> None:
        try:
            kept = json.loads((self.folder / KEPT).read_text(encoding="utf-8"))
            self.summary = _summary(kept["files"])
            self.files, self.ids, self.version, self.read_at = (kept[k] for k in ("files", "ids", "version", "read_at"))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, ArchiveError):
            return  # missing or damaged: everything is read again
