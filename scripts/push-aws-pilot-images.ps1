param(
    [string]$Region = "ap-southeast-2",
    [string]$Tag = ""
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
$terraformDir = Join-Path $repoRoot "infra/terraform/pilot"

if ([string]::IsNullOrWhiteSpace($Tag)) {
    $commit = (& git -C $repoRoot rev-parse --short=12 HEAD).Trim()
    if ($LASTEXITCODE -ne 0) { throw "Could not read the current Git commit. Pass -Tag explicitly if building a source snapshot." }
    $Tag = "manual-$commit-$(Get-Date -Format 'yyyyMMddHHmmss')"
}
if ($Tag -notmatch "^[A-Za-z0-9_.-]{1,64}$") { throw "Tag must contain only letters, numbers, periods, underscores, or hyphens." }

$accountId = (& aws sts get-caller-identity --query Account --output text).Trim()
if ($LASTEXITCODE -ne 0 -or $accountId -notmatch "^\d{12}$") { throw "AWS CLI is not authenticated to an account." }

$backendRepository = (& terraform "-chdir=$terraformDir" output -raw backend_ecr_repository_url).Trim()
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($backendRepository)) { throw "Apply the pilot Terraform stack before pushing images." }
$frontendRepository = (& terraform "-chdir=$terraformDir" output -raw frontend_ecr_repository_url).Trim()
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($frontendRepository)) { throw "Terraform did not return the frontend ECR repository." }

& aws ecr get-login-password --region $Region | & docker login --username AWS --password-stdin "$accountId.dkr.ecr.$Region.amazonaws.com"
if ($LASTEXITCODE -ne 0) { throw "ECR login failed." }

$backendImage = "${backendRepository}:$Tag"
$frontendImage = "${frontendRepository}:$Tag"
& docker build -f (Join-Path $repoRoot "backend/Dockerfile") -t $backendImage (Join-Path $repoRoot "backend")
if ($LASTEXITCODE -ne 0) { throw "Backend image build failed." }
& docker build -f (Join-Path $repoRoot "frontend/Dockerfile.pilot") -t $frontendImage (Join-Path $repoRoot "frontend")
if ($LASTEXITCODE -ne 0) { throw "Frontend image build failed." }
& docker push $backendImage
if ($LASTEXITCODE -ne 0) { throw "Backend image push failed." }
& docker push $frontendImage
if ($LASTEXITCODE -ne 0) { throw "Frontend image push failed." }

Write-Output "Pushed immutable pilot images with tag $Tag"
Write-Output "Backend: $backendImage"
Write-Output "Frontend: $frontendImage"
