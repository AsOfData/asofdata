"""Vahan as a plug-in: how fast each listed vehicle maker's registrations grow.

A month is used only after the 10th of the next one, as the number that was known then. Our daily copies start in
December 2026, so nobody can say what was known of the months before: those are today's revised numbers.
"""

from __future__ import annotations

import pandas as pd

from lab.plugins import Plugin

COLUMNS = ("vahan_growth_1m", "vahan_growth_3m", "vahan_share_change")
LABELS = {"vahan_growth_1m": "Vahan: growth in registrations, last month against a year before",
          "vahan_growth_3m": "Vahan: growth in registrations, last 3 months against a year before",
          "vahan_share_change": "Vahan: change in market share against a year before"}
KNOWN_AFTER = pd.Timedelta(days=9)  # from the first day of the next month, so the 10th
TOO_OLD = pd.Timedelta(days=62)  # a month is not used longer than this, if the next ones are missing
YEAR = pd.DateOffset(years=1)


def company_months(raw: pd.DataFrame, links: pd.DataFrame) -> pd.DataFrame:
    """Registrations and market share for each company and month, by the company a name belonged to then."""
    raw = raw.assign(month=pd.to_datetime(raw["month"]))
    market = raw.groupby("month")["value"].sum()
    linked = raw.merge(links, left_on="name", right_on="vahan_maker")
    start, end = (pd.to_datetime(linked[side].replace("", None)) for side in ("valid_from", "valid_to"))
    linked = linked[(start.isna() | (start <= linked["month"])) & (end.isna() | (linked["month"] <= end))]
    months = linked.groupby(["nse_symbol", "month"])["value"].sum().to_frame()
    months["share"] = months["value"] / market.reindex(months.index.get_level_values("month")).to_numpy()
    return months


def _changed(links: pd.DataFrame) -> dict[str, list[pd.Timestamp]]:
    """When a name joined or left each company, as the first month after it."""
    dates: dict[str, list[pd.Timestamp]] = {}
    for link in links.itertuples():
        if link.valid_from:
            dates.setdefault(link.nse_symbol, []).append(pd.Timestamp(link.valid_from))
        if link.valid_to:
            dates.setdefault(link.nse_symbol, []).append(pd.Timestamp(link.valid_to) + pd.Timedelta(days=1))
    return dates


def signals(months: pd.DataFrame, links: pd.DataFrame) -> pd.DataFrame:
    """Each month against the same time a year before. Empty when either side is missing or is not the same company."""
    changed, parts = _changed(links), {}
    for company, own in months.groupby(level="nse_symbol"):
        own = own.droplevel("nse_symbol").asfreq("MS")
        three = own["value"].rolling(3).sum()
        found = pd.DataFrame({
            "vahan_growth_1m": own["value"] / own["value"].shift(12) - 1,
            "vahan_growth_3m": three / three.shift(12) - 1,
            "vahan_share_change": own["share"] - own["share"].shift(12),
        })
        for day in changed.get(company, []):
            found.loc[(found.index >= day) & (found.index < day + YEAR)] = None
            found.loc[(found.index >= day) & (found.index < day + YEAR + pd.DateOffset(months=2)), "vahan_growth_3m"] = None
        parts[company] = found
    return pd.concat(parts, names=["nse_symbol", "month"])


def registrations(raw: pd.DataFrame, links: pd.DataFrame) -> Plugin:
    """raw: finished months only, as name, month and value, and the day that a number was known if somebody can say it."""
    monthly = signals(company_months(raw, links), links).reset_index()
    monthly["known"] = monthly["month"] + pd.DateOffset(months=1) + KNOWN_AFTER
    if "known" in raw:
        seen = raw.groupby("month")["known"].max()
        monthly["known"] = monthly[["known"]].assign(seen=monthly["month"].map(seen)).max(axis="columns")
    monthly = monthly.rename(columns={"nse_symbol": "instrument"}).sort_values("known")

    def make(prices: pd.DataFrame) -> pd.DataFrame:
        days = prices.index.to_frame(index=False).sort_values("datetime")
        joined = pd.merge_asof(days, monthly, left_on="datetime", right_on="known", by="instrument",
                               allow_exact_matches=False, tolerance=TOO_OLD)
        return joined.set_index(["datetime", "instrument"])[list(COLUMNS)]

    return Plugin(name="vahan", version="2", columns=COLUMNS, make=make, labels=LABELS,
                  about="Registrations against a year before. Months before December 2026 are today's revised numbers, "
                        "because nobody saved what was known then")
