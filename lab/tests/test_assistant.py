"""The assistant, with a stand-in for Claude: no test uses the network or needs a key."""
import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from lab.assistant import Assistant, AssistantError
from lab.assistant import Claude as Service

CHOICES = {"signals": [
    {"column": "vahan_growth_3m", "label": "Vahan growth over 3 months", "about": "Registrations", "shares": 14,
     "first": "2016-04-11"},
    {"column": "average_200d", "label": "Price against its 200-day average", "about": "Price", "shares": 215,
     "first": "2016-10-25"}], "last": "2026-12-29"}
READ = {"can_test": True, "signal": "vahan_growth_3m", "best": "high", "hold": 3, "cost": 0.2, "start": "2020-01-01",
        "end": "2026-12-29", "understood": "Hold the 3 fastest growing makers.", "assumed": ["Cost of 0.2%"], "answer": ""}


class Claude:
    def __init__(self, *replies):
        self.replies, self.asked = list(replies), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **request):
        self.asked.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def reply(found, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="thinking", thinking=""),
                                                      SimpleNamespace(type="text", text=json.dumps(found))])


def test_a_question_becomes_the_settings_of_a_test():
    found = Assistant(CHOICES, Service(Claude(reply(READ)))).read("Do fast growing vehicle makers do better?")
    assert found["idea"] == {"signal": "vahan_growth_3m", "best": "high", "hold": 3, "cost": 0.2, "start": "2020-01-01",
                             "end": "2026-12-29"}
    assert found["understood"] == "Hold the 3 fastest growing makers."
    assert found["assumed"] == ["Cost of 0.2%"]


def test_claude_can_only_choose_signals_we_have():
    claude = Claude(reply(READ))
    Assistant(CHOICES, Service(claude)).read("anything")
    schema = claude.asked[0]["output_config"]["format"]["schema"]
    assert schema["properties"]["signal"]["enum"] == ["vahan_growth_3m", "average_200d", "none"]
    assert "Vahan growth over 3 months" in claude.asked[0]["system"]


def test_an_empty_account_is_named():
    problem = error(anthropic.BadRequestError, 400)
    problem.message = "Your credit balance is too low to access the Anthropic API."
    with pytest.raises(AssistantError, match="no credit"):
        Assistant(CHOICES, Service(Claude(problem))).read("anything")


def test_what_cannot_be_tested_gets_an_answer_and_no_test():
    no = READ | {"can_test": False, "signal": "none", "answer": "We have no option prices."}
    found = Assistant(CHOICES, Service(Claude(reply(no)))).read("Sell weekly NIFTY options?")
    assert found["idea"] is None and found["answer"] == "We have no option prices."


def test_a_follow_up_is_read_with_the_test_before_it():
    claude = Claude(reply(READ))
    Assistant(CHOICES, Service(claude)).read("now with 5 shares", before={"hold": 3, "signal": "vahan_growth_3m"})
    said = claude.asked[0]["messages"][0]["content"]
    assert "now with 5 shares" in said and '"hold": 3' in said


@pytest.mark.parametrize("wrong", [{"hold": 0}, {"cost": 50}, {"start": "last year"}, {"signal": "none"}])
def test_settings_that_make_no_sense_are_not_used(wrong):
    with pytest.raises(AssistantError, match="another way"):
        Assistant(CHOICES, Service(Claude(reply(READ | wrong)))).read("anything")


@pytest.mark.parametrize("stop", ["max_tokens", "schema_enforcement_failed", "refusal"])
def test_an_unfinished_reply_is_not_used(stop):
    with pytest.raises(AssistantError, match="another way"):
        Assistant(CHOICES, Service(Claude(reply(READ, stop)))).read("anything")


def error(kind, status):
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return kind("secret detail", response=httpx2.Response(status, request=request), body=None)


@pytest.mark.parametrize(("problem", "says"), [
    (error(anthropic.AuthenticationError, 401), "sign-in"),
    (error(anthropic.RateLimitError, 429), "busy"),
    (error(anthropic.BadRequestError, 400), "did not accept"),
    (error(anthropic.InternalServerError, 500), "did not accept"),
    (anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com")), "reach"),
    (TypeError("Could not resolve authentication method"), "sign-in"),
])
def test_a_problem_with_claude_is_told_in_plain_words(problem, says):
    with pytest.raises(AssistantError, match=says) as told:
        Assistant(CHOICES, Service(Claude(problem))).read("anything")
    assert "secret detail" not in str(told.value)
