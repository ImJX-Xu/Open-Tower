[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ConsoleArgs = @()
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$runtimePath = Join-Path $repoRoot "runtime"

if ([string]::IsNullOrWhiteSpace($env:PYTHONPATH)) {
    $env:PYTHONPATH = $runtimePath
} elseif (-not (($env:PYTHONPATH -split ";") -contains $runtimePath)) {
    $env:PYTHONPATH = "$runtimePath;$($env:PYTHONPATH)"
}

Set-Location $repoRoot

$py = Get-Command py -ErrorAction SilentlyContinue
if ($py) {
    & py -3 -m opentower_cli @ConsoleArgs
    exit $LASTEXITCODE
}

$python = Get-Command python -ErrorAction SilentlyContinue
if ($python) {
    & python -m opentower_cli @ConsoleArgs
    exit $LASTEXITCODE
}

throw "Python was not found on PATH."
