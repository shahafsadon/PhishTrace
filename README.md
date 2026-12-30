# PhishTrace

PhishTrace analyzes email files locally and explains which signals contributed to a risk score. The standalone CLI and FastAPI service share one offline detection engine. The API stores reduced reports and action history in PostgreSQL. The React dashboard shows live statistics, investigation reports and scan activity.

## AWS demonstration

Terraform deploys a digest-pinned image from private ECR to two EC2 instances across two Stockholm availability zones. Session Manager forwards localhost traffic to an internal ALB. Both replicas share a private, encrypted Single-AZ PostgreSQL instance over verified TLS. The database is a shared failure point. Use synthetic messages only.

1. Follow the [operator runbook](infra/README.md) for deployment, migration, access on port 9090 and cleanup.
2. Use the [CloudWatch guide](infra/monitoring.md) to check host health, request outcomes and logs by request or scan ID.
3. Review the [controlled application failover](docs/failover-test.md). The test measured 98.17% success across 545 probes, including 10 HTTP 502 responses during detection. After the test, we deployed a seventh alarm to detect bursts of ALB-generated 5XX responses.

## Run the packaged application

The [statistics cache and benchmark guide](docs/performance.md) covers optional local Valkey, a private ElastiCache node and measuring database work. Caching defaults to off.

With Docker Desktop running Linux containers, follow the [one-time environment setup](docs/docker.md) and run the following from the repository root.

```powershell
docker compose up --build -d --wait
```

Open [PhishTrace on port 8080](http://127.0.0.1:8080). FastAPI serves the production React build and API from one image. Compose starts local PostgreSQL, migrates once and waits for application readiness. See the [Docker runbook](docs/docker.md) for configuration, logs, shutdown and external PostgreSQL deployment.

## Run the dashboard with Vite

Start [PostgreSQL and FastAPI](docs/api.md) first. From the repository root in a second PowerShell window, use Node.js 24 and npm.

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

Open [PhishTrace](http://127.0.0.1:5173). Select a synthetic file from `samples/synthetic` and choose **Scan email**. Only the immediate view shows approved evidence. Refreshing or reopening the report loads the stored version and records a view event. Only the theme is saved in browser storage.

In **Scan History**, enter the full scan ID or its first few hexadecimal digits and press Enter. Search covers every page and combines with the severity filter. Use **Back to History** to return to the same results. In **Activity Log**, hover over a shortened ID to see the full UUID or use the copy button to copy it.

The sidebar checks database-backed API readiness every 30 seconds while the tab is visible. It shows the engine version from the most recent successful readiness check. See the [API guide](docs/api.md#contract) for search syntax, evidence retention and scoring limits.

Run `npm.cmd test`, `npm.cmd run lint` and `npm.cmd run build` inside `frontend`. The build checks strict TypeScript and writes static assets to `frontend/dist`. Vite proxies relative `/api` and `/health` requests to the local API during development. Set `API_PROXY_TARGET` to override the development target. The packaged API serves the built assets at the site root.

## Run the local API

Follow the [PowerShell setup and API guide](docs/api.md) for the local PostgreSQL services, Alembic migrations and HTTP examples. After startup, explore [interactive API documentation](http://127.0.0.1:8000/docs).

## Standalone CLI on Windows

Use Python 3.12. From the repository root in PowerShell, create an isolated environment and install the CLI dependencies.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-cli.txt
```

No web server, database, Docker daemon or cloud credentials are required for CLI scans.

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m app.cli ..\samples\synthetic\business.txt
..\.venv\Scripts\python.exe -m app.cli ..\samples\synthetic\credentials.txt
..\.venv\Scripts\python.exe -m app.cli ..\samples\synthetic\combined.eml
```

On Linux or macOS, use `.venv/bin/python` from the project root and `../.venv/bin/python` from `backend`.

## Reading a result

The CLI accepts a `.txt` or `.eml` file up to 2 MiB. It prints a heuristic score, classification, supporting evidence, awarded points and analysis limitations. A successful scan exits with code 0 at every risk level. Invalid or unreadable input exits with code 2.

For example, `credentials.txt` scores 60. The credential request and numeric link add 20 points each. A different reply domain adds 10. The account threat and urgency appear with zero wording points because that category is full. A separate 10-point finding explains why the combination of a credential request, an account threat and an IP link in the same body deserves closer review.

The score is a triage aid. A low result cannot establish that a message is safe. See the [detection guide](docs/detection.md) for weights, limits and known failure modes.

## Explore the code

Start with [the engine](backend/app/detection/engine.py). Its public function accepts raw bytes and returns a structured report. The [CLI](backend/app/cli.py) handles file input and terminal output. [Synthetic examples](samples/synthetic/) and [automated tests](backend/tests/) cover ordinary messages, suspicious indicators and unsupported inputs.

## Privacy

The scanner uses a bundled domain suffix list. It never opens destinations, loads remote images or executes attachments. The CLI does not save reports, but its terminal output can contain domain evidence. The immediate API response can show limited evidence. Stored reports and application logs exclude evidence values. See the [API privacy rules](docs/api.md#architecture-and-data-handling). Keep private email, credentials, generated output and local settings outside version control. Use only synthetic examples for shared demonstrations.
