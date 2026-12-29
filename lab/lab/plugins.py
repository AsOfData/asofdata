"""Plug-ins: everything that adds a column to the daily table connects here.

A plug-in gets the daily prices and gives back its own columns for the same days and shares. To add one, such as
a trend, write its `make` and put it in the list given to `build`. Nothing else changes.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

import pandas as pd


class PluginError(RuntimeError):
    """A plug-in did not give what it promised."""


@dataclass(frozen=True)
class Plugin:
    name: str
    version: str  # change it whenever the numbers could change, so that old results stay explained
    about: str  # what the numbers are, and how honest their history is
    columns: tuple[str, ...]
    # Daily prices, by datetime and instrument -> the columns. A row may use only what was known when that day closed.
    make: Callable[[pd.DataFrame], pd.DataFrame]
    labels: Mapping[str, str] = field(default_factory=dict)  # each column in plain words, for the page and the assistant


def build(prices: pd.DataFrame, plugins: Sequence[Plugin]) -> pd.DataFrame:
    """One table with every plug-in's columns, for exactly the days and shares that have prices."""
    parts = [pd.DataFrame(index=prices.index)]
    taken: set[str] = set()
    for plugin in plugins:
        made = plugin.make(prices.copy())
        if tuple(made.columns) != plugin.columns:
            raise PluginError(f"{plugin.name} {plugin.version} promised {', '.join(plugin.columns)}, "
                              f"gave {', '.join(map(str, made.columns))}")
        if twice := taken & set(plugin.columns):
            raise PluginError(f"{plugin.name} gives {', '.join(sorted(twice))}, which another plug-in already gives")
        taken |= set(plugin.columns)
        parts.append(made.reindex(prices.index))
    return pd.concat(parts, axis=1)


def uses_no_future(plugin: Plugin, prices: pd.DataFrame, cuts: int = 4) -> bool:
    """Whether past values stay the same when the later days are taken away."""
    full = build(prices, [plugin])
    days = prices.index.get_level_values("datetime")
    unique = days.unique().sort_values()
    for part in range(1, cuts + 1):
        kept = days <= unique[len(unique) * part // (cuts + 1)]
        try:
            pd.testing.assert_frame_equal(build(prices[kept], [plugin]), full[kept])
        except AssertionError:
            return False
    return True
