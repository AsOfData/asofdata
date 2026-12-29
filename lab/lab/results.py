"""Load our real data, and sum up what a test earned."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

YEAR = 252  # trading days


def load_prices(folder: Path, shares: list[str]) -> pd.DataFrame:
    parts = {share: pd.read_parquet(folder / f"{share}.parquet").set_index("date") for share in shares}
    return pd.concat(parts, names=["instrument", "datetime"]).swaplevel().sort_index()


def finished(table: pd.DataFrame) -> pd.DataFrame:
    """The finished months of one table from our archive."""
    done = table[table["is_period_complete"]]
    return pd.DataFrame({"name": done["entity"], "month": pd.to_datetime(done["period_start"]), "value": done["value"]})


def load_vahan(past: Path, archive: Path) -> pd.DataFrame:
    """Past years as they are today, then the latest copy of each year in our archive."""
    latest = {}
    for path in sorted((archive / "table" / "source=vahan").glob("*/*-maker-*-ALL-*.parquet")):
        latest[path.name.split("-maker-")[1][:4]] = path  # the names sort by time, so the last one wins
    if not latest:
        raise FileNotFoundError(f"No Vahan tables in {archive}. Set ASOFDATA_ARCHIVE to the collector's data folder.")
    old = [pd.read_parquet(p) for p in sorted(past.glob("maker-*.parquet")) if p.stem[-4:] not in latest]
    return pd.concat([*old, *(finished(pd.read_parquet(p, partitioning=None)) for p in latest.values())], ignore_index=True)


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
