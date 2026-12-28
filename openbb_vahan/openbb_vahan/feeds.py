"""The data feeds we collect. Adding one here is all the collector, the schedule and the dashboard need.

See "Adding a feed" in the main README.
"""

from __future__ import annotations

from openbb_vahan.company_feed import FILINGS
from openbb_vahan.feed import Feed
from openbb_vahan.ppac_feed import PPAC
from openbb_vahan.vahan_feed import VAHAN

FEEDS: dict[str, Feed] = {feed.id: feed for feed in (VAHAN, FILINGS, PPAC)}  # PPAC shows the companies' figures beside its own
