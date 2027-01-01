"""Short in-process comparison against local test PostgreSQL and Valkey."""

import json
import logging
import os
from statistics import mean, quantiles
from time import perf_counter
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from app.database import database_url
from app.main import create_app
from app.operations import logger

REQUESTS = 100
ROWS = 10_000


class Measurements(logging.Handler):
    def __init__(self):
        super().__init__()
        self.events = []

    def emit(self, record):
        self.events.append(json.loads(record.getMessage()))


def measure(engine, enabled, logs):
    os.environ["CACHE_HOST"] = "127.0.0.1" if enabled else ""
    os.environ["CACHE_PORT"] = os.getenv("TEST_CACHE_PORT", "56379")
    os.environ["CACHE_TTL"] = "30"
    app = create_app(engine)
    app.state.cache.key = "benchmark:" + uuid4().hex
    with TestClient(app) as client:
        for _ in range(5):
            response = client.get("/api/v1/stats")
            response.raise_for_status()
            if response.json()["total"] != ROWS:
                raise RuntimeError("Unexpected benchmark dataset")
        # Exclude pool setup and the initial cache fill from both measurement windows.
        logs.events.clear()
        latencies = []
        errors = 0
        start = perf_counter()
        for _ in range(REQUESTS):
            before = perf_counter()
            response = client.get("/api/v1/stats")
            latencies.append((perf_counter() - before) * 1000)
            if response.status_code != 200 or response.json()["total"] != ROWS:
                errors += 1
        elapsed = perf_counter() - start
    hits = sum(e.get("cache_status") == "hit" for e in logs.events)
    queries = sum(e.get("db_aggregations", 0) for e in logs.events)
    print(f"{'warm' if enabled else 'off ':4}  avg {mean(latencies):.2f} ms  "
          f"p95 {quantiles(latencies, n=100, method='inclusive')[94]:.2f} ms  "
          f"{REQUESTS / elapsed:.1f} req/s  errors {errors / REQUESTS:.1%}  "
          f"aggregations {queries}  hit rate {hits / REQUESTS:.1%}")
    if errors or len(logs.events) != REQUESTS or (enabled and not hits):
        raise RuntimeError("Invalid comparison. Check the test database and local Valkey.")


if __name__ == "__main__":
    # One connection owns the temporary table. No permanent schema is visible.
    engine = create_engine(database_url(test=True), poolclass=StaticPool, pool_pre_ping=True,
                           connect_args={"options": "-c search_path=pg_temp"})
    logs = Measurements()
    logger.handlers = [logs]
    try:
        with engine.begin() as connection:
            if connection.scalar(text("SELECT current_database()")) != "phishtrace_test":
                raise RuntimeError("Expected the isolated test database")
            connection.execute(text("""
                CREATE TEMP TABLE scans AS
                SELECT gen_random_uuid() AS id, i % 100 AS duration_ms,
                       (ARRAY['Low','Medium','High','Critical'])[1 + i % 4] AS classification
                FROM generate_series(1, :rows) AS i
            """), {"rows": ROWS})
        for enabled in (False, True):
            measure(engine, enabled, logs)
    finally:
        engine.dispose()
