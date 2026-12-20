@echo off
setlocal
cd /d "%~dp0"

set "PYW=C:\Users\18203\AppData\Local\Programs\Python\Python314\pythonw.exe"
if not exist "%PYW%" (
    for /f "delims=" %%I in ('where pythonw 2^>nul') do set "PYW=%%I"
)
if not exist "%PYW%" (
    echo Could not find pythonw.exe.
    echo Please install Python or run "python desktop.py" in this folder.
    pause
    exit /b 1
)

"%PYW%" -c "import PySide6" >nul 2>nul
if errorlevel 1 (
    echo PySide6 is not installed.
    echo Run: python -m pip install PySide6-Essentials
    pause
    exit /b 1
)

start "" "%PYW%" "%~dp0desktop.py" %*
endlocal
