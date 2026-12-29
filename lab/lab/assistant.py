"""Turns a trading question in plain English into the settings of a test. It never gives results: Qlib does the sums."""

from __future__ import annotations

import json
from datetime import date
from typing import Any, Literal

import anthropic
from pydantic import BaseModel, Field, ValidationError

MODEL = "claude-opus-5-6"
AGAIN = "I could not turn that into a test. Please ask it another way."
SIGN_IN = "The assistant has no working Claude sign-in on this PC. The README says how to set it up. The form still works."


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


class Assistant:
    def __init__(self, choices: dict[str, Any], claude: Any = None):
        self.signals = [s["column"] for s in choices["signals"]]
        lines = [f"- {s['column']}: {s['label']}. {s['about']}. {s['shares']} shares, from {s['first']}."
                 for s in choices["signals"]]
        self.rules = RULES.format(signals="\n".join(lines), last=choices["last"])
        self._claude = claude

    def read(self, question: str, before: dict[str, Any] | None = None) -> dict[str, Any]:
        said = question if before is None else f"The test before this one: {json.dumps(before)}\n\nNew message: {question}"
        reply = self._ask(said)
        if reply.stop_reason != "end_turn":
            raise AssistantError(AGAIN)
        try:
            found = json.loads(next(b.text for b in reversed(reply.content) if b.type == "text"))
            told = {name: found[name] for name in ("understood", "assumed", "answer")}
            if not found["can_test"]:
                return {"idea": None, **told}
            idea = Idea(**{name: found[name] for name in Idea.model_fields})
        except (StopIteration, ValueError, KeyError, ValidationError) as e:
            raise AssistantError(AGAIN) from e
        if idea.signal not in self.signals:
            raise AssistantError(AGAIN)
        return {"idea": idea.model_dump(mode="json"), **told}

    def _ask(self, said: str) -> Any:
        text, listed = {"type": "string"}, {"type": "array", "items": {"type": "string"}}
        wanted = {"can_test": {"type": "boolean"}, "signal": {"type": "string", "enum": [*self.signals, "none"]},
                  "best": {"type": "string", "enum": ["high", "low"]}, "hold": {"type": "integer"},
                  "cost": {"type": "number"}, "start": {"type": "string", "format": "date"},
                  "end": {"type": "string", "format": "date"}, "understood": text, "assumed": listed, "answer": text}
        schema = {"type": "object", "properties": wanted, "required": list(wanted), "additionalProperties": False}
        try:
            self._claude = self._claude or anthropic.Anthropic(timeout=60, max_retries=1)
            return self._claude.beta.messages.create(
                model=MODEL, max_tokens=8000, system=self.rules, messages=[{"role": "user", "content": said}],
                output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
                betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError, TypeError) as e:
            raise AssistantError(SIGN_IN) from e  # the library raises TypeError when it finds no sign-in at all
        except anthropic.RateLimitError as e:
            raise AssistantError("Claude is busy, or this account has reached its limit. Please try again in a minute.") from e
        except anthropic.APIStatusError as e:
            if "credit balance" in e.message:  # it has no error type of its own
                raise AssistantError("The Claude account has no credit left. Add some in the Claude Console under "
                                     "Billing. The form still works.") from e
            raise AssistantError(f"Claude did not accept the question (error {e.status_code}). The form still works.") from e
        except anthropic.APIConnectionError as e:
            raise AssistantError("I could not reach Claude. Check the internet connection. The form still works.") from e
