"""PhishTrace REST API. Detection and SQL run in FastAPI's synchronous worker pool."""

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from ipaddress import ip_address
from time import perf_counter
from typing import Annotated, get_args
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, defer

from .cache import StatsCache
from .database import ROOT, Action, Scan, database_url, make_engine
from .detection import analyze
from .detection.models import ENGINE_VERSION
from .detection.scoring import CAPS, MAX_SCORE
from .detection.rules import ARCHIVES, EXECUTABLE, MACROS, PHRASES
from .operations import install_operations
from .schemas import (
    ActionRecord, ErrorResponse, Page, Pagination, Risk, ScanQuery, ScanReport,
    ScanStats, ScanSummary, StoredFinding,
)
from .uploads import ScanUpload, read_upload

READINESS_SECONDS = 4
router = APIRouter(
    prefix="/api/v1",
    responses={status: {"model": ErrorResponse} for status in (400, 404, 413, 415, 422, 500, 503)},
)


EXTENSION_RULES = {"EXECUTABLE": EXECUTABLE, "MACROS": MACROS, "ARCHIVE": ARCHIVES}


def preview_evidence(rule_id: str, value: str) -> str | None:
    """Default to withholding evidence, including any new engine rule."""
    if rule_id in {"CREDENTIALS", "URGENCY", "PAYMENT", "THREAT"} and PHRASES[rule_id].fullmatch(value):
        return value
    if rule_id in EXTENSION_RULES:
        for suffix in EXTENSION_RULES[rule_id]:
            if value == f"File extension [.]{suffix}":
                return value
    if rule_id == "IP_LINK":
        try:
            address = ip_address(value.replace("[.]", "."))
        except ValueError:
            return None
        return f"IPv{address.version} literal"
    return None


def assess(raw: bytes) -> tuple[Scan, list[str | None]]:
    """Separate the response preview from the persisted record before opening a session."""
    started = perf_counter()
    report = analyze(raw)
    duration_ms = round((perf_counter() - started) * 1000)
    findings = [StoredFinding.model_validate(item).model_dump() for item in report.findings]
    preview = [preview_evidence(item.rule_id, item.evidence) for item in report.findings]
    scan = Scan(
        score=report.score, classification=report.classification, summary=report.summary,
        engine_version=report.engine_version, duration_ms=duration_ms,
        findings=findings, limitations=list(report.limitations),
    )
    return scan, preview


def public_report(scan: Scan) -> ScanReport:
    """Explain known limits using awarded points, without rescoring stored reports."""
    report = ScanReport.model_validate(scan)
    if report.engine_version != ENGINE_VERSION:
        return report
    totals: dict[str, int] = {}
    for item in report.findings:
        totals[item.category] = totals.get(item.category, 0) + item.points
    for item in report.findings:
        if item.points:
            continue
        cap = CAPS.get(item.category)
        if cap is not None and totals[item.category] == cap:
            item.scoring_note = f"Other findings reached the {cap}-point {item.category} limit."
        elif item.category == "Context" and report.score == MAX_SCORE:
            item.scoring_note = f"The overall score already reached its {MAX_SCORE}-point limit."
    return report


@router.post("/scans", status_code=201, openapi_extra={
    "requestBody": {
        "required": True,
        "content": {"multipart/form-data": {"schema": ScanUpload.model_json_schema()}},
    }
})
async def create_scan(request: Request, raw: Annotated[bytes, Depends(read_upload)]) -> ScanReport:
    result = await run_in_threadpool(save_scan, request, raw)
    # The transaction has committed. Cache failure must never undo a successful upload.
    if not await request.app.state.cache.invalidate():
        request.state.cache_log = {"cache_invalidation": "unavailable"}
    return result


def save_scan(request: Request, raw: bytes) -> ScanReport:
    """Analyze one email and atomically save the report and creation event."""
    scan, preview = assess(raw)
    with Session(request.app.state.engine) as session, session.begin():
        session.add(scan)
        # Allocate the scan ID now, but commit only if its audit event also succeeds.
        session.flush()
        session.add(Action(scan_id=scan.id, event="scan_created", request_id=request.state.request_id))
        result = public_report(scan)
    for finding, evidence in zip(result.findings, preview, strict=True):
        finding.evidence = evidence
    request.state.scan_id = str(result.id)
    request.state.event = "scan_created"
    return result


