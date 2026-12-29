"""The only place that talks to Qlib: storing prices for it, its price signals, its models and its backtest."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

import qlib
from qlib.config import C
from qlib.contrib.data.loader import Alpha158DL
from qlib.contrib.evaluate import backtest_daily
from qlib.contrib.model.gbdt import LGBModel
from qlib.contrib.model.linear import LinearModel
from qlib.contrib.strategy import TopkDropoutStrategy
from qlib.data import D
from qlib.data.dataset import DatasetH
from qlib.data.dataset.handler import DataHandlerLP
from qlib.data.dataset.loader import StaticDataLoader
from qlib.workflow import R

Span = tuple[str, str]
FIELDS = ["open", "high", "low", "close", "volume"]
LABEL = "Ref($close, -2)/Ref($close, -1) - 1"  # Qlib's own: decide after today's close, buy at the next, sell one later
MONEY = 1e8
THREADS = 4


def _code(share: str) -> str:
    """Qlib uses the name as a folder, and reads - and & as sums."""
    return share.replace("&", "_and_").replace("-", "_").upper()


def write_store(prices: pd.DataFrame, folder: Path) -> None:
    """Prices, by datetime and instrument, as the files Qlib reads: one list of days, and one file for each number."""
    days = prices.index.get_level_values("datetime").unique().sort_values()
    for name in ("calendars", "instruments"):
        (folder / name).mkdir(parents=True, exist_ok=True)
    (folder / "calendars" / "day.txt").write_text("\n".join(f"{d:%Y-%m-%d}" for d in days) + "\n")
    listed = []
    for share, own in prices.groupby(level="instrument"):
        own = own.droplevel("instrument")
        first, last = days.get_loc(own.index[0]), days.get_loc(own.index[-1])
        own = own.reindex(days[first:last + 1])
        listed.append(f"{_code(share)}\t{own.index[0]:%Y-%m-%d}\t{own.index[-1]:%Y-%m-%d}")
        place = folder / "features" / _code(share).lower()
        place.mkdir(parents=True, exist_ok=True)
        own["factor"] = own["close"] / own["close"]  # 1, because Fyers' prices are already adjusted; empty if not traded
        for field in [*FIELDS, "factor"]:
            np.concatenate([[first], own[field]]).astype("<f4").tofile(place / f"{field}.day.bin")
    (folder / "instruments" / "all.txt").write_text("\n".join(listed) + "\n")


def start(folder: Path) -> None:
    notes = (folder / "notes").resolve()
    qlib.init(provider_uri=str(folder), region="us", kernels=1, logging_level=logging.ERROR,
              exp_manager={"class": "MLflowExpManager", "module_path": "qlib.workflow.expm",
                           "kwargs": {"uri": notes.as_uri(), "default_exp_name": "lab"}})
    C["trade_unit"] = 1  # one share at a time, as on NSE


def features(fields: list[str], names: list[str], shares: list[str]) -> pd.DataFrame:
    """Qlib's formulas, worked out for each day and share."""
    codes = {_code(share): share for share in shares}
    table = D.features(list(codes), fields, freq="day")
    table.columns = names
    table.index = table.index.set_levels(table.index.levels[0].map(codes), level=0)
    return table.astype("float32").swaplevel().sort_index()


def price_signals() -> tuple[list[str], list[str]]:
    """Qlib's Alpha158, without the one that needs the day's average traded price, which Fyers does not give."""
    return Alpha158DL.get_feature_config({
        "kbar": {}, "price": {"windows": [0], "feature": ["OPEN", "HIGH", "LOW"]}, "rolling": {}})


def _model(name: str) -> Any:
    if name == "Linear":
        return LinearModel(estimator="ridge", alpha=1.0, fit_intercept=True)
    # Qlib's own settings for Alpha158, with a fixed seed so that a run can be repeated
    return LGBModel(loss="mse", colsample_bytree=0.8879, learning_rate=0.05, subsample=0.8789, lambda_l1=205.6999,
                    lambda_l2=580.9768, max_depth=8, num_leaves=210, num_threads=THREADS, seed=1, deterministic=True)


