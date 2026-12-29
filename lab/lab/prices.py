"""Daily share prices from Fyers. This reads prices only: it has no code that can place an order."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import requests

URL = "https://api-t1.fyers.in/data/history"
COLUMNS = ["date", "open", "high", "low", "close", "volume"]
YEAR = timedelta(days=365)  # Fyers gives at most 366 days at once
PAUSE = 2.2  # seconds between requests, about half of what Fyers allows, because live trading may share the login
JUMP = 0.25  # a one-day move this large needs a look


class PriceError(RuntimeError):
    """Fyers gave no prices for a share."""


class LimitReached(RuntimeError):
    """Fyers asked us to slow down. Stop, because going on can block the account for the day."""


def read_auth(path: Path) -> str:
    """The login that your own Fyers sign-in saved today. It is used, and never printed or copied."""
    saved = json.loads(path.read_text(encoding="utf-8"))
    return f"{saved['client_id']}:{saved['access_token']}"


class Fyers:
    def __init__(self, auth: str, get: Callable[..., Any] = requests.get, pause: float = PAUSE,
                 sleep: Callable[[float], None] = time.sleep):
        self._auth, self._get, self._pause, self._sleep = auth, get, pause, sleep

    def daily(self, share: str, start: date, end: date, symbol: str | None = None) -> pd.DataFrame:
        """Every trading day from start to end, already adjusted by Fyers for splits and bonuses."""
        candles: list[list[float]] = []
        while end >= start:
            begin = max(start, end - YEAR)
            found = self._candles(share, symbol or f"NSE:{share}-EQ", begin, end)
            if not found:
                break  # it was not listed yet
            candles += found
            end = begin - timedelta(days=1)
        days = pd.DataFrame(candles, columns=COLUMNS)
        ist = pd.to_datetime(days["date"], unit="s", utc=True).dt.tz_convert("Asia/Kolkata")
        days["date"] = ist.dt.tz_localize(None).dt.normalize()
        return days.drop_duplicates("date").sort_values("date", ignore_index=True)

    def _candles(self, share: str, symbol: str, start: date, end: date) -> list[list[float]]:
        asked = {"symbol": symbol, "resolution": "D", "date_format": "1", "cont_flag": "1",
                 "range_from": start.isoformat(), "range_to": end.isoformat()}
        try:
            reply = self._get(URL, params=asked, headers={"Authorization": self._auth}, timeout=30)
            body = reply.json()
        except (requests.RequestException, ValueError) as e:
            raise PriceError(f"{share}: {type(e).__name__}") from None
        finally:
            self._sleep(self._pause)
        if reply.status_code == 429 or body.get("code") == -429:
            raise LimitReached("Fyers' request limit was reached")
        if body.get("s") == "no_data":
            return []
        if body.get("s") != "ok":
            raise PriceError(f"{share}: {body.get('message') or 'no reason given'}")
        return body["candles"]


def download(client: Fyers, shares: Iterable[str], folder: Path, start: date, end: date) -> dict[str, str]:
    """Save a file for each share that has none yet. Returns the shares that failed, and why."""
    folder.mkdir(parents=True, exist_ok=True)
    failed = {}
    for share in shares:
        path = folder / f"{share}.parquet"
        if path.exists():
            continue
        try:
            days = client.daily(share, start, end)
        except PriceError as e:
            failed[share] = str(e)
            continue
        part = path.with_suffix(".part")
        days.to_parquet(part, index=False)
        part.replace(path)
    return failed


def problems(days: pd.DataFrame) -> list[str]:
    """What a person should look at before trusting these prices."""
    day = days["date"].dt.strftime("%Y-%m-%d")
    move = days["close"].pct_change()
    found = [(d, f"price moved {m:+.0%}") for d, m in zip(day, move, strict=True) if abs(m) > JUMP]
    prices = days[["open", "close"]]
    outside = (prices.max(axis=1) > days["high"]) | (prices.min(axis=1) < days["low"]) | (days["low"] <= 0)
    found += [(d, "prices do not fit the day's high and low") for d in day[outside]]
    return [f"{d}: {what}" for d, what in sorted(found)]
