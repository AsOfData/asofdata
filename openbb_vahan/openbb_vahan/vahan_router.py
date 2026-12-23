"""VAHAN router: vehicle registrations for NSE-listed automakers."""

from openbb_core.app.model.command_context import CommandContext
from openbb_core.app.model.example import APIEx
from openbb_core.app.model.obbject import OBBject
from openbb_core.app.provider_interface import ExtraParams, ProviderChoices, StandardParams
from openbb_core.app.query import Query as OpenBBQuery
from openbb_core.app.router import Router

router = Router(prefix="", description="Indian vehicle registrations from the VAHAN dashboard.")


@router.command(
    model="VahanRegistrations",
    methods=["GET"],
    examples=[
        APIEx(
            description="Monthly registrations for Maruti and M&M this year, all states.",
            parameters={"provider": "vahan", "symbol": "MARUTI,M&M", "rollup": True},
        ),
        APIEx(
            description="Every listed automaker, one row per parent per month.",
            parameters={"provider": "vahan", "listed_only": True, "rollup": True},
        ),
        APIEx(
            description="Registrations by fuel type in Maharashtra, 2025.",
            parameters={"provider": "vahan", "dimension": "fuel", "year": 2025, "state": "MH"},
        ),
    ],
)
async def registrations(
    cc: CommandContext,
    provider_choices: ProviderChoices,
    standard_params: StandardParams,
    extra_params: ExtraParams,
) -> OBBject:
    """Vehicle registrations by month from India's VAHAN dashboard.

    With dimension='maker', each maker is mapped to its NSE-listed parent
    (subsidiaries, divisions and old company names included), so you can
    filter by NSE symbol or roll everything up to the parent.

    Counts are registrations at RTOs, not factory dispatches. The current
    month is month-to-date (is_month_complete=false) and keeps rising as
    late entries arrive; each row carries the time it was read (as_of).
    """
    return await OBBject.from_query(OpenBBQuery(**locals()))
