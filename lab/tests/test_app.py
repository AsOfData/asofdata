"""The page's server, with made-up prices and the real Qlib."""
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from lab import engine
from lab.app import Lab, create_app
from lab.assistant import AssistantError
from lab.average import average_distance
from lab.plugins import Plugin

SHARES = ["AAA", "BBB", "CCC", "DDD", "EEE"]


FEEDS = [{"number": 1, "id": "cars", "name": "Cars", "last_collected": "2026-12-30T20:00:00+05:30"}]


class FakeAssistant:
    def __init__(self):
        self.who = {"name": "Made-up", "company": "Nobody"}

    def read(self, question, before=None):
        if question == "broken":
            raise AssistantError("Claude is busy.")
        return {"idea": None, "understood": "", "assumed": [], "answer": f"{question} {before and before['hold']}"}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    root = tmp_path_factory.mktemp("lab")
    index = pd.MultiIndex.from_product([pd.bdate_range("2024-01-01", periods=400), SHARES], names=["datetime", "instrument"])
    move = np.random.default_rng(5).normal(0.0005, 0.01, (400, 5))
    close = pd.Series(100 * np.exp(np.cumsum(move, axis=0)).ravel(), index=index)
    prices = pd.DataFrame({"open": close, "high": close * 1.01, "low": close * 0.99, "close": close, "volume": 1000.0})
    some = Plugin("some", "3", "Only two shares", ("some",), lambda p: pd.DataFrame(
        {"some": p["close"][p.index.get_level_values("instrument").isin(["AAA", "BBB"])]}))
    engine.write_store(prices, root / "qlib")
    engine.start(root / "qlib")
    lab = Lab(prices, close.xs("AAA", level="instrument"), [some, average_distance(20)], root / "results", FEEDS)
    return TestClient(create_app(lab, FakeAssistant()), base_url="http://127.0.0.1")


def idea(**changes):
    return {"signal": "average_20d", "best": "high", "hold": 2, "cost": 0.2, "start": "2024-04-01",
            "end": "2025-06-30"} | changes


def test_lists_what_can_be_tested(client):
    found = client.get("/api/choices").json()
    assert [(s["column"], s["version"], s["shares"]) for s in found["signals"]] == [("some", "3", 2), ("average_20d", "1", 5)]
    assert [s["label"] for s in found["signals"]] == ["some", "Price only: how far the price is above its own 20-day average"]
    assert found["last"] == "2025-07-11"
    assert found["feeds"] == FEEDS
    assert found["assistant"] == {"name": "Made-up", "company": "Nobody"}


def test_an_idea_gives_results_beside_the_plain_choices(client):
    found = client.post("/api/test", json=idea()).json()
    assert set(found["results"]) == {"idea", "equal", "nifty"}
    assert set(found["results"]["idea"]) >= {"yearly", "worst_fall", "swing", "grew_to"}
    assert len(found["lines"]["day"]) == len(found["lines"]["idea"]) == len(found["lines"]["nifty"])
    assert found["changes"] and 0 <= found["luck"] <= 1
    assert found["plugin"] == "average 1"
    assert found["leader"] is None or found["leader"]["share"] in SHARES


def test_a_test_can_run_up_to_the_newest_day(client):
    reply = client.post("/api/test", json=idea(end="2025-07-11"))
    assert reply.status_code == 200 and reply.json()["end"] == "2025-07-10"  # Qlib needs one more day after the last


def test_lowest_first_is_a_different_test(client):
    high, low = (client.post("/api/test", json=idea(best=b)).json() for b in ("high", "low"))
    assert high["results"]["idea"] != low["results"]["idea"]


def test_equal_parts_covers_only_the_shares_the_idea_could_pick(client):
    all_five, two = (client.post("/api/test", json=idea(signal=s, hold=1)).json() for s in ("average_20d", "some"))
    assert all_five["shares"] == 5 and two["shares"] == 2
    assert all_five["results"]["equal"] != two["results"]["equal"]


def test_counts_every_different_idea_tried(client):
    before = client.post("/api/test", json=idea()).json()["tried"]
    assert client.post("/api/test", json=idea()).json()["tried"] == before
    assert client.post("/api/test", json=idea(cost=0.35)).json()["tried"] == before + 1


@pytest.mark.parametrize("wrong", [{"signal": "close"}, {"hold": 0}, {"hold": 3}, {"hold": 5}, {"cost": -1}, {"start": "2026-01-01"},
                                   {"best": "middle"}, {"end": "2024-04-05"}])
def test_an_impossible_idea_is_refused_in_words(client, wrong):
    reply = client.post("/api/test", json=idea(**wrong))
    assert reply.status_code in (400, 422) and reply.json()["detail"]


def test_a_question_goes_to_the_assistant_with_the_last_idea(client):
    assert client.post("/api/ask", json={"question": "Why?"}).json()["answer"] == "Why? None"
    assert client.post("/api/ask", json={"question": "And 4?", "before": idea()}).json()["answer"] == "And 4? 2"


def test_a_problem_with_the_assistant_is_told(client):
    reply = client.post("/api/ask", json={"question": "broken"})
    assert reply.status_code == 503 and reply.json()["detail"] == "Claude is busy."


@pytest.mark.parametrize("question", ["", "x" * 501])
def test_an_empty_or_very_long_question_is_not_sent(client, question):
    assert client.post("/api/ask", json={"question": question}).status_code == 422


def test_another_website_cannot_ask_through_this_page(client):
    """Browsers let any website send plain text here, and each question costs money."""
    reply = client.post("/api/ask", content='{"question": "Why?"}', headers={"content-type": "text/plain"})
    assert reply.status_code == 422


def test_model_results_are_empty_until_they_have_run(client):
    assert client.get("/api/models").json() is None


def test_other_names_for_this_pc_are_refused(client):
    assert client.get("/api/choices", headers={"host": "evil.example"}).status_code == 400


def test_the_page_is_served(client):
    page = client.get("/")
    assert page.status_code == 200 and "script-src 'self'" in page.headers["content-security-policy"]
