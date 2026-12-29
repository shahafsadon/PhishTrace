# PhishTrace

PhishTrace analyzes email files locally and explains which signals contributed to a risk score. The standalone CLI and FastAPI service share one offline detection engine. The API stores reduced reports and action history in PostgreSQL. A browser interface and monitored AWS deployment are planned.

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
