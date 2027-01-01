"""Ask a website for something without being a burden to it."""

from __future__ import annotations

import time
from typing import Any

import requests

from openbb_vahan.feed import SourceRefused

TRIES = 3  # sites often let a connection time out, then answer the next one
TIMEOUT_SECONDS = (15, 45)  # to connect, and between two parts of the answer
REFUSALS = (401, 403, 406, 429)


def ask(site: str, method: str, address: str, pause: float, error: type[Exception],
        data: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> bytes:
    """One answer, after a pause. A lost connection is tried again, a refusal is not.

    site: what people call it, for messages.
    """
    for attempt in range(1, TRIES + 1):
        time.sleep(pause)
        try:
            reply = requests.request(method, address, data=data, headers=headers, timeout=TIMEOUT_SECONDS, allow_redirects=False)
            break
        except (requests.ConnectionError, requests.Timeout):
            if attempt == TRIES:
                raise
    if reply.status_code in REFUSALS:
        raise SourceRefused(f"{site} answered {reply.status_code}")
    if reply.status_code != 200:
        raise error(f"{site} answered {reply.status_code}")
    return reply.content
