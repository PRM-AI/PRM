@echo off
chcp 65001 >nul
rem 不用内嵌 WebView2 窗口，改用 Edge 应用窗口显示（WebView2 出问题时用）
start "" "%~dp0PC_Resource_Monitor_Beta6.8.2.exe" --browser
