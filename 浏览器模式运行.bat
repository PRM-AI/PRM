@echo off
chcp 65001 >nul
rem 不用内嵌 WebView2 窗口，改用 Edge 应用窗口显示（WebView2 出问题时用）
rem 6.8.3：在线升级后 exe 文件名保持不变，这里按名称自动找同一文件夹里的程序
for %%f in ("%~dp0PC_Resource_Monitor_*.exe") do (
  start "" "%%~ff" --browser
  goto :eof
)
echo 没有找到 PC_Resource_Monitor_*.exe，请把本文件和程序放在同一个文件夹。
pause
