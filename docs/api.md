# Local API and PostgreSQL

Use PowerShell 7, Python 3.12 and Docker Desktop running Linux containers. Run commands from the repository root. In this development workflow PostgreSQL runs in containers and FastAPI runs in the local virtual environment. For the combined production build see the [Docker runbook](docker.md).

## Setup

```powershell
if (!(Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
if (!(Test-Path .env)) {
    .\.venv\Scripts\python.exe -c "import secrets; open('.env', 'x').write('POSTGRES_PASSWORD=' + secrets.token_hex(32) + '\n')"
}
docker compose --profile test up -d --wait db test-db
.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini check
.\.venv\Scripts\python.exe -m pytest -q
```

The ignored root `.env` holds a locally generated password. See `.env.example` for optional overrides. Environment variables take precedence. Do not replace this password for an existing initialized volume. Changing the file does not update the database user. Keep the password private and avoid sharing rendered Compose configuration.

- Development uses `127.0.0.1:55432`, database and user `phishtrace`, and named volume `phishtrace_pg_data`.
- Integration tests use `127.0.0.1:55433`, database and user `phishtrace_test`, and a separate in-memory service. Each test creates a unique schema, runs the real migration and removes only that schema. Tests fail if the test database is unavailable. Development is never a fallback.
- For development alone use `docker compose up -d --wait db`. To stop both services without deleting volumes use `docker compose --profile test stop db test-db`. The test service loses its ephemeral data on stop.
- Run migrations once before starting the API. A new application process does not create tables or reset existing data.

## Start the API

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --app-dir backend --host 127.0.0.1 --port 8000 --no-access-log
```

Leave this terminal running. Use Ctrl+C to stop the foreground server. Open [Swagger UI](http://127.0.0.1:8000/docs) or [OpenAPI JSON](http://127.0.0.1:8000/openapi.json). The server has no authentication. Keep it on localhost and use synthetic input.

## Manual checks in a second PowerShell terminal

```powershell
$base = 'http://127.0.0.1:8000'
Invoke-RestMethod "$base/health/live"
Invoke-RestMethod "$base/health/ready"
$file = Get-Item .\samples\synthetic\credentials.txt
$scan = Invoke-RestMethod -Method Post -Uri "$base/api/v1/scans" -Form @{file=$file} -ResponseHeadersVariable headers
$headers['X-Request-ID']
$scan | ConvertTo-Json -Depth 6
$id = $scan.id
Invoke-RestMethod "$base/api/v1/scans/$id"
(Invoke-RestMethod "$base/api/v1/scans?classification=High&page=1&page_size=10").items
(Invoke-RestMethod "$base/api/v1/actions?page=1&page_size=10").items
```

Expect 60 points and High with engine 1.1. To verify persistence, stop and start the API in the first terminal. Keep PostgreSQL running and repeat the detail request in the second terminal using the same ID.

## Contract

| Request | Success | Behavior |
|---|---|---|
| POST /api/v1/scans | 201 | One multipart field named `file`, ending in .txt or .eml. Returns a UUID and assessment. |
| GET /api/v1/stats | 200 | All-time scan count, severity totals, mean scan duration and current engine version. |
| GET /api/v1/scans | 200 | Paginated summaries. Optional `scan_id` prefix and case-sensitive `classification` of Low, Medium, High or Critical. |
| GET /api/v1/scans/{scan_id} | 200 | Stored findings, points, summary and limitations. Successful lookups add a view event. |
| GET /api/v1/actions | 200 | Paginated events with request and scan IDs. |
| GET /health/live | 200 | Process responsiveness, independent of PostgreSQL. |
| GET /health/ready | 200 or 503 | Checks database access to both tables with a four-second HTTP deadline. Returns `status` and `engine_version` when ready. |

The dashboard reads `total`, `counts`, `average_duration_ms` and `engine_version` from the stats endpoint. PostgreSQL aggregates all scans in a single query. Empty history returns zero for each classification and a null mean. The engine version identifies the running scanner, independent of earlier assessments.

Use `GET /api/v1/scans?scan_id=abcd&classification=High` to combine filters. A scan ID may be a full UUID or a prefix of 1 to 32 hexadecimal digits, case-insensitive, with optional standard UUID separators. Malformed values return 422. The query binds lower and upper UUID bounds so the primary key index remains usable. Filtering happens before the count and page selection. Searching creates no activity event.

For findings awarded zero points, `scoring_note` explains a known category limit or the overall score limit for a context finding. The API reads awarded points and the matching engine version’s limits. If the reason cannot be established, the note is null. No historical score is recalculated.

Both histories return `page`, `page_size`, `total` and `items`. Pages begin at 1 and default to 20 items, maximum 100. Results sort by UTC creation time descending with a UUID tie-breaker. The count and rows share one database snapshot per request. New inserts can shift offset-based pages between requests.

An assessment and its `scan_created` event commit together. A successful detail lookup appends `report_viewed`, including repeat requests. Listing scans or actions adds no event. Events record API activity, not authenticated user identity. A failed database write rolls back the transaction. There is no unsaved-success response.

Errors include `code`, `message` and `request_id`. Expect 400 for malformed multipart data, 404 for unknown scans, 413 for oversized requests, 415 for unsupported media or extensions, 422 for invalid message content or parameters, 500 for unexpected failures and 503 for connection outages or timeouts. Every response has an `X-Request-ID` header.

## Architecture and data handling

- The upload dependency counts bytes while receiving multipart chunks, including requests with no Content-Length. The file limit is 2 MiB and transport overhead has a 16 KiB allowance. Files remain in memory. See [engine limits](detection.md).
- FastAPI runs synchronous detection and SQLAlchemy work in worker threads. Stream ingestion and the readiness deadline are asynchronous. Each process owns a bounded connection pool. Each operation uses its own session, so instances can share the same PostgreSQL state.
- Relational columns support constraints, foreign keys, filtering and time-based indexes. JSONB preserves the variable list of findings and limitations as produced by that engine version. Historical scores are not recomputed. Scan duration measures analysis alone.
- Reports retain rule IDs, categories, titles, points and explanations. Only the immediate POST response can show evidence. It allows matched phrases from a fixed vocabulary, recognized file extensions and IP family labels such as `IPv6 literal`. Other evidence is null. The database receives no evidence values, and GET returns `evidence: null` for each finding. The standalone CLI retains its original evidence output. Raw mail, filenames, attachment content and addresses are excluded. Development history persists until explicitly removed. No automatic expiration is configured.
- JSON request logs contain UTC time, severity, event, method, route template, request ID, optional scan ID, HTTP status and request duration in milliseconds. Search for the response’s `X-Request-ID` in the `request_id` field. Logs exclude evidence and request bodies. Keep Uvicorn access logs disabled to avoid recording raw URLs.

## Future deployment considerations

Two EC2 instances behind an ALB can use the same RDS PostgreSQL writer. No session affinity or shared upload directory is required. Check `/health/ready` for routing and `/health/live` for process health. Run migrations once per release. With one worker per instance, allow up to 12 application connections (4 pooled plus 2 overflow per worker), with additional capacity for migrations and administration.

Compose is for local use. For deployment, supply `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER` and `POSTGRES_PASSWORD` through the runtime environment. Use a restricted application role, a separate migration role, managed secrets and verified TLS. Configure authentication, retention, load balancer timeouts and log forwarding before exposure. The integration suite checks independent application pools against a shared local database. AWS routing and failover remain untested.
