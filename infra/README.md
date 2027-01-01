# PhishTrace infrastructure

Two Terraform roots use independent local state in their respective default workspaces on one protected workstation. The foundation owns PostgreSQL and networking. The application root starts with ECR and adds an optional fleet after publication. A single module gates the entire fleet on an immutable digest. It reads the foundation's local outputs and never retrieves database passwords through Terraform.

## Deployment inventory

The assignment requires a **live Terraform deployment**. Begin with an empty project or prepare only the first ten resources in advance. For a prepared database, run preflight and step 1, confirm RDS is available and the foundation plan is clean, then resume at **Live networking** in step 2. For an existing fleet, preserve all selectors and use step 5 for inspection. Never simulate a fresh start by discarding state.

| Stage | Root | Expected plan from preceding stage | Managed resources in this root after apply |
|---|---|---|---:|
| [RDS preparation](foundation/database.tf) | Foundation | +10 · VPC, two private subnets, route table and two associations, default and DB security groups, DB subnet group and RDS | 10 |
| [Live networking](foundation/network.tf) and [access](foundation/security.tf) | Foundation | +17 · gateway, two public subnets, table, route, two associations, two groups, seven rules and empty runtime secret | 27 |
| [Registry](application/registry.tf) | Application | +1 · private ECR repository | 1 |
| [Fleet](application/main.tf) with cache off | Application | +17 · IAM role, profile and policy, log group, launch template, ASG, ALB, listener, target group, 20-widget dashboard and seven alarms | 18 |
| [Prepare Valkey](application/fleet/cache.tf) | Application | +9 · group and two network rules, secret and version, user and user group, subnet group and replication group. Update dashboard to 23 widgets. | 27 |
| [Enable clients](application/fleet/compute.tf) | Application | Three in-place updates to the instance policy, launch template and ASG. Roll hosts separately. | 27 |

The full configuration has **54 Terraform-managed resources**. Counts exclude data sources, ASG-created instances and disks, release images, service-linked roles, the RDS-managed master secret and runtime login value. These are expected transitions for this revision. Check actual addresses and plan actions at every stage.

## Before starting

