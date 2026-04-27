[CmdletBinding()]
param(
    [switch]$BackendInWsl
)

$ErrorActionPreference = "Stop"

if ($BackendInWsl) {
    & (Join-Path $PSScriptRoot "test-backend.ps1") -Wsl
} else {
    & (Join-Path $PSScriptRoot "test-backend.ps1")
}

& (Join-Path $PSScriptRoot "build-frontend.ps1")
