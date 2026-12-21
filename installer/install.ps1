# MathFormula installer: registers the app where it already lives.
# No files are copied. Creates shortcuts and an uninstall entry (HKCU)
# pointing at this folder.
# Run via: installer\install.ps1  or  安装 MathFormula.bat
param(
    [string]$AppDir = (Split-Path -Parent $PSScriptRoot),
    [string]$PythonBin = ""
)

$ErrorActionPreference = "Stop"

Write-Host "== MathFormula installer =="
Write-Host "App folder : $AppDir"

if (-not (Test-Path (Join-Path $AppDir "desktop.py"))) {
    throw "desktop.py not found in: $AppDir"
}

# ---- locate pythonw.exe -----------------------------------------------------
if (-not $PythonBin) {
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python314\pythonw.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python313\pythonw.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\pythonw.exe")
    )
    foreach ($cmd in @("pythonw.exe", "python.exe")) {
        $found = Get-Command $cmd -ErrorAction SilentlyContinue
        if ($found) { $candidates += $found.Source }
    }
    $PythonBin = $candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
}
if (-not $PythonBin -or -not (Test-Path $PythonBin)) {
    throw "pythonw.exe not found. Re-run with -PythonBin <path to pythonw.exe>."
}
$pythonw = $PythonBin -replace "python\.exe$", "pythonw.exe"
if (-not (Test-Path $pythonw)) { $pythonw = $PythonBin }
Write-Host "Python     : $pythonw"

# ---- dependency check: PySide6 ------------------------------------------------
$pythonExe = $pythonw -replace "pythonw\.exe$", "python.exe"
if (-not (Test-Path $pythonExe)) { $pythonExe = $pythonw }
& $pythonExe -c "import PySide6" 2>$null
if ($LASTEXITCODE -ne 0) {
    $ans = Read-Host "PySide6 is missing. Install PySide6-Essentials now (needs internet)? [Y/n]"
    if ($ans -notmatch "^[Nn]") {
        & $pythonExe -m pip install PySide6-Essentials
        if ($LASTEXITCODE -ne 0) {
            Write-Warning "pip install failed. Run manually: python -m pip install PySide6-Essentials"
        }
    } else {
        Write-Warning "Skipped. The app will not start until PySide6-Essentials is installed."
    }
} else {
    Write-Host "PySide6    : OK"
}

# ---- dependency check: TeX Live (latex + dvisvgm) ------------------------------
function Test-TexLive {
    if (Get-Command latex.exe -ErrorAction SilentlyContinue) { return $true }
    $roots = @("D:\PgrmLanguage\texlive", "C:\texlive", "D:\texlive", "E:\texlive")
    foreach ($root in $roots) {
        if (-not (Test-Path $root)) { continue }
        foreach ($year in Get-ChildItem $root -Directory -ErrorAction SilentlyContinue) {
            foreach ($sub in @("bin\windows", "bin\win64")) {
                $p = Join-Path $year.FullName $sub
                if ((Test-Path (Join-Path $p "latex.exe")) -and
                    (Test-Path (Join-Path $p "dvisvgm.exe"))) { return $true }
            }
        }
    }
    return $false
}
if (Test-TexLive) {
    Write-Host "TeX Live   : OK"
} else {
    Write-Warning "TeX Live (latex + dvisvgm) not detected. The app will start,"
    Write-Warning "but rendering needs TeX Live: https://tug.org/texlive/"
}

# ---- regenerate the DSH MCP bundle patch with this machine's paths ----------
$bundleDir = Join-Path $AppDir "dsh-bundle"
if (Test-Path $bundleDir) {
    $pythonFwd = ($pythonExe -replace '\\', '/')
    $appFwd = ($AppDir -replace '\\', '/')
    $patch = @"
- insert:
    - id: mathformula-mcp
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: mathformula
        transport: stdio
        command: '$pythonFwd'
        args:
          - '$appFwd/mcp_server.py'
        cwd: '$appFwd'
        failOnStartupError: true
"@
    Set-Content -Path (Join-Path $bundleDir "cordis.patch.yml") -Value $patch -Encoding UTF8
    Write-Host "DSH bundle : cordis.patch.yml regenerated with this machine's paths"
    Write-Host "             In Token Works: Plugins -> Add plugin -> select $bundleDir"
}

# ---- shortcuts (prefer the native launcher exe) -------------------------------
$shell = New-Object -ComObject WScript.Shell
$icon = Join-Path $AppDir "assets\mathformula-tex.ico"
$desktopPy = Join-Path $AppDir "desktop.py"
$launcher = Join-Path $AppDir "MathFormula.exe"
$targets = @(
    (Join-Path ([Environment]::GetFolderPath("StartMenu") + "\Programs") "MathFormula.lnk"),
    (Join-Path ([Environment]::GetFolderPath("Desktop")) "MathFormula.lnk")
)
foreach ($target in $targets) {
    $lnk = $shell.CreateShortcut($target)
    if (Test-Path $launcher) {
        $lnk.TargetPath = $launcher
        $lnk.Arguments = ""
    } else {
        $lnk.TargetPath = $pythonw
        $lnk.Arguments = ('"' + $desktopPy + '"')
    }
    $lnk.WorkingDirectory = $AppDir
    if (Test-Path $icon) { $lnk.IconLocation = "$icon,0" }
    $lnk.Description = "MathFormula (TeX to EMF)"
    $lnk.Save()
}
Write-Host "Shortcuts  : Start Menu + Desktop -> $desktopPy"

# ---- uninstall registry entry (HKCU, shows in Settings -> Apps) ---------------
$version = "1.0"
$initPy = Join-Path $AppDir "mathformula\__init__.py"
if (Test-Path $initPy) {
    $m = Select-String -Path $initPy -Pattern '__version__\s*=\s*"([^"]+)"'
    if ($m) { $version = $m.Matches[0].Groups[1].Value }
}
$sizeKB = [math]::Round(
    ((Get-ChildItem $AppDir -Recurse -File -ErrorAction SilentlyContinue |
        Measure-Object Length -Sum).Sum) / 1KB)

$uninstallBat = Join-Path $AppDir "卸载 MathFormula.bat"
if (-not (Test-Path $uninstallBat)) {
    $uninstallBat = Join-Path $AppDir "installer\uninstall.ps1"
}

$key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\MathFormula"
New-Item -Path $key -Force | Out-Null
Set-ItemProperty $key "DisplayName"     "MathFormula (TeX to EMF)"
Set-ItemProperty $key "DisplayVersion"  $version
Set-ItemProperty $key "Publisher"       "MathFormula"
Set-ItemProperty $key "DisplayIcon"     "$icon,0"
Set-ItemProperty $key "InstallLocation" $AppDir
Set-ItemProperty $key "UninstallString" ('"' + $uninstallBat + '"')
Set-ItemProperty $key "NoModify"        1 -Type DWord
Set-ItemProperty $key "NoRepair"        1 -Type DWord
Set-ItemProperty $key "EstimatedSize"   $sizeKB -Type DWord
Write-Host ("Registered  : {0} (version {1}, {2} KB)" -f $key, $version, $sizeKB)

Write-Host ""
Write-Host "Done. The app stays in its current folder; nothing was copied."
Write-Host "Launch from the Start Menu, Desktop, or: $pythonw"
Write-Host "Uninstall from Settings -> Apps, or run the uninstall bat."
