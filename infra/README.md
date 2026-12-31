# PhishTrace infrastructure

Two Terraform roots use independent local state in their respective default workspaces on one protected workstation. The foundation owns PostgreSQL and networking. The application root starts with ECR and adds an optional fleet after publication. A single module gates the entire fleet on an immutable digest. It reads the foundation's local outputs and never retrieves database passwords through Terraform.

## Rehearsal order

Use PowerShell 7.4+ from the repository root with Terraform 1.17.3, AWS CLI v2, the Session Manager plugin, Docker Desktop in Linux mode and Python 3.12. Use the same revision throughout. For a fresh rebuild, complete the preflight below, reset local flags only after verifying an empty environment, then follow steps 1–5 and the optional cache step 5a. Stop on a failed command or unexpected plan. Obtain approval before each deployment or deletion.

## Read-only validation

The fleet defaults to caching off. Registry-only mode requires `off`. For an existing deployment, retain the current private variables and inspect both plans before choosing a stage.

Use Terraform 1.11 or later in the 1.x series, a current AWS CLI and the temporary `phishtrace` profile. Run in PowerShell at the repository root. If the identity check fails because the session expired, renew with `aws login --profile phishtrace`. Never paste CLI output containing identity or resource identifiers into public issues.

```powershell
$env:AWS_PROFILE = 'phishtrace'
$env:AWS_REGION = 'eu-north-1'
aws sts get-caller-identity --query 'length(Account)' --output text
aws freetier get-account-plan-state --region us-east-1 --query '[accountPlanType,accountPlanStatus,accountPlanRemainingCredits.amount]'
terraform fmt -recursive -check infra
terraform -chdir=infra/foundation init -lockfile=readonly
terraform -chdir=infra/application init -lockfile=readonly
terraform -chdir=infra/foundation validate
terraform -chdir=infra/application validate
terraform -chdir=infra/foundation state list
terraform -chdir=infra/application state list
```

Verify the caller against the expected account privately. A missing state file on a new workstation does not prove AWS is empty. Check both service inventories and state before any reset. Restore missing state if resources still exist. To inspect an existing environment, run `terraform -chdir=infra/foundation plan` and `terraform -chdir=infra/application plan`. A null digest plans fleet removal.

Keep both local states and their backups on a protected, encrypted workstation. Use one operator and one run at a time. Keep state until cleanup is verified. For approved changes, save plans only under the ignored *.tfplan names below. Keep them private and retire them after use. Never print sensitive outputs, enable debug logging or pass passwords as Terraform variables. Sensitive outputs mask resource metadata on the console, but state still contains identifiers. Only provider dependency lockfiles belong in version control. Keep the repository public and sanitize screenshots.

## Operator runbook for an approved deployment

### Fleet deployment

