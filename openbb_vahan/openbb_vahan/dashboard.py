"""Sector dashboard: a web page on this PC that reads the collector's archive.

Run it with: python -m openbb_vahan.dashboard --data-dir PATH
or, for the copy on Hugging Face: python -m openbb_vahan.dashboard --hf-dataset OWNER/NAME
"""

from __future__ import annotations

import argparse
import mimetypes
import sys
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

import uvicorn
from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from openbb_vahan.archive import ArchiveError
from openbb_vahan.client import IST
from openbb_vahan.cloud import CloudCopy, cache_folder, is_dataset_name
from openbb_vahan.feed import Feed
from openbb_vahan.feeds import FEEDS
from openbb_vahan.gold import GoldResults
from openbb_vahan.insights import Archive
from openbb_vahan.tables import Tables
from openbb_vahan.vahan_feed import VAHAN

STATIC = Path(__file__).resolve().parent / "static"
HOST = "127.0.0.1"  # this PC only: there is no login
PORT = 7300


# The kinds of feed the Workbench can show. A feed's page file names its own.
MONTHS = "months"  # one number a month for each company, which adds up, such as registrations
WORKBENCHES: dict[str, type[Archive | Tables]] = {MONTHS: Archive, "tables": Tables}
OTHER_KIND = "this feed does not have this view"
PART = Tables  # a feed that is shown inside another one, which its page file names in `part_of`


def _reader(root: Path, feed: Feed, cloud: CloudCopy | None) -> Archive | Tables:
    kind = feed.page.get("workbench", MONTHS)
    if kind not in WORKBENCHES:
        raise ValueError(f"{feed.id} asks for an unknown workbench: {kind}")
    return (PART if "part_of" in feed.page else WORKBENCHES[kind])(root, feed, cloud)


def _pick(request: Request, feed: str = VAHAN.id) -> Archive | Tables:
    """The part of the archive that holds the feed a question is about."""
    archives: dict[str, Archive | Tables] = request.app.state.archives
    if feed not in archives:
        raise LookupError(f"no feed called {feed}")
    return archives[feed]


Chosen = Annotated[Archive | Tables, Depends(_pick)]


def _pick_months(archive: Chosen) -> Archive:
    if isinstance(archive, Archive):
        return archive
    raise LookupError(OTHER_KIND)


def _pick_tables(archive: Chosen) -> Tables:
    if isinstance(archive, Tables):
        return archive
    raise LookupError(OTHER_KIND)


Months = Annotated[Archive, Depends(_pick_months)]
Many = Annotated[Tables, Depends(_pick_tables)]


def _problem(archive: Archive | Tables | None, error: Exception) -> str:
    """What to tell the page. The reason can name a file, which a feed of many tables must not show."""
    if not isinstance(archive, Tables) or not isinstance(error, ArchiveError):
        return str(error)
    name = archive.feed.page["name"]
    print(f"{name}: {error}", file=sys.stderr)
    return f"{name} could not be read; the dashboard's own window says why"


def _state(archive: Archive | Tables) -> dict[str, Any]:
    """What a feed holds, or what is wrong with it, so one damaged feed does not hide the rest."""
    try:
        return {"status": archive.status(), "problem": None}
    except ArchiveError as e:
        return {"status": None, "problem": _problem(archive, e)}


