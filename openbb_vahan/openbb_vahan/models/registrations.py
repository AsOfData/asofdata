"""VAHAN vehicle registrations, mapped to NSE-listed parents."""

from __future__ import annotations

import csv
from datetime import date as dateType
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from openbb_core.app.model.abstract.error import OpenBBError
from openbb_core.provider.abstract.annotated_result import AnnotatedResult
from openbb_core.provider.abstract.data import Data
from openbb_core.provider.abstract.fetcher import Fetcher
from openbb_core.provider.abstract.query_params import QueryParams
from pydantic import Field

from openbb_vahan.client import IST, MONTHS, REPORT_URL, VahanError, fetch_month_wise
from openbb_vahan.feed import Links, link_on

STATES = Literal[
    "ALL", "AN", "AP", "AR", "AS", "BR", "CG", "CH", "DD", "DL", "GA", "GJ", "HP",
    "HR", "JH", "JK", "KA", "KL", "LA", "LD", "MH", "ML", "MN", "MP", "MZ", "NL",
    "OR", "PB", "PY", "RJ", "SK", "TG", "TN", "TR", "UK", "UP", "WB",
]


@lru_cache(maxsize=1)
def maker_map() -> Links:
    """Dashboard maker name -> its rows in maker_map.csv, one for each listed parent it has had."""
    path = Path(__file__).resolve().parent.parent / "maker_map.csv"
    links: Links = {}
    with path.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            links.setdefault(" ".join(row["vahan_maker"].split()), []).append(row)
    return links


class VahanRegistrationsQueryParams(QueryParams):
    """Query parameters for VAHAN registrations."""

    dimension: Literal["maker", "fuel", "vehicle_category", "vehicle_class", "norms"] = Field(
        default="maker",
        description="What to break registrations down by. Only 'maker' carries NSE symbols.",
    )
    year: int | None = Field(
        default=None,
        ge=2003,
        description="Calendar year, back to 2003. Defaults to the current year.",
    )
    state: STATES = Field(
        default="ALL",
        description="Two-letter state code, or ALL for the whole country.",
    )
    symbol: str | None = Field(
        default=None,
        description="NSE symbol, e.g. MARUTI or M&M. Keeps only makers that map to it."
        + " Comma-separate several symbols.",
    )
    listed_only: bool = Field(
        default=False,
        description="Keep only makers mapped to an NSE-listed parent.",
    )
    rollup: bool = Field(
        default=False,
        description="Sum all makers of the same listed parent into one row per month.",
    )


class VahanRegistrationsData(Data):
    """One month of registrations for one maker (or fuel, class, ...)."""

    month: dateType = Field(description="First day of the registration month.")
    name: str = Field(description="Maker, fuel, category, class or norm as VAHAN names it.")
    registrations: int = Field(description="Vehicles registered in the month.")
    nse_symbol: str | None = Field(default=None, description="NSE symbol of the listed parent.")
    listed_parent: str | None = Field(default=None, description="Listed parent company.")
    relation: str | None = Field(
        default=None,
        description="How the maker relates to the parent: self, division, subsidiary, former_name.",
    )
    mapping_verified: str | None = Field(
        default=None, description="yes / partial / no: how sure the maker-to-parent mapping is."
    )
    state: str = Field(description="State scope of the count.")
    is_month_complete: bool = Field(
        description="False for the current month: the count is month-to-date and will rise."
    )
    as_of: datetime = Field(description="When this value was read from VAHAN (IST).")
    source: str = Field(description="Where the value came from.")


class VahanRegistrationsFetcher(
    Fetcher[VahanRegistrationsQueryParams, list[VahanRegistrationsData]]
):
    """Fetch VAHAN registrations."""

    @staticmethod
    def transform_query(params: dict[str, Any]) -> VahanRegistrationsQueryParams:
        """Build the query."""
        q = VahanRegistrationsQueryParams(**params)
        if q.year is None:
            q.year = datetime.now(IST).year
        return q

    @staticmethod
    async def aextract_data(
        query: VahanRegistrationsQueryParams,
        credentials: dict[str, str] | None,
        **kwargs: Any,
    ) -> dict:
        """Read the table from the VAHAN dashboard."""
        import asyncio

        state = "-1" if query.state == "ALL" else query.state
        try:
            table = await asyncio.to_thread(
                fetch_month_wise, query.dimension, query.year, state
            )
        except (VahanError, OSError) as e:
            raise OpenBBError(f"VAHAN dashboard: {e}") from e
        return {
            "rows": table.rows,
            "title": table.title,
            "state_label": table.state_label,
            "fetched_at": table.fetched_at,
        }

    @staticmethod
    def transform_data(
        query: VahanRegistrationsQueryParams,
        data: dict,
        **kwargs: Any,
    ) -> AnnotatedResult[list[VahanRegistrationsData]]:
        """Attach listed parents, drop future months, optionally roll up."""
        fetched_at: datetime = data["fetched_at"]
        year = query.year or fetched_at.year
        last_month = 12 if year < fetched_at.year else fetched_at.month
        if year > fetched_at.year:
            raise OpenBBError(f"{year} has not started yet.")
        wanted = (
            {s.strip().upper() for s in query.symbol.split(",") if s.strip()}
            if query.symbol
            else None
        )
        mapping = maker_map() if query.dimension == "maker" else {}

        out: list[dict] = []
        for cell in data["rows"]:
            m = MONTHS.index(cell["month"]) + 1
            if m > last_month:
                continue
            link = link_on(mapping, cell["name"], dateType(year, m, 1)) or {}
            sym = link.get("nse_symbol") or None
            if (query.listed_only or wanted) and not sym:
                continue
            if wanted and sym not in wanted:
                continue
            out.append({
                "month": dateType(year, m, 1),
                "name": cell["name"],
                "registrations": cell["value"],
                "nse_symbol": sym,
                "listed_parent": link.get("listed_parent") or None,
                "relation": link.get("relation") or None,
                "mapping_verified": link.get("verified") or None,
                "state": data["state_label"],
                "is_month_complete": not (
                    year == fetched_at.year and m == fetched_at.month
                ),
                "as_of": fetched_at,
                "source": f"VAHAN public dashboard ({REPORT_URL})",
            })

        if query.rollup and query.dimension == "maker":
            groups: dict[tuple, dict] = {}
            for r in out:
                if not r["nse_symbol"]:
                    continue
                key = (r["nse_symbol"], r["month"])
                g = groups.setdefault(key, {
                    **r,
                    "name": f"{r['listed_parent']} (all mapped makers)",
                    "registrations": 0,
                    "relation": "rollup",
                    "mapping_verified": "yes",
                })
                g["registrations"] += r["registrations"]
                if r["mapping_verified"] != "yes":
                    g["mapping_verified"] = "partial"
            out = list(groups.values())

        if not out:
            raise OpenBBError("No rows matched. Check the symbol, or try listed_only=false.")
        out.sort(key=lambda r: (r["name"], r["month"]))
        return AnnotatedResult(
            result=[VahanRegistrationsData(**r) for r in out],
            metadata={
                "title": data["title"],
                "as_of": fetched_at.isoformat(),
                "note": "Registrations, not dispatches. Months not yet complete keep"
                + " rising as RTOs upload late entries, so store each read with its as_of.",
            },
        )
