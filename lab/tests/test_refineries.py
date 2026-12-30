import pandas as pd
import pytest

from lab.plugins import build, uses_no_future
from lab.refineries import COLUMN, load_refineries, refinery_growth


def figure(period, value, known, item="IOCL-A", company="IOCL", unit="thousand tonnes", version=1):
    return {"company": company, "item": item, "period_type": "month", "period": period, "is_total": False,
            "value": value, "unit": unit, "known_at": f"{known}T11:00:00+05:30", "version": version}


def table(*figures):
    return pd.DataFrame(figures)


def prices(start="2026-01-01", end="2026-12-31", shares=("IOC", "MARUTI")):
    index = pd.MultiIndex.from_product([pd.bdate_range(start, end), shares], names=["datetime", "instrument"])
    return pd.DataFrame({"close": 100.0}, index=index)


def seen(raw, share="IOC"):
    return build(prices(), [refinery_growth(raw)])[COLUMN].xs(share, level="instrument")


YEAR_BEFORE = figure("2025-01", 100, "2025-02-20")


def test_growth_is_against_the_same_month_a_year_before():
    assert seen(table(YEAR_BEFORE, figure("2026-01", 110, "2026-02-19"))).loc["2026-03-02"] == pytest.approx(0.1)


def test_a_figure_is_used_only_from_the_day_after_it_was_known():
    growth = seen(table(YEAR_BEFORE, figure("2026-01", 110, "2026-02-19")))
    assert growth.first_valid_index() == pd.Timestamp("2026-02-20")


def test_a_year_before_that_came_later_is_waited_for():
    growth = seen(table(figure("2025-01", 100, "2026-04-15"), figure("2026-01", 110, "2026-02-19")))
    assert growth.first_valid_index() == pd.Timestamp("2026-04-16")


def test_a_corrected_figure_counts_only_from_its_own_day():
    growth = seen(table(YEAR_BEFORE, figure("2026-01", 110, "2026-02-19"), figure("2026-01", 120, "2026-03-19", version=2)))
    assert growth.loc["2026-03-19"] == pytest.approx(0.1)
    assert growth.loc["2026-03-20"] == pytest.approx(0.2)


def test_a_companys_refineries_are_added_up_and_totals_left_out():
    total = {**figure("2026-01", 999, "2026-02-19", item="IOCL TOTAL"), "is_total": True}
    growth = seen(table(YEAR_BEFORE, figure("2025-01", 100, "2025-02-20", item="IOCL-B"), figure("2026-01", 110, "2026-02-19"),
                        figure("2026-01", 130, "2026-02-19", item="IOCL-B"), total))
    assert growth.loc["2026-03-02"] == pytest.approx(0.2)


def test_without_one_of_its_refineries_a_company_has_no_growth():
    """Else a figure that is missing would look like a refinery that stood still."""
    assert seen(table(YEAR_BEFORE, figure("2025-01", 100, "2025-02-20", item="IOCL-B"),
                      figure("2026-01", 110, "2026-02-19"))).isna().all()
    assert seen(table(YEAR_BEFORE, figure("2025-01", 100, "2025-02-20", item="IOCL-B"), figure("2026-01", 110, "2026-02-19"),
                      figure("2026-01", None, "2026-02-19", item="IOCL-B"))).isna().all()


def test_the_two_units_are_made_the_same():
    printed = figure("2025-01", 0.1, "2025-02-20", unit="million tonnes (as printed)")
    assert seen(table(printed, figure("2026-01", 110, "2026-02-19"))).loc["2026-03-02"] == pytest.approx(0.1)


def test_another_unit_is_refused():
    with pytest.raises(ValueError, match="barrels"):
        refinery_growth(table(figure("2026-01", 1, "2026-02-19", unit="barrels")))


def test_an_old_month_is_not_used_for_ever():
    growth = seen(table(YEAR_BEFORE, figure("2026-01", 110, "2026-02-19")))
    assert growth.last_valid_index() == pd.Timestamp("2026-05-29")  # the last trading day of four months after January


def test_an_older_month_that_comes_late_does_not_replace_a_newer_one():
    growth = seen(table(YEAR_BEFORE, figure("2026-01", 110, "2026-02-19"), figure("2024-12", 100, "2025-01-20"),
                        figure("2025-12", 190, "2026-03-19")))
    assert growth.loc["2026-04-01"] == pytest.approx(0.1)


def test_other_shares_have_no_growth():
    assert seen(table(YEAR_BEFORE, figure("2026-01", 110, "2026-02-19")), "MARUTI").isna().all()


def test_it_uses_no_future():
    raw = table(YEAR_BEFORE, figure("2026-01", 110, "2026-02-19"), figure("2026-01", 120, "2026-03-19", version=2))
    assert uses_no_future(refinery_growth(raw), prices())


class Data:
    """What the collector has: PPAC's figures, if it has that feed."""

    def __init__(self, *figures):
        self.feeds, self.figures = [{"id": "ppac"}] if figures else [], figures

    def values(self, feed, name):
        assert (feed, name) == ("ppac", "crude_processed")
        found = table(*self.figures)
        return found.assign(known_at=pd.to_datetime(found["known_at"], utc=True).dt.tz_convert("Asia/Kolkata"), extra=1)


def test_the_collected_figures_give_the_same_growth():
    raw = load_refineries(Data(YEAR_BEFORE, figure("2026-01", 110, "2026-02-19")))
    assert seen(raw).first_valid_index() == pd.Timestamp("2026-02-20")


def test_without_oil_and_gas_there_are_no_figures():
    assert load_refineries(Data()).empty


@pytest.mark.parametrize(("figures", "columns"), [([], ["average_200d"]), ([YEAR_BEFORE], ["average_200d", COLUMN])])
def test_the_signal_is_offered_only_if_we_have_its_figures(monkeypatch, figures, columns):
    from lab import real
    monkeypatch.setattr(real, "vahan", lambda data: real.average_distance(200))
    monkeypatch.setattr(real, "load_refineries", lambda data: table(*figures))
    assert list(dict.fromkeys(column for plugin in real.plugins(None) for column in plugin.columns)) == columns
