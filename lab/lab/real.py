"""Our real data, and the plug-ins that are switched on."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from lab.average import average_distance
from lab.collected import Collected, connect
from lab.plugins import Plugin
from lab.refineries import load_refineries, refinery_growth
from lab.results import load_prices, load_vahan
from lab.vahan import registrations

HERE = Path(__file__).resolve().parent.parent
DATA = HERE / "data"
RESULTS = HERE / "results"
MAKERS = HERE.parent / "openbb_vahan" / "openbb_vahan" / "maker_map.csv"


def prices() -> pd.DataFrame:
    """Every share that has been downloaded so far."""
    return load_prices(DATA / "prices", sorted(p.stem for p in (DATA / "prices").glob("[!_]*.parquet")))


def nifty() -> pd.Series:
    return pd.read_parquet(DATA / "prices" / "_NIFTY50.parquet").set_index("date")["close"]


def collected() -> Collected:
    """The daily collector's data, from Hugging Face."""
    return connect(DATA / "collected")


def vahan(data: Collected) -> Plugin:
    return registrations(load_vahan(DATA / "vahan", data), pd.read_csv(MAKERS, dtype=str, keep_default_na=False))


def plugins(data: Collected) -> list[Plugin]:
    """To add or remove one, change only this list."""
    oil = load_refineries(data)
    return [vahan(data), average_distance(200), *([] if oil.empty else [refinery_growth(oil)])]
