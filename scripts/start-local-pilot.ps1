param()
$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
$settings = Join-Path $project "pilot.env.local"
if (-not (Test-Path -LiteralPath $settings)) {
    $lines = foreach ($name in "PILOT_DB_PASSWORD","PILOT_JWT_SECRET","PILOT_PII_KEY") {
        $bytes = New-Object byte[] 32
        $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
        try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
        $name + "=" + ([BitConverter]::ToString($bytes) -replace "-", "")
    }
    $file = [IO.File]::Open($settings, [IO.FileMode]::CreateNew)
    try {
        $writer = New-Object IO.StreamWriter($file)
        foreach ($line in $lines) { $writer.WriteLine($line) }
        $writer.Flush()
    } finally { $file.Dispose() }
}
docker compose --env-file $settings -f (Join-Path $project "compose.pilot.yml") up --build -d --wait
if ($LASTEXITCODE -ne 0) { throw "Pilot startup failed. Inspect the Compose logs." }
Write-Output "Open http://localhost:5180 to use the local pilot."
