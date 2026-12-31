"""A web page on this PC for testing ideas with Qlib. Run it with: python serve.py"""

from __future__ import annotations

import json
import threading
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from lab import engine
from lab.assistant import Assistant, AssistantError, Idea
from lab.plugins import Plugin, build
from lab.results import by_year, equal_parts, luck, summary

HOST = "127.0.0.1"  # this PC only: there is no login
SHORTEST = 60  # trading days


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    before: Idea | None = None


class Lab:
    """The daily table, and the tests done on it."""

    def __init__(self, prices: pd.DataFrame, nifty: pd.Series, plugins: Sequence[Plugin], results: Path,
                 feeds: Sequence[dict[str, Any]] = ()):
        self.close, self.nifty, self.results = prices["close"], nifty, results
        self.plugins = {column: plugin for plugin in plugins for column in plugin.columns}
        self.feeds = list(feeds)
        self.table = build(prices, plugins)
        self.days = prices.index.unique("datetime").sort_values()
        self._one_at_a_time = threading.Lock()  # Qlib keeps one state for the whole program

    def choices(self) -> dict[str, Any]:
        signals = []
        for column, plugin in self.plugins.items():
            known = self.table[column].dropna().index
            signals.append({"column": column, "label": plugin.labels.get(column, column),
                            "plugin": plugin.name, "version": plugin.version, "about": plugin.about,
                            "shares": known.get_level_values("instrument").nunique(),
                            "first": f"{known.get_level_values('datetime').min():%Y-%m-%d}"})
        return {"signals": signals, "last": f"{self.days[-1]:%Y-%m-%d}"}

    def test(self, idea: Idea) -> dict[str, Any]:
        if idea.signal not in self.plugins:
            raise ValueError(f"There is no signal called {idea.signal}.")
        score = self.table[idea.signal].dropna().sort_index()
        # The score of one day is used on the next, so the first day needs one before it. Qlib needs one after the last.
        days = score.index.unique("datetime")
        days = days[(days > days[0]) & (days < self.days[-1]) & (days >= pd.Timestamp(idea.start))
                    & (days <= pd.Timestamp(idea.end))]
        if len(days) < SHORTEST:
            raise ValueError(f"This signal has only {len(days)} trading days in that period. Choose at least {SHORTEST}.")
        shares = score.index.unique("instrument")
        fewest = int(score.loc[days[0]:days[-1]].groupby(level="datetime").size().min())
        if idea.hold > fewest // 2:
            raise ValueError(f"On some days only {fewest} shares have this signal, so hold {fewest // 2} at most.")
        if idea.best == "low":
            score = -score
        start, end = f"{days[0]:%Y-%m-%d}", f"{days[-1]:%Y-%m-%d}"
        close = self.close[self.close.index.get_level_values("instrument").isin(shares)]
        with self._one_at_a_time:
            tried = self._count(idea)
            report, changes, leader = engine.trade(score, start, end, idea.hold, idea.hold, idea.cost / 100)
            chance = luck(close, score, start, end, idea.hold)
        earned = {"idea": report["return"] - report["cost"], "equal": equal_parts(close),
                  "nifty": self.nifty.pct_change(fill_method=None)}
        earned = {name: own.reindex(report.index).fillna(0) for name, own in earned.items()}
        worth = pd.DataFrame({name: (1 + own).cumprod() for name, own in earned.items()})
        weekly = worth.iloc[sorted({*range(0, len(worth), 5), len(worth) - 1})]
        plugin = self.plugins[idea.signal]
        return {
            "start": start, "end": end, "shares": len(shares), "luck": chance, "tried": tried, "changes": changes,
            "leader": leader,
            "plugin": f"{plugin.name} {plugin.version}", "about": plugin.about,
            "results": {name: summary(own) for name, own in earned.items()},
            "years": {name: by_year(own) for name, own in earned.items()},
            "cost_a_year": float(report["cost"].mean() * 252),
            "lines": {"day": [f"{d:%Y-%m-%d}" for d in weekly.index], **{c: weekly[c].round(4).tolist() for c in weekly}},
        }

    def _count(self, idea: Idea) -> int:
        """How many different ideas were tried. The more there are, the more likely a good one is only luck."""
        self.results.mkdir(parents=True, exist_ok=True)
        path = self.results / "ideas.jsonl"
        text = json.dumps(idea.model_dump(mode="json"), sort_keys=True)
        seen = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        if text not in seen:
            seen.append(text)
            path.write_text("\n".join(seen) + "\n", encoding="utf-8")
        return len(seen)

    def models(self) -> Any:
        path = self.results / "models.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def create_app(lab: Lab, assistant: Assistant) -> FastAPI:
    app = FastAPI(title="AsOfData lab", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])

    @app.middleware("http")
    async def lock_down(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = ("default-src 'self'; script-src 'self'; style-src 'self'; "
                                                       "frame-ancestors 'none'")
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/choices")
    def choices() -> dict[str, Any]:
        return lab.choices() | {"assistant": assistant.who, "feeds": lab.feeds}

    @app.post("/api/test")
    def test(idea: Idea) -> dict[str, Any]:
        try:
            return lab.test(idea)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    @app.post("/api/ask")
    def ask(asked: Question) -> dict[str, Any]:
        try:
            return assistant.read(asked.question, asked.before.model_dump(mode="json") if asked.before else None)
        except AssistantError as e:
            raise HTTPException(503, str(e)) from e

    @app.get("/api/models")
    def models() -> Any:
        return lab.models()

    app.mount("/", StaticFiles(directory=Path(__file__).resolve().parent / "static", html=True))
    return app
