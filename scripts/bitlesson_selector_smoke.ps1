$ErrorActionPreference = "Stop"

$tempRoot = Join-Path $env:USERPROFILE ".codex\memories\tmp"
New-Item -ItemType Directory -Force -Path $tempRoot | Out-Null
$env:TMP = $tempRoot
$env:TEMP = $tempRoot
$env:TMPDIR = $tempRoot

$powerShellResult = & bitlesson-selector
$powerShellExit = $LASTEXITCODE
if ($powerShellExit -ne 0) {
    throw "PowerShell bitlesson-selector failed with exit code $powerShellExit"
}

$gitBashResult = & 'C:\Program Files\Git\usr\bin\bash.exe' -lc 'command -v bitlesson-selector >/dev/null 2>&1 && bitlesson-selector'
$gitBashExit = $LASTEXITCODE
if ($gitBashExit -ne 0) {
    throw "Git Bash bitlesson-selector failed with exit code $gitBashExit"
}

Write-Output "powershell=$powerShellResult"
Write-Output "git_bash=$gitBashResult"
