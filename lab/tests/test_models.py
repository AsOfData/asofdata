import numpy as np
import pandas as pd
import pytest

from lab import engine
from lab.models import compare, gain

DAYS = pd.bdate_range("2024-01-01", periods=320)
SHARES = [f"S{n:02}" for n in range(60)]
PERIODS = {"train": ("2024-01-01", "2024-09-30"), "valid": ("2024-10-01", "2024-11-29"), "test": ("2024-12-02", "2025-03-14")}


def daily(values):
    return pd.Series(values, index=pd.bdate_range("2025-01-01", periods=len(values)), dtype=float)


def test_a_steady_gain_is_surer_than_a_wild_one():
    before = daily([0.0] * 100)
    steady, wild = gain(before, daily([0.01, 0.03] * 50)), gain(before, daily([-0.98, 1.02] * 50))
    assert steady["gain"] == pytest.approx(wild["gain"]) == pytest.approx(0.02)
    assert steady["sure"] > 5 and abs(wild["sure"]) < 1


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    folder = tmp_path_factory.mktemp("qlib")
    chance = np.random.default_rng(2)
    index = pd.MultiIndex.from_product([DAYS, SHARES], names=["datetime", "instrument"])
    move = chance.normal(0, 0.01, (len(DAYS), len(SHARES)))
    close = pd.Series(100 * np.exp(np.cumsum(move, axis=0)).ravel(), index=index)
    prices = pd.DataFrame({f: close for f in engine.FIELDS})
    engine.write_store(prices, folder)
    engine.start(folder)
    label = engine.features([engine.LABEL], ["label"], SHARES)["label"]
    useless = pd.DataFrame({"noise": chance.normal(0, 1, len(label))}, index=label.index)
    ours = pd.DataFrame({"helps": label + chance.normal(0, 0.01, len(label))}, index=label.index)
    return compare(useless, ours, label, close, PERIODS, models=["Linear"], hold=5, swap=2, cost=0.002, group=SHARES[:20])


def test_each_model_runs_without_and_with_our_data(results):
    assert [(r["model"], r["data"]) for r in results["runs"]] == [("Linear", "prices"), ("Linear", "prices and ours")]


def test_data_that_helps_shows_as_a_sure_gain(results):
    without, with_ours = results["runs"]
    assert abs(without["rank_ic"]) < 0.05
    assert with_ours["rank_ic"] > 0.4
    assert results["gains"]["Linear"]["all"]["sure"] > 5
    assert results["gains"]["Linear"]["group"]["gain"] > 0.3
    assert with_ours["result"]["yearly"] > without["result"]["yearly"]
