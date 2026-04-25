$ErrorActionPreference = "Stop"

$powerShellResult = & bitlesson-selector
$gitBashResult = & 'C:\Program Files\Git\usr\bin\bash.exe' -lc 'bitlesson-selector'

Write-Output "powershell=$powerShellResult"
Write-Output "git_bash=$gitBashResult"
