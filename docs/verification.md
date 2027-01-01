# Verification map

[Run the demonstration](../README.md#live-demonstration) · [Code map](../README.md#code-navigation) · [Operator runbook](../infra/README.md)

**Tested** means covered by the local suite. **Observed** refers to a previous deployment or exercise. Neither establishes current AWS health. **Captured** links to selected screenshots. **Pending** identifies work that still needs operational evidence. Private logs, IDs and state are excluded.

## Screenshot evidence

The [gallery](../README.md#screenshot-gallery) groups 12 captures from separate sessions. Each illustrates a specific observation. Scan totals and time ranges vary across sessions.

| Captured evidence | What to check |
|---|---|
| [Overview](screenshots/overview.webp) · [Report](screenshots/investigation-report.webp) | Synthetic scan distribution, severity, explanations and capped findings |
| [History](screenshots/scan-history.webp) · [Activity](screenshots/activity-log.webp) | Searchable results, separate creation and view events and request ID prefixes |
| [Instances](screenshots/ec2-instances.webp) · [ALB targets](screenshots/alb-targets.webp) | Two running hosts in distinct AZs and two healthy application targets |
| [EC2](screenshots/cloudwatch-ec2.webp) · [ALB](screenshots/cloudwatch-alb.webp) · [RDS](screenshots/cloudwatch-rds.webp) | Host checks, CPU, routed requests, status classes, latency and database headroom. The alarm strip is a partial view. |
| [Valkey](screenshots/cloudwatch-valkey.webp) · [Logs Insights](screenshots/logs-insights.webp) | Key activity and per-request aggregations. Replica A and Replica B replace private hostnames. The 20 displayed records are separate from the [30 measured requests](performance.md#statistics-requests-on-three-existing-scans). |
| [Failover](screenshots/failover.webp) | Target health fell from two to one and recovered. The [UTC report](failover-test.md#client-measurements) documents 535/545 successful statistics probes, including all 271 during confirmed single-target operation. |

## Email assessment

| Requirement | Status and implementation | Evidence and boundary |
|---|---|---|
| File input and printed verdict | Tested · [CLI](../backend/app/cli.py) `main`, `format_report` | [CLI tests](../backend/tests/test_cli.py) and synthetic text and MIME runs. CLI output can contain defanged evidence. |
| Unusual domains and IP links | Tested · [rules](../backend/app/detection/rules.py) `link_rules`, `domain_rules` | [Detection tests](../backend/tests/test_detection.py) cover structural signals, IPv4, IPv6 and misleading labels. No live reputation queries. |
| Sender impersonation | Tested · [rules](../backend/app/detection/rules.py) `sender_rules`, `mimicked_brand` | `lookalike.txt` scores 30. A small protected list and header comparisons cannot prove authenticity. |
| Wording | Tested · [rules](../backend/app/detection/rules.py) `wording_rules`, `content_rules` | Subject boundary, negation and MIME alternative regressions. Limited English patterns. |
| Risk score | Tested · [scoring](../backend/app/detection/scoring.py) `score_signals`, `classify` | Boundary, cap and determinism tests. [Weights](detection.md) are heuristic. |
| Attachments | Tested · [parser](../backend/app/detection/parser.py) `body_parts`, `attachment_rules` in rules | [Parsing tests](../backend/tests/test_parsing.py) and `attachment.eml`. Filename metadata only. |
| Actions and history | Tested and observed · [API](../backend/app/main.py) `save_scan`, `get_scan`, `history` | [API tests](../backend/tests/test_api.py) cover transaction rollback, search and shared pools. Creation and successful view events do not establish user identity. |
| Upload and results UI | Tested and observed · [Scanner](../frontend/src/Scanner.tsx), [Investigation](../frontend/src/Report.tsx) | [Component tests](../frontend/src/dashboard.test.tsx) cover submission, evidence and filters. [AWS upload](performance.md#invalidation-and-monitoring) persisted a fourth scan. |
| Gmail add-on | Optional, intentionally omitted | File uploads and CLI only. |

## Infrastructure and monitoring

| Requirement | Status and implementation | Evidence and boundary |
|---|---|---|
| Frontend and backend | Tested and observed · [Dockerfile](../Dockerfile) `ui` and `runtime`, `create_app` | Frontend build and API production route tests. One release serves both. |
| Two EC2 instances and ALB | Observed · [ASG](../infra/application/fleet/compute.tf) `app`, [listener and targets](../infra/application/fleet/load-balancer.tf) `app` | [Failover timeline](failover-test.md) and [rollout](performance.md#live-aws-validation). The ALB is internal. |
| RDS storage and retrieval | Observed · [database](../infra/foundation/database.tf) `aws_db_instance.postgres`, [initializer](../infra/scripts/initialize_db.py) `migrate` | Earlier summaries and actions survived deployment. Single-AZ, no recovery snapshot. |
| Availability and recovery | Observed · [bootstrap](../infra/application/fleet/bootstrap.sh.tftpl) `phishtrace.service` and `ready` | 271 successful single-target probes. No complete host, zone or database loss test. |
| Permissions and security | Implemented, partially verified · [flows](../infra/foundation/security.tf), [instance policy](../infra/application/fleet/iam.tf), `initialize` | Runtime privilege checks, TLS configuration and [mock plans](../infra/application/tests/fleet.tftest.hcl). Access is private. No end-user authentication or independent security certification. |
| Terraform and live demonstration | Observed in stages · [foundation](../infra/foundation/), [application](../infra/application/main.tf) `module.fleet` | [Inventory](../infra/README.md#deployment-inventory) confirms 27 managed resources per root in local state with Valkey. Independent [live deployment](../README.md#deploy-live-with-terraform) from empty or RDS-only state is required and still pending. |
| Host health and consumption | Observed · [dashboard](../infra/application/fleet/dashboard.tf) `local.hosts` | Status and CPU captured for both hosts. Show credit balance live. No guest memory agent. |
| Request volume | Observed · same dashboard, `local.traffic` | Captured RequestCount samples. Compare routed requests with target health and time range. |
| Success and failure | Observed · [alarms](../infra/application/fleet/alarms.tf) `threshold` and `error_rate` | Ten ALB 502s during failure detection. The seventh alarm was added afterwards. |
| Application logs | Observed · [middleware](../backend/app/operations.py) `log_request`, `aws_cloudwatch_log_group.app` | Correlated request IDs and replica streams. [Queries](../infra/monitoring.md#logs-insights) require retained logs. |
| Performance bonus | Measured · [benchmark](../backend/benchmark.py) `measure` and API `aggregate_stats` | [Local and AWS measurements](performance.md) use different workloads and timing boundaries. |
| ElastiCache bonus | Observed · [private primary](../infra/application/fleet/cache.tf) `stats`, [client](../backend/app/cache.py) `StatsCache` | Cross-host hits, expiry, invalidation and native metrics. One node. Fallback exercised locally. |

## Submission checks

| Requirement | Status and next check |
|---|---|
| Free Plan and budget | Final cost check pending. Two `t3.small` hosts, `db.t4g.micro` and one `cache.t4g.micro` limit cost. Verify the new assignment account, Free Plan, no payment method or upgrade and cumulative spend against the $100 ceiling in Billing. Remaining credits alone cannot establish total cost. |
| No secrets in Git | Reviewed tracked sources and ignore rules. Keep local state, backups, plans, private variables and raw evidence outside publication. Reviewed all 12 captures and their metadata. Check the final staged diff before publishing. |
| Cleanup | Pending. A prior retirement was interrupted. [Staged teardown](../infra/README.md#6-retire-the-deployment) needs both empty states and independent inventory checks. |
| Source, Terraform and documentation | Included in the [repository overview](../README.md). Preserve provider lockfiles and review the final branch before publishing. |
| Screenshots | Captured and linked [above](#screenshot-evidence). Include the 12 WebP files with the submission. |
