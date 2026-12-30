# Shared statistics cache

**Validation status:** Local PostgreSQL, Valkey and TLS tests passed. AWS node deployment, application activation and live performance measurements remain pending.

Each overview visit requests statistics and the newest five scans. Statistics count and average the entire scan history in one query. Different visitors can reuse the same small result. History pages have different filters and offsets, and opening a report records an audit event. Those operations still use PostgreSQL.

## How it works

With no `CACHE_HOST`, every stats request queries PostgreSQL. With caching enabled, both replicas read the same Valkey key, `phishtrace:stats:v1`. It holds only totals, severity counts, average detection time and engine version. Scans, evidence, reports and identifiers stay out of the cache.

On a miss, one reader reserves the key with a random token for five seconds before querying PostgreSQL. Other readers can query PostgreSQL immediately. A short atomic script publishes the result only if the token still matches. A successful scan commit deletes the key, so an older reader cannot put back its stale result. A rolled-back scan leaves the key alone.

Results expire after 30 seconds by default (`CACHE_TTL`, 1–300 seconds). Failed invalidation or an older replica during rollout can leave stale counts until expiry. A cache failure falls back to PostgreSQL. Connection and socket timeouts are 200 and 100 ms, with a 350 ms deadline per cache step. Readiness always checks PostgreSQL independently. A cache hit cannot demonstrate database health.

## Local demonstration

Use PowerShell from the repository root after [setting up the local password](docker.md#start-locally). Start the optional profile and issue two requests within the TTL.

```powershell
$env:CACHE_HOST = 'valkey'
docker compose --profile cache up --build -d --wait
1..2 | ForEach-Object { Invoke-RestMethod http://127.0.0.1:8080/api/v1/stats }
docker compose logs --tail 20 app | Select-String 'cache_status'
```

Look for a cold `miss` with `db_aggregations=1`, then a `hit` with zero aggregations. A warm key may already exist. Wait 31 seconds to see another miss. Upload a synthetic message through the local UI and return to Overview to see the count increase immediately. For a local fallback demonstration, stop only the local cache with `docker compose --profile cache stop valkey`. Repeat the requests and check for `unavailable` and a successful response. Restart with `docker compose --profile cache start valkey`.

Remove the shell override with `Remove-Item Env:CACHE_HOST` and run `docker compose up -d --wait app` to return to the default workflow. Local Valkey is disposable, uses no persistence and exposes only a loopback port to the host.

## Reproduce the short benchmark

Use a Python 3.12 virtual environment with `backend/requirements-dev.txt` installed. Use free local ports for the dedicated test services.

```powershell
$env:TEST_CACHE_PORT = '56379'
docker compose --profile test --profile cache up -d --wait test-db valkey
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe backend/benchmark.py
```

The script uses only the loopback test database, one connection, a temporary table of 10,000 synthetic rows and a randomly named cache key. The table disappears on disconnect and the key expires. Both runs make five warm-up requests and 100 measured sequential requests to the same FastAPI endpoint. Compare mean, P95, throughput, errors, successful aggregations and hit rate. These in-process timings include the test client and local database or cache round trips. They exclude the ALB, SSM tunnel and browser. They measure warm reads on a simplified dataset. Small datasets and infrequent visits may see little benefit.

## AWS rollout

The Serverless deployment could not obtain permission to create a VPC endpoint. A node-based replication group uses a private network interface instead. Both application hosts share one Valkey 8.2 primary (`cache.t4g.micro`, cluster mode disabled). The subnet group spans two private subnets, but the node runs in one zone. There is no replica or automatic failover. During maintenance or a cache outage, PostgreSQL handles the additional reads.

Follow the [operator runbook](../infra/README.md) using the existing foundation and release variables. Keep the selected `cache_mode` in an ignored application `.auto.tfvars` file across plans. Omitting it defaults to `off` and schedules cache removal. Review a fresh saved plan before every approved change.

Preview preparation without changing the deployment or saved variables.

```powershell
terraform -chdir=infra/application init -lockfile=readonly
terraform -chdir=infra/application validate
terraform -chdir=infra/application test
terraform -chdir=infra/application plan -input=false -var="cache_mode=prepare"
```

1. **prepare** adds the cache subnet group, replication group and three dashboard widgets. A fresh deployment also creates the security group, two rules, RBAC user and group, secret and version. Preserve them if present. No host refresh is expected. Verify the primary is available with encryption at rest, required TLS and the intended user group before publishing.
2. **enabled** requires the new digest from the existing image publisher. Review the additional secret read permission, launch template and ASG update. Roll one host at a time. The ASG checks EC2 health only. Watch target readiness during the 180-second warm-up, cancel the refresh if the first replacement fails to become healthy and revert to the previous digest and mode. Reconnect the tunnel through a healthy host as needed.
3. Verify both targets, then request stats repeatedly through the tunnel. In CloudWatch Logs Insights, use the query below to compare both streams. The native dashboard shows cache key hits, misses and server-side read latency. Internal token checks also count as key reads, so use application logs for the HTTP hit rate.
4. For removal, return to **prepare** first and confirm both clients are disabled after the rolling refresh. Then select **off**. Expect nine cache resources to be removed and the dashboard to return to 20 widgets. No cache snapshots are retained. Wait for the node and network interface to disappear before removing the VPC.

```text
fields @logStream, cache_status, cache_lookup_ms, db_aggregations, duration_ms
| filter route = "/api/v1/stats" and status = 200
| stats count(*) as requests, sum(db_aggregations) as queries,
    avg(cache_lookup_ms) as lookup_ms, pct(duration_ms, 95) as p95_ms by @logStream, cache_status
```

The app uses the primary on port 6379 with verified TLS and a key-restricted user. Terraform uses ephemeral values and write-only password fields. Bootstrap mounts the secret read-only from host runtime storage. If fetching it fails, the app uses PostgreSQL until the next successful service start. Never print credentials or publish plans or state.
