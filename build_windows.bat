@echo off
chcp 65001 >nul
setlocal EnableExtensions
rem ============================================================
rem  PC Resource Monitor Beta 6.9.1 — Windows 构建脚本
rem  要求：Windows 10/11 x64、Python 3.11+（推荐 3.13 x64）
rem        Microsoft Edge WebView2 Runtime
rem ============================================================
cd /d "%~dp0"

echo [1/6] 检查 Python ...
where py >nul 2>&1
if errorlevel 1 (
  echo 未找到 py 启动器，请安装 Python 3.11+ x64 并勾选 "Add to PATH"。
  pause
  exit /b 1
)
for /f "tokens=2 delims= " %%v in ('py -c "import sys; print(sys.version)" 2^>nul') do set PYVER=%%v
echo     Python: %PYVER%

echo [2/6] 检查 WebView2 Runtime 提示 ...
reg query "HKLM\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE4A-4C6F-8A86-3C7B0B6E9C3C}" /v pv >nul 2>&1
if errorlevel 1 (
  reg query "HKLM\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE4A-4C6F-8A86-3C7B0B6E9C3C}" /v pv >nul 2>&1
)
if errorlevel 1 (
  echo     警告：未检测到 WebView2 Runtime 注册表项。
  echo     若运行时窗口无法打开，请安装：
  echo     https://developer.microsoft.com/microsoft-edge/webview2/
) else (
  echo     WebView2 注册表项存在。
)

echo [3/6] 安装 / 升级依赖 ...
py -m pip install --upgrade pip
if errorlevel 1 goto :fail
py -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto :fail

echo [4/6] 编译 Rust Core Engine（release）...
where cargo >nul 2>&1
if errorlevel 1 (
  echo 未找到 Rust Cargo。请先安装 Rust stable 工具链：https://rustup.rs/
  echo （默认 MSVC 工具链还需要 Visual Studio Build Tools 的“使用 C++ 的桌面开发”组件）
  goto :fail
)
cargo test --locked --manifest-path rust_core\Cargo.toml
if errorlevel 1 goto :fail
cargo build --locked --release --manifest-path rust_core\Cargo.toml
if errorlevel 1 goto :fail

copy /Y rust_core\target\release\prm-rust-core.exe rust_core\prm-rust-core.exe >nul
if errorlevel 1 goto :fail

echo [5/6] PyInstaller 打包（onefile + windowed）...
py -m PyInstaller --clean --noconfirm ^
  --onefile --windowed ^
  --name PC_Resource_Monitor_Beta6.9.1 ^
  --icon app.ico ^
  --collect-all webview ^
  --collect-all pythonnet ^
  --collect-all clr_loader ^
  --add-data "web;web" ^
  --add-binary "rust_core\prm-rust-core.exe;rust_core" ^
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

echo [6/6] 完成
echo.
echo 输出文件：dist\PC_Resource_Monitor_Beta6.9.1.exe
echo 请在本机按《更新记录.md》中的验收清单做 Windows 实机验证。
pause
exit /b 0

:fail
echo.
echo 构建失败，请检查上方错误信息。
pause
exit /b 1
