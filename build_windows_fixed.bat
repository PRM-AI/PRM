@echo off
chcp 65001 >nul
setlocal EnableExtensions
title PRM 6.9.5F - Windows Build

rem ============================================================
rem PC Resource Monitor Beta 6.9.5F - Windows build script
rem Run this BAT from the extracted project folder.
rem ============================================================

cd /d "%~dp0"
if errorlevel 1 goto :fail

echo.
echo ============================================================
echo   PRM 6.9.5F - Windows EXE Build
echo ============================================================
echo Project folder: %CD%
echo.

echo [1/5] Checking Python launcher...
where py >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python launcher "py" was not found.
    echo Install Python 3.11+ x64 and enable "Add Python to PATH".
    goto :fail
)

py --version
if errorlevel 1 (
    echo ERROR: Python could not be started.
    goto :fail
)

echo.
echo [2/5] Checking required project files...
for %%F in (main.py requirements.txt app.ico) do (
    if not exist "%%F" (
        echo ERROR: Missing required file: %%F
        goto :fail
    )
)

rem These files are passed to PyInstaller as --add-data inputs.
for %%F in (LibreHardwareMonitor.zip CPU-Z.zip GPU-Z.exe MPL-2.0.txt THIRD-PARTY-NOTICES.txt LpcACPIEC.bin) do (
    if not exist "%%F" (
        echo ERROR: Missing build resource: %%F
        echo Check that the complete source ZIP was extracted.
        goto :fail
    )
)

if not exist "web\" (
    echo ERROR: Missing web folder.
    goto :fail
)
if not exist "ec_profiles\" (
    echo ERROR: Missing ec_profiles folder.
    goto :fail
)

echo Required files found.

echo.
echo [3/5] Checking WebView2 Runtime...
reg query "HKLM\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE4A-4C6F-8A86-3C7B0B6E9C3C}" /v pv >nul 2>&1
if errorlevel 1 reg query "HKLM\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE4A-4C6F-8A86-3C7B0B6E9C3C}" /v pv >nul 2>&1
if errorlevel 1 (
    echo WARNING: WebView2 Runtime registry entry was not detected.
    echo Install WebView2 Runtime if the application window fails to open:
    echo https://developer.microsoft.com/microsoft-edge/webview2/
) else (
    echo WebView2 Runtime registry entry detected.
)

echo.
echo [4/5] Installing Python dependencies...
py -m pip install --upgrade pip
if errorlevel 1 goto :fail

py -m pip install -r requirements.txt pyinstaller==6.22.3
if errorlevel 1 goto :fail

echo.
echo [5/5] Building EXE with PyInstaller...
py -m PyInstaller --clean --noconfirm ^
  --onefile --windowed ^
  --name PRM_base ^
  --icon app.ico ^
  --collect-all webview ^
  --collect-all pythonnet ^
  --collect-all clr_loader ^
  --add-data "web;web" ^
  --add-data "LibreHardwareMonitor.zip;." ^
  --add-data "CPU-Z.zip;." ^
  --add-data "GPU-Z.exe;." ^
  --add-data "MPL-2.0.txt;." ^
  --add-data "THIRD-PARTY-NOTICES.txt;." ^
  --add-data "app.ico;." ^
  --add-data "LpcACPIEC.bin;." ^
  --add-data "ec_profiles;ec_profiles" ^
  main.py

if errorlevel 1 goto :fail

echo.
echo ============================================================
echo BUILD SUCCESS
echo BASE EXE: %CD%\dist\PRM_base.exe
echo ============================================================
if not exist "dist\PRM_base.exe" (
    echo ERROR: PyInstaller returned success but EXE was not found.
    goto :fail
)

echo.
echo Adding the animated launcher...
py tools\repack_festival.py --exe "dist\PRM_base.exe" --app . --launcher "launcher\prm_launcher.exe" --out "dist\PC_Resource_Monitor_Beta6.9.5.1.exe"
if errorlevel 1 goto :fail
echo FINAL EXE: %CD%\dist\PC_Resource_Monitor_Beta6.9.5.1.exe
pause
exit /b 0

:fail
echo.
echo ============================================================
echo BUILD FAILED - Read the error message above.
echo The window will remain open so you can inspect the problem.
echo ============================================================
pause
exit /b 1
