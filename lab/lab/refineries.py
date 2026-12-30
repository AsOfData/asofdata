"""Oil and gas as a plug-in: how fast each listed refiner's crude processing grows, from our PPAC feed.

Every figure is used only from the day after it was known, in the version of that day. PPAC put its older reports up
again in December 2022, so there is almost nothing before that.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from lab.plugins import Plugin

COLUMN = "refinery_growth_1m"
SHARES = {"IOCL": "IOC", "BPCL": "BPCL", "HPCL": "HINDPETRO", "RIL": "RELIANCE", "CPCL": "CHENNPETRO", "MRPL": "MRPL"}
TONNES = {"thousand tonnes": 1, "million tonnes (as printed)": 1000}  # each unit in thousand tonnes
NEW_FOR = 5  # months from the start of a month until its figure is too old to use
FIELDS = ["company", "item", "period_type", "period", "is_total", "value", "unit", "known_at", "version"]


def load_refineries(archive: Path) -> pd.DataFrame:
    """Every version of every figure the collector has. Empty if this archive has no oil and gas."""
    files = sorted((archive / "exports" / "ppac" / "crude_processed").glob("*.json"))
    return pd.DataFrame([entry for path in files for entry in json.loads(path.read_text(encoding="utf-8"))], columns=FIELDS)


def _newest(known: pd.DataFrame) -> dict[str, object] | None:
    """One company's newest month that can be compared with a year before, or None."""
    months = known.drop_duplicates(["month", "item"], keep="last").pivot(index="month", columns="item", values="tonnes")
    for month in months.index[::-1]:
        before = month - pd.DateOffset(years=1)
        if before not in months.index:
            continue
        both = months.loc[[before, month]].dropna(axis="columns", how="all")
        old, new = both.sum(axis="columns", skipna=False)  # empty if any refinery is missing on one side
        if old > 0 and pd.notna(new):
            return {"month": month, COLUMN: new / old - 1}
    return None


def growth(raw: pd.DataFrame) -> pd.DataFrame:
    """For each company and each day something became known: its newest growth, as far as was known then."""
    if other := set(raw["unit"]) - set(TONNES):
        raise ValueError(f"cannot add up {', '.join(sorted(other))}")
    rows = raw[(raw["period_type"] == "month") & ~raw["is_total"].astype(bool) & raw["company"].isin(SHARES)]
    when = pd.to_datetime(rows["known_at"], format="ISO8601", utc=True).dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    rows = rows.assign(when=when, known=when.dt.normalize(), month=pd.to_datetime(rows["period"], format="%Y-%m"),
                       tonnes=rows["value"].astype(float) * rows["unit"].map(TONNES)).sort_values(["when", "version"])
    found = [{"instrument": SHARES[company], "known": day, **newest}
             for company, own in rows.groupby("company") for day in own["known"].unique()
             if (newest := _newest(own[own["known"] <= day]))]
    return pd.DataFrame(found, columns=["instrument", "known", "month", COLUMN]).sort_values("known")


def refinery_growth(raw: pd.DataFrame) -> Plugin:
    known = growth(raw).astype({"known": "datetime64[ns]", "month": "datetime64[ns]", "instrument": object})

    def make(prices: pd.DataFrame) -> pd.DataFrame:
        days = prices.index.to_frame(index=False).sort_values("datetime").astype({"datetime": "datetime64[ns]"})
        joined = pd.merge_asof(days, known, left_on="datetime", right_on="known", by="instrument", allow_exact_matches=False)
        joined.loc[joined["datetime"] >= joined["month"] + pd.DateOffset(months=NEW_FOR), COLUMN] = None
        return joined.set_index(["datetime", "instrument"])[[COLUMN]]

    return Plugin(name="refineries", version="1", columns=(COLUMN,), make=make,
                  labels={COLUMN: "Oil and gas: growth in crude oil processed, newest month against a year before"},
                  about="PPAC's figures, each from the day after it was known. Few refiners, and most figures have one "
                        "decimal of a million tonnes, so small differences mean nothing")
