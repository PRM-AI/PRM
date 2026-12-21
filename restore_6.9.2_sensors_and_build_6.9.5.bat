@echo off
chcp 65001 >nul
setlocal EnableExtensions
title PRM 6.9.5 - Restore 6.9.2 Sensors and Build

cd /d "%~dp0"
if errorlevel 1 goto :fail

echo ============================================================
echo PRM 6.9.5 - Restore GitHub sensors and build EXE
echo Sensor source: PRM-AI/PRM main branch (sensors folder)
echo ============================================================
echo.

for %%F in (main.py collector.py requirements.txt app.ico) do (
  if not exist "%%F" (
    echo ERROR: Missing %%F. Put this BAT in the PRM 6.9.5 project root.
    goto :fail
  )
)

echo [1/6] Downloading original sensor modules from GitHub...
if not exist sensors mkdir sensors

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
 "$ErrorActionPreference='Stop'; $base='https://raw.githubusercontent.com/PRM-AI/PRM/main/sensors/'; $files=@('__init__.py','pdh_sensor.py','lhm_sensor.py','disk_temp_merge.py','ec_core.py'); foreach($f in $files){ $dst=Join-Path 'sensors' $f; Invoke-WebRequest -Uri ($base+$f) -OutFile $dst; if(!(Test-Path $dst) -or (Get-Item $dst).Length -le 0 -and $f -ne '__init__.py'){ throw ('Download failed or empty: '+$f) }; Write-Host ('Downloaded '+$f) }"
if errorlevel 1 goto :fail

echo.
echo [2/6] Checking downloaded files...
for %%F in (sensors\__init__.py sensors\pdh_sensor.py sensors\lhm_sensor.py sensors\disk_temp_merge.py sensors\ec_core.py) do (
  if not exist "%%F" (
    echo ERROR: Missing sensor module %%F
    goto :fail
  )
)
for %%F in (sensors\pdh_sensor.py sensors\lhm_sensor.py sensors\disk_temp_merge.py sensors\ec_core.py) do (
  if %%~zF LEQ 0 (
    echo ERROR: Empty sensor module %%F
    goto :fail
  )
)

echo.
echo [3/6] Python syntax and import checks...
py -m py_compile sensors\__init__.py sensors\pdh_sensor.py sensors\lhm_sensor.py sensors\disk_temp_merge.py sensors\ec_core.py
if errorlevel 1 goto :fail

py -c "from sensors.pdh_sensor import PdhReader; from sensors.lhm_sensor import LhmHttpReader; from sensors.disk_temp_merge import merge_disk_temps, same_disk; from sensors import ec_core; print('SENSORS_IMPORT_OK')"
if errorlevel 1 goto :fail

echo.
echo [4/6] Installing build dependencies...
py -m pip install --upgrade pip
if errorlevel 1 goto :fail
py -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto :fail

echo.
echo [5/6] Building EXE...
py -m PyInstaller --clean --noconfirm ^
  --onefile --windowed ^
  --name PC_Resource_Monitor_Beta6.9.5 ^
  --icon app.ico ^
  --collect-all webview ^
  --collect-all pythonnet ^
  --collect-all clr_loader ^
  --collect-submodules sensors ^
  --hidden-import sensors.pdh_sensor ^
  --hidden-import sensors.lhm_sensor ^
  --hidden-import sensors.disk_temp_merge ^
  --hidden-import sensors.ec_core ^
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
echo [6/6] Verifying output...
if not exist "dist\PC_Resource_Monitor_Beta6.9.5.exe" (
  echo ERROR: EXE was not generated.
  goto :fail
)

echo.
echo ============================================================
echo BUILD SUCCESS
echo EXE: %CD%\dist\PC_Resource_Monitor_Beta6.9.5.exe
echo ============================================================
pause
exit /b 0

:fail
echo.
echo ============================================================
echo BUILD FAILED. The window is kept open for diagnosis.
echo Send a screenshot of the error shown above.
echo ============================================================
pause
exit /b 1