def history(engine: Engine, query: Pagination, model: type[Scan] | type[Action]) -> dict[str, object]:
    """Use a UUID tie-breaker when records share a timestamp."""
    statement = select(model)
    if isinstance(query, ScanQuery):
        statement = statement.options(defer(Scan.findings), defer(Scan.limitations))
        if query.classification:
            statement = statement.where(Scan.classification == query.classification)
        if query.scan_id:
            # A UUID range keeps the primary-key index usable for prefix searches.
            lower = UUID(hex=query.scan_id.ljust(32, "0"))
            upper = UUID(hex=query.scan_id.ljust(32, "f"))
            statement = statement.where(Scan.id.between(lower, upper))
    # Keep total and items on one snapshot when another instance inserts a row.
    with Session(engine.execution_options(isolation_level="REPEATABLE READ")) as session:
        total = session.scalar(statement.with_only_columns(func.count(), maintain_column_froms=True))
        rows = session.scalars(
            statement.order_by(model.created_at.desc(), model.id.desc())
            .offset((query.page - 1) * query.page_size).limit(query.page_size)
        ).all()
    return {"items": rows, "page": query.page, "page_size": query.page_size, "total": total}


@router.get("/stats")
async def stats(request: Request) -> ScanStats:
    cache: StatsCache = request.app.state.cache
    start = perf_counter()
    status, cached, token = await cache.lookup()
    request.state.cache_log = {
        "cache_status": status,
        "cache_lookup_ms": round((perf_counter() - start) * 1000, 3),
        "db_aggregations": 0,
    }
    if cached is not None:
        return cached
    result = await run_in_threadpool(aggregate_stats, request)
    if token and not await cache.publish(token, result):
        request.state.cache_log["cache_fill"] = "skipped"
    return result


def aggregate_stats(request: Request) -> ScanStats:
    """Aggregate the full history in one snapshot without reading report JSON."""
    bands = get_args(Risk)
    statement = select(
        func.count(Scan.id).label("total"),
        func.avg(Scan.duration_ms).label("average"),
        *(func.count().filter(Scan.classification == band).label(band) for band in bands),
    )
    with Session(request.app.state.engine) as session:
        row = session.execute(statement).mappings().one()
        request.state.cache_log["db_aggregations"] = 1
    return ScanStats(
        total=row["total"],
        counts={band: row[band] for band in bands},
        average_duration_ms=row["average"],
        engine_version=ENGINE_VERSION,
    )


@router.get("/scans")
def scans(request: Request, query: Annotated[ScanQuery, Query()]) -> Page[ScanSummary]:
    """List newest assessments first, optionally filtered by severity and scan ID prefix."""
    return Page[ScanSummary].model_validate(history(request.app.state.engine, query, Scan))


@router.get("/scans/{scan_id}")
def get_scan(request: Request, scan_id: UUID) -> ScanReport:
    """Retrieve a stored report and record a successful lookup."""
    request.state.scan_id = str(scan_id)
    with Session(request.app.state.engine) as session, session.begin():
        scan = session.get(Scan, scan_id)
        if scan is None:
            raise HTTPException(404, "Scan not found.")
        result = public_report(scan)
        session.add(Action(scan_id=scan_id, event="report_viewed", request_id=request.state.request_id))
    request.state.event = "report_viewed"
    return result


@router.get("/actions")
def actions(request: Request, query: Annotated[Pagination, Query()]) -> Page[ActionRecord]:
    """List creation and report lookup events, newest first."""
    return Page[ActionRecord].model_validate(history(request.app.state.engine, query, Action))


def check_database(engine: Engine) -> None:
    """Check access to both tables even on an empty database. Valkey is optional."""
    with engine.connect() as connection:
        connection.execute(text("SELECT scans.id, actions.id FROM scans, actions LIMIT 0"))


def create_app(engine: Engine | None = None) -> FastAPI:
    """Build an application with one shared connection pool and request-scoped sessions."""
    pool = engine if engine is not None else make_engine(database_url())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await app.state.cache.close()
            if engine is None:
                pool.dispose()

    docs = os.getenv("API_DOCS", "true").lower() == "true"
    app = FastAPI(
        title="PhishTrace", version="1.0", lifespan=lifespan,
        openapi_url="/openapi.json" if docs else None,
    )
    app.state.engine = pool
    app.state.cache = StatsCache()
    install_operations(app)
    app.include_router(router)

    @app.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "alive"}

    @app.get("/health/ready", responses={503: {"model": ErrorResponse}})
    async def ready() -> dict[str, str]:
        # The HTTP deadline also covers waiting for a pool slot or a stalled socket.
        try:
            async with asyncio.timeout(READINESS_SECONDS):
                await asyncio.to_thread(check_database, pool)
        except (SQLAlchemyError, TimeoutError):
            raise HTTPException(503, "Database temporarily unavailable.") from None
        return {"status": "ready", "engine_version": ENGINE_VERSION}

    static = ROOT / "static"
    if static.is_dir():
        # React uses URL fragments. Only these paths belong to the UI.
        app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")

        @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
        @app.api_route("/index.html", methods=["GET", "HEAD"], include_in_schema=False)
        async def index() -> FileResponse:
            return FileResponse(static / "index.html", headers={"Cache-Control": "no-cache"})

        @app.api_route("/mark.svg", methods=["GET", "HEAD"], include_in_schema=False)
        async def logo() -> FileResponse:
            return FileResponse(static / "mark.svg", headers={"Cache-Control": "no-cache"})

    return app
