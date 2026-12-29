import numpy as np
import pandas as pd
import pytest

from lab.average import average_distance
from lab.plugins import Plugin, PluginError, build, uses_no_future


def prices(days=8, shares=("AAA", "BBB")):
    index = pd.MultiIndex.from_product([pd.bdate_range("2026-01-01", periods=days), shares], names=["datetime", "instrument"])
    close = pd.Series(np.arange(len(index), dtype=float) + 100, index=index)
    return pd.DataFrame({"open": close, "high": close + 1, "low": close - 1, "close": close, "volume": 1000.0})


def plugin(name="double", columns=("double",), make=lambda p: pd.DataFrame({"double": p["close"] * 2})):
    return Plugin(name=name, version="1", about="", columns=columns, make=make)


def test_each_plugin_adds_its_columns():
    table = build(prices(), [plugin(), average_distance(3)])
    assert table.columns.tolist() == ["double", "average_3d"]
    assert len(table) == 16


def test_without_plugins_there_are_no_columns():
    assert build(prices(), []).shape == (16, 0)


def test_what_a_plugin_does_not_know_stays_empty():
    known = plugin(make=lambda p: pd.DataFrame({"double": p["close"] * 2}).iloc[:4])
    assert build(prices(), [known])["double"].isna().sum() == 12


def test_a_plugin_must_give_the_columns_it_promised():
    with pytest.raises(PluginError, match="double 1 promised other, gave double"):
        build(prices(), [plugin(columns=("other",))])


def test_two_plugins_cannot_give_the_same_column():
    with pytest.raises(PluginError, match="double"):
        build(prices(), [plugin(), plugin(name="again")])


def test_a_plugin_cannot_change_the_prices():
    def spoil(p):
        p["close"] = 0
        return pd.DataFrame({"double": p["close"]})

    given = prices()
    build(given, [plugin(make=spoil)])
    assert given["close"].min() == 100


def test_a_plugin_that_uses_only_the_past_passes():
    assert uses_no_future(average_distance(3), prices())


def test_a_plugin_that_looks_ahead_is_caught():
    peek = plugin(make=lambda p: pd.DataFrame({"double": p["close"].groupby("instrument").shift(-1)}))
    assert not uses_no_future(peek, prices())


def test_a_plugin_that_uses_the_whole_periods_average_is_caught():
    whole = plugin(make=lambda p: pd.DataFrame({"double": p["close"] - p["close"].mean()}))
    assert not uses_no_future(whole, prices())


def test_average_distance_compares_the_price_with_its_own_average():
    column = average_distance(3).make(prices())["average_3d"].xs("AAA", level="instrument")
    assert column.isna().tolist()[:3] == [True, True, False]
    assert column.iloc[2] == pytest.approx(104 / 102 - 1)
