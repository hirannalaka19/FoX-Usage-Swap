# FoX CSwap Usage - sign-in helper (re-login an account, or add a new one).
# Opened by the app in its own console window. Signs in through Claude Code,
# saves the login into cswap, then (optionally) switches back to the account
# that was active before.
param(
    [Parameter(Mandatory = $true)][string]$Claude,
    [Parameter(Mandatory = $true)][string]$Cswap,
    [ValidateSet("relogin", "add")][string]$Mode = "relogin",
    [string]$Email = "",
    [string]$Alias = "",
    [int]$RestoreNumber = 0
)
$label = if ($Mode -eq "add") { "add account" } else { "re-login" }
$target = if ($Email) { $Email } else { "a new account" }

$ErrorActionPreference = "Continue"
$Host.UI.RawUI.WindowTitle = "FoX CSwap $label - $target"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

function Write-Step([string]$n, [string]$text) {
    Write-Host ""
    Write-Host "  $n  " -NoNewline -ForegroundColor Black -BackgroundColor Cyan
    Write-Host "  $text" -ForegroundColor White
}
function Write-Note([string]$text, [string]$color = "DarkGray") {
    Write-Host "      $text" -ForegroundColor $color
}
function Finish([int]$code) {
    Write-Host ""
    if ($code -eq 0) { Write-Host "  Done. You can close this window." -ForegroundColor Green }
    else { Write-Host "  Sign-in did not finish. Nothing else was changed." -ForegroundColor Yellow }
    Write-Host ""
    Read-Host "  Press Enter to close" | Out-Null
    exit $code
}
function Get-LoggedInEmail {
    try {
        $status = & $Claude auth status --json 2>$null | Out-String | ConvertFrom-Json
        if ($status.loggedIn) { return [string]$status.email }
    } catch {}
    return ""
}

Clear-Host
Write-Host ""
Write-Host "  FoX CSwap - $label" -ForegroundColor Cyan
Write-Host "  $target" -ForegroundColor Gray
$total = if ($RestoreNumber -gt 0) { 4 } else { 3 }
$step = 0

if ($RestoreNumber -gt 0) {
    $step++
    Write-Step "$step/$total" "Saving the login that is active right now"
    & $Cswap add
    if ($LASTEXITCODE -ne 0) { Write-Note "Could not save it (continuing anyway)." "Yellow" }
}

$step++
Write-Step "$step/$total" "Sign in as $target in your browser"
Write-Note "A browser tab opens. Choose the account and approve."
if ($Email) { & $Claude auth login --claudeai --email $Email }
else { & $Claude auth login --claudeai }
if ($LASTEXITCODE -ne 0) {
    Write-Note "Claude Code login failed or was cancelled." "Red"
    Finish 1
}

$signedIn = Get-LoggedInEmail
if ($Email -and $signedIn -and ($signedIn -ne $Email)) {
    Write-Note "You signed in as $signedIn, not $Email." "Yellow"
    $answer = Read-Host "      Save $signedIn to cswap anyway? [y/N]"
    if ($answer -notmatch '^(y|yes)$') { Finish 1 }
}

$step++
Write-Step "$step/$total" "Saving the login into cswap"
if ($signedIn) { Write-Note "Signed in as $signedIn" }
if ($Alias) { & $Cswap add --alias $Alias } else { & $Cswap add }
if ($LASTEXITCODE -ne 0) {
    Write-Note "cswap add failed. Run it yourself: cswap add" "Red"
    Finish 1
}

if ($RestoreNumber -gt 0) {
    $step++
    Write-Step "$step/$total" "Switching back to account #$RestoreNumber"
    & $Cswap switch $RestoreNumber
    if ($LASTEXITCODE -ne 0) { Write-Note "Switch back failed. Run: cswap switch $RestoreNumber" "Yellow" }
}

Finish 0
