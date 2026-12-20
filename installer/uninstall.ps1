# MathFormula uninstaller: removes shortcuts and the uninstall registry
# entry. The program folder is NOT touched (it is the user's own folder).
# User data (preamble, cache, history) is removed only if you confirm.
$ErrorActionPreference = "Continue"
$key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\MathFormula"
$appDir = $null
if (Test-Path $key) {
    $appDir = (Get-ItemProperty $key).InstallLocation
}

Write-Host "== MathFormula uninstaller =="

# ---- shortcuts ---------------------------------------------------------------
$shell = New-Object -ComObject WScript.Shell
$targets = @(
    (Join-Path ([Environment]::GetFolderPath("StartMenu") + "\Programs") "MathFormula.lnk"),
    (Join-Path ([Environment]::GetFolderPath("Desktop")) "MathFormula.lnk")
)
foreach ($target in $targets) {
    if (Test-Path -LiteralPath $target) {
        Remove-Item -LiteralPath $target -Force
        Write-Host "Removed shortcut: $target"
    }
}

# ---- registry ----------------------------------------------------------------
if (Test-Path $key) {
    Remove-Item -Path $key -Recurse -Force
    Write-Host "Removed registry entry: $key"
}

# ---- user data (optional) -----------------------------------------------------
$dataDir = Join-Path $env:LOCALAPPDATA "MathFormula"
$answer = Read-Host "Also delete user data (preamble.tex, cache, history) at $dataDir? [y/N]"
if ($answer -match "^[Yy]") {
    if (Test-Path $dataDir) {
        Remove-Item -LiteralPath $dataDir -Recurse -Force
        Write-Host "Deleted user data: $dataDir"
    }
}

Write-Host ""
if ($appDir -and (Test-Path $appDir)) {
    Write-Host "The program folder was kept as is: $appDir"
    Write-Host "(Delete it manually if you no longer need it.)"
}
Write-Host "MathFormula uninstalled."
Start-Sleep -Seconds 2
