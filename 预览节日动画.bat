@echo off
chcp 65001 >nul
rem 逐套预览启动动画，每套约 5 秒，不启动主程序。请和PC_Resource_Monitor_Beta6.9.5.1.exe 放在同一个文件夹。
set "EXE="
for %%f in ("%~dp0PC_Resource_Monitor_Beta6.9.5.1.exe" "%~dp0dist\PC_Resource_Monitor_Beta6.9.5.1.exe") do if exist "%%~ff" set "EXE=%%~ff"
if not defined EXE (
  echo 没有找到PC_Resource_Monitor_Beta6.9.5.1.exe。
  pause
  exit /b 1
)
for %%t in (daily xmas newyear spring lantern valentine labour dragon qixi moon national halloween) do (
  echo 正在播放：%%t
  start "" /wait "%EXE%" --splash-demo=%%t
)