Use PowerShell 7.4+ at the repository root, Terraform 1.11–1.x (tested with 1.17.3), AWS CLI v2 with the temporary `phishtrace` profile, the [Windows Session Manager plugin](https://docs.aws.amazon.com/systems-manager/latest/userguide/install-plugin-windows.html), Docker Desktop in Linux mode and Python 3.12. Keep one revision and one operator throughout. Confirm the dedicated assignment account privately and check cumulative charges in Billing. Stay below $100 on the Free Plan. Do not add a card or upgrade.

## Read-only validation

The fleet defaults to caching off. Registry-only mode requires `off`. For an existing deployment, retain the current private variables and inspect both plans before choosing a stage.

Run the profile and region setup in **every terminal**. If the temporary login has expired, renew with `aws login --profile phishtrace`. Keep account details and infrastructure identifiers private.

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$env:AWS_PROFILE = 'phishtrace'
$env:AWS_REGION = 'eu-north-1'
aws sts get-caller-identity --query Account --output text
aws ec2 describe-regions --region-names eu-north-1 --query 'Regions[].RegionName'
aws freetier get-account-plan-state --region us-east-1 --query '[accountPlanType,accountPlanStatus,accountPlanRemainingCredits.amount]'
```

In terminal A, initialize both roots. Check for an existing default-workspace state before listing it. These checks do not provision resources.

```powershell
terraform fmt -recursive -check infra
terraform -chdir=infra/foundation init -lockfile=readonly
terraform -chdir=infra/application init -lockfile=readonly
terraform -chdir=infra/foundation validate
terraform -chdir=infra/application validate
foreach ($root in 'foundation','application') {
    if ((terraform "-chdir=infra/$root" workspace show) -ne 'default') { throw 'Check the workspace' }
    if (Test-Path "infra/$root/terraform.tfstate") { terraform "-chdir=infra/$root" state list }
    else { Write-Warning "No local $root state. Verify the AWS inventory before continuing." }
}
```

Verify the caller against the expected account privately. A missing state file on a new workstation does not prove AWS is empty. Check both service inventories and state before any reset. Restore missing state if resources still exist. To inspect an existing environment, run `terraform -chdir=infra/foundation plan` and `terraform -chdir=infra/application plan`. A null digest plans fleet removal when cache mode is off. After any interruption, check for active operations, inspect both local states and compare with AWS before creating fresh plans. Never replay an old retirement plan or overwrite the current state with an earlier backup.

Keep both local states and their backups on a protected, encrypted workstation. Use one operator and one run at a time. Keep state until cleanup is verified. Save plans only under the ignored `*.tfplan` names below. Keep them private and retire them after use. Never print sensitive outputs, enable debug logging or pass passwords as Terraform variables. Sensitive outputs mask resource metadata on the console, but state still contains identifiers. Only provider dependency lockfiles belong in version control. Keep the repository public and sanitize screenshots.

## Operator runbook

**Billable actions.** Follow steps 1–5 in order and step 5a for the ElastiCache bonus. Use terminal A for provisioning and B for each long-running tunnel. Run commands one at a time. Review each saved plan before applying it, including resource ownership, counts, replacements and output changes. Stop on failure or any unexpected change. Saved plans can execute without another confirmation.

### 1. Prepare the release workstation

```powershell
if (!(Test-Path .venv)) { py -3.12 -m venv .venv }
session-manager-plugin --version
docker version
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt "boto3[crt]>=1.41,<2"
terraform -chdir=infra/application test
```

The SDK with CRT is an operator dependency for [temporary login credentials](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html). It is excluded from the image. Use the same checked-out revision for publication and migration. Test the mock fleet with Terraform 1.17.3. The test uses a plan only and makes no AWS calls.

### 2. Create PostgreSQL, extend networking and create the registry

**Empty project only.** After confirming both local states and the AWS inventories contain no project resources, reset the ignored stage selectors. This prevents a stale digest lookup, unintended networking or a cache rollout. Retain state, backups and dependency lockfiles.

```powershell
Set-Content infra/foundation/live.auto.tfvars 'enable_application_network = false'
Set-Content infra/application/release.auto.tfvars.json '{"image_digest":null}'
Set-Content infra/application/cache.auto.tfvars 'cache_mode = "off"'
terraform -chdir=infra/foundation plan -out=database.tfplan
# Review exactly ten additions and zero updates or deletions before proceeding.
terraform -chdir=infra/foundation apply database.tfplan
```

**Live networking.** For either starting path, confirm the ten foundation resources and no application resources. Verify `enable_application_network = false`, a null image digest and `cache_mode = "off"` (or their defaults). Check RDS and plan before proceeding. Expect `available` and no changes.

```powershell
aws rds wait db-instance-available --db-instance-identifier phishtrace-demo-postgres
aws rds describe-db-instances --db-instance-identifier phishtrace-demo-postgres --query 'DBInstances[0].DBInstanceStatus'
terraform -chdir=infra/foundation plan -detailed-exitcode
```

Keep live mode in the ignored file until the fleet is removed.

```powershell
Set-Content infra/foundation/live.auto.tfvars 'enable_application_network = true'
terraform -chdir=infra/foundation plan -out=network.tfplan
terraform -chdir=infra/application plan -out=registry.tfplan
```

Stop if the first plan changes any existing resource or requests anything beyond 17 additions. The second should add only the private registry. Review the two saved plans before applying them individually.

```powershell
terraform -chdir=infra/foundation apply network.tfplan
terraform -chdir=infra/application apply registry.tfplan
```

The two public subnets have an internet gateway. Only the launch template requests public IPv4 for outbound access. Inbound traffic is restricted to security group pairs. EC2 forwards SSM connections to the internal ALB on 80. The ALB reaches EC2 on 8000. EC2 reaches RDS on 5432. HTTPS egress supports AWS services and package downloads. No NAT or SSH is required.

### 3. Publish and plan compute

```powershell
$tag = 'demo-' + (Get-Date -Format yyyyMMddHHmmss)
.\infra\scripts\Publish-Image.ps1 -Tag $tag -Confirm
terraform -chdir=infra/application plan -out=fleet.tfplan
```

The publisher records the registry digest in ignored `infra/application/release.auto.tfvars.json`. The plan checks that digest in ECR. Inspect the actual plan for the IAM role, inline policy, instance profile, log group, launch template, ASG, internal ALB, listener and target group. A fresh fleet now adds 17 resources including the dashboard and seven alarms. Apply only if those are the sole changes.

```powershell
terraform -chdir=infra/application apply fleet.tfplan
```

ASG capacity is fixed at two with balanced-only distribution. It uses EC2 health, independently of database readiness. Hosts start SSM first. The systemd unit installs Docker, pulls by digest, mounts the regional CA and a read-only runtime password file under /run, and restarts after sustained liveness failures. An empty secret before initialization causes retries every 20 seconds. The ALB checks /health/ready every 15 seconds. Database failure alone should not trigger instance replacement. CloudWatch receives container output with one stream per host and three-day retention. The instance role permits host metrics only under PhishTrace/Host. The fleet includes the CloudWatch dashboard and alarms. Allow the first hosts time to reach SSM before step 4. Do not wait for ALB readiness until after database initialization. No guest metrics agent is installed.

#### If the first ASG creation reports AccessDenied

The first deployment recorded a service-linked role assumption failure during load balancer validation. Auto Scaling retried successfully. The timing was consistent with role propagation, but the cause was not proven. Do not grant extra permissions or rerun a stale plan. Check the Auto Scaling activity history, the AWSServiceRoleForAutoScaling trust relationship, both zones, instance checks, target registration and launch template version. Distinguish EC2 health from pending database readiness.

If both instances recover, inspect a fresh plan and the exact address from `terraform -chdir=infra/application state list`. Back up state outside the repository with restricted access. Only if both hosts match the intended configuration and an isolated state copy confirms that the taint alone causes replacement, use `terraform -chdir=infra/application untaint 'module.fleet[0].aws_autoscaling_group.app'`. If the deployment output is missing, save a refresh-only plan, review all state differences and apply only the verified refresh-only plan. Recheck both roots. If launch attempts keep failing, investigate IAM and account restrictions before proceeding.

### 4. Initialize PostgreSQL once per release

Start a database tunnel in a separate terminal. This step needs one InService SSM node and never waits for target health. Keep the tunnel open for the migration.

```powershell
.\infra\scripts\Access-PhishTrace.ps1 -Mode Database
```

In the original window download the public [RDS trust bundle](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/UsingWithRDS.SSL.html) and run the operator migration.

```powershell
$ca = Join-Path $env:TEMP 'phishtrace-eu-north-1.pem'
Invoke-WebRequest 'https://truststore.pki.rds.amazonaws.com/eu-north-1/eu-north-1-bundle.pem' -OutFile $ca
.\.venv\Scripts\python.exe infra/scripts/initialize_db.py --ca $ca
```

The operator needs RDS describe, read access to the RDS-managed master secret and describe/read/write access to the single runtime secret. The code checks the endpoint against foundation state, connects to loopback on 15432 with the actual RDS hostname for verified TLS and takes a PostgreSQL advisory lock. It assumes the non-login schema owner for transactional Alembic upgrades. Only SELECT and INSERT on scans and actions are granted to the runtime login, along with database CONNECT and schema USAGE. The application cannot read migration credentials. A new login is tested before publishing its secret. On retry, an existing secret is reused. If publication failed before creating a version, the next run replaces the unpublished password. Never print SDK responses, SQL parameters or password files. Close the database tunnel after success.

### 5. Verify and demonstrate recovery

```powershell
.\infra\scripts\Access-PhishTrace.ps1 -Mode Check
.\infra\scripts\Access-PhishTrace.ps1 -Mode Dashboard -Zone eu-north-1b -LocalPort 9090
```

In terminal A, expect `alive`, `ready` and a statistics object. An empty database has total zero.

```powershell
Invoke-RestMethod http://127.0.0.1:9090/health/live
Invoke-RestMethod http://127.0.0.1:9090/health/ready
Invoke-RestMethod http://127.0.0.1:9090/api/v1/stats
Start-Process http://127.0.0.1:9090
```

Check mode requires two healthy registered targets in different zones and SSM Online status. Dashboard mode needs only one. Keep the forwarding terminal open. If disconnected, check the local listener and reconnect on the same port through a healthy host. If the forwarding host itself fails, open a new terminal and run:

```powershell
.\infra\scripts\Access-PhishTrace.ps1 -Mode Dashboard -Zone eu-north-1a -LocalPort 18081
Invoke-RestMethod http://127.0.0.1:18081/health/ready # in another terminal
```

Choose the surviving zone. The script looks up current ASG membership, SSM and target health each time. Sessions cannot transfer between nodes. Restrict operator forwarding permissions to project nodes and intended destinations. Use synthetic mail only. The internal HTTP listener is for this private demonstration. Single-AZ RDS remains a shared failure point. If both targets are unhealthy the ALB can fail open.

**Monitoring.** Follow the [host checks](../README.md#reach-the-private-deployment) and [read-only statistics burst](../README.md#trace-traffic-in-cloudwatch) in A. In Stockholm open `phishtrace-demo-operations`. Expect 20 widgets before cache preparation and 23 afterwards, two healthy targets, both host streams over repeated reads and seven alarms OK after evaluation. Check request counts, CPU, target responses and ALB errors. [Trace a request](../README.md#investigate-a-request) using its response ID. Allow for publication delay.

**Synthetic write.** To demonstrate persistence, upload `samples/synthetic/combined.eml`, open its history entry, and check the activity log. Compare the request ID from the browser response with the structured logs in [CloudWatch](monitoring.md). Show both target states and the [measured recovery timeline](../docs/failover-test.md) without disrupting a running host.

Session Manager forwarding uses StartSession. Run Command previously returned per-node AccessDenied even after SendCommand was accepted. The exact policy cause was not established. Check CloudTrail, document and target authorization, and SSM session status independently. An online node does not establish shell or sudo access. Use only authorized session types. Do not expand the instance role to resolve an operator denial.

### 5a. Prepare and activate Valkey

**Billable cache and sequential host replacement.** Keep a healthy replica throughout. This procedure can cause transient HTTP errors.

#### Account prerequisite

Before the first [cache preparation](../docs/performance.md#aws-rollout), confirm the intended account and permission to create the role if missing. The block below creates it only when absent. This AWS-managed service-linked role is shared at account level, outside Terraform management. Leave it in place during project teardown. Skip this step for deployments without caching.

```powershell
& {
    $ErrorActionPreference = 'Stop'
    $PSNativeCommandUseErrorActionPreference = $true
    $role = 'AWSServiceRoleForElastiCache'
    $service = 'elasticache.amazonaws.com'
    $found = aws iam list-roles --profile phishtrace --path-prefix "/aws-service-role/$service/" `
        --query "Roles[?RoleName=='$role'].RoleName" --output text
    if ($role -notin $found) {
        aws iam create-service-linked-role --profile phishtrace --aws-service-name $service --query Role.RoleName --output text
        Start-Sleep -Seconds 15
    }
    aws iam wait role-exists --profile phishtrace --role-name $role
}
```

If `CreateUser` failed with `ServiceLinkedRoleNotFoundFault`, verify the role, then generate a fresh preparation plan. Preserve the existing secret version and network rules. Stop if Terraform proposes replacing them.

#### Private primary and client rollout

The step 3 image already contains the optional client when built from this revision. Keep the same digest for a fresh installation. For an older fleet, retain the prior digest and select the verified cache-aware image only at activation. Run these commands one stage at a time, inspecting each saved plan before applying. From a clean deployment preparation adds nine resources and appends three widgets to the existing dashboard. With the seven cache dependencies already present, expect only two additions and one dashboard update.

```powershell
Set-Content infra/application/cache.auto.tfvars 'cache_mode = "prepare"'
terraform -chdir=infra/application plan -out=prepare.tfplan
terraform -chdir=infra/application show prepare.tfplan
terraform -chdir=infra/application apply prepare.tfplan
aws elasticache describe-replication-groups --replication-group-id phishtrace-demo-stats --query 'ReplicationGroups[0].[Status,AtRestEncryptionEnabled,TransitEncryptionEnabled,ClusterEnabled,MemberClusters]'
```

Confirm one available primary, both encryption settings true and cluster mode disabled. Keep the dashboard tunnel open. Preserve the current release digest in a private backup before selecting a new image. Verify the selected digest in ECR and retain the previous digest for rollback. On a fresh install both stages use the same image. Record the previous template version and two original instance IDs privately. Check both instances are InService and healthy in separate zones, both ALB targets are healthy and no scaling activity or refresh is active. Compare scan and action history before and after deployment. Start the [readiness sampler](#replace-one-application-host-at-a-time) now in a third terminal. Avoid writes during mixed versions because the old client cannot invalidate cached statistics.

```powershell
$group = 'phishtrace-demo'
$deployment = terraform -chdir=infra/application output -json deployment | ConvertFrom-Json
aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names $group --query 'AutoScalingGroups[0].Instances[].[InstanceId,AvailabilityZone,LaunchTemplate.Version,HealthStatus,LifecycleState]'
aws autoscaling describe-instance-refreshes --auto-scaling-group-name $group --query 'InstanceRefreshes[0].Status'
aws autoscaling describe-scaling-activities --auto-scaling-group-name $group --query 'Activities[?EndTime==null].StatusCode'
aws ssm describe-sessions --state Active --query 'Sessions[].[Target,DocumentName]'
.\infra\scripts\Access-PhishTrace.ps1 -Mode Check
terraform -chdir=infra/foundation plan
# Confirm the intended release in release.auto.tfvars.json and a clean foundation plan.
Set-Content infra/application/cache.auto.tfvars 'cache_mode = "enabled"'
terraform -chdir=infra/application plan -out=activate.tfplan
terraform -chdir=infra/application show activate.tfplan
# Stop unless only the instance policy, launch template and ASG update in place.
terraform -chdir=infra/application apply activate.tfplan
```

#### Replace one application host at a time

Activation adds only the dedicated cache secret read, updates launch template user data and points the existing ASG at the new version. Terraform does not start an instance refresh. The group uses EC2 health, so a fixed delay cannot guarantee application readiness. Confirm the same two hosts are still serving after apply. Sample `/health/ready` through the ALB throughout, recording timestamps, HTTP codes and connection errors. Keep the healthy survivor and stop on failed validation. Require 45 consecutive successful one-second probes before each replacement.

In a dedicated PowerShell window, start this read-only sampler before activation. Keep it running during replacement. Stop it with Ctrl+C when finished. For a tunnel handoff, start another copy with the temporary port and verify it before closing the old tunnel.

```powershell
$port = 9090
$streak = 0
while ($true) {
    $start = [DateTime]::UtcNow
    try {
        $code = (Invoke-WebRequest "http://127.0.0.1:$port/health/ready" -TimeoutSec 2 -DisableKeepAlive -SkipHttpErrorCheck).StatusCode
    } catch { $code = 'connection error' }
    if ($code -eq 200) { $streak++ } else { $streak = 0 }
    "$($start.ToString('o')) $code consecutive successes=$streak"
    Start-Sleep -Milliseconds ([Math]::Max(0, [int](1000 - ([DateTime]::UtcNow - $start).TotalMilliseconds)))
}
```

Identify the 9090 forwarding host from the session target and local plugin process. Extract only the target ID because the full Session Manager command line can contain sensitive information.

```powershell
$listener = Get-NetTCPConnection -State Listen -LocalPort 9090 | Select-Object -First 1
$plugin = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
$forwarder = [regex]::Match($plugin.CommandLine, '\bi-[0-9a-f]{17}\b').Value
$forwarder
```

Match the ID to the active forwarding session and ASG membership. Stop if missing or ambiguous. Choose the **other original** first. Run this command once per replacement, never in a loop. Recheck the tunnel and the two current group members each time.

```powershell
$retire = Read-Host 'Verified original instance ID outside the active tunnel'
$members = @((aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names $group --output json | ConvertFrom-Json).AutoScalingGroups[0].Instances.InstanceId)
if ($group -cne 'phishtrace-demo' -or $members.Count -ne 2 -or $forwarder -notin $members -or
    $retire -notin $members -or $retire -eq $forwarder) { throw 'Check fleet membership and the tunnel target.' }
aws autoscaling terminate-instance-in-auto-scaling-group --instance-id $retire --no-should-decrement-desired-capacity
```

Recheck group membership above. Wait for the new ID to use the intended template version and reach Healthy and InService. Verify both EC2 checks, both target IDs and SSM before opening a shell on the replacement.

```powershell
$replacement = Read-Host 'Verified new instance ID'
aws ec2 wait instance-status-ok --instance-ids $replacement
aws ec2 describe-instance-status --instance-ids $replacement --query 'InstanceStatuses[].[SystemStatus.Status,InstanceStatus.Status]'
aws elbv2 describe-target-health --target-group-arn $deployment.target_group --query 'TargetHealthDescriptions[].[Target.Id,TargetHealth.State]'
.\infra\scripts\Access-PhishTrace.ps1 -Mode Check
aws ssm start-session --target $replacement
```

In the authorized shell verify the container is running at the selected digest and local readiness returns 200. Use the hostname to identify its application log stream.

```bash
hostname
systemctl is-active phishtrace
sudo -n docker inspect --format '{{.State.Running}} {{.Config.Image}}' phishtrace
curl -fsS -o /dev/null -w '%{http_code}\n' http://localhost:8000/health/ready
exit
```

Send repeated GETs to `/api/v1/stats` via the tunnel. Readiness verifies PostgreSQL even when the cache is unavailable.

```powershell
1..12 | ForEach-Object {
    $response = Invoke-WebRequest http://127.0.0.1:9090/api/v1/stats -TimeoutSec 7
    $response.Headers['X-Request-ID']
}
```

In Logs Insights select `/phishtrace/demo/application` and the last five minutes. Match the request IDs to the replacement's hostname. Require a hit with zero aggregations and check for fallback. If all requests reached the old host, repeat the reads. Confirm history and follow the [cache verification guide](../docs/performance.md#aws-rollout).

```text
fields @timestamp, @logStream, request_id, cache_status, db_aggregations, duration_ms
| filter route = "/api/v1/stats" and status = 200
| sort @timestamp desc
| limit 50
```

Open a temporary tunnel using step 5 with the new zone and port 9091. Verify readiness and move probes there before closing the original 9090 tunnel. Reopen 9090 through the new host, verify it, move probes back and close only the temporary tunnel. Repeat the full gate before replacing the remaining original, then verify the second host the same way. Confirm desired capacity two, no refresh, seven alarms OK, 23 widgets and both Terraform plans clean.

For a failed first replacement, leave the survivor running. To roll back, select the previous release digest and `prepare`, review a fresh plan and restore the previous configuration. Replace only the failed host through the same gate. If an enabled host still serves, keep its secret access until healthy replacements can take traffic. Never reuse an old plan.

During the cache activation rehearsal, the two new targets passed the full EC2 and ALB health checks about 255 and 263 seconds after their respective replacement requests. The former 180-second warmup would have elapsed before either target was confirmed ready. See [observed availability and cache results](../docs/performance.md#live-aws-validation).

### 6. Retire the deployment

**Destructive.** Proceed only when the project can be retired. Capture sanitized evidence first. Use the [same preflight](#read-only-validation) before changing selectors.

Close only project SSM sessions. Save and review each teardown plan separately before the corresponding apply. Confirm the AWS profile, region and project names. Back up both states to a private encrypted location outside Git before teardown. Preserve the provider lockfiles and never restore a pre-deletion state over a fresh deployment. A teardown permanently discards historical data at the database stage.

For full shutdown retire the fleet, monitoring and cache together, keeping ECR until ASG termination completes. Expect 26 removals from a full stack (17 fleet and monitoring plus nine cache), with no additions or updates. For a partial stack, verify the exact inventory first. Do not apply a previous full-root preview after staging changes. Keep the existing digest privately until shutdown is verified.

```powershell
Set-Content infra/application/cache.auto.tfvars 'cache_mode = "off"'
Set-Content infra/application/release.auto.tfvars.json '{"image_digest":null}'
terraform -chdir=infra/application plan -out=retire.tfplan
# Confirm only fleet, monitoring and existing cache resources would be removed.
terraform -chdir=infra/application apply retire.tfplan
aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names phishtrace-demo --query 'length(AutoScalingGroups)'
```

Wait for zero ASGs and terminated fleet instances. ECR refuses deletion while nonempty. Verify the repository belongs to this root, inspect the project tags and delete only verified project release tags. Repeat the tag check and deletion for each release before planning registry removal. Never empty unrelated repositories.

```powershell
aws ecr list-images --profile phishtrace --region eu-north-1 --repository-name phishtrace-demo --query 'imageIds[].imageTag'
$tag = Read-Host 'Reviewed release tag to remove'
if ($tag -cnotmatch '^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}$') { throw 'Invalid tag' }
aws ecr batch-delete-image --profile phishtrace --region eu-north-1 --repository-name phishtrace-demo --image-ids "imageTag=$tag" --query 'failures[].failureCode'
aws ecr list-images --repository-name phishtrace-demo --query 'length(imageIds)'
# Require zero images. Stop for separate review of any untagged manifests.
terraform -chdir=infra/application plan -destroy -out=remove-registry.tfplan
terraform -chdir=infra/application apply remove-registry.tfplan
terraform -chdir=infra/application state list
```

**Choose one foundation path.** For complete teardown skip the retention block below and go directly to [full removal](#full-removal).

<details>
<summary>Retain only the ten RDS resources for a later demonstration · charges continue</summary>

After the application root is empty, remove the additional networking and runtime secret. A future deployment must initialize the new runtime secret again.

```powershell
Set-Content infra/foundation/live.auto.tfvars 'enable_application_network = false'
terraform -chdir=infra/foundation plan -out=retain-db.tfplan
# Stop if anything besides the 17 additions would be removed.
terraform -chdir=infra/foundation apply retain-db.tfplan
```

</details>

#### Full removal

Require an empty application root and a plan removing only the remaining foundation resources (27 for a full deployment or 10 after retention). The foundation skips the final snapshot, deletes automated backups, has no deletion protection and explicitly schedules immediate removal of the runtime secret. RDS owns its master secret. This is for disposable synthetic data only.

```powershell
terraform -chdir=infra/foundation plan -destroy -out=remove-foundation.tfplan
terraform -chdir=infra/foundation apply remove-foundation.tfplan
terraform -chdir=infra/application state list
terraform -chdir=infra/foundation state list
```

Independently check the regional service inventories for the phishtrace-demo names and Project tag. Verify EC2 instances, EBS volumes, ENIs, ASG, templates, ALB, target groups, repositories, log groups, roles, instance profiles, databases, snapshots, secrets and networking. Wait for asynchronous deletion to finish. Verify cumulative charges and remaining Free Plan credit after billing updates. Keep the state files until verified.

After **full** teardown, expect zero for these spot checks. An authorization error is an unknown result. Also verify the cache subnet group, user group, user, security group and secret in their consoles. Check pending deletions, retained RDS snapshots and the VPC separately. Tag queries alone can miss untagged resources.

```powershell
aws elasticache describe-replication-groups --query "length(ReplicationGroups[?starts_with(ReplicationGroupId, 'phishtrace-demo')])"
aws elasticache describe-cache-clusters --query "length(CacheClusters[?starts_with(CacheClusterId, 'phishtrace-demo')])"
aws rds describe-db-instances --query "length(DBInstances[?DBInstanceIdentifier=='phishtrace-demo-postgres'])"
aws elbv2 describe-load-balancers --query "length(LoadBalancers[?LoadBalancerName=='phishtrace-demo'])"
aws ecr describe-repositories --query "length(repositories[?repositoryName=='phishtrace-demo'])"
aws cloudwatch describe-alarms --alarm-name-prefix phishtrace-demo- --query 'length(MetricAlarms)'
aws cloudwatch list-dashboards --dashboard-name-prefix phishtrace-demo- --query 'length(DashboardEntries)'
aws logs describe-log-groups --log-group-name-prefix /phishtrace/demo/ --query 'length(logGroups)'
```

## Operations

Before reusing names, wait for RDS, ALB, ASG, cache users and groups, IAM profile and repository deletion to finish. Allow time for network interfaces to detach and IAM changes to propagate. The runtime and cache secrets use generated suffixes and zero recovery days. Deletion is asynchronous. RDS removes its own managed secret. The application log group and stored logs are removed with the fleet. Keep shared AWS service-linked roles, historical account metrics and audit records. Terraform releases management of the default security group and AWS removes it with the VPC.

See [CloudWatch monitoring](monitoring.md) for dashboard interpretation, alarms, costs and six Logs Insights queries.
