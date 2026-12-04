# FoX Usage Swap - sign-in helper (re-login an account, or add a new one).
# Opened by the app in its own console window. Runs `cswap login` (cswap 1.3+),
# which signs in through Claude Code in a separate scratch profile: the account
# Claude Code is using right now stays signed in and nothing is switched.
param(
    [Parameter(Mandatory = $true)][string]$Cswap,
    [string]$ClaudeDir = "",         # folder holding claude.exe, added to PATH for cswap
    [int]$Number = 0,                # slot to sign in again; 0 = add a new account
    [string]$Label = "",             # name shown in the window title
    [string]$Alias = "",             # alias for a new account
    [switch]$Browser                 # let Claude Code open the default browser
)

$ErrorActionPreference = "Continue"
$target = if ($Number -gt 0) { if ($Label) { $Label } else { "account #$Number" } } else { "a new account" }
$Host.UI.RawUI.WindowTitle = "FoX Usage Swap sign-in - $target"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
if ($ClaudeDir -and (Test-Path $ClaudeDir)) { $env:PATH = "$ClaudeDir;$env:PATH" }

function Finish([int]$code) {
    Write-Host ""
    if ($code -eq 0) { Write-Host "  Done. The app picks up the new login on its next refresh." -ForegroundColor Green }
    else { Write-Host "  Sign-in did not finish. Nothing else was changed." -ForegroundColor Yellow }
    Write-Host ""
    Read-Host "  Press Enter to close" | Out-Null
    exit $code
}

Clear-Host
Write-Host ""
Write-Host "  FoX Usage Swap - sign in to $target" -ForegroundColor Cyan
Write-Host "  The account Claude Code is using now stays signed in." -ForegroundColor Gray
Write-Host ""
if (-not $Browser) {
    Write-Host "  cswap prints a sign-in link below. Open it in a PRIVATE browser window," -ForegroundColor White
    Write-Host "  sign in as $target, then paste the code the page shows back here." -ForegroundColor White
    Write-Host ""
}

$cswapArgs = @("login")
if ($Number -gt 0) { $cswapArgs += [string]$Number }
if ($Alias) { $cswapArgs += @("--alias", $Alias) }
if ($Browser) { $cswapArgs += "--browser" }
& $Cswap @cswapArgs
Finish $LASTEXITCODE
