# FoX Usage Swap - swap in a downloaded update.
# Started hidden by the app just before it closes. Waits for the app to exit,
# checks the download once more, puts it in place of the .exe and starts the
# new version. The old .exe is kept until the new one is in place and is put
# back if anything fails, so there is always a working app to start.
param(
    [Parameter(Mandatory = $true)][int]$ProcessId,
    [Parameter(Mandatory = $true)][string]$Source,
    [Parameter(Mandatory = $true)][string]$Target,
    [Parameter(Mandatory = $true)][string]$Sha256
)

$ErrorActionPreference = "Stop"
$log = Join-Path (Split-Path $Source) "update.log"
function Note([string]$text) { "$(Get-Date -Format s) $text" | Out-File -FilePath $log -Append -Encoding utf8 }

try { Wait-Process -Id $ProcessId -Timeout 30 -ErrorAction SilentlyContinue } catch {}

$new = "$Target.new"
$old = "$Target.old"
$swapped = $false
try {
    $actual = (Get-FileHash -LiteralPath $Source -Algorithm SHA256).Hash.ToLower()
    if ($actual -ne $Sha256.ToLower()) { throw "the downloaded file does not match its checksum" }
    Copy-Item -LiteralPath $Source -Destination $new -Force
    if ((Get-FileHash -LiteralPath $new -Algorithm SHA256).Hash.ToLower() -ne $Sha256.ToLower()) {
        throw "the copy of the update is damaged"
    }
    for ($try = 1; $try -le 40 -and -not $swapped; $try++) {
        try {
            Remove-Item -LiteralPath $old -Force -ErrorAction SilentlyContinue
            Move-Item -LiteralPath $Target -Destination $old -Force
            try {
                Move-Item -LiteralPath $new -Destination $Target -Force
                $swapped = $true
            } catch {
                Move-Item -LiteralPath $old -Destination $Target -Force      # put the old version back
                throw
            }
        } catch {
            Start-Sleep -Milliseconds 500     # the old app is still closing
        }
    }
} catch {
    Note "update not installed: $_"
}

if ($swapped) {
    Note "updated $Target"
    Remove-Item -LiteralPath $Source -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $old -Force -ErrorAction SilentlyContinue
} else {
    Note "kept the old version of $Target"
    Remove-Item -LiteralPath $new -Force -ErrorAction SilentlyContinue
}
if (Test-Path -LiteralPath $Target) { Start-Process -FilePath $Target }