def learn(model: str, table: pd.DataFrame, label: pd.Series, train: Span, valid: Span, test: Span) -> pd.Series:
    """Train on one period, tune on the next, and score each share on each day of a later one."""
    data = pd.concat({"feature": table, "label": label.to_frame("LABEL0")}, axis=1)
    tidy = [{"class": "RobustZScoreNorm", "kwargs": {"fields_group": "feature", "fit_start_time": train[0],
                                                     "fit_end_time": train[1]}},
            {"class": "Fillna", "kwargs": {"fields_group": "feature"}}]
    handler = DataHandlerLP(
        data_loader=StaticDataLoader(data), infer_processors=tidy if model == "Linear" else [],
        learn_processors=[{"class": "DropnaLabel"}, {"class": "CSRankNorm", "kwargs": {"fields_group": "label"}}],
        drop_raw=True)
    dataset = DatasetH(handler, {"train": train, "valid": valid, "test": test})
    with R.start(experiment_name="lab"):
        chosen = _model(model)
        chosen.fit(dataset, **({"verbose_eval": 0} if model == "LightGBM" else {}))
        score = chosen.predict(dataset)
    return score.rename("score")


def daily_quality(score: pd.Series, label: pd.Series) -> pd.Series:
    """How well a score ordered the shares, for each day: 1 is a perfect order, 0 is chance, -1 is upside down."""
    both = pd.DataFrame({"score": score, "label": label}).dropna()
    return both.groupby(level="datetime").apply(lambda day: day["score"].corr(day["label"], method="spearman")).dropna()


def quality(score: pd.Series, label: pd.Series) -> dict[str, float]:
    daily = daily_quality(score, label)
    return {"rank_ic": float(daily.mean()), "steadiness": float(daily.mean() / daily.std()) if daily.std() else 0.0,
            "days_right": float((daily > 0).mean()), "days": len(daily)}


def _changes(positions: dict[pd.Timestamp, Any], names: dict[str, str]) -> list[dict[str, Any]]:
    held: set[str] = set()
    changes = []
    for day, position in positions.items():
        now = {names[code] for code in position.get_stock_list()}
        if now != held:
            changes.append({"day": f"{day:%Y-%m-%d}", "bought": sorted(now - held), "sold": sorted(held - now)})
        held = now
    return changes


def _leader(positions: dict[pd.Timestamp, Any], names: dict[str, str], close: pd.DataFrame) -> dict[str, Any] | None:
    """The share that made the most money, its part of the whole profit, and the largest part of the money it ever was."""
    held = pd.DataFrame({day: {code: p.get_stock_amount(code) for code in p.get_stock_list()}
                         for day, p in positions.items()}).T.reindex(columns=close.columns).fillna(0)
    close = close.ffill().reindex(held.index)
    profit = (held.shift(1) * close.diff()).sum()
    if profit.empty or profit.sum() <= 0:
        return None
    worth = held * close
    code = profit.idxmax()
    return {"share": names[code], "profit": float(profit[code] / profit.sum()),
            "most_held": float((worth[code] / worth.sum(axis=1)).max())}


def trade(score: pd.Series, start: str, end: str, hold: int, swap: int, cost: float,
          ) -> tuple[pd.DataFrame, list[dict[str, Any]], dict[str, Any] | None]:
    """Qlib's backtest: hold the best shares, and on each day replace at most `swap` that are no longer among them.

    cost: the part of each purchase and each sale that is lost. Gives each day's return before cost and its cost,
    what was bought and sold, and the share that earned the most.
    """
    signal = score.dropna().copy()
    fewest = int(signal[slice(pd.Timestamp(start), pd.Timestamp(end))].groupby(level="datetime").size().min())
    if swap < 1 or hold + swap > fewest:  # Qlib would sell shares and have none to buy instead, without a word
        raise ValueError(f"On some days only {fewest} shares have this signal. Holding {hold} and replacing up to {swap} "
                         f"needs at least {hold + max(swap, 1)}.")
    names = {_code(share): share for share in signal.index.unique("instrument")}
    signal.index = pd.MultiIndex.from_arrays([signal.index.get_level_values("datetime"),
                                              signal.index.get_level_values("instrument").map(_code)],
                                             names=["datetime", "instrument"])
    strategy = TopkDropoutStrategy(signal=signal, topk=hold, n_drop=swap, risk_degree=1 - 2 * cost)
    nothing = pd.Series(0.0, index=D.calendar(start, end))
    report, positions = backtest_daily(start, end, strategy, account=MONEY, benchmark=nothing, exchange_kwargs={
        "deal_price": "close", "open_cost": cost, "close_cost": cost, "min_cost": 0, "limit_threshold": 0.195,
        "codes": sorted(names)})
    close = D.features(list(names), ["$close"], start, end)["$close"].unstack("instrument")
    return report[["return", "cost", "turnover", "value", "account"]], _changes(positions, names), _leader(positions, names, close)
