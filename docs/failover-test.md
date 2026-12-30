# PhishTrace application failover

**30 December 2026 · eu-north-1 · UTC**

The internal ALB continued serving requests when one application stopped, but clients experienced 10 intermittent HTTP 502 responses during detection. Every sampled request succeeded while the ALB reported only one healthy target.

## Scope and safeguards

The test exercised an application failure on one of two t3.small instances in separate availability zones. The internal ALB routes to port 8000 on both replicas, which share a private PostgreSQL database. The protected host in eu-north-1b carried the Session Manager dashboard tunnel throughout. Only `phishtrace.service` in eu-north-1a was stopped. Both EC2 instances remained InService. The ASG uses EC2 health, so this experiment did not test machine replacement, loss of the tunnel host or database failover.

Before disruption, both targets were healthy, both instances passed EC2 checks, RDS was available and all six alarms were OK. CloudWatch logs showed HTTP 200 for both health routes on each host. The application history contained two scans. Both Terraform roots had empty plans.

A verified interactive Session Manager session used existing sudo access. A five-minute transient systemd timer on the affected host was armed **before** the stop. A separate session checked its start command, waiting state and monotonic deadline. The host checked the timer again immediately before stopping. This matters because an explicit systemd stop suppresses automatic restart. The timer remained independent of the operator's connection, assuming a functioning host and systemd.

The controller monitored consecutive failures, target health, EC2 and ASG status, RDS availability and the recovery safeguard. A watchdog and a final cleanup path could start the service early. No early recovery was needed.

## Event timeline

| UTC | Evidence |
|---|---|
| 12:12:35.686 | Continuous sampling began. The first 30 requests succeeded. |
| 12:13:10–12:13:13 | Timer creation acknowledged and independently verified with 297 seconds left. |
| 12:13:30.587 | Stop issued on the host with 278 seconds remaining. |
| 12:13:31.463 | Service confirmed inactive. |
| 12:13:33.223–12:13:52.344 | First and last failed probe starts. Successful requests were interleaved. |
| 12:14:02.192 | First target poll showing one healthy target. |
| 12:14:08.029 | Synthetic email upload returned 201. The survivor served it. All three records were readable. |
| 12:15:12 | Timer still waiting with 177 seconds left at the check. |
| 12:17:19.566 | CloudWatch recorded reduced capacity in ALARM. |
| 12:18:09 | Local timer journal and systemd activation timestamp confirmed restart. |
| 12:18:10.588 | Docker reported the replacement application container running on the same host. |
| 12:18:13.639 | First observed HTTP 200 readiness log from the recovered replica. |
| 12:18:35.424 | First target poll showing both targets healthy again. |
| 12:18:38.085 | First correlated successful statistics request logged by the recovered replica after rejoining. |
| 12:21:44.583 | Last continuous probe. The controller's final check still saw the capacity alarm in ALARM. |
| 12:22:19.567 | CloudWatch history recorded OK. Independent follow-up checks confirmed six OK alarms and all three scans. |

## Client measurements

A Windows client sent approximately one GET per second to `/api/v1/stats` through the survivor's SSM tunnel and the ALB. Each probe used a fresh connection, a two-second socket timeout and no retry. A successful probe required HTTP 200, a request ID and a valid database-backed count. The synthetic POST, history reads, readiness checks and other control requests are excluded from the denominator.

| Probe start window | Attempts | 200 | 502 | Success |
|---|---:|---:|---:|---:|
| Before the stop | 55 | 55 | 0 | 100% |
| Stop to first observed unhealthy state | 31 | 21 | 10 | 67.74% |
| One target reported healthy | 271 | 271 | 0 | 100% |
| After both reported healthy | 188 | 188 | 0 | 100% |
| **Full sample** | **545** | **535** | **10** | **98.17%** |