def _routes(feeds: dict[str, Feed], archives: dict[str, Archive | Tables], gold: GoldResults | None) -> APIRouter:
    api = APIRouter(prefix="/api")

    @api.get("/feeds")
    def feed_list() -> list[dict[str, Any]]:
        return [{"id": key, "number": feed.number, "said": bool(feed.quotes), **feed.page, **_state(archives[key])} for key, feed in feeds.items()]

    @api.get("/gold")
    def gold_results() -> dict[str, Any]:
        return gold.view(datetime.now(IST)) if gold else {"dataset": None}

    @api.get("/runs")
    def runs(archive: Chosen) -> list[dict[str, Any]]:
        return archive.runs()

    @api.get("/overview")
    def overview(archive: Months, as_of: datetime | None = None) -> dict[str, Any]:
        return archive.overview(as_of or datetime.now(IST))

    @api.get("/company")
    def company(archive: Months, symbol: str, as_of: datetime | None = None) -> dict[str, Any]:
        return archive.company(symbol, as_of or datetime.now(IST))

    @api.get("/revisions")
    def revisions(archive: Months, symbol: str, month: str, as_of: datetime | None = None) -> list[dict[str, Any]]:
        return archive.revisions(symbol, month, as_of or datetime.now(IST))

    @api.get("/compare")
    def compare(archive: Months, start: datetime, end: datetime) -> dict[str, Any]:
        return archive.compare(start, end)

    @api.get("/breakdown")
    def breakdown(archive: Months, dimension: str, as_of: datetime | None = None) -> dict[str, Any]:
        return archive.breakdown(dimension, as_of or datetime.now(IST))

    @api.get("/verify")
    def verify(archive: Months, snapshot_id: str) -> dict[str, Any]:
        return archive.verify(snapshot_id)

    @api.get("/export.csv")
    def export(archive: Chosen, feed: str = VAHAN.id, as_of: datetime | None = None) -> Response:
        when = as_of or datetime.now(IST)
        name = f"asofdata_{feed}_{when:%Y%m%dT%H%M}.csv"
        return Response(archive.export(when), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    return api


def _tables_routes() -> APIRouter:
    """The views of a feed of many tables."""
    api = APIRouter(prefix="/api")

    @api.get("/tables")
    def tables(archive: Many, as_of: datetime | None = None) -> dict[str, Any]:
        return archive.overview(as_of or datetime.now(IST))

    @api.get("/figures")
    def figures(archive: Many, dataset: str, unit: str, as_of: datetime | None = None, since: datetime | None = None) -> dict[str, Any]:
        return archive.figures(dataset, unit, as_of or datetime.now(IST), since)

    @api.get("/changes")
    def changes(archive: Many, dataset: str | None = None, as_of: datetime | None = None) -> dict[str, Any]:
        return archive.changes(as_of or datetime.now(IST), dataset)

    @api.get("/companies")
    def companies(archive: Many, as_of: datetime | None = None) -> dict[str, Any]:
        return archive.companies(as_of or datetime.now(IST))

    @api.get("/said")
    def said(archive: Many, as_of: datetime | None = None) -> dict[str, Any]:
        return archive.said(as_of or datetime.now(IST))

    return api


def _answer_with(status: int) -> Callable[[Request, Exception], JSONResponse]:
    def handler(request: Request, error: Exception) -> JSONResponse:
        archive = request.app.state.archives.get(request.query_params.get("feed", VAHAN.id))
        return JSONResponse({"detail": _problem(archive, error)}, status_code=status)

    return handler


def create_app(root: Path, feeds: dict[str, Feed] = FEEDS, cloud: CloudCopy | None = None,
               gold: GoldResults | None = None) -> FastAPI:
    """The dashboard for one archive folder, filled from Hugging Face if `cloud` is given.

    `gold` adds our paper trading results to the Strategy Analytics page.
    """
    # Windows can have .js registered as plain text, which browsers refuse to run.
    mimetypes.add_type("text/javascript", ".js")
    app = FastAPI(title="AsOfData dashboard", docs_url=None, redoc_url=None, openapi_url=None)
    for problem, status in ((LookupError, 404), (ValueError, 400), (ArchiveError, 500)):
        app.add_exception_handler(problem, _answer_with(status))
    # Refusing other names stops a web page elsewhere from pointing its own name at this server.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])

    @app.middleware("http")
    async def lock_down(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-cache"
        return response

    app.state.archives = {key: _reader(root, feed, cloud) for key, feed in feeds.items()}
    app.include_router(_routes(feeds, app.state.archives, gold))
    app.include_router(_tables_routes())
    app.mount("/", StaticFiles(directory=STATIC, html=True))
    return app


def main(argv: list[str] | None = None) -> int:
    """Serve the dashboard until stopped. Returns 1 if there is no archive to show."""
    parser = argparse.ArgumentParser(description="Show the archive as a sector dashboard on this PC.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--data-dir", type=Path, help="folder that holds the archive")
    source.add_argument("--hf-dataset", metavar="OWNER/NAME", help="Hugging Face dataset that holds the archive")
    parser.add_argument("--gold-dataset", metavar="OWNER/NAME", help="private Hugging Face dataset with our gold paper trading results")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args(argv)
    if args.hf_dataset and not is_dataset_name(args.hf_dataset):
        parser.error("--hf-dataset must look like OWNER/NAME")
    if args.gold_dataset and not is_dataset_name(args.gold_dataset):
        parser.error("--gold-dataset must look like OWNER/NAME")
    gold = GoldResults(args.gold_dataset, cache_folder(args.gold_dataset)) if args.gold_dataset else None
    try:
        if args.hf_dataset:
            print(f"Loading records from {args.hf_dataset}. The first time takes longest.")
            cloud = CloudCopy(args.hf_dataset, cache_folder(args.hf_dataset))
            app = create_app(cloud.folder, cloud=cloud, gold=gold)
        else:
            app = create_app(args.data_dir, gold=gold)
    except ArchiveError as e:
        print(e, file=sys.stderr)
        return 1
    print(f"Open http://{HOST}:{args.port} (Ctrl+C to stop)")
    uvicorn.run(app, host=HOST, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
