# FoX Usage Swap - update cswap (claude-swap) in its own console window.
# `cswap upgrade` cannot replace its own running .exe on Windows, so the app
# runs the package manager directly while it pauses its own cswap calls.
param(
    [Parameter(Mandatory = $true)][ValidateSet("uv", "pipx")][string]$Tool,
    [Parameter(Mandatory = $true)][string]$ToolPath,
    [Parameter(Mandatory = $true)][string]$Cswap
)

$ErrorActionPreference = "Continue"
$Host.UI.RawUI.WindowTitle = "FoX Usage Swap - update cswap"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

Write-Host ""
Write-Host "  FoX Usage Swap - updating cswap" -ForegroundColor Cyan
Write-Host ""
$before = (& $Cswap --version 2>$null) -join " "
Write-Host "  Installed: $before" -ForegroundColor Gray
Write-Host ""

if ($Tool -eq "uv") { & $ToolPath tool upgrade claude-swap } else { & $ToolPath upgrade claude-swap }
$code = $LASTEXITCODE

$after = (& $Cswap --version 2>$null) -join " "
Write-Host ""
if ($code -eq 0) {
    Write-Host "  Now installed: $after" -ForegroundColor Green
    if ($after -eq $before) {
        Write-Host "  Nothing changed. If a newer release exists, uv may hold it back for a few days;" -ForegroundColor Yellow
        Write-Host "  run:  uv tool upgrade claude-swap --exclude-newer `"0 days`"" -ForegroundColor Yellow
    }
} else {
    Write-Host "  The update did not finish (exit code $code). Close any terminal running cswap and try again." -ForegroundColor Yellow
}
Write-Host ""
Read-Host "  Press Enter to close" | Out-Null
exit $code
