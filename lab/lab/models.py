"""Does our data help Qlib's models? Train each one twice, on prices only and on prices and our data."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pandas as pd

from lab import engine
from lab.results import by_year, equal_parts, summary


def gain(before: pd.Series, after: pd.Series) -> dict[str, float]:
    """How much better the daily order became. `sure` above 2 or below -2 is unlikely to be only chance."""
    change = (after - before).dropna()
    spread = change.std()
    return {"gain": float(change.mean()), "sure": float(change.mean() / spread * len(change) ** 0.5) if spread else 0.0}


def _only(series: pd.Series, shares: Sequence[str]) -> pd.Series:
    return series[series.index.get_level_values("instrument").isin(shares)]


def compare(price_signals: pd.DataFrame, ours: pd.DataFrame, label: pd.Series, close: pd.Series,
            periods: dict[str, engine.Span], models: Sequence[str], hold: int, swap: int, cost: float,
            group: Sequence[str]) -> dict[str, Any]:
    """group: the companies our data is about, which are also scored by themselves."""
    runs, gains, start, end = [], {}, *periods["test"]
    for model in models:
        daily: dict[str, list[pd.Series]] = {"all": [], "group": []}
        for data in ("prices", "prices and ours"):
            table = price_signals if data == "prices" else pd.concat([price_signals, ours], axis=1)
            score = engine.learn(model, table, label, **periods)
            del table
            daily["all"].append(engine.daily_quality(score, label))
            daily["group"].append(engine.daily_quality(_only(score, group), label))
            report, _, leader = engine.trade(score, start, end, hold, swap, cost)
            earned = report["return"] - report["cost"]
            runs.append({"model": model, "data": data, **engine.quality(score, label),
                         "group_rank_ic": float(daily["group"][-1].mean()), "result": summary(earned),
                         "years": by_year(earned), "leader": leader, "cost_a_year": float(report["cost"].mean() * 252)})
        gains[model] = {which: gain(*both) for which, both in daily.items()}
    equal = equal_parts(close).loc[start:end]
    return {"runs": runs, "gains": gains, "equal": summary(equal), "periods": periods, "hold": hold, "swap": swap,
            "cost": cost, "shares": close.index.get_level_values("instrument").nunique(), "group": len(group)}
