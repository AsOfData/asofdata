"""Turns a trading question in plain English into the settings of a test. It never gives results: Qlib does the sums."""

from __future__ import annotations

import json
import os
from datetime import date
from typing import Any, Literal

import anthropic
import openai
from pydantic import BaseModel, Field, ValidationError

AGAIN = "I could not turn that into a test. Please ask it another way."


class AssistantError(RuntimeError):
    """The question could not be read. The words are for the person who asked."""


class Idea(BaseModel):
    signal: str
    best: Literal["high", "low"] = "high"
    hold: int = Field(ge=1, le=50)
    cost: float = Field(ge=0, le=5)  # percent of each purchase and each sale
    start: date
    end: date


RULES = """You turn questions about Indian shares into one backtest that this program can run. The program runs the \
test after you, so never state or guess a result.

The one kind of test it can run: each day, rank the shares by one signal and hold the N highest or lowest, bought at \
the next day's close, long only, with a cost for each trade. It is compared with holding all the same shares in equal \
parts, and with NIFTY 50.

Signals:
{signals}

Prices are daily and end on {last}. Unless the question says otherwise use: hold 3, cost 0.2 (percent of each trade), \
start 2017-04-03, end {last}.

If the question fits, or a close version of it does, set can_test to true. In understood, say in one or two short \
sentences what will be tested, and say so plainly if it is not exactly what was asked. In assumed, list each choice you \
made that the question did not, in a few words each. Leave answer empty.

If it does not fit, set can_test to false, signal to "none", and use answer to say in one or two sentences what is \
missing, and to offer the nearest question that can be tested, if there is one. Do this for options, futures, short \
selling, trading within a day, single shares, rules that combine signals, or data that is not in the list. Do the same \
when someone asks what to buy or sell: this tool tests ideas and gives no advice.

A message may come with the test before it. If it is a change to that test, keep every setting it does not change. \
Write simple English, for someone who does not know statistics."""


class Service:
    """A company's AI that reads the question. Both libraries name their errors alike."""
    name: str
    company: str
    library: Any
    errors: tuple[type[Exception], ...]
    sign_in: str

    def __init__(self, client: Any = None):
        self._client = client

    def ask(self, rules: str, said: str, schema: dict[str, Any]) -> str:
        """The reply, which is JSON, or nothing if it was refused or not finished."""
        try:
            return self._send(rules, said, schema)
        except self.errors as e:
            raise AssistantError(self._explain(e)) from e

    def _send(self, rules: str, said: str, schema: dict[str, Any]) -> str:
        raise NotImplementedError

    def _out_of_money(self, error: Any) -> str | None:
        """What to say if the account cannot pay for the question."""
        raise NotImplementedError

    def _explain(self, error: Any) -> str:
        library = self.library
        if isinstance(error, library.APIConnectionError):
            return f"I could not reach {self.name}. Check the internet connection. The form still works."
        if not isinstance(error, library.APIStatusError) or error.status_code in (401, 403):
            return self.sign_in
        if stopped := self._out_of_money(error):
            return stopped
        if isinstance(error, library.RateLimitError):
            return f"{self.name} is busy, or this account has reached its limit. Please try again in a minute."
        return f"{self.name} did not accept the question (error {error.status_code}). The form still works."


class Claude(Service):
    name, company, library = "Claude", "Anthropic", anthropic
    errors = (anthropic.APIError, TypeError)  # the library raises TypeError when it finds no sign-in at all
    sign_in = "The assistant has no working Claude sign-in on this PC. The README says how to set it up. The form still works."

    def _send(self, rules: str, said: str, schema: dict[str, Any]) -> str:
        self._client = self._client or anthropic.Anthropic(timeout=60, max_retries=1)
        reply = self._client.beta.messages.create(
            model="claude-opus-5-6", max_tokens=8000, system=rules, messages=[{"role": "user", "content": said}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        texts = [b.text for b in reply.content if b.type == "text"] if reply.stop_reason == "end_turn" else []
        return str(texts[-1]) if texts else ""

    def _out_of_money(self, error: Any) -> str | None:
        if "credit balance" not in error.message:  # it has no error type of its own
            return None
        return "The Claude account has no credit left. Add some in the Claude Console under Billing. The form still works."


class ChatGPT(Service):
    name, company, library = "ChatGPT", "OpenAI", openai
    errors = (openai.OpenAIError,)
    sign_in = "The assistant has no working ChatGPT key on this PC. The README says how to set it up. The form still works."

    def _send(self, rules: str, said: str, schema: dict[str, Any]) -> str:
        self._client = self._client or openai.OpenAI(timeout=60, max_retries=1)
        reply = self._client.responses.create(
            model="gpt-6.2-sol", max_output_tokens=8000, instructions=rules, input=said, reasoning={"effort": "low"},
            text={"format": {"type": "json_schema", "name": "test", "schema": schema, "strict": True}},
            store=False)  # OpenAI is asked not to keep the question for us
        return str(reply.output_text) if reply.status == "completed" else ""

    def _out_of_money(self, error: Any) -> str | None:
        if str(error.code).endswith(("spend_limit_exceeded", "usage_limit_exceeded")):
            return "The OpenAI account has reached its spending limit. The form still works."
        if error.code == "credit_balance_exhausted" or error.type == "insufficient_quota":
            return "The OpenAI account has no credit left. Add some on the OpenAI platform under Billing. The form still works."
        return None


def chosen() -> Service:
    """ChatGPT if this PC has a key for it, and Claude otherwise."""
    return ChatGPT() if os.environ.get("OPENAI_API_KEY", "").strip() else Claude()


class Assistant:
    def __init__(self, choices: dict[str, Any], service: Service):
        self.signals = [s["column"] for s in choices["signals"]]
        lines = [f"- {s['column']}: {s['label']}. {s['about']}. {s['shares']} shares, from {s['first']}."
                 for s in choices["signals"]]
        self.rules = RULES.format(signals="\n".join(lines), last=choices["last"])
        self.service = service
        self.who = {"name": service.name, "company": service.company}

    def read(self, question: str, before: dict[str, Any] | None = None) -> dict[str, Any]:
        said = question if before is None else f"The test before this one: {json.dumps(before)}\n\nNew message: {question}"
        try:
            found = json.loads(self.service.ask(self.rules, said, self._schema()))
            told = {name: found[name] for name in ("understood", "assumed", "answer")}
            if not found["can_test"]:
                return {"idea": None, **told}
            idea = Idea(**{name: found[name] for name in Idea.model_fields})
        except (ValueError, KeyError, ValidationError) as e:
            raise AssistantError(AGAIN) from e
        if idea.signal not in self.signals:
            raise AssistantError(AGAIN)
        return {"idea": idea.model_dump(mode="json"), **told}

    def _schema(self) -> dict[str, Any]:
        text, listed = {"type": "string"}, {"type": "array", "items": {"type": "string"}}
        wanted = {"can_test": {"type": "boolean"}, "signal": {"type": "string", "enum": [*self.signals, "none"]},
                  "best": {"type": "string", "enum": ["high", "low"]}, "hold": {"type": "integer"},
                  "cost": {"type": "number"}, "start": {"type": "string", "format": "date"},
                  "end": {"type": "string", "format": "date"}, "understood": text, "assumed": listed, "answer": text}
        return {"type": "object", "properties": wanted, "required": list(wanted), "additionalProperties": False}
