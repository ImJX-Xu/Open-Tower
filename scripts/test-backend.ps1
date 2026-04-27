[CmdletBinding()]
param(
    [switch]$Wsl
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendRoot = Join-Path $RepoRoot "backend"

if ($Wsl) {
    $windowsBackendRoot = $BackendRoot.Replace("\", "/")
    $wslBackendRoot = (& wsl.exe wslpath -a $windowsBackendRoot).Trim()
    $escapedBackendRoot = $wslBackendRoot.Replace("'", "'\''")
    & wsl.exe -e bash -lc "cd '$escapedBackendRoot' && python3 -m pytest -q tests"
} else {
    Push-Location $BackendRoot
    try {
        $py = Get-Command py -ErrorAction SilentlyContinue
        if ($py) {
            & py -3 -m pytest -q tests
        } else {
            & python -m pytest -q tests
        }
    } finally {
        Pop-Location
    }
}

if ($LASTEXITCODE -ne 0) {
    throw "Backend tests failed with code $LASTEXITCODE."
}
