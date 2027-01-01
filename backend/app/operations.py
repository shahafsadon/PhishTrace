"""Request correlation, operational logs and a single public error format."""

import json
import logging
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from starlette.exceptions import HTTPException
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from .detection import ScanError

logger = logging.getLogger("phishtrace")
logger.setLevel(logging.INFO)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())

LOG_METHODS = {"GET", "POST", "HEAD", "OPTIONS", "PUT", "DELETE", "PATCH"}
CODES = {
    400: "bad_request", 404: "not_found", 405: "method_not_allowed",
    413: "upload_too_large", 415: "unsupported_media_type", 422: "invalid_input",
    500: "internal_error", 503: "database_unavailable",
}


def error(request: Request, status: int, message: str) -> JSONResponse:
    return JSONResponse({
        "code": CODES.get(status, "request_error"),
        "message": message,
        "request_id": str(request.state.request_id),
    }, status_code=status)


def install_operations(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return error(request, exc.status_code, exc.detail)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Validation details can echo query strings and user input.
        return error(request, 422, "Check the scan ID, classification and pagination parameters.")

    @app.exception_handler(ScanError)
    async def invalid_email(request: Request, exc: ScanError) -> JSONResponse:
        return error(request, 422, str(exc))

    @app.middleware("http")
    async def log_request(request: Request, call_next: RequestResponseEndpoint) -> Response:
        start = perf_counter()
        # One server-generated ID joins the HTTP response, audit row and log stream.
        request.state.request_id = uuid4()
        try:
            response = await call_next(request)
        except (OperationalError, InterfaceError, PoolTimeout, TimeoutError):
            response = error(request, 503, "Database temporarily unavailable.")
        except Exception:
            response = error(request, 500, "Unexpected server error.")

        status = response.status_code
        request_id = str(request.state.request_id)
        response.headers["X-Request-ID"] = request_id
        if status in (200, 206, 304) and request.url.path.startswith("/assets/"):
            # Vite fingerprints every file in the assets directory.
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers.setdefault("Cache-Control", "no-store")
        level = logging.ERROR if status >= 500 else logging.WARNING if status >= 400 else logging.INFO
        # Whitelist operational fields. Never include raw paths, filenames or exception text.
        logger.log(level, json.dumps({
            "timestamp": datetime.now(UTC).isoformat(),
            "level": logging.getLevelName(level),
            "event": CODES.get(status, getattr(request.state, "event", "request_completed")),
            "route": getattr(request.scope.get("route"), "path", "unmatched"),
            "method": request.method if request.method in LOG_METHODS else "OTHER",
            "request_id": request_id,
            "scan_id": getattr(request.state, "scan_id", None),
            "status": status,
            "duration_ms": round((perf_counter() - start) * 1000, 2),
            **getattr(request.state, "cache_log", {}),
        }))
        return response
