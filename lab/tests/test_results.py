import numpy as np
import pandas as pd
import pytest

from lab.results import by_year, equal_parts, finished, load_vahan, luck, summary


def returns(values):
    return pd.Series(values, index=pd.bdate_range("2025-01-01", periods=len(values)), dtype=float)


def test_summary_of_a_steady_year():
    found = summary(returns([0.001] * 252))
    assert found["yearly"] == pytest.approx(1.001 ** 252 - 1)
    assert found["worst_fall"] == 0


def test_worst_fall_is_from_the_highest_point_before_it():
    assert summary(returns([0.1, -0.5, 0.2, -0.1]))["worst_fall"] == pytest.approx(-0.5)


def test_a_fall_from_the_first_day_counts():
    assert summary(returns([-0.1, 0.05]))["worst_fall"] == pytest.approx(-0.1)


def test_equal_parts_is_the_average_of_the_shares_traded_that_day():
    index = pd.MultiIndex.from_product([pd.bdate_range("2025-01-01", periods=3), ["A", "B"]], names=["datetime", "instrument"])
    close = pd.Series([100, float("nan"), 110, 50, 110, 60], index=index)
    assert equal_parts(close).tolist() == pytest.approx([0, 0.1, 0.1])


def test_only_finished_months_are_used_from_the_archive():
    table = pd.DataFrame({"entity": ["A", "A"], "period_start": pd.to_datetime(["2026-11-01", "2026-12-01"]),
                          "value": [5, 2], "is_period_complete": [True, False]})
    assert finished(table).to_dict("records") == [{"name": "A", "month": pd.Timestamp("2026-11-01"), "value": 5}]


def test_each_year_is_added_up_by_itself():
    earned = pd.Series([0.1, 0.1, -0.5], index=pd.to_datetime(["2024-12-30", "2024-12-31", "2025-01-01"]))
    assert by_year(earned) == {"2024": pytest.approx(0.21), "2025": pytest.approx(-0.5)}


def test_says_when_this_years_vahan_data_is_missing(tmp_path):
    with pytest.raises(FileNotFoundError, match="ASOFDATA_ARCHIVE"):
        load_vahan(tmp_path, tmp_path)


def market(best):
    """Ten shares over two years. The first one rises by `best` a day more than the others."""
    index = pd.MultiIndex.from_product([pd.bdate_range("2024-01-01", periods=500), list("ABCDEFGHIJ")],
                                       names=["datetime", "instrument"])
    move = np.random.default_rng(3).normal(0, 0.01, (500, 10))
    move[:, 0] += best
    return pd.Series(100 * np.exp(np.cumsum(move, axis=0)).ravel(), index=index)


def picks(close, share):
    return pd.Series((close.index.get_level_values("instrument") == share).astype(float), index=close.index)


def test_a_rule_that_knows_the_best_share_beats_random_picks():
    close = market(best=0.01)
    assert luck(close, picks(close, "A"), "2024-02-01", "2025-11-01", hold=1) > 0.99


def test_random_picks_are_only_from_shares_the_rule_could_choose():
    close = market(best=0.01)
    score = picks(close, "A").where(close.index.get_level_values("instrument") == "A")
    assert luck(close, score, "2024-02-01", "2025-11-01", hold=1) == 0.5  # nothing else to pick, so no better and no worse
