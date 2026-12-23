"""After openbb-build, check that the vahan registrations command is really there."""

import sys

from openbb import obb
from openbb_core.api.rest_api import app
from openbb_core.app.provider_interface import ProviderInterface

ROUTE = "/api/v1/vahan/registrations"

problems = []
if not callable(getattr(getattr(obb, "vahan", None), "registrations", None)):
    problems.append("obb.vahan.registrations is missing from the Python library")
if ROUTE not in app.openapi()["paths"]:
    problems.append(f"{ROUTE} is missing from the REST API")
if "vahan" not in ProviderInterface().available_providers:
    problems.append("the vahan provider is not registered")

for p in problems:
    print(f"FAIL {p}")
if not problems:
    print("vahan registrations: found in the Python library, the REST API and the provider list")
sys.exit(1 if problems else 0)
