# Requires PowerShell 7.4+. Run after the registry-only deployment.
#Requires -Version 7.4
[CmdletBinding(SupportsShouldProcess)]
param([Parameter(Mandatory)][ValidatePattern('^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}$')][string]$Tag)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$root = Resolve-Path "$PSScriptRoot/../.."
$app = "$root/infra/application"
$repo = terraform "-chdir=$app" output -raw repository_url
$registry = $repo.Split('/')[0]
$account = aws sts get-caller-identity --profile phishtrace --region eu-north-1 --query Account --output text
if ($repo -cne "$account.dkr.ecr.eu-north-1.amazonaws.com/phishtrace-demo") {
    throw 'The registry does not match the selected account and region.'
}
if (!$PSCmdlet.ShouldProcess('PhishTrace ECR', "Build and publish immutable tag $Tag")) { return }

$image = "$repo`:$Tag"
docker build --platform linux/amd64 --provenance=false --tag $image $root
# Separate the short-lived registry login from the normal Docker credential store.
$config = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))
try {
    aws ecr get-login-password --profile phishtrace --region eu-north-1 |
        docker --config $config.FullName login --username AWS --password-stdin $registry
    docker --config $config.FullName push $image
    # Pin what ECR will serve to new instances, independently of the local Docker tag.
    $digest = aws ecr describe-images --profile phishtrace --region eu-north-1 --repository-name phishtrace-demo --image-ids "imageTag=$Tag" --query 'imageDetails[0].imageDigest' --output text
    if ($digest -cnotmatch '^sha256:[a-f0-9]{64}$') { throw 'Release digest unavailable.' }
    @{image_digest=$digest} | ConvertTo-Json | Set-Content "$app/release.auto.tfvars.json" -Encoding utf8
    Write-Output 'Digest verified and recorded locally. Review a new application plan.'
} finally {
    docker --config $config.FullName logout $registry
}
