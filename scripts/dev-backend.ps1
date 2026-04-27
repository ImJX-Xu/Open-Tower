[CmdletBinding()]
param(
    [string]$HostName = "127.0.0.1",
    [int]$Port = 8765
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendRoot = Join-Path $RepoRoot "backend"

Push-Location $BackendRoot
try {
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) {
        & py -3 -m opentower_cli serve-api --host $HostName --port $Port
    } else {
        & python -m opentower_cli serve-api --host $HostName --port $Port
    }

    if ($LASTEXITCODE -ne 0) {
        throw "Backend API exited with code $LASTEXITCODE."
    }
} finally {
    Pop-Location
}
