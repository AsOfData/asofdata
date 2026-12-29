"""These run the real Qlib on made-up prices, and compare it with the same sums done without it."""
from itertools import pairwise

import numpy as np
import pandas as pd
import pytest

from lab import engine

DAYS = pd.bdate_range("2024-01-01", periods=300)
SHARES = ["AAA", "BAJAJ-AUTO", "M&M", "ZZZ"]


@pytest.fixture(scope="module")
def prices():
    chance = np.random.default_rng(7)
    parts = {}
    for share in SHARES:
        close = pd.Series(100 * np.exp(np.cumsum(chance.normal(0, 0.01, len(DAYS)))), index=DAYS)
        parts[share] = pd.DataFrame({"open": close * 0.999, "high": close * 1.01, "low": close * 0.99, "close": close,
                                     "volume": chance.integers(1000, 9000, len(DAYS)).astype(float)})
    parts["ZZZ"] = parts["ZZZ"].iloc[100:]  # listed later
    return pd.concat(parts, names=["instrument", "datetime"]).swaplevel().sort_index()


@pytest.fixture(scope="module", autouse=True)
def store(prices, tmp_path_factory):
    folder = tmp_path_factory.mktemp("qlib")
    engine.write_store(prices, folder)
    engine.start(folder)


def test_qlib_gives_back_the_prices_we_stored(prices):
    read = engine.features(["$close"], ["close"], SHARES)
    pd.testing.assert_series_equal(read["close"], prices["close"], check_dtype=False, rtol=1e-5, check_freq=False)


def test_price_signals_are_qlibs_own_set_without_the_one_we_have_no_price_for():
    fields, names = engine.price_signals()
    assert len(names) == len(fields) == 157
    assert "VWAP0" not in names


def test_label_is_the_return_after_we_could_have_bought(prices):
    label = engine.features([engine.LABEL], ["label"], ["M&M"])["label"].droplevel("instrument")
    close = prices["close"].xs("M&M", level="instrument")
    assert label.iloc[10] == pytest.approx(close.iloc[12] / close.iloc[11] - 1, rel=1e-3)


def by_hand(prices, score, start, end):
    """Hold the best-scored share. Yesterday's score decides, and we trade at today's close."""
    close, score = prices["close"].unstack(), score.unstack()
    held, worth, out = None, 1.0, {}
    for before, day in pairwise(DAYS):
        if not pd.Timestamp(start) <= day <= pd.Timestamp(end):
            continue
        if held:
            worth *= close.loc[day, held] / close.loc[before, held]
        out[day] = worth
        held = score.loc[before].idxmax()
    return pd.Series(out)


def test_qlibs_backtest_matches_the_same_sums_done_by_hand(prices):
    month = prices.index.get_level_values("datetime").month
    order = prices.index.get_level_values("instrument").map({s: i for i, s in enumerate(SHARES)})
    score = pd.Series((order + month) % 4, index=prices.index, dtype=float)  # a new best share each month
    report, _, _ = engine.trade(score, "2024-07-01", "2025-01-31", hold=1, swap=1, cost=0)
    worth = (1 + report["return"]).cumprod()
    hand = by_hand(prices, score, "2024-07-01", "2025-01-31")
    np.testing.assert_allclose(worth.to_numpy(), hand.to_numpy(), rtol=2e-4)


def test_costs_are_taken_for_each_buy_and_sell(prices):
    score = pd.Series(1.0, index=prices.index).where(prices.index.get_level_values("instrument") == "AAA", 0)
    report, _, _ = engine.trade(score, "2024-07-01", "2024-08-30", hold=1, swap=1, cost=0.002)
    assert report["cost"].iloc[0] == pytest.approx(0.002, rel=0.02)
    assert report["cost"].iloc[1:].sum() == 0


@pytest.mark.parametrize(("hold", "swap"), [(1, 0), (len(SHARES), 1), (1, len(SHARES))])
def test_refuses_what_qlib_would_get_wrong(prices, hold, swap):
    """With no spare shares to buy, or no swaps, Qlib's rule sells good shares and does not replace them."""
    with pytest.raises(ValueError, match="shares"):
        engine.trade(prices["close"], "2024-07-01", "2024-07-31", hold=hold, swap=swap, cost=0)


def test_lists_what_was_bought_and_sold_on_each_day(prices):
    late = prices.index.get_level_values("datetime") >= "2024-07-10"
    best = np.where(late, "M&M", "BAJAJ-AUTO")
    score = pd.Series((prices.index.get_level_values("instrument") == best).astype(float), index=prices.index)
    _, changes, _ = engine.trade(score, "2024-07-01", "2024-07-31", hold=1, swap=1, cost=0)
    assert changes == [{"day": "2024-07-01", "bought": ["BAJAJ-AUTO"], "sold": []},
                       {"day": "2024-07-11", "bought": ["M&M"], "sold": ["BAJAJ-AUTO"]}]


def test_quality_of_a_perfect_and_a_backward_score(prices):
    label = engine.features([engine.LABEL], ["label"], SHARES)["label"]
    assert engine.quality(label, label)["rank_ic"] == pytest.approx(1)
    assert engine.quality(-label, label)["rank_ic"] == pytest.approx(-1)


@pytest.mark.parametrize("model", ["Linear", "LightGBM"])
def test_a_model_finds_a_signal_that_is_really_there(model):
    index = pd.MultiIndex.from_product([DAYS, [f"S{n}" for n in range(100)]], names=["datetime", "instrument"])
    chance = np.random.default_rng(1)
    label = pd.Series(chance.normal(0, 0.01, len(index)), index=index)
    table = pd.DataFrame({"hint": label + chance.normal(0, 0.01, len(index)), "noise": chance.normal(0, 1, len(index))},
                         index=index)
    score = engine.learn(model, table, label, train=("2024-01-01", "2024-08-31"), valid=("2024-09-01", "2024-10-31"),
                         test=("2024-11-01", "2025-02-15"))
    assert score.index.get_level_values("datetime").min() == pd.Timestamp("2024-11-01")
    assert engine.quality(score, label)["rank_ic"] > 0.5
    assert abs(engine.quality(table["noise"], label)["rank_ic"]) < 0.05
