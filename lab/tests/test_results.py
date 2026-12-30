from datetime import date

import numpy as np
import pandas as pd
import pytest

from lab.collected import Copy
from lab.results import by_year, equal_parts, load_vahan, luck, summary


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


def test_only_finished_months_are_used_from_the_archive(tmp_path):
    assert vahan(tmp_path, {"2026-12-23": {"2026-11-01": 5, "2026-12-01": 2}}) == {"2026-11": (5, None)}


def test_each_year_is_added_up_by_itself():
    earned = pd.Series([0.1, 0.1, -0.5], index=pd.to_datetime(["2024-12-30", "2024-12-31", "2025-01-01"]))
    assert by_year(earned) == {"2024": pytest.approx(0.21), "2025": pytest.approx(-0.5)}


class Copies:
    """The daily copies of one Vahan table, as {the day it was collected: {month: registrations}}."""

    def __init__(self, days):
        self.days, self.read = {pd.Timestamp(f"{day}T20:00:00+05:30"): months for day, months in days.items()}, []

    def copies(self, feed, table):
        assert (feed, table) == ("vahan", "maker")
        return [Copy(str(day), day, int(next(iter(months))[:4])) for day, months in self.days.items()]

    def table(self, copy):
        self.read.append(copy)
        months = self.days[copy.known_at]
        ends = [pd.Timestamp(month) + pd.offsets.MonthEnd(1) for month in months]
        return pd.DataFrame({"entity": "A", "period_start": pd.to_datetime(list(months)), "value": list(months.values()),
                             "is_period_complete": [end.tz_localize("Asia/Kolkata") < copy.known_at.normalize() for end in ends]})


def vahan(tmp_path, days):
    found = load_vahan(tmp_path, Copies(days))
    return {f"{row.month:%Y-%m}": (row.value, None if pd.isna(row.known) else f"{row.known:%Y-%m-%d}") for row in found.itertuples()}


def test_says_when_this_years_vahan_data_is_missing(tmp_path):
    with pytest.raises(FileNotFoundError, match="no Vahan tables"):
        load_vahan(tmp_path, Copies({}))


def test_a_month_is_the_number_that_was_known_on_the_tenth_of_the_next(tmp_path):
    """Later corrections are left out, because a test on that day could not have seen them."""
    found = vahan(tmp_path, {"2027-01-31": {"2027-01-01": 3}, "2027-02-02": {"2027-01-01": 100},
                             "2027-02-09": {"2027-01-01": 120}, "2027-02-20": {"2027-01-01": 130, "2027-02-01": 9}})
    assert found == {"2027-01": (120, "2027-02-10")}


def test_a_month_first_seen_after_the_tenth_counts_from_the_day_it_was_seen(tmp_path):
    found = vahan(tmp_path, {"2027-01-20": {"2027-01-01": 50}, "2027-02-15": {"2027-01-01": 125}, "2027-02-16": {"2027-01-01": 126}})
    assert found == {"2027-01": (125, "2027-02-15")}


def test_a_month_from_before_the_collecting_began_has_no_day(tmp_path):
    """Nobody saved what was known then, so nobody can say it."""
    found = vahan(tmp_path, {"2026-12-23": {"2026-10-01": 70, "2026-11-01": 80}, "2026-12-30": {"2026-10-01": 71, "2026-11-01": 81}})
    assert found == {"2026-10": (71, None), "2026-11": (81, None)}


def test_an_older_year_comes_from_the_files_here_without_a_day(tmp_path):
    pd.DataFrame({"name": ["A"], "month": [pd.Timestamp("2024-05-01")], "value": [7]}).to_parquet(tmp_path / "maker-2024.parquet")
    assert vahan(tmp_path, {"2026-12-23": {"2026-11-01": 80}}) == {"2024-05": (7, None), "2026-11": (80, None)}


def test_older_files_with_plain_dates_fit_the_newer_months(tmp_path):
    pd.DataFrame({"name": ["A"], "month": [date(2024, 5, 1)], "value": [7]}).to_parquet(tmp_path / "maker-2024.parquet")
    found = load_vahan(tmp_path, Copies({"2027-02-09": {"2027-01-01": 120}}))
    assert found["month"].tolist() == [pd.Timestamp("2024-05-01"), pd.Timestamp("2027-01-01")]


def test_only_the_copies_that_are_used_are_downloaded(tmp_path):
    many = Copies({f"2027-02-{day:02}": {"2027-01-01": day} for day in range(1, 28)})
    load_vahan(tmp_path, many)
    assert [copy.known_at.day for copy in many.read] == [10]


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
