[CmdletBinding()]
param(
    [string]$HostName = "127.0.0.1"
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$FrontendRoot = Join-Path $RepoRoot "frontend"

Push-Location $FrontendRoot
try {
    if (-not (Test-Path -LiteralPath "node_modules")) {
        npm ci
        if ($LASTEXITCODE -ne 0) {
            throw "npm ci failed with code $LASTEXITCODE."
        }
    }

    npm run dev -- --host $HostName
    if ($LASTEXITCODE -ne 0) {
        throw "Frontend dev server exited with code $LASTEXITCODE."
    }
} finally {
    Pop-Location
}
