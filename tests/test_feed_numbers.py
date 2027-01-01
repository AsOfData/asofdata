"""Every feed has a number of its own that never changes, and belongs to one of the two runs."""

from dataclasses import replace

import pytest

from archive_maker import FLIGHTS
from openbb_vahan.feeds import FEEDS

# Add a line for each new feed. Never change or reuse a number: people write them down.
NUMBERS = {"vahan": 1, "companies": 2, "government": 3, "ppac": 4, "sec": 5}
EVENING = {"vahan", "companies", "government", "ppac"}


def test_every_feed_keeps_its_number():
    assert {feed.id: feed.number for feed in FEEDS.values()} == NUMBERS


def test_the_evening_feeds_stay_in_the_evening():
    assert {feed.id for feed in FEEDS.values() if feed.run == "evening"} == EVENING


@pytest.mark.parametrize("changes", [{"number": 0}, {"run": "noon"}])
def test_a_number_or_a_run_that_makes_no_sense_is_refused(changes):
    with pytest.raises(ValueError, match=next(iter(changes))):
        replace(FLIGHTS, **changes)


@pytest.mark.parametrize(("feed", "table", "is_look"), [
    ("companies", "CPCL list of filings", True), ("companies", "CPCL", False), ("companies", "CPCL yearly report", False),
    ("government", "PIB releases of a month", True), ("government", "PIB release", False), ("vahan", "maker", False),
    ("sec", "Infosys list of filings", True), ("sec", "Infosys ready-made figures", False)])
def test_every_run_looks_again_at_lists_but_not_at_files(feed, table, is_look):
    assert FEEDS[feed].is_look(table) is is_look
