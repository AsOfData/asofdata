"""The assistant with ChatGPT in place of Claude, with a stand-in for it: no test uses the network or needs a key."""
import json
from types import SimpleNamespace

import httpx2
import openai
import pytest

from lab.assistant import Assistant, AssistantError, ChatGPT, Claude, chosen

from .test_assistant import CHOICES, READ

URL = "https://api.openai.com/v1/responses"


class Client:
    def __init__(self, reply):
        self.reply, self.asked = reply, []
        self.responses = SimpleNamespace(create=self.create)

    def create(self, **request):
        self.asked.append(request)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def reply(found, status="completed"):
    return SimpleNamespace(status=status, output_text=found if isinstance(found, str) else json.dumps(found))


def error(kind, status, **body):
    response = httpx2.Response(status, request=httpx2.Request("POST", URL))
    return kind("secret detail", response=response, body=body)


def read(answer, question="anything", before=None):
    client = Client(answer)
    return Assistant(CHOICES, ChatGPT(client)).read(question, before), client


def test_a_question_becomes_the_settings_of_a_test():
    found, _ = read(reply(READ))
    assert found["idea"] == {name: READ[name] for name in ("signal", "best", "hold", "cost", "start", "end")}
    assert found["understood"] == "Hold the 3 fastest growing makers."


def test_chatgpt_gets_the_rules_and_can_only_choose_signals_we_have():
    _, client = read(reply(READ), "now with 5 shares", before={"hold": 3})
    [asked] = client.asked
    wanted = asked["text"]["format"]
    assert wanted["type"] == "json_schema" and wanted["strict"] is True
    assert wanted["schema"]["properties"]["signal"]["enum"] == ["vahan_growth_3m", "average_200d", "none"]
    assert "Vahan growth over 3 months" in asked["instructions"]
    assert "now with 5 shares" in asked["input"] and '"hold": 3' in asked["input"]


def test_openai_is_asked_not_to_keep_the_question():
    _, client = read(reply(READ))
    assert client.asked[0]["store"] is False


@pytest.mark.parametrize("bad", [reply(READ, "incomplete"), reply(READ, "failed"), reply(""), reply(READ | {"hold": 0})])
def test_an_unfinished_refused_or_impossible_reply_is_not_used(bad):
    with pytest.raises(AssistantError, match="another way"):
        read(bad)


@pytest.mark.parametrize(("problem", "says"), [
    (error(openai.AuthenticationError, 401), "ChatGPT key"),
    (error(openai.PermissionDeniedError, 403), "ChatGPT key"),
    (openai.OpenAIError("no key"), "ChatGPT key"),
    (error(openai.RateLimitError, 429, code="rate_limit_exceeded"), "ChatGPT is busy"),
    (error(openai.RateLimitError, 429, code="credit_balance_exhausted"), "OpenAI account has no credit"),
    (error(openai.RateLimitError, 429, type="insufficient_quota"), "OpenAI account has no credit"),
    (error(openai.RateLimitError, 429, code="project_spend_limit_exceeded"), "spending limit"),
    (error(openai.NotFoundError, 404), "did not accept"),
    (error(openai.InternalServerError, 500), "did not accept"),
    (openai.APITimeoutError(request=httpx2.Request("POST", URL)), "could not reach ChatGPT"),
])
def test_a_problem_with_chatgpt_is_told_in_plain_words(problem, says):
    with pytest.raises(AssistantError, match=says) as told:
        read(problem)
    assert "secret detail" not in str(told.value) and "Claude" not in str(told.value)


@pytest.mark.parametrize(("key", "kind"), [("made-up", ChatGPT), (" ", Claude), (None, Claude)])
def test_chatgpt_is_used_only_when_its_key_is_set(monkeypatch, key, kind):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    if key is not None:
        monkeypatch.setenv("OPENAI_API_KEY", key)
    assert type(chosen()) is kind


def test_the_page_can_say_who_gets_the_question():
    assert Assistant(CHOICES, ChatGPT()).who == {"name": "ChatGPT", "company": "OpenAI"}
    assert Assistant(CHOICES, Claude()).who == {"name": "Claude", "company": "Anthropic"}