For an existing healthy fleet, complete preflight and go to step 5. For a new deployment, review each plan and obtain approval before provisioning. Run from the project root in PowerShell 7.4 or newer. Keep the local state and ignored variable files on this workstation. Use a single operator. Set the profile and region as above in each window. Use Docker Desktop in Linux mode, Python 3.12, a current AWS CLI and the [Windows Session Manager plugin](https://docs.aws.amazon.com/systems-manager/latest/userguide/install-plugin-windows.html). Renew an expired temporary session before starting. Confirm the account is still on the Free Plan. Do not change plans or payment settings.

### 1. Prepare the release workstation

```powershell
py -3.12 -m venv .venv # only when missing
session-manager-plugin --version
docker version
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt "boto3[crt]>=1.41,<2"
terraform -chdir=infra/application test
```

The SDK with CRT is an operator dependency for [temporary login credentials](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html). It is excluded from the image. Use the same checked-out revision for publication and migration. Test the mock fleet with Terraform 1.17.3. The test uses a plan only and makes no AWS calls.

### 2. Create PostgreSQL, extend networking and create the registry

Only after full teardown or on a verified empty account, reset the ignored stage selectors. This prevents a stale digest lookup, unintended networking or a cache rollout. Retain state, backups and dependency lockfiles.

```powershell
Set-Content infra/foundation/live.auto.tfvars 'enable_application_network = false'
Set-Content infra/application/release.auto.tfvars.json '{"image_digest":null}'
Set-Content infra/application/cache.auto.tfvars 'cache_mode = "off"'
terraform -chdir=infra/foundation plan -out=database.tfplan
# Review exactly ten additions and zero updates or deletions before proceeding.
terraform -chdir=infra/foundation apply database.tfplan
terraform -chdir=infra/foundation plan -detailed-exitcode
```

Wait for RDS to be available and the follow-up plan to exit 0. Do not repeat the initial database deployment. First verify the existing ten-resource state is present. The following first-deployment commands persist live mode in an ignored file. Keep the setting until the fleet is removed.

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

The publisher records the registry digest in ignored `infra/application/release.auto.tfvars.json`. The plan checks that digest in ECR. Inspect the actual plan for the IAM role, inline policy, instance profile, log group, launch template, ASG, internal ALB, listener and target group. A fresh fleet now adds 17 resources including the dashboard and seven alarms. An existing six-alarm fleet should add only one alarm and update the dashboard. Stop on other changes. Only after review and approval run the following.

```powershell
terraform -chdir=infra/application apply fleet.tfplan
```

ASG capacity is fixed at two with balanced-only distribution. It uses EC2 health, independently of database readiness. Hosts start SSM first. The systemd unit installs Docker, pulls by digest, mounts the regional CA and a read-only runtime password file under /run, and restarts after sustained liveness failures. An empty secret before initialization causes retries every 20 seconds. The ALB checks /health/ready every 15 seconds. Database failure alone should not trigger instance replacement. CloudWatch receives container output with one stream per host and three-day retention. The instance role permits host metrics only under PhishTrace/Host. The fleet includes the CloudWatch dashboard and alarms. Allow the first hosts time to reach SSM before step 4. Do not wait for ALB readiness until after database initialization. No guest metrics agent is installed.

#### If the first ASG creation reports AccessDenied

The first deployment recorded a service-linked role assumption failure during load balancer validation. Auto Scaling retried successfully. The timing was consistent with role propagation, but the cause was not proven. Do not grant extra permissions or rerun a stale plan. Check the Auto Scaling activity history, the AWSServiceRoleForAutoScaling trust relationship, both zones, instance checks, target registration and launch template version. Distinguish EC2 health from pending database readiness.

If both instances recover, inspect a fresh plan and the exact address from `terraform -chdir=infra/application state list`. Back up state outside the repository with restricted access. Only after separately approving recovery and proving on an isolated copy that the taint alone causes replacement, use `terraform -chdir=infra/application untaint 'module.fleet[0].aws_autoscaling_group.app'`. If the deployment output is missing, save a refresh-only plan, review all state differences and apply only that plan after approval. Recheck both roots. If launch attempts keep failing, investigate IAM and account restrictions before proceeding.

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

From a second window run:

```powershell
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

For a live walkthrough, upload `samples/synthetic/combined.eml`, open its history entry, and check the activity log. Compare the request ID from the browser response with the structured logs in [CloudWatch](monitoring.md). Show both target states and the [measured recovery timeline](../docs/failover-test.md) without disrupting a running host.

Session Manager forwarding uses StartSession. Run Command previously returned per-node AccessDenied even after SendCommand was accepted. The exact policy cause was not established. Check CloudTrail, document and target authorization, and SSM session status independently. An online node does not establish shell or sudo access. Use only authorized session types. Do not expand the instance role to resolve an operator denial.

### 5a. Prepare and activate Valkey after separate approval

#### Account prerequisite

Before the first [cache preparation](../docs/performance.md#aws-rollout), confirm the intended AWS account and obtain approval to create the role if missing. This AWS-managed service-linked role is shared at account level, outside Terraform management. Leave it in place during project teardown. Skip this step for deployments without caching.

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

The step 3 image already contains the optional client when built from this revision. Keep the same digest. Run these commands one stage at a time, inspecting each saved plan before applying. From a clean deployment preparation adds nine resources and appends three widgets to the existing dashboard. With the seven cache dependencies already present, expect only two additions and one dashboard update.

```powershell
Set-Content infra/application/cache.auto.tfvars 'cache_mode = "prepare"'
terraform -chdir=infra/application plan -out=prepare.tfplan
terraform -chdir=infra/application show prepare.tfplan
terraform -chdir=infra/application apply prepare.tfplan
aws elasticache describe-replication-groups --replication-group-id phishtrace-demo-stats --query 'ReplicationGroups[0].[Status,AtRestEncryptionEnabled,TransitEncryptionEnabled,ClusterEnabled,MemberClusters]'
```

Confirm one available primary, both encryption settings true and cluster mode disabled. Keep the dashboard tunnel open. Preserve the current release digest in a private backup before selecting a new image. Verify both immutable digests in ECR. Record the previous template version and two original instance IDs privately. Check both instances are InService and healthy in separate zones, both ALB targets are healthy and no scaling activity or refresh is active. Compare scan and action history before and after deployment. Avoid writes during mixed versions because the old client cannot invalidate cached statistics.

```powershell
$group = 'phishtrace-demo'
$deployment = terraform -chdir=infra/application output -json deployment | ConvertFrom-Json
aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names $group --query 'AutoScalingGroups[0].Instances[].[InstanceId,AvailabilityZone,LaunchTemplate.Version,HealthStatus,LifecycleState]'
aws autoscaling describe-instance-refreshes --auto-scaling-group-name $group --query 'InstanceRefreshes[0].Status'
aws autoscaling describe-scaling-activities --auto-scaling-group-name $group --query 'Activities[?EndTime==null].StatusCode'
aws ssm describe-sessions --state Active --query 'Sessions[].[Target,DocumentName]'
.\infra\scripts\Access-PhishTrace.ps1 -Mode Check
terraform -chdir=infra/foundation plan
# After selecting the approved release in release.auto.tfvars.json
Set-Content infra/application/cache.auto.tfvars 'cache_mode = "enabled"'
terraform -chdir=infra/application plan -out=activate.tfplan
terraform -chdir=infra/application show activate.tfplan
# Only after approval of the three in-place updates
terraform -chdir=infra/application apply activate.tfplan
```

#### Replace one application host at a time

Activation adds only the dedicated cache secret read, updates launch template user data and points the existing ASG at the new version. Terraform does not start an instance refresh. The group uses EC2 health, so a fixed delay cannot guarantee application readiness. Confirm the same two hosts are still serving after apply. Sample `/health/ready` through the ALB throughout, recording timestamps, HTTP codes and connection errors. Keep the healthy survivor and stop on failed validation. Require 45 consecutive successful one-second probes before each replacement.

Identify the 9090 forwarding host from the session target and local plugin process. Extract only the target ID because the full Session Manager command line can contain sensitive information.

```powershell
$listener = Get-NetTCPConnection -State Listen -LocalPort 9090 | Select-Object -First 1
$plugin = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
$forwarder = [regex]::Match($plugin.CommandLine, '\bi-[0-9a-f]{17}\b').Value
$forwarder
```

Match the ID to the active forwarding session and ASG membership. Stop if missing or ambiguous. Choose the **other original** first. Run this command once per approved replacement, never in a loop.

```powershell
$retire = Read-Host 'Verified original instance ID outside the active tunnel'
if (!$forwarder -or $retire -eq $forwarder) { throw 'Check the tunnel target before proceeding.' }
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

In the authorized shell verify the container is running at the approved digest and local readiness returns 200. Use the hostname to identify its application log stream.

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

For a failed first replacement, leave the survivor running. After rollback approval select the previous release digest and `prepare`, review a fresh plan and restore the previous configuration. Replace only the failed host through the same gate. If an enabled host still serves, keep its secret access until healthy replacements can take traffic. Never reuse an old plan.

During the cache activation rehearsal, the two new targets passed the full EC2 and ALB health checks about 255 and 263 seconds after their respective replacement requests. The former 180-second warmup would have elapsed before either target was confirmed ready. See [observed availability and cache results](../docs/performance.md#live-aws-validation).

### 6. Retire after separate approval

Stop SSM sessions. Save and review each teardown plan separately before the corresponding apply. Confirm the AWS profile, region and project names. Back up both states to a private encrypted location outside Git before teardown. Preserve the provider lockfiles and never restore a pre-deletion state over a fresh deployment. A teardown permanently discards historical data at the database stage.

For full shutdown retire the fleet, monitoring and cache together, keeping ECR until ASG termination completes. Expect 17 fleet resources plus the actual cache inventory (seven dependencies during partial preparation or nine with the node). Do not apply a previous full-root preview after staging changes. Keep the existing digest privately until shutdown is verified.

```powershell
Set-Content infra/application/cache.auto.tfvars 'cache_mode = "off"'
Set-Content infra/application/release.auto.tfvars.json '{"image_digest":null}'
terraform -chdir=infra/application plan -out=retire.tfplan
# Confirm only fleet, monitoring and existing cache resources would be removed.
terraform -chdir=infra/application apply retire.tfplan
aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names phishtrace-demo --query 'length(AutoScalingGroups)'
```

Wait for zero ASGs and terminated fleet instances. ECR refuses deletion while nonempty. Verify the repository belongs to this root, inspect the project tags and delete only explicitly approved release tags. Repeat for additional approved tags if needed. Never empty unrelated repositories.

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

For a short rehearsal gap, keep the live foundation unchanged. To return to the initial ten resources only, remove the additional networking and runtime secret after the application root is empty:

```powershell
Set-Content infra/foundation/live.auto.tfvars 'enable_application_network = false'
terraform -chdir=infra/foundation plan -out=retain-db.tfplan
# Stop if anything besides the 17 additions would be removed.
terraform -chdir=infra/foundation apply retain-db.tfplan
```

For complete removal after the application root is empty, use the following instead. The foundation skips the final snapshot, deletes automated backups, has no deletion protection and explicitly schedules immediate removal of the runtime secret. RDS owns its master secret. This is for disposable synthetic data only.

```powershell
terraform -chdir=infra/foundation plan -destroy -out=remove-foundation.tfplan
terraform -chdir=infra/foundation apply remove-foundation.tfplan
terraform -chdir=infra/application state list
terraform -chdir=infra/foundation state list
```

Independently check the regional service inventories for the phishtrace-demo names and Project tag. Verify EC2 instances, EBS volumes, ENIs, ASG, templates, ALB, target groups, repositories, log groups, roles, instance profiles, databases, snapshots, secrets and networking. Wait for asynchronous deletion to finish. Check remaining Free Plan credit after billing updates. Keep the state files until verified.

## Operations

Before reusing names, wait for RDS, ALB, ASG, cache users and groups, IAM profile and repository deletion to finish. Allow time for network interfaces to detach and IAM changes to propagate. The runtime and cache secrets use generated suffixes and zero recovery days. Deletion is asynchronous. RDS removes its own managed secret. The application log group and stored logs are removed with the fleet. Keep shared AWS service-linked roles, historical account metrics and audit records. Terraform releases management of the default security group and AWS removes it with the VPC.

See [CloudWatch monitoring](monitoring.md) for dashboard interpretation, alarms, costs and six Logs Insights queries.
