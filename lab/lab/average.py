"""A plug-in made only from prices: how far each share is above or below its own average."""

from __future__ import annotations

import pandas as pd

from lab.plugins import Plugin


def average_distance(days: int = 200) -> Plugin:
    column = f"average_{days}d"

    def make(prices: pd.DataFrame) -> pd.DataFrame:
        close = prices["close"].unstack("instrument")
        distance = close / close.rolling(days).mean() - 1
        return distance.stack(future_stack=True).to_frame(column)

    return Plugin(name="average", version="1", about=f"Price against its own {days}-day average",
                  columns=(column,), make=make,
                  labels={column: f"Price only: how far the price is above its own {days}-day average"})