* No other HTTP statuses, connection failures or timeouts occurred in the probes. Stop through observed restoration was 292/302 successful (96.69%).
* Mean latency was **113.21 ms** and nearest-rank p95 was **125.00 ms** for all attempts, including failures. Times include the tunnel, response transfer and client decoding.
* The longest streak was **two consecutive failures**. The longest sampled failure interval was **2.01 s**, from the failed probe starting at 12:13:46.301 to the next successful probe starting at 12:13:48.311. This approximates client impact at the sampling cadence. It cannot establish exact continuous outage duration.
* The ALB recorded 10 load-balancer-generated 5XX responses in the 12:13 UTC minute. The 535 successful probe IDs matched application logs. The 10 failed probes had no matching application request log.

## Detection, recovery and persistence

The ALB checks HTTP 200 on `/health/ready` every 15 seconds with a five-second timeout and two consecutive failures or successes. First observed removal from healthy rotation took **31.6 s** from the stop command, or **30.7 s** from confirmed inactivity. Target status polling was approximately every three seconds. Client, EC2 and AWS timestamps come from different clocks, so cross-system intervals and phase boundaries are approximate.

Systemd restarted the service about **278 s** after the stop. The new container started after **280.0 s** and the first logged readiness success came after **283.1 s**. The ALB reported both targets healthy after **304.8 s**, about **26 s** after systemd activation.

The reduced-capacity alarm uses the one-minute minimum HealthyHostCount below two for two of three periods. CloudWatch recorded ALARM **229.0 s** after the stop (197.4 s after detection), citing the 12:13 and 12:14 datapoints. It returned to OK **224.1 s** after observed target recovery, citing 12:18 and 12:19. The alarm remained in ALARM for five minutes. The client sampling window ended about 35 seconds before the alarm cleared, so the alarm timeline comes from CloudWatch state history. No alarm states were forced.

During the one-target interval, request IDs matched all 271 successful probes and the single synthetic upload to the eu-north-1b stream. After recovery, 92 probes matched eu-north-1a and 96 matched eu-north-1b. The two pre-test scan summaries matched their original values during degradation and after restoration. The synthetic scan remained present, and its creation action matched the upload request ID. These checks used the application API against the shared database.

Both instances finished Healthy and InService, both ALB targets were healthy and both hosts logged successful liveness and readiness checks. RDS remained available. Both post-test Terraform plans reported zero additions, changes or removals. Raw observations and identifiers remain outside the repository.

## Lessons and screenshot guide

**Monitoring follow-up.** The six alarms deployed during this exercise included a target 5XX rate alarm. It cannot see 502s generated by the load balancer itself. The [seventh alarm](../infra/monitoring.md#why-count-alb-errors-separately), deployed after the test, evaluates the ALB 5XX sum independently. The 12:13 UTC bucket contained 10 errors, above its threshold of three. This is a retrospective comparison.

* Redundancy sustained traffic once the unhealthy target left rotation. The initial errors show why planned maintenance should drain a target before stopping it. Avoid automatically retrying scan submissions without duplicate protection.
* Use direct target polling for early recovery decisions. Allow additional time for metric publication and alarm evaluation. Application health recovered several minutes before alarm clearance.
* The single client, protected tunnel, light traffic and shared Single-AZ database limit conclusions about broader availability. No EC2 failure, ASG replacement or database failover was attempted.

Use **30 December 2026, UTC** in Stockholm. Capture evidence before the three-day application log retention expires.

| View | UTC range | What to capture |
|---|---|---|
| ALB health and errors | 12:11–12:24 | One-minute healthy minimum, unhealthy maximum and ALB 5XX sum. Include target errors separately. |
| Reduced-capacity alarm | 12:11–12:25 | Alarm history showing both transitions and the threshold. |
| Application logs | 12:14:10–12:18:25 | Group statistics requests by host stream to show survivor traffic. The synthetic creation event is at 12:14:07. |
| Restored distribution | 12:18:40–12:21:40 | Compare statistics requests by stream after recovery. |

For the two traffic screenshots, select the application log group in Logs Insights. Redact account, host and request identifiers before publishing.

```sql
filter route = "/api/v1/stats" and method = "GET"
| stats count(*) as requests by @logStream, status
```
