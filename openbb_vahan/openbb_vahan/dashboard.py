"""Sector dashboard: a web page on this PC that reads the collector's archive.

Run it with: python -m openbb_vahan.dashboard --data-dir PATH
"""

from __future__ import annotations

import argparse
import mimetypes
import sys
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from openbb_vahan.archive import ArchiveError
from openbb_vahan.client import IST
from openbb_vahan.insights import Archive

STATIC = Path(__file__).resolve().parent / "static"
HOST = "127.0.0.1"  # this PC only: there is no login
PORT = 7300


def _routes(archive: Archive) -> APIRouter:
    api = APIRouter(prefix="/api")

    @api.get("/runs")
    def runs() -> list[dict[str, Any]]:
        return archive.runs()

    @api.get("/overview")
    def overview(as_of: datetime | None = None) -> dict[str, Any]:
        return archive.overview(as_of or datetime.now(IST))

    @api.get("/company")
    def company(symbol: str, as_of: datetime | None = None) -> dict[str, Any]:
        return archive.company(symbol, as_of or datetime.now(IST))

    @api.get("/revisions")
    def revisions(symbol: str, month: str, as_of: datetime | None = None) -> list[dict[str, Any]]:
        return archive.revisions(symbol, month, as_of or datetime.now(IST))

    @api.get("/compare")
    def compare(start: datetime, end: datetime) -> dict[str, Any]:
        return archive.compare(start, end)

    @api.get("/breakdown")
    def breakdown(dimension: str, as_of: datetime | None = None) -> dict[str, Any]:
        return archive.breakdown(dimension, as_of or datetime.now(IST))

    @api.get("/verify")
    def verify(snapshot_id: str) -> dict[str, Any]:
        return archive.verify(snapshot_id)

    @api.get("/export.csv")
    def export(as_of: datetime | None = None) -> Response:
        when = as_of or datetime.now(IST)
        name = f"asofdata_{when:%Y%m%dT%H%M}.csv"
        return Response(archive.export(when), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    return api


def _answer_with(status: int) -> Callable[[Request, Exception], JSONResponse]:
    def handler(request: Request, error: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=status)

    return handler


def create_app(root: Path) -> FastAPI:
    """The dashboard for one archive folder."""
    # Windows can have .js registered as plain text, which browsers refuse to run.
    mimetypes.add_type("text/javascript", ".js")
    app = FastAPI(title="AsOfData sector dashboard", docs_url=None, redoc_url=None, openapi_url=None)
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

    app.include_router(_routes(Archive(root)))
    app.mount("/", StaticFiles(directory=STATIC, html=True))
    return app


def main(argv: list[str] | None = None) -> int:
    """Serve the dashboard until stopped. Returns 1 if there is no archive to show."""
    parser = argparse.ArgumentParser(description="Show the archive as a sector dashboard on this PC.")
    parser.add_argument("--data-dir", type=Path, required=True, help="folder that holds the archive")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args(argv)
    try:
        app = create_app(args.data_dir)
    except ArchiveError as e:
        print(e, file=sys.stderr)
        return 1
    print(f"Open http://{HOST}:{args.port} (Ctrl+C to stop)")
    uvicorn.run(app, host=HOST, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
