import pandas as pd
import pytest

from lab.plugins import uses_no_future
from lab.vahan import company_months, registrations, signals

LINKS = pd.DataFrame(
    [["MARUTI SUZUKI", "MARUTI", "", ""], ["MARUTI UDYOG", "MARUTI", "", ""],
     ["TATA MOTORS", "TMPV", "", "2025-09-30"], ["TATA MOTORS", "TMCV", "2025-10-01", ""]],
    columns=["vahan_maker", "nse_symbol", "valid_from", "valid_to"])


def rows(name, first, values):
    return pd.DataFrame({"name": name, "month": pd.date_range(first, periods=len(values), freq="MS"), "value": values})


def test_adds_up_the_names_of_one_company():
    raw = pd.concat([rows("MARUTI SUZUKI", "2025-01-01", [10]), rows("MARUTI UDYOG", "2025-01-01", [1]),
                     rows("UNLISTED", "2025-01-01", [89])])
    months = company_months(raw, LINKS)
    assert months.loc[("MARUTI", "2025-01-01")].tolist() == [11, 0.11]


def test_a_name_counts_for_the_company_it_belonged_to_then():
    months = company_months(rows("TATA MOTORS", "2025-09-01", [5, 7]), LINKS)["value"]
    assert months.to_dict() == {("TMCV", pd.Timestamp("2025-10-01")): 7, ("TMPV", pd.Timestamp("2025-09-01")): 5}


def test_growth_compares_three_months_with_the_same_months_a_year_before():
    raw = rows("MARUTI SUZUKI", "2024-01-01", [100] * 12 + [110, 120, 130])
    found = signals(company_months(raw, LINKS), LINKS)
    assert found.loc[("MARUTI", "2025-03-01"), "vahan_growth_3m"] == pytest.approx(0.2)
    assert found.loc[("MARUTI", "2025-03-01"), "vahan_growth_1m"] == pytest.approx(0.3)
    assert pd.isna(found.loc[("MARUTI", "2024-12-01"), "vahan_growth_1m"])


def test_a_missing_month_gives_no_growth():
    raw = rows("MARUTI SUZUKI", "2024-01-01", [100] * 15).drop(index=1)  # no February 2024
    found = signals(company_months(raw, LINKS), LINKS)
    assert ("MARUTI", pd.Timestamp("2025-02-01")) in found.index
    assert pd.isna(found.loc[("MARUTI", "2025-02-01"), "vahan_growth_1m"])
    assert pd.isna(found.loc[("MARUTI", "2025-03-01"), "vahan_growth_3m"])


def test_no_growth_across_a_change_in_what_the_company_is():
    raw = pd.concat([rows("TATA MOTORS", "2024-10-01", [100] * 24)])
    found = signals(company_months(raw, LINKS), LINKS)["vahan_growth_1m"]
    assert pd.isna(found[("TMCV", "2025-10-01")])
    assert found[("TMCV", "2026-09-01")] != found[("TMCV", "2026-09-01")]


def test_share_change_is_against_a_year_before():
    raw = pd.concat([rows("MARUTI SUZUKI", "2024-01-01", [40] * 12 + [50]), rows("OTHER", "2024-01-01", [60] * 12 + [50])])
    found = signals(company_months(raw, LINKS), LINKS)
    assert found.loc[("MARUTI", "2025-01-01"), "vahan_share_change"] == pytest.approx(0.1)


def prices(start="2025-01-01", end="2025-06-30", shares=("MARUTI", "OTHERCO")):
    index = pd.MultiIndex.from_product([pd.bdate_range(start, end), shares], names=["datetime", "instrument"])
    return pd.DataFrame({"close": 100.0}, index=index)


def maruti(raw):
    return registrations(raw, LINKS).make(prices())["vahan_growth_1m"].xs("MARUTI", level="instrument")


def test_a_month_is_used_only_after_the_tenth_of_the_next():
    daily = maruti(rows("MARUTI SUZUKI", "2024-01-01", [100] * 12 + [150, 160]))
    assert pd.isna(daily["2025-02-10"])
    assert daily["2025-02-11"] == pytest.approx(0.5)
    assert daily["2025-03-10"] == pytest.approx(0.5)
    assert daily["2025-03-11"] == pytest.approx(0.6)


def test_a_month_that_was_known_later_is_used_later():
    raw = rows("MARUTI SUZUKI", "2024-01-01", [100] * 12 + [150]).assign(known=pd.NaT)
    raw["known"] = pd.to_datetime(raw["known"])
    raw.loc[raw["month"] == "2025-01-01", "known"] = pd.Timestamp("2025-02-15")
    daily = maruti(raw)
    assert pd.isna(daily["2025-02-14"])
    assert daily["2025-02-17"] == pytest.approx(0.5)


def test_an_old_month_is_not_used_for_ever():
    daily = maruti(rows("MARUTI SUZUKI", "2024-01-01", [100] * 12 + [150]))
    assert daily["2025-03-14"] == pytest.approx(0.5)
    assert pd.isna(daily["2025-04-30"])


def test_other_companies_have_no_registrations():
    raw = rows("MARUTI SUZUKI", "2024-01-01", [100] * 13)
    assert "OTHERCO" not in registrations(raw, LINKS).make(prices()).dropna().index.get_level_values("instrument")


def test_uses_no_future():
    assert uses_no_future(registrations(rows("MARUTI SUZUKI", "2024-01-01", [100] * 12 + [150, 160, 170]), LINKS), prices())


def test_no_growth_when_a_name_left_the_company():
    links = pd.concat([LINKS, pd.DataFrame([["TATA CARS", "TMPV", "", ""]], columns=LINKS.columns)])
    raw = pd.concat([rows("TATA MOTORS", "2024-01-01", [100] * 36), rows("TATA CARS", "2024-01-01", [50] * 36)])
    growth = signals(company_months(raw, links), links)["vahan_growth_1m"]
    assert growth[("TMPV", "2025-09-01")] == 0
    assert pd.isna(growth[("TMPV", "2025-10-01")])
    assert pd.isna(growth[("TMPV", "2026-09-01")])
    assert growth[("TMPV", "2026-10-01")] == 0
