#Requires -Version 7.4
[CmdletBinding()]
param(
    [ValidateSet('Database','Dashboard','Check')][string]$Mode='Check',
    [ValidateRange(1024,65535)][int]$LocalPort,
    [ValidateSet('eu-north-1a','eu-north-1b','eu-north-1c')][string]$Zone
)
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
function Read-Cloud([string[]]$Arguments) {
    aws @Arguments --region eu-north-1 --profile phishtrace --output json --no-cli-pager | ConvertFrom-Json
}
$deployment = terraform "-chdir=$PSScriptRoot/../application" output -json deployment | ConvertFrom-Json
$identity = Read-Cloud @('sts','get-caller-identity')
if ($deployment.asg -cne 'phishtrace-demo' -or
    !$deployment.target_group.StartsWith("arn:aws:elasticloadbalancing:eu-north-1:$($identity.Account):targetgroup/phishtrace-demo/") -or
    $deployment.alb -notmatch '^internal-phishtrace-demo-[0-9]+\.eu-north-1\.elb\.amazonaws\.com$') {
    throw 'Check the profile and application deployment output before opening a session.'
}
if ($Mode -eq 'Check' -and $Zone) { throw 'Check requires both zones. Omit -Zone.' }
$deadline = (Get-Date).AddMinutes(10)
do {
    $group = (Read-Cloud @('autoscaling','describe-auto-scaling-groups','--auto-scaling-group-names',$deployment.asg)).AutoScalingGroups[0]
    $online = (Read-Cloud @('ssm','describe-instance-information','--filters','Key=PingStatus,Values=Online')).InstanceInformationList.InstanceId
    $nodes = @($group.Instances | Where-Object {
        $_.LifecycleState -eq 'InService' -and $_.InstanceId -in $online -and (!$Zone -or $_.AvailabilityZone -eq $Zone)
    })
    # Database setup must work before the first migration makes the ALB healthy.
    if ($Mode -ne 'Database') {
        $targets = (Read-Cloud @('elbv2','describe-target-health','--target-group-arn',$deployment.target_group)).TargetHealthDescriptions
        $healthy = @($targets | Where-Object { $_.TargetHealth.State -eq 'healthy' } | ForEach-Object { $_.Target.Id })
        $nodes = @($nodes | Where-Object { $_.InstanceId -in $healthy })
    }
    if ($Mode -eq 'Check') {
        if ($nodes.Count -eq 2 -and ($nodes.AvailabilityZone | Sort-Object -Unique).Count -eq 2) {
            Write-Output 'Two healthy targets in distinct zones, both online in SSM.'
            return
        }
    } elseif ($nodes.Count) { break }
    Start-Sleep -Seconds 10
} while ((Get-Date) -lt $deadline)
if (!$nodes.Count -or $Mode -eq 'Check') { throw 'Timed out waiting for eligible nodes. Check ASG, SSM and target health.' }

if ($Mode -eq 'Database') {
    $destination = (terraform "-chdir=$PSScriptRoot/../foundation" output -json database | ConvertFrom-Json).host
    $database = Read-Cloud @('rds','describe-db-instances','--db-instance-identifier','phishtrace-demo-postgres')
    if (!$destination -or $destination -cne $database.DBInstances[0].Endpoint.Address) {
        throw 'Database endpoint does not match the active profile.'
    }
    $remotePort = 5432
    if (!$LocalPort) { $LocalPort = 15432 }
} else {
    $destination = $deployment.alb
    $remotePort = 80
    if (!$LocalPort) { $LocalPort = 18080 }
}
if (Get-NetTCPConnection -LocalPort $LocalPort -State Listen -ErrorAction SilentlyContinue) {
    throw 'Local tunnel port already in use. Choose another -LocalPort.'
}
$node = $nodes | Sort-Object AvailabilityZone | Select-Object -First 1
Write-Output "Forwarding $Mode on 127.0.0.1 via $($node.AvailabilityZone), local port $LocalPort. Keep this window open."
aws ssm start-session --profile phishtrace --region eu-north-1 --target $node.InstanceId --document-name AWS-StartPortForwardingSessionToRemoteHost --parameters "host=$destination,portNumber=$remotePort,localPortNumber=$LocalPort"
