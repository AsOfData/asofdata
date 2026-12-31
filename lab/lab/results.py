"""Load our real data, and sum up what a test earned."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

from lab.collected import Collected, Copy
from lab.vahan import KNOWN_AFTER

YEAR = 252  # trading days


def load_prices(folder: Path, shares: list[str]) -> pd.DataFrame:
    parts = {share: pd.read_parquet(folder / f"{share}.parquet").set_index("date") for share in shares}
    return pd.concat(parts, names=["instrument", "datetime"]).swaplevel().sort_index()


def _months(table: pd.DataFrame) -> pd.DataFrame:
    """The finished months of one copy."""
    done = table[table["is_period_complete"]]
    return pd.DataFrame({"name": done["entity"], "month": pd.to_datetime(done["period_start"]), "value": done["value"]})


def _day(moment: pd.Timestamp) -> pd.Timestamp:
    return moment.tz_localize(None).normalize()


def _copy_for(month: pd.Timestamp, copies: list[Copy]) -> tuple[Copy, pd.Timestamp | None] | None:
    """Which copy of its year a month is taken from, and the day that number was known. copies: oldest first.

    It is the last one by the 10th of the next month, or else the first one after. A month whose 10th had passed before the
    collecting began is as the newest copy has it, without a day.
    """
    over = [copy for copy in copies if _day(copy.known_at) >= month + pd.DateOffset(months=1)]
    if not over:
        return None
    tenth = month + pd.DateOffset(months=1) + KNOWN_AFTER
    if tenth < _day(copies[0].known_at):
        return over[-1], None
    in_time = [copy for copy in over if _day(copy.known_at) <= tenth]
    copy = in_time[-1] if in_time else over[0]
    return copy, max(tenth, _day(copy.known_at))


def load_vahan(past: Path, collected: Collected) -> pd.DataFrame:
    """Past years as they are in our files here, then each month as the collector first had it.

    known: the day a number was known. It is empty where nobody saved what was known then.
    """
    years: dict[int, list[Copy]] = defaultdict(list)
    for copy in collected.copies("vahan", "maker"):
        years[copy.year].append(copy)
    if not years:
        raise FileNotFoundError("The collected data has no Vahan tables.")
    parts = [pd.read_parquet(p) for p in sorted(past.glob("maker-*.parquet")) if int(p.stem[-4:]) not in years]
    for year, copies in sorted(years.items()):
        months: dict[Copy, dict[pd.Timestamp, pd.Timestamp | None]] = defaultdict(dict)
        for month in pd.date_range(f"{year}-01-01", periods=12, freq="MS"):
            if found := _copy_for(month, copies):
                months[found[0]][month] = found[1]
        for copy, known in months.items():
            rows = _months(collected.table(copy))
            rows = rows[rows["month"].isin(list(known))]
            parts.append(rows.assign(known=pd.to_datetime(rows["month"].map(known))))
    dated = [part.assign(month=pd.to_datetime(part["month"]), known=part.get("known", pd.NaT))
             .astype({"known": "datetime64[ns]"}) for part in parts]
    return pd.concat(dated, ignore_index=True)


def equal_parts(close: pd.Series) -> pd.Series:
    """Each day's return of holding every share in equal parts, before costs. The plain choice any idea must beat."""
    wide = close.unstack("instrument")
    return wide.pct_change(fill_method=None).mean(axis=1).fillna(0)


def summary(returns: pd.Series) -> dict[str, float]:
    worth = np.concatenate([[1.0], (1 + returns).cumprod()])
    spread = returns.std() * YEAR ** 0.5
    yearly = worth[-1] ** (YEAR / len(returns)) - 1
    return {"yearly": float(yearly), "swing": float(spread), "worst_fall": float((worth / np.maximum.accumulate(worth)).min() - 1),
            "grew_to": float(worth[-1])}


def by_year(returns: pd.Series) -> dict[str, float]:
    return {str(year): float((1 + own).prod() - 1) for year, own in returns.groupby(returns.index.year)}


def luck(close: pd.Series, score: pd.Series, start: str, end: str, hold: int, draws: int = 500) -> float:
    """How many of 500 random choices earned less than the rule, as a part of 1. Near 0.5 the rule is no better than chance.

    Both choose once a month from the shares that had a score, hold them in equal parts, and pay no costs.
    """
    moves = close.unstack("instrument").pct_change(fill_method=None).fillna(0)
    scores = score.unstack("instrument").reindex_like(moves).shift(2)  # known two closes before the day's move
    moves, scores = moves.loc[start:end], scores.loc[start:end]
    chance = np.random.default_rng(1)
    rule, random = 0.0, np.zeros(draws)
    for _, month in moves.groupby([moves.index.year, moves.index.month]):
        known = scores.loc[month.index[0]].dropna()
        if known.empty:
            continue
        there, count = month[known.index].to_numpy(), min(hold, len(known))
        rule += np.log1p(there[:, np.argsort(-known.to_numpy(), kind="stable")[:count]].mean(axis=1)).sum()
        chosen = np.argsort(chance.random((draws, len(known))), axis=1)[:, :count]
        random += np.log1p(there[:, chosen].mean(axis=2)).sum(axis=0)
    return float((random < rule - 1e-9).mean() + (abs(random - rule) <= 1e-9).mean() / 2)
