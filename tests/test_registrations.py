"""Company mapping, rollup and month handling in the plugin's output."""

import asyncio
import json
from collections import defaultdict
from datetime import date, datetime

import pytest
from openbb_core.app.model.abstract.error import OpenBBError

from conftest import ROOT
from openbb_vahan.client import IST, MONTHS, VahanError, fetch_month_wise
from openbb_vahan.models import registrations
from openbb_vahan.models.registrations import VahanRegistrationsFetcher as Fetcher
from openbb_vahan.models.registrations import maker_map

READ_AT = datetime(2026, 12, 13, 16, 22, tzinfo=IST)


def cells(*makers, value=10):
    """Twelve months for each maker, as the client returns them."""
    return [{"name": n, "month": m, "value": value} for n in makers for m in MONTHS]


def run(rows, read_at=READ_AT, **params):
    query = Fetcher.transform_query({"year": 2026, **params})
    data = {"rows": rows, "title": "t", "state_label": "All", "fetched_at": read_at}
    return Fetcher.transform_data(query, data).result


def test_command_is_on_the_router():
    from openbb_vahan.vahan_router import router

    assert [r.path for r in router.api_router.routes] == ["/registrations"]


# Mapping


def test_makers_get_their_listed_parent():
    row = run(cells("TATA PASSENGER ELECTRIC MOBILITY LTD"))[0]
    assert (row.nse_symbol, row.relation, row.mapping_verified) == ("TMPV", "subsidiary", "yes")
    assert row.listed_parent == "Tata Motors Passenger Vehicles Limited"


def test_unmapped_maker_is_kept_without_a_symbol():
    row = run(cells("EICHER TRACTORS"))[0]
    assert (row.nse_symbol, row.listed_parent, row.mapping_verified) == (None, None, None)


def test_listed_only_and_symbol_filters():
    rows = cells("MARUTI SUZUKI INDIA LTD", "BAJAJ AUTO LTD", "EICHER TRACTORS")
    assert {r.nse_symbol for r in run(rows, listed_only=True)} == {"MARUTI", "BAJAJ-AUTO"}
    assert {r.nse_symbol for r in run(rows, symbol=" maruti ,")} == {"MARUTI"}


def test_only_the_maker_view_is_mapped():
    row = run(cells("MARUTI SUZUKI INDIA LTD"), dimension="fuel")[0]
    assert row.nse_symbol is None


def test_nothing_matched_is_an_error():
    with pytest.raises(OpenBBError, match="No rows matched"):
        run(cells("EICHER TRACTORS"), listed_only=True)


# Rollup


def test_rollup_adds_up_a_parents_makers():
    out = run(cells("MARUTI SUZUKI INDIA LTD", "MARUTI UDYOG LTD", "EICHER TRACTORS"), rollup=True)
    assert len(out) == 12
    assert {r.registrations for r in out} == {20}
    assert {r.mapping_verified for r in out} == {"yes"}
    assert {r.name for r in out} == {"Maruti Suzuki India Limited (all mapped makers)"}


@pytest.mark.parametrize("unsure", ["MAHINDRA GUJARAT TRACTOR LIMITED", "HARLEY DAVIDSON (IMPORTER: HERO MOTOCORP)"])
def test_rollup_is_partial_when_any_part_is_unverified(unsure):
    symbol = maker_map()[unsure][-1]["nse_symbol"]
    sure = [n for n, [*_, r] in maker_map().items() if r["nse_symbol"] == symbol and r["verified"] == "yes"]
    for order in ([unsure, *sure], [*sure, unsure]):
        assert {r.mapping_verified for r in run(cells(*order), rollup=True)} == {"partial"}


def test_rollup_of_saved_export_matches_the_saved_api_answer(site):
    """Same day, two saved files: the raw export at 16:14 and the API's answer at 16:22."""
    saved = json.loads((ROOT / "test_rollup.json").read_text(encoding="utf-8"))["results"]
    want = {(r["nse_symbol"], r["month"]): r["registrations"] for r in saved if r["is_month_complete"]}
    out = run(fetch_month_wise("maker", 2026).rows, symbol="MARUTI,M&M,TMPV", rollup=True)
    got = {(r.nse_symbol, r.month.isoformat()): r.registrations for r in out if r.is_month_complete}
    assert len(want) == 33
    assert got == want


def test_a_name_that_changed_company_is_split_by_month():
    """Tata Motors split on 1 October 2025. Until then this name was the company now called TMPV."""
    out = run(cells("TATA MOTORS LTD"), year=2025)
    assert [r.nse_symbol for r in sorted(out, key=lambda r: r.month)] == ["TMPV"] * 9 + ["TMCV"] * 3
    assert {r.month.month for r in run(cells("TATA MOTORS LTD"), year=2025, symbol="TMCV")} == {10, 11, 12}


# Months


def test_current_month_is_incomplete_and_future_months_are_dropped():
    out = run(cells("BAJAJ AUTO LTD"), read_at=datetime(2026, 3, 1, 0, 5, tzinfo=IST))
    assert [(r.month, r.is_month_complete) for r in out] == [
        (date(2026, 1, 1), True),
        (date(2026, 2, 1), True),
        (date(2026, 3, 1), False),
    ]
    assert {r.as_of for r in out} == {datetime(2026, 3, 1, 0, 5, tzinfo=IST)}


def test_past_year_is_complete():
    out = run(cells("BAJAJ AUTO LTD"), year=2025)
    assert len(out) == 12
    assert all(r.is_month_complete for r in out)


def test_future_year_is_refused():
    with pytest.raises(OpenBBError, match="2027 has not started yet"):
        run(cells("BAJAJ AUTO LTD"), year=2027)


def test_year_defaults_to_this_year():
    assert Fetcher.transform_query({}).year == datetime.now(IST).year


# The whole path, and errors on it


def test_extract_reads_the_dashboard(site):
    query = Fetcher.transform_query({"year": 2025, "state": "MH"})
    data = asyncio.run(Fetcher.aextract_data(query, None))
    assert data["state_label"] == "Maharashtra"
    by_month: dict[str, int] = defaultdict(int)
    for r in data["rows"]:
        by_month[r["month"]] += r["value"]
    assert set(by_month) == set(MONTHS)


@pytest.mark.parametrize("error", [VahanError("page layout changed?"), OSError("no route")])
def test_extract_passes_on_a_clear_error(monkeypatch, error):
    def broken(*args):
        raise error

    monkeypatch.setattr(registrations, "fetch_month_wise", broken)
    with pytest.raises(OpenBBError, match=f"VAHAN dashboard: {error}"):
        asyncio.run(Fetcher.aextract_data(Fetcher.transform_query({}), None))


def test_maruti_total_for_november_matches_the_handoff(site):
    """196,543 was recorded on 13 Dec 2026: 196,542 under the current name and 1 under the old one."""
    out = run(fetch_month_wise("maker", 2026).rows, symbol="MARUTI", rollup=True)
    assert [r.registrations for r in out if r.month == date(2026, 11, 1)] == [196543]
