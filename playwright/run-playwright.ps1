param(
  [switch]$KeepServices,
  [switch]$Headed
)

$ErrorActionPreference = "Stop"
$playwrightDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$composeFile = Join-Path $playwrightDir "docker-compose.yml"
$rootDir = Split-Path -Parent $playwrightDir
Push-Location $playwrightDir
try {
  Write-Host "Resetting the isolated Playwright database and services..."
  docker compose -f $composeFile down --remove-orphans
  if ($LASTEXITCODE -ne 0) { throw "Could not reset the isolated Playwright stack." }
  $databaseVolume = docker volume ls -q --filter "name=^playwright_playwright_pgdata$"
  if ($databaseVolume) {
    docker volume rm $databaseVolume
    if ($LASTEXITCODE -ne 0) { throw "Could not reset the isolated Playwright database volume." }
  }

  Write-Host "Starting isolated MarketFlow Playwright services..."
  docker compose -f $composeFile up -d --build
  if ($LASTEXITCODE -ne 0) { throw "Could not start the isolated Playwright stack." }

  $backendReady = $false
  for ($attempt = 0; $attempt -lt 90; $attempt++) {
    try {
      $health = Invoke-RestMethod -Uri "http://127.0.0.1:28000/health" -TimeoutSec 3
      if ($health.status -eq "healthy") { $backendReady = $true; break }
    } catch { Start-Sleep -Seconds 2 }
  }
  if (-not $backendReady) { docker compose -f $composeFile logs backend; throw "Playwright API did not become healthy." }

  docker compose -f $composeFile exec -T backend python /playwright/support/seed.py
  if ($LASTEXITCODE -ne 0) { throw "Could not seed the isolated Playwright database." }

  $frontendReady = $false
  for ($attempt = 0; $attempt -lt 60; $attempt++) {
    try {
      $null = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:25173/login/admin" -TimeoutSec 3
      $frontendReady = $true; break
    } catch { Start-Sleep -Seconds 2 }
  }
  if (-not $frontendReady) { docker compose -f $composeFile logs frontend; throw "Playwright frontend did not become reachable." }

  if (-not (Test-Path (Join-Path $playwrightDir "node_modules"))) {
    npm install
    if ($LASTEXITCODE -ne 0) { throw "Could not install Playwright project dependencies." }
  }
  npx playwright install chromium
  if ($LASTEXITCODE -ne 0) { throw "Could not install the Playwright Chromium browser." }

  $env:PLAYWRIGHT_BASE_URL = "http://127.0.0.1:25173"
  if ($Headed) { npx playwright test --headed }
  else { npx playwright test }
  $testExitCode = $LASTEXITCODE
  if ($testExitCode -ne 0) { throw "Playwright reported failing test cases (exit code $testExitCode). See playwright/test-results and playwright/playwright-report." }
  Write-Host "All 281 Playwright test cases passed (148 widget-registry + 132 application-wide + 1 end-to-end partner-to-run workflow)."
} finally {
  if (-not $KeepServices) {
    docker compose -f $composeFile down --remove-orphans
    $databaseVolume = docker volume ls -q --filter "name=^playwright_playwright_pgdata$"
    if ($databaseVolume) { docker volume rm $databaseVolume }
  } else {
    Write-Host "Isolated services left running by request."
  }
  Pop-Location
}
