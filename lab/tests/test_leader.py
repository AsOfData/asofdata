"""In its own file, because Qlib has one store of prices at a time."""
import numpy as np
import pandas as pd
import pytest

from lab import engine


@pytest.fixture(scope="module")
def close(tmp_path_factory):
    folder = tmp_path_factory.mktemp("qlib")
    index = pd.MultiIndex.from_product([pd.bdate_range("2024-01-01", periods=60), ["M&M", "FLAT", "SPARE"]],
                                       names=["datetime", "instrument"])
    close = pd.Series(100.0, index=index)
    close[index.get_level_values("instrument") == "M&M"] = np.linspace(100, 400, 60)
    engine.write_store(pd.DataFrame({f: close for f in engine.FIELDS}), folder)
    engine.start(folder)
    return close


def test_names_the_share_that_earned_the_most(close):
    order = pd.Series(close.index.get_level_values("instrument").map({"M&M": 3.0, "FLAT": 2.0, "SPARE": 1.0}), index=close.index)
    report, _, leader = engine.trade(order, "2024-01-02", "2024-03-20", hold=2, swap=1, cost=0)
    assert leader["share"] == "M&M"
    assert leader["profit"] == pytest.approx(1, abs=0.01)
    assert 0.75 < leader["most_held"] < 0.82  # half the money grew almost four times, and the other half stood still
    assert (1 + report["return"]).prod() == pytest.approx((1 + 385 / 105) / 2, rel=0.05)


def test_no_leader_when_nothing_was_earned(close):
    flat = pd.Series(close.index.get_level_values("instrument").map({"M&M": 1.0, "FLAT": 3.0, "SPARE": 2.0}), index=close.index)
    assert engine.trade(flat, "2024-01-02", "2024-03-20", hold=1, swap=1, cost=0)[2] is None
