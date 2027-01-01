# PhishTrace

PhishTrace analyzes suspicious email offline and explains the evidence behind a 0–100 risk score. The CLI and web dashboard share one Python engine. On AWS, you can follow a scan from the browser through the load balancer to the application replica that handled it.

![PhishTrace overview with risk distribution, email upload and recent synthetic scans](docs/screenshots/overview.webp)

[Quick start](#quick-start) · [Architecture](#architecture) · [Results](#engineering-results) · [Screenshots](#screenshot-gallery) · [Live demo](#live-demonstration) · [Code map](#code-navigation) · [Tests](#testing-and-validation) · [Cleanup](#cleanup)

## What a scan tells you

- **Detection.** Upload a `.txt` or `.eml` file up to 2 MiB. The scanner checks sender impersonation, suspicious links, wording and attachment names without visiting URLs or executing files.
- **Scoring.** Each rule scores once. Sender, links, wording and attachments contribute up to 30, 25, 20 and 25 points respectively. A credential request, account threat and numeric link in the same body can add up to 10 context points within the overall cap. Findings remain visible even when they add zero.
- **Interpretation.** Low 0–19, Medium 20–49, High 50–74 and Critical 75–100 are [heuristic bands](docs/detection.md). A low score cannot establish safety.
- **Investigation.** Search saved assessments by scan ID or severity. A request ID links each creation or report view to a structured log entry. Only the initial response can display sanitized evidence previews.

## Quick start

Use **PowerShell 7.4+** from the repository root (the directory containing `compose.yaml`). Choose either path. All examples use [synthetic mail](samples/synthetic/). Keep the examples local unless you intend to create records in AWS.

### Offline CLI

Requires Python 3.12 with the Windows Python launcher. No database, Docker or AWS account is needed.

```powershell
if (!(Test-Path .venv)) { py -3.12 -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-cli.txt
Push-Location backend
..\.venv\Scripts\python.exe -m app.cli ..\samples\synthetic\business.txt
..\.venv\Scripts\python.exe -m app.cli ..\samples\synthetic\credentials.txt
Pop-Location
```

Expect **0/100 Low** and **60/100 High**. The second report awards 10 for a different reply domain, 20 for an IP link, 20 for a credential request and 10 for the combination of credentials, an account threat and an IP link in one body. Urgency and the threat remain visible after the wording cap is reached. [Scoring policy and examples](docs/detection.md)

### Local dashboard

Use Docker Desktop with Linux containers and current Compose v2. The build includes React, FastAPI and the migration command. Preserve an existing `.env` and its database password.

```powershell
if (!(Test-Path .env)) {
    $password = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
    Set-Content .env "POSTGRES_PASSWORD=$password" -Encoding ascii
    Remove-Variable password
}
docker compose config --quiet
docker compose up --build -d --wait
Invoke-RestMethod http://127.0.0.1:8080/health/ready
Start-Process http://127.0.0.1:8080
```

Expect `ready` and engine `1.1`. The one-shot migration container exits successfully. The app and PostgreSQL stay running in the background. [Docker configuration and troubleshooting](docs/docker.md)

<details>
<summary>Develop with FastAPI and Vite instead</summary>

Use the same local `.env`, Python 3.12 virtual environment and Node.js 24. Run each block from the root in its own terminal and leave both servers open. Use only the local database for development.

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
docker compose up -d --wait db
.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --app-dir backend --host 127.0.0.1 --port 8000 --no-access-log
```

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

Open [Vite on 5173](http://127.0.0.1:5173) or [local API docs](http://127.0.0.1:8000/docs). Vite proxies `/api` and `/health` to FastAPI. [API contract](docs/api.md#contract)

</details>

## Architecture

In Stockholm (`eu-north-1`), a Session Manager tunnel uses one online EC2 instance to reach the internal load balancer. The ALB can select **either** replica, regardless of which host carries the tunnel. Solid arrows show the request and data paths. Dotted arrows show image delivery, secret retrieval and telemetry.

```mermaid
flowchart TB
    Browser["Browser · localhost:9090"] --> SSM["SSM forwarding via either app host"]
    SSM --> ALB["Internal ALB · HTTP 80"]
    subgraph Fleet["Auto Scaling group · 2 instances"]
        A["EC2 · zone A<br/>React + FastAPI"]
        B["EC2 · zone B<br/>React + FastAPI"]
    end
    ALB -->|8000| A
    ALB -->|8000| B
    A --> DB[("Private RDS PostgreSQL 17<br/>Single-AZ")]
    B --> DB
    A --> Cache[("Private ElastiCache for Valkey<br/>One node · shared statistics")]
    B --> Cache
    ECR["Private ECR · pinned image"] -.-> Fleet
    Secrets["Secrets Manager"] -.-> Fleet
    Fleet -.-> CW["CloudWatch<br/>Metrics, logs and alarms"]
    ALB -.-> CW
    DB -.-> CW
    Cache -.-> CW
```

**Security and availability.** Security groups limit application traffic to the ALB and database and cache connections to application hosts. PostgreSQL and Valkey use TLS and encrypted storage. The ALB checks `/health/ready` against PostgreSQL. The ASG uses EC2 health so a shared database outage does not trigger host replacement. [Deployment and recovery runbook](infra/README.md)

| Technology | Role |
|---|---|
| Python, standard email parser, tldextract | Parse text, MIME and HTML, compare registrable domains using a bundled suffix list and score independent signals. |
| React, TypeScript, Vite | Upload files and display investigations, history, activity and risk distribution. FastAPI serves the compiled assets. |
| FastAPI, SQLAlchemy, psycopg, Alembic | Validate uploads, commit scans and actions atomically, migrate the schema and expose health endpoints. |
| Docker, ECR, EC2, systemd | Run the same immutable Linux AMD64 release on two `t3.small` hosts in separate zones. |
| RDS and optional Valkey | PostgreSQL is authoritative. Only aggregate statistics use the shared 30-second cache. |
| Terraform, IAM, Systems Manager, CloudWatch | Provision the network and fleet, limit access, forward private traffic and investigate requests. |

### Repository layout

[backend](backend/) holds the API, scanner, tests and migrations. [frontend](frontend/) holds the UI and browser component tests. [infra](infra/) contains two independently managed Terraform roots and [operator scripts](infra/scripts/). [docs](docs/) contains the decision rules, procedures and measurements.

## Engineering results

| Check | Recorded result | Scope |
|---|---|---|
| [Automated tests](#testing-and-validation) | **150 passed** | 135 backend, 12 frontend and 3 mocked Terraform plans |
| [AWS deployment](docs/verification.md) | Two healthy replicas in two AZs, 23 dashboard widgets and 7 alarms | Previously verified with Valkey enabled |
| [Application stop](docs/failover-test.md#client-measurements) | **535/545** statistics probes succeeded (98.17%), including **271/271** with one healthy target | Ten ALB 502s during detection. A timer restored the service on the same host. |
| [Later rolling deployment](docs/performance.md#live-aws-validation) | **795/799** readiness probes succeeded (99.50%) | Four isolated ALB 502s. The precise cause remains unknown. |
| [Local benchmark](docs/performance.md#local-benchmark-on-10000-synthetic-records) | Mean **14.25 ms** uncached and **5.10 ms** warm | FastAPI TestClient, 10,000 synthetic rows, 100 requests per mode |
| [AWS statistics reads](docs/performance.md#statistics-requests-on-three-existing-scans) | Mean application time **8.47 ms** for 5 misses and **1.75 ms** for 25 hits | Three stored scans. Client means including SSM and network were 119.76 and 109.21 ms respectively. |

Availability reflects the sampled windows only. Both AWS timing groups used caching. This small comparison provides no uncached AWS baseline.

## Screenshot gallery

<details>
<summary>Application walkthrough · findings, history and activity</summary>

![Critical investigation showing contributing and capped findings](docs/screenshots/investigation-report.webp)

The combined sample reaches 100/100. A capped finding still explains a signal without adding points.

![Scan history with severity filters and ID search](docs/screenshots/scan-history.webp)

Use a scan ID prefix or severity to find a saved assessment and reopen it.

![Scan creation and report views with separate request IDs](docs/screenshots/activity-log.webp)

Creation and viewing share a scan ID. Each operation has its own request ID.

</details>

<details>
<summary>AWS infrastructure · two zones and healthy targets</summary>

![Two running EC2 instances passing status checks in different zones](docs/screenshots/ec2-instances.webp)

Both `t3.small` hosts pass EC2 status checks in separate Availability Zones.

![Two healthy application targets registered on port 8000](docs/screenshots/alb-targets.webp)

The internal ALB independently checks database-backed readiness on each target.

</details>

<details>
<summary>CloudWatch monitoring · EC2, ALB and RDS</summary>

![EC2 status check failures and CPU utilization by instance](docs/screenshots/cloudwatch-ec2.webp)

Both hosts show zero failed status checks in this window. CPU is plotted separately for each host.

![Routed requests, healthy targets, latency and HTTP response classes](docs/screenshots/cloudwatch-alb.webp)

Compare request volume and p95 latency with target responses. The separate ALB error panel has no samples in this window.

![PostgreSQL CPU, connection count, free storage and freeable memory](docs/screenshots/cloudwatch-rds.webp)

Database connections and remaining capacity help distinguish database pressure from application load.

</details>

<details>
<summary>Log investigation and shared caching · Valkey and Logs Insights</summary>

![Valkey key hits, misses and read command latency](docs/screenshots/cloudwatch-valkey.webp)

Native Valkey metrics count key operations. Read latency is in microseconds. One HTTP request may perform multiple operations.

![Statistics requests showing cache status and database aggregations on two replicas](docs/screenshots/logs-insights.webp)

A miss required one database aggregation. Hits on both replicas required none. **Replica A** and **Replica B** replace private hostnames. These 20 displayed log records are separate from the 30-request AWS timing comparison.

</details>

<details>
<summary>Application failover and recovery · historical exercise</summary>

![ALB healthy targets moving from two to one and back to two with a burst of ALB errors](docs/screenshots/failover.webp)

The ALB continued routing traffic while one service was down. The chart uses a clock two hours ahead of the [UTC event timeline](docs/failover-test.md#event-timeline). The host stayed running throughout.

</details>

## Live demonstration

Start each **PowerShell 7.4+** window at the repository root. **8080 is local. 9090 is AWS.** Use only synthetic mail. Cloud reads can incur logging and query charges. Opening a saved report records a view.

| Demonstrate | Instructions | Command or action | Expected observation |
|---|---|---|---|
| Local stack | [Docker](#local-dashboard) | Create `.env` if missing, then `docker compose up --build -d --wait` | Dashboard on 8080 and database ready |
| Offline verdicts | [CLI](#offline-cli) | Analyze `business.txt` and `credentials.txt` | Low 0 and High 60 |
| Upload and scoring | [Walkthrough](#explain-a-scan-and-verify-persistence) | Upload `combined.eml` once | Critical 100, including capped findings |
| History and actions | [Persistence](#explain-a-scan-and-verify-persistence) | Reopen the scan, filter by ID and check Activity Log | One scan, two events with distinct request IDs |
| Health and API | [Local requests](#explain-a-scan-and-verify-persistence) | Read `/health/live`, `/health/ready` and `/api/v1/stats` | `alive`, `ready` and a scan total |
| Regression suite | [Test setup](#testing-and-validation) | Run pytest, npm checks and Terraform tests | 135 backend, 12 UI and 3 mock plans |
| Local performance | [Benchmark](#local-performance-and-fallback) | Run `backend/benchmark.py` against test services | Compare means, p95 and aggregation counts |
| PostgreSQL fallback | [Isolated test](#local-performance-and-fallback) | Run `test_unavailable_cache` locally | Readiness works and a database query supplies stats |
| Required live deployment | [Live steps](#deploy-live-with-terraform) | Review and apply staged plans, publish, initialize and verify | Two healthy targets, then shared caching with step 5a |
| Private access | [SSM](#reach-the-private-deployment) | Start `-Mode Dashboard` in terminal B | Internal ALB reachable on 9090 |
| Host and target health | [AWS checks](#reach-the-private-deployment) | Run `-Mode Check` in B, inspect EC2 and ALB in A | Two zones, both hosts and both targets healthy |
| Controlled traffic | [Read-only burst](#trace-traffic-in-cloudwatch) | Send 12 statistics GETs | HTTP 200 and unique request IDs |
| Monitoring | [Dashboard](#trace-traffic-in-cloudwatch) | Compare host, ALB and RDS charts with alarm history | Routed requests, status classes and seven alarm states |
| Request correlation | [Logs Insights](#investigate-a-request) | Filter by one full `X-Request-ID` | Matching route, result, duration and log stream |
| Load distribution | [Stream counts](#investigate-a-request) | Group repeated reads by `@logStream` | Both hosts should appear over enough requests |
| Shared cache and TTL | [Cache reads](#verify-shared-caching) | Wait 32 seconds before each batch | One aggregation on a miss, zero on warm hits |
| Cache invalidation | [Synthetic write](#verify-shared-caching) | Warm the cache and submit one file | New total on the next read, then a hit |
| Failure and recovery | [Historical evidence](#review-failover) | Compare the health dip and ALB errors | Two targets → one → two after timer recovery |
| Complete teardown | [Destructive steps](infra/README.md#6-retire-the-deployment) | Retire fleet, empty ECR, remove registry and foundation | Both states empty and AWS inventories independently checked |

### Explain a scan and verify persistence

**Local write.** Run the two CLI examples and start the local dashboard above. In [the local UI](http://127.0.0.1:8080), choose **New scan → browse**, select `samples/synthetic/combined.eml` and click **Scan email**.

1. Expect **100/100 Critical**. Show the lookalike sender, misleading link, credential request and disguised executable. The executable uses all 25 attachment points, so the double extension adds zero.
2. Copy the scan ID. Reload the report. The assessment remains, but the immediate evidence preview is gone. In **Scan History**, search the first eight hexadecimal digits and filter by **Critical**.
3. Open **Activity Log**. Compare **Scan created** and **Report viewed** for the same scan. Each has its own request ID. The CLI never writes history.

To verify persistence independently of the browser, paste the copied UUID in the local PowerShell window. The same row should appear in the API response and the linked action list. These list requests do not record report views.

```powershell
Invoke-RestMethod http://127.0.0.1:8080/health/live
Invoke-RestMethod http://127.0.0.1:8080/health/ready
Invoke-RestMethod http://127.0.0.1:8080/api/v1/stats
$id = [guid](Read-Host 'Paste the scan ID')
(Invoke-RestMethod "http://127.0.0.1:8080/api/v1/scans?scan_id=$id").items
(Invoke-RestMethod 'http://127.0.0.1:8080/api/v1/actions?page_size=100').items |
    Where-Object scan_id -eq $id.ToString() | Select-Object event,request_id
```

### Deploy live with Terraform

**Required, billable and state-changing.** Start with a verified empty project or only the ten RDS foundation resources prepared in advance. An existing fleet is useful for a walkthrough, but the assignment requires provisioning during the demo. Never reset variables on a running stack.

1. Follow the [inventory and preflight](infra/README.md#deployment-inventory). Use terminal A for reviewed plans and terminal B for long-running tunnels.
2. [Provision the network and registry](infra/README.md#2-create-postgresql-extend-networking-and-create-the-registry), then [publish the image and deploy the fleet](infra/README.md#3-publish-and-plan-compute). Review each saved plan before applying it.
3. [Initialize PostgreSQL](infra/README.md#4-initialize-postgresql-once-per-release) through SSM as soon as one host is online. Readiness depends on the schema and runtime secret.
4. Verify both targets and monitoring below. For the ElastiCache bonus, [prepare Valkey and activate clients](infra/README.md#5a-prepare-and-activate-valkey) one host at a time. Recheck health and cache logs before proceeding to the next host.
5. Capture sanitized evidence before [cleanup](#cleanup). Full teardown permanently removes the database.

### Reach the private deployment

**Existing fleet or completed initialization.** Use the [AWS prerequisites and preflight](infra/README.md#read-only-validation) in each terminal. Keep account information, host IDs and endpoint output off public screens.

**Terminal B · leave open.** Check both targets and start forwarding. If the project tunnel on 9090 already works, reuse it and run Check in A. To reconnect, close the disconnected session, confirm the port is free and repeat the Dashboard command. During degradation omit `-Zone` to select any healthy SSM host. The two-host Check can time out while degraded.

```powershell
.\infra\scripts\Access-PhishTrace.ps1 -Mode Check
.\infra\scripts\Access-PhishTrace.ps1 -Mode Dashboard -Zone eu-north-1b -LocalPort 9090
```

<details>
<summary>Terminal A · verify EC2, ALB, RDS and both health endpoints</summary>

Expect two InService, Healthy instances in different zones, EC2 system and instance checks `ok`, two healthy targets, available RDS, `alive` and `ready`. Readiness checks access to both database tables. An EC2 health check cannot tell whether the application is serving requests.

```powershell
$base = 'http://127.0.0.1:9090'
$group = 'phishtrace-demo'
$deployment = terraform -chdir=infra/application output -json deployment | ConvertFrom-Json
$nodes = (aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names $group --output json | ConvertFrom-Json).AutoScalingGroups[0].Instances
$nodes | Select-Object InstanceId,AvailabilityZone,LifecycleState,HealthStatus
aws ec2 describe-instance-status --instance-ids $nodes.InstanceId --query 'InstanceStatuses[].[InstanceId,SystemStatus.Status,InstanceStatus.Status]'
aws elbv2 describe-target-health --target-group-arn $deployment.target_group --query 'TargetHealthDescriptions[].[Target.Id,TargetHealth.State]'
aws rds describe-db-instances --db-instance-identifier phishtrace-demo-postgres --query 'DBInstances[0].DBInstanceStatus'
Invoke-RestMethod "$base/health/live"
Invoke-RestMethod "$base/health/ready"
Start-Process $base
```

</details>

### Trace traffic in CloudWatch

Keep B open. In A, use `$base` and `$nodes` from [the host checks](#reach-the-private-deployment) to generate a small **read-only** burst through the ALB. These requests do not create scans or activity events. Opening an individual report would create a view event.

```powershell
1..12 | ForEach-Object {
    $r = Invoke-WebRequest "$base/api/v1/stats" -TimeoutSec 7 -SkipHttpErrorCheck
    [pscustomobject]@{ Status = $r.StatusCode; RequestId = $r.Headers['X-Request-ID'] -join '' }
    Start-Sleep -Milliseconds 300
}
aws ec2 describe-instances --instance-ids $nodes.InstanceId --query 'Reservations[].Instances[].[InstanceId,PrivateDnsName,Placement.AvailabilityZone]'
aws cloudwatch describe-alarms --alarm-name-prefix phishtrace-demo- --query 'MetricAlarms[].[AlarmName,StateValue]'
aws cloudwatch describe-alarm-history --alarm-name phishtrace-demo-reduced-capacity --history-item-type StateUpdate --max-items 5 --query 'AlarmHistoryItems[].[Timestamp,HistorySummary]'
```

<details>
<summary>Read the dashboard and investigate alarm transitions</summary>

Open **CloudWatch → Dashboards → phishtrace-demo-operations** in Stockholm. Select the last 30 minutes and refresh. Allow several minutes for publication and alarm evaluation. A missing sample is distinct from zero. [Dashboard guide and seven alarm thresholds](infra/monitoring.md)

| Question | Widgets to compare | What to look for |
|---|---|---|
| Are both machines working? | EC2 Status Check Failures (0 or 1), CPU Utilization (%), CPU Credit Balance (credits) | Two host series. Basic CPU and credit samples span five minutes. A small burst may barely move CPU. |
| Is traffic arriving? | Requests routed per minute, Registered target health (hosts) | RequestCount sums routed requests. Normal healthy minimum is two. ALB health checks do not count as client traffic. |
| Where did failures originate? | Target responses per minute, ALB-generated errors per minute, Target response time (seconds) | Compare target status classes with balancer errors and average versus p95 latency. A balancer error can precede any application log. |
| Is the database under pressure? | Database connections, Database CPU (%), Free storage (bytes), Freeable memory (bytes) | Look for sustained changes. Connection pooling and cache hits can keep connection counts flat. |
| What needs investigation? | PhishTrace • Alarm status, Recent application errors, Recent API requests and scans | Open an alarm's **History** tab. A short incident can end before its alarm evaluates. |

</details>

### Investigate a request

In **CloudWatch → Logs Insights**, select `/phishtrace/demo/application` and the same window. For a UI event, open **Activity Log** on 9090 and copy an existing row's full request ID. Alternatively copy a probe ID above or the `X-Request-ID` response header in browser DevTools → Network. Substitute the ID below. The scan ID connects different operations on the same report.

```text
fields @timestamp, @logStream, request_id, scan_id, route, status, duration_ms
| filter request_id = "PASTE_FULL_REQUEST_ID"
| sort @timestamp desc
```

Compare `@logStream` with the EC2 private DNS names in A. The container logs to its host's name. Count requests by replica with the next query. Expect both streams over repeated requests, without assuming equal distribution or alternating routing. Keep raw IDs and hostnames private.

```text
filter route = "/api/v1/stats" and method = "GET"
| stats count(*) as requests by @logStream, status
```

### Verify shared caching

<details>
<summary>Read statistics across replicas and optionally create one scan</summary>

Use terminals A and B from [SSM access](#reach-the-private-deployment) with cache mode `enabled`, both replicas validated and no other stats traffic. Leave Overview while testing. Wait beyond the 30-second TTL, then compare identical reads.

```powershell
1..2 | ForEach-Object {
    Start-Sleep -Seconds 32
    1..6 | ForEach-Object {
        $r = Invoke-WebRequest "$base/api/v1/stats" -TimeoutSec 7
        [pscustomobject]@{ RequestId = $r.Headers['X-Request-ID'] -join ''; Total = ($r.Content | ConvertFrom-Json).total }
    }
}
```

```text
fields @timestamp, @logStream, request_id, cache_status, db_aggregations, duration_ms
| filter route = "/api/v1/stats" and status = 200
| sort @timestamp asc
```

Match request IDs. Look for a miss with one aggregation, then a hit on the other host with zero. The next batch should miss after expiry. `unavailable` means PostgreSQL fallback. Inspect **Cache hits and misses per minute** and **Mean read command latency (µs)**. Internal cache operations also count as key reads.

**AWS write.** Use only a disposable synthetic dataset. Keep other clients idle. After the 32-second wait, let the GET, POST and follow-up reads run together within one TTL. Check the same query for a miss and then a hit after the POST. The total should increase by one before expiry. A failed response may follow a committed upload, so inspect history before any retry.

```powershell
Start-Sleep -Seconds 32
$before = Invoke-RestMethod "$base/api/v1/stats"
$file = Get-Item .\samples\synthetic\credentials.txt
$scan = Invoke-RestMethod "$base/api/v1/scans" -Method Post -Form @{file=$file}
$before.total
1..2 | ForEach-Object { (Invoke-RestMethod "$base/api/v1/stats").total }
```

</details>

### Local performance and fallback

Complete the [local test setup](#testing-and-validation) first. Keep `test-db` and `valkey` running. The [benchmark](docs/performance.md#local-benchmark-on-10000-synthetic-records) uses a temporary table and unique cache key. Run it separately from pytest.

```powershell
$env:TEST_CACHE_PORT = '56379'
.\.venv\Scripts\python.exe backend/benchmark.py
.\.venv\Scripts\python.exe -m pytest -q backend/tests/test_api.py::test_unavailable_cache
```

Compare `off` and `warm`, especially database aggregations. The separate test points the client at an unreachable loopback port and checks readiness, a synthetic upload and statistics from PostgreSQL. It leaves the deployed cache alone.

### Review failover

<details>
<summary>Explain failover using historical evidence only</summary>

Compare the [captured target health and errors](docs/screenshots/failover.webp) with the [UTC timeline and evidence guide](docs/failover-test.md). If still available, inspect **30 December 2026, 12:11–12:25 UTC** on the dashboard. Compare the healthy minimum, ALB errors and reduced-capacity alarm history. Logs expire after three days and recreated alarms may lack earlier history.

The 10 ALB 502s occurred during the 31.6-second detection window. Both targets were healthy again 304.8 seconds after the service stop. The six alarms at the time included a target 5XX alarm that could not see balancer-generated errors. The [seventh alarm](infra/monitoring.md#why-count-alb-errors-separately) now covers that gap. The [later cache rollout](docs/performance.md#live-aws-validation) involved actual host replacements and a different probe endpoint.

</details>

## Code navigation

| Capability | Source file | Function or resource | Responsibility |
|---|---|---|---|
| Offline assessment | [CLI](backend/app/cli.py), [engine](backend/app/detection/engine.py) | `main`, `format_report`, `analyze` | Bounded input, common pipeline and printable results |
| Parsing | [parser.py](backend/app/detection/parser.py) | `parse_email`, `body_parts`, `TextExtractor` | Decode MIME, separate subject and bodies, pair anchor labels and destinations |
| Impersonation and links | [rules.py](backend/app/detection/rules.py) | `sender_rules`, `mimicked_brand`, `link_rules`, `domain_rules` | Compare sites, lookalikes, numeric hosts and link labels |
| Wording and attachments | [rules.py](backend/app/detection/rules.py) | `wording_rules`, `content_rules`, `attachment_rules` | Negation, contextual combinations and suspicious suffixes |
| Scoring | [scoring.py](backend/app/detection/scoring.py) | `score_signals`, `classify` | Deduplicate signals, cap categories and assign a risk band |
| Upload and display | [Scanner](frontend/src/Scanner.tsx), [API client](frontend/src/api.ts), [Report](frontend/src/Report.tsx) | `validate`, `submit`, `request`, `api.upload`, `Investigation` | Validate a file, send multipart data and group findings |
| API privacy | [uploads.py](backend/app/uploads.py), [main.py](backend/app/main.py), [schemas.py](backend/app/schemas.py) | `read_upload`, `preview_evidence`, `StoredFinding` | Bound streaming input and separate allowed previews from storage |
| Scan and activity writes | [API](backend/app/main.py), [tables](backend/app/database.py) | `create_scan`, `save_scan`, `get_scan` | Commit a scan with its creation event and record each successful view |
| History | [History](frontend/src/History.tsx), [API](backend/app/main.py), [tables](backend/app/database.py) | `History`, `Activity`, `history`, `get_scan`, `Scan`, `Action` | Search, pagination, stored reports and view events |
| Health and tracing | [API](backend/app/main.py), [operations](backend/app/operations.py) | `create_app`, `live`, `ready`, `check_database`, `install_operations` | Process health, table access and correlated JSON logs |
| Statistics and fallback | [Overview](frontend/src/Overview.tsx), [API](backend/app/main.py), [cache](backend/app/cache.py) | `stats`, `StatsCache.lookup`, `aggregate_stats` | Return cached counts or query PostgreSQL on a miss, outage or disabled cache |
| Cache consistency | [Upload handler](backend/app/main.py), [cache](backend/app/cache.py) | `create_scan`, `StatsCache.invalidate`, `StatsCache.publish` | Invalidate after commit and prevent a stale in-flight query from refilling the key |
| Network and storage | [network](infra/foundation/network.tf), [rules](infra/foundation/security.tf), [RDS](infra/foundation/database.tf) | `aws_vpc.main`, `local.flows`, `aws_db_instance.postgres` | Separate subnets, service traffic and encrypted storage |
| Delivery | [Dockerfile](Dockerfile), [registry](infra/application/registry.tf), [publisher](infra/scripts/Publish-Image.ps1) | `runtime`, `aws_ecr_repository.application` | Build and deliver a non-root, digest-pinned release |
| Fleet | [compute](infra/application/fleet/compute.tf), [bootstrap](infra/application/fleet/bootstrap.sh.tftpl), [ALB](infra/application/fleet/load-balancer.tf) | `aws_launch_template.app`, `aws_autoscaling_group.app`, `phishtrace.service`, `aws_lb.internal`, `aws_lb_target_group.app` | Spread, start and route to healthy replicas |
| Access and schema | [IAM](infra/application/fleet/iam.tf), [access](infra/scripts/Access-PhishTrace.ps1), [initializer](infra/scripts/initialize_db.py) | `aws_iam_role_policy.app`, `Read-Cloud`, `initialize`, `migrate` | Restrict secret access, select SSM hosts and serialize migrations |
| Shared cache | [cache.tf](infra/application/fleet/cache.tf) | `aws_elasticache_replication_group.stats` | Private primary, TLS and restricted user group |
| Observability | [dashboard](infra/application/fleet/dashboard.tf), [alarms](infra/application/fleet/alarms.tf) | `aws_cloudwatch_dashboard.operations`, `aws_cloudwatch_metric_alarm.threshold`, `error_rate` | Discover hosts by tags, separate error sources and monitor capacity |
| Verification | [Backend tests](backend/tests/), [UI tests](frontend/src/dashboard.test.tsx), [Terraform tests](infra/application/tests/fleet.tftest.hcl), [benchmark](backend/benchmark.py) | `test_shared_stats_and_invalidation`, `prepare_cache`, `measure` | Check behavior, inspect mock plans and compare local reads |

### One upload from browser to report

1. `Scanner.submit` calls `api.upload`. FastAPI's `read_upload` accepts one multipart file and enforces a 2 MiB limit while streaming. Middleware assigns the request ID.
2. `create_scan` runs `save_scan` in a worker thread. `assess` parses the message, evaluates offline rules and separates allowed preview evidence from the findings to persist.
3. PostgreSQL commits the scan and `scan_created` action together. Only then does the API invalidate the aggregate cache. A failed invalidation cannot undo a scan. The TTL bounds staleness.
4. Middleware logs duration, route, status and IDs. `App.showReport` keeps the preview in memory and renders `Investigation`. Reloading calls `get_scan` and records a separate `report_viewed` event.

## Testing and validation

From the root, use the [CLI virtual environment](#offline-cli), [local Docker setup](#local-dashboard), Node.js 24 with npm and Terraform 1.17.3. The build includes TypeScript checking. Provider initialization needs network access on first use. Use default ports 55433 and 56379. The backend suite uses isolated schemas on `phishtrace_test` and unique cache keys. Without `TEST_CACHE_PORT`, Valkey integration cases skip. Run these checks separately from the benchmark.

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
docker compose --profile test --profile cache up -d --wait test-db valkey
$env:TEST_CACHE_PORT = '56379'
.\.venv\Scripts\python.exe -m pytest -q
Push-Location frontend
npm.cmd ci
npm.cmd test
npm.cmd run lint
npm.cmd run build
Pop-Location
terraform fmt -check -recursive infra
terraform -chdir=infra/foundation init -lockfile=readonly
terraform -chdir=infra/application init -lockfile=readonly
terraform -chdir=infra/foundation validate
terraform -chdir=infra/application validate
terraform -chdir=infra/application test
```

Recorded baseline **150 tests** across 135 backend tests, 12 frontend tests and three mocked Terraform plans. The mocks cover off, prepare and enabled modes without provisioning AWS. [Verification matrix](docs/verification.md)

## Security and limitations

- Use only synthetic mail. No user authentication or tenant isolation is implemented. The internal HTTP listener is for a private demonstration. No public inbound or SSH rule is required. Hosts use public IPv4 for egress, IMDSv2 and encrypted disks.
- The CLI can show defanged domain evidence. The API retains no raw mail, addresses, filenames or evidence values in history. Avoid sharing terminal output, private state, plans, session information or raw logs.
- Scores are heuristics. The scanner cannot authenticate senders, establish destination reputation or inspect attachment contents. The optional Gmail add-on was intentionally omitted.
- Two application zones do not remove the shared Single-AZ RDS dependency. Single-node Valkey has no automatic failover. A cache error falls back to PostgreSQL and may increase database load. Losing the forwarding host disconnects the local tunnel.
- The encrypted database is disposable. There are no automatic backups or final snapshot. Keep the two local Terraform states secure and use one operator at a time.

## Cleanup

For a local pause, `docker compose stop app db` preserves the PostgreSQL volume. Stop optional test and cache services separately when finished.

<details>
<summary>Optional disruptive rehearsal · separate authorization required</summary>

Use the [controlled failure procedure](docs/failover-test.md#optional-controlled-rehearsal) only in an isolated environment with two healthy hosts, a verified independent timer and an operator ready to restore service. No disruption is needed for the historical walkthrough.

</details>

<details>
<summary>Complete AWS teardown · irreversible data loss</summary>

**Only retire a disposable project you are authorized to remove. This deletes records, logs, cache credentials and images.** Capture sanitized evidence first, close project SSM sessions and back up both states outside Git. Use the [ordered teardown commands and checks](infra/README.md#6-retire-the-deployment) from the root. Review a fresh saved plan at every stage.

1. Retire the fleet, monitoring and all nine cache resources together. Wait for ASG termination and Valkey deletion. Preserve ECR until no host needs its image.
2. Verify the project repository and each release tag, including rollback releases. Remove only verified project images, confirm empty inventory, then remove the registry.
3. For complete teardown remove the foundation, including runtime secret, RDS without a final snapshot and networking. Preserve shared service-linked roles.
4. Confirm both managed state inventories are empty and check AWS independently for residual instances, disks, snapshots, cache resources, logs, alarms, load balancers and network interfaces. Check billing after usage posts. Wait for name release before a rebuild.

A full clean rebuild followed by independently verified destruction remains a rehearsal task.

</details>
