"""VAHAN provider for OpenBB: Indian vehicle registrations mapped to NSE symbols."""

from openbb_core.provider.abstract.provider import Provider

from openbb_vahan.models.registrations import VahanRegistrationsFetcher

vahan_provider = Provider(
    name="vahan",
    website="https://vahan.parivahan.gov.in/vahan4dashboard/",
    description="Monthly vehicle registrations from the VAHAN public dashboard"
    + " (Ministry of Road Transport & Highways), mapped to NSE-listed parents.",
    fetcher_dict={"VahanRegistrations": VahanRegistrationsFetcher},
    repr_name="VAHAN Vehicle Registrations",
)
