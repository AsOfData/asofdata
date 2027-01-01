"""The data feeds we collect. Adding one here is all the collector, the schedule and the dashboard need.

Every feed here is listed under Feeds and opens in the one Workbench; none gets a page of its own. See "Adding a feed"
in the main README.
"""

from __future__ import annotations

from openbb_vahan.company_feed import FILINGS
from openbb_vahan.feed import Feed
from openbb_vahan.government_feed import GOVERNMENT
from openbb_vahan.ppac_feed import PPAC
from openbb_vahan.sec_feed import SEC
from openbb_vahan.vahan_feed import VAHAN

FEEDS: dict[str, Feed] = {feed.id: feed for feed in (VAHAN, FILINGS, GOVERNMENT, PPAC, SEC)}  # PPAC's Excel file shows what the two before it have
