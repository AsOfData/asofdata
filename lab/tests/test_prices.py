from datetime import UTC, date, datetime

import pandas as pd
import pytest

from lab.prices import Fyers, LimitReached, PriceError, download, problems

AUTH = "test-app:test-token"


def candle(day, close=100.0):
    seconds = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())
    return [seconds, close, close + 1, close - 1, close, 1000]


class Reply:
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status

    def json(self):
        return self.body


class Site:
    """Answers like Fyers for a share that was listed on a day."""

    def __init__(self, listed=date(2024, 6, 3)):
        self.listed, self.asked = listed, []

    def __call__(self, url, params, headers, timeout):
        self.asked.append(params)
        start, end = (date.fromisoformat(params[k]) for k in ("range_from", "range_to"))
        days = [d.date() for d in pd.bdate_range(max(start, self.listed), end)] if end >= self.listed else []
        return Reply({"s": "ok", "candles": [candle(d) for d in days]} if days else {"s": "no_data"})


def fyers(site):
    return Fyers(AUTH, get=site, sleep=lambda seconds: None)


def test_reads_each_day_with_its_prices():
    days = fyers(Site()).daily("MARUTI", date(2026, 1, 1), date(2026, 1, 2))
    assert days["date"].tolist() == [pd.Timestamp("2026-01-01"), pd.Timestamp("2026-01-02")]
    assert days.iloc[0][["open", "high", "low", "close", "volume"]].tolist() == [100, 101, 99, 100, 1000]


def test_asks_for_at_most_a_year_at_a_time():
    site = Site(listed=date(2000, 1, 1))
    fyers(site).daily("MARUTI", date(2023, 5, 1), date(2026, 1, 2))
    spans = [date.fromisoformat(p["range_to"]) - date.fromisoformat(p["range_from"]) for p in site.asked]
    assert max(s.days for s in spans) <= 365


def test_stops_asking_about_years_before_the_share_was_listed():
    site = Site(listed=date(2024, 6, 3))
    fyers(site).daily("NEWCO", date(2010, 1, 1), date(2026, 1, 2))
    assert len(site.asked) == 3  # the last has nothing before it was listed


def test_has_no_day_twice_and_is_in_order():
    days = fyers(Site()).daily("MARUTI", date(2024, 1, 1), date(2026, 1, 2))["date"]
    assert days.is_unique and days.is_monotonic_increasing


def test_waits_between_requests():
    waits = []
    Fyers(AUTH, get=Site(), pause=2, sleep=waits.append).daily("MARUTI", date(2025, 1, 1), date(2026, 1, 2))
    assert waits == [2, 2]


def test_an_unknown_share_is_an_error_without_the_token():
    reply = Reply({"s": "error", "code": -300, "message": "Invalid symbol provided"}, 400)
    with pytest.raises(PriceError, match="DHFL: Invalid symbol") as caught:
        Fyers(AUTH, get=lambda *a, **k: reply, sleep=lambda s: None).daily("DHFL", date(2026, 1, 1), date(2026, 1, 2))
    assert "test-token" not in str(caught.value)


@pytest.mark.parametrize("reply", [Reply({}, 429), Reply({"s": "error", "code": -429, "message": "limit"})])
def test_a_limit_stops_everything(reply, tmp_path):
    client = Fyers(AUTH, get=lambda *a, **k: reply, sleep=lambda s: None)
    with pytest.raises(LimitReached):
        download(client, ["A", "B"], tmp_path, date(2026, 1, 1), date(2026, 1, 2))


def test_download_goes_on_after_a_share_that_fails(tmp_path):
    site = Site()

    def get(url, params, **rest):
        if "BAD" in params["symbol"]:
            return Reply({"s": "error", "code": -300, "message": "Invalid symbol provided"}, 400)
        return site(url, params, **rest)

    failed = download(fyers(get), ["BAD", "M&M"], tmp_path, date(2026, 1, 1), date(2026, 1, 2))
    assert list(failed) == ["BAD"]
    assert len(pd.read_parquet(tmp_path / "M&M.parquet")) == 2


def test_download_does_not_ask_again_for_what_it_has(tmp_path):
    site = Site()
    for _ in range(2):
        download(fyers(site), ["MARUTI"], tmp_path, date(2026, 1, 1), date(2026, 1, 2))
    assert len(site.asked) == 1


def frame(closes):
    c = pd.Series(closes, dtype=float)
    return pd.DataFrame({"date": pd.bdate_range("2026-01-01", periods=len(c)), "open": c, "high": c + 1,
                         "low": c - 1, "close": c, "volume": 1000})


def test_good_prices_have_no_problems():
    assert problems(frame([100, 101, 99])) == []


def test_a_sudden_jump_is_a_problem():
    assert problems(frame([100, 50])) == ["2026-01-02: price moved -50%"]


def test_a_price_outside_the_days_range_is_a_problem():
    days = frame([100, 101])
    days.loc[1, "high"] = 90
    assert problems(days) == ["2026-01-02: prices do not fit the day's high and low"]
