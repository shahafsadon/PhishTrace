# PhishTrace Docker runbook

## Start locally

Use PowerShell 7 from the repository root and a current Docker Desktop with Linux containers. No host Node.js or Python installation is needed. Preserve the password of an initialized volume. On first use only, create a random local password if the file is absent.

```powershell
if (!(Test-Path .env)) {
    $password = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
    Set-Content -Path .env -Value "POSTGRES_PASSWORD=$password" -Encoding ascii
    Remove-Variable password
}
docker compose config --quiet
docker compose up --build -d --wait
```

Open [the dashboard](http://127.0.0.1:8080). Use **New scan** with `samples/synthetic/combined.eml`. Expect 100 points and Critical. Reload the report to confirm evidence disappears while the assessment remains accessible. Each successful historical lookup adds an action.

## How it runs

The Node stage installs the lockfile with npm ci and builds the dashboard. The Linux AMD64 Python 3.12 stage runs Uvicorn as UID 10001. FastAPI serves the shell and logo with revalidation and Vite fingerprinted assets with immutable caching. React routes such as `/#history` use browser fragments. Missing assets and API routes return JSON errors. API responses use no-store.

Compose creates a project network. The local `db` service uses the existing `phishtrace_pg_data` volume. Once PostgreSQL is healthy, `migrate` runs Alembic upgrade head using the application image. Exit code 0 is expected. Only then does `app` start. Both application services use read-only filesystems. The test profile is separate and is unnecessary for normal startup. See [development and integration testing](api.md) for host servers and test service commands.

| Setting | Local Compose behavior |
|---|---|
| POSTGRES_PASSWORD | Required runtime password from the ignored .env or shell. Never pass it as a build argument. |
| APP_PORT | Host port 8080 by default. Container listens on 8000. |
| DB_PORT | Host PostgreSQL port 55432. Compose containers always use db on port 5432. |
| TEST_DB_PORT | Optional test service on host port 55433. |
| API_DOCS | Set true to enable /docs, /redoc and /openapi.json. Disabled in the image by default. |

All published ports bind to 127.0.0.1. Shell variables override .env. Avoid sharing rendered Compose configuration, environment dumps or raw container inspection output.

## Verify and operate

```powershell
$base = 'http://127.0.0.1:8080'
Invoke-RestMethod "$base/health/live"
Invoke-RestMethod "$base/health/ready"
Invoke-RestMethod "$base/api/v1/stats"
docker compose ps -a
docker compose logs --tail 50 app migrate
docker compose exec -T app python -m alembic -c alembic.ini current
docker compose exec -T app python -m alembic -c alembic.ini check
```

Readiness checks both database tables. Liveness checks the process. Find the response X-Request-ID in the JSON request logs on stderr. Uvicorn access logging is disabled. Stop or restart without deleting data.

```powershell
docker compose restart --no-deps app
docker compose stop app db
docker compose up --build -d --wait
```

Use the last command after code or configuration changes. Restart alone keeps the old image and environment. Uvicorn receives SIGTERM directly and has 20 seconds to finish requests inside the 30-second Compose stop window.

If startup fails, inspect `docker compose logs --tail 50 migrate db`. Check port conflicts and the original database password. Editing .env does not rotate an existing PostgreSQL password. After correcting configuration, rerun startup. To explicitly retry migrations with the database healthy and current image built, run `docker compose run --rm migrate`. Do not reset the volume.

## External PostgreSQL deployment

Deploy the same application image on both EC2 instances. The local Compose database and its volume stay local. The [AWS deployment](../infra/README.md) supplies DB_HOST (writer hostname), DB_PORT, DB_NAME and DB_USER. POSTGRES_PASSWORD_FILE points to a read-only runtime file populated from Secrets Manager. Psycopg accepts libpq environment settings PGSSLMODE=verify-full and PGSSLROOTCERT pointing to a trusted CA bundle mounted read-only. Local Compose explicitly disables database TLS on its development network.

Run `python -m alembic -c alembic.ini upgrade head` once per release with a migration role before rolling out replicas. Use a restricted runtime role. Each process has four pooled connections plus two overflow slots. Budget twelve connections for two single-process replicas plus administrative headroom. Route the ALB to port 8000 and check /health/ready. Configure HTTPS, network restrictions, authentication, retention and log forwarding before external exposure. No shared upload storage or sticky sessions are required.
