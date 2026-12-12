# 电脑资源监视器 PC Resource Monitor Beta 6.8.2

WebView2 + Python 网页版资源监视器，内置 11 款 UI 皮肤。版本变更见 `更新记录.md`。

## 直接运行
双击 `PC_Resource_Monitor_Beta6.8.2.exe`（需要 Microsoft Edge WebView2 Runtime，Windows 10/11 一般已自带）。
WebView2 窗口打不开时，双击 `浏览器模式运行.bat`，改用 Edge 应用窗口显示。

## 运行源码
Windows 10/11 x64，Python 3.11+（推荐 3.13 x64）：双击 `运行源码.bat`，或
```bat
py -m pip install -r requirements.txt
py main.py
```

## 构建 EXE
- Windows：双击 `build_windows.bat`（标准 PyInstaller 构建），输出 `dist\PC_Resource_Monitor_Beta6.8.2.exe`。
- 其他系统：`tools/repack_exe.py`（以 Beta6.3.1 网页版 exe 为底重新封装，需 Python 3.13）。

## 笔记本 / 迷你主机的风扇转速（6.8.0）
LHM 读不到风扇时，打开 设置 → 风扇探测（EC），或液态玻璃皮肤风扇卡片上的“风扇探测”，约 2.5 分钟自动找出本机风扇在 EC 里的位置。需要 PawnIO 驱动（以管理员身份运行一次附带的 LibreHardwareMonitor，按提示安装）和一次 UAC 授权。只读取 EC，不写入。
探测结果自动保存为本机配置（`%APPDATA%\ResourceMonitor\ec_profiles`），以后启动自动读取（6.8.2）：第一次授权（UAC）后注册一个只由本程序按需启动的计划任务，之后启动不再弹出授权窗口；可在 设置 → 风扇探测（EC）→ 启动时自动读取 关闭。

## 小状态栏（6.8.1 / 6.8.2）
按住左侧 PRM 徽章拖动：小窗口用 Windows 原生拖动，松开时靠近屏幕边缘就吸附，否则悬停在松开的位置。拖动末端把手调整长度，把手跟着鼠标走，最后一个图块按露出比例淡入，松开时露出过半就补全；按住 Shift 拖动调整整体大小。只留徽章（最小图标）时：单击显示简短操作提示，双击或右击显示快捷操作（隐藏 / 弹出全部图块 / 最大化）。

## 测试
双击 `运行测试.bat`，或 `py -m unittest discover -s tests -v`。

## 目录
| 路径 | 内容 |
|---|---|
| `main.py`、`server.py`、`collector.py`、`hardware.py`、`config.py`、`logging_setup.py` | 主程序、本机 HTTP 接口、采集 |
| `sensors/`、`process/` | 传感器读取、LHM / CPU-Z / GPU-Z 进程管理、后台线程池；6.8.0 的 EC 风扇读取（`sensors/ec_core.py`、`process/ec_helper.py`、`process/ec_bridge.py`） |
| `LpcACPIEC.bin`、`ec_profiles/` | 6.8.0：PawnIO 官方 EC 模块（取自附带的 LHM，原样未改）、内置机型配置（Intel NUC BELM13IBi516W） |
| `web/` | 界面：`index.html`、`app.js`、`style.css`、`themes.js`，背景 `bg/`、图标 `icons/`、许可 `licenses/` |
| `tests/` | 自动化测试 |
| `LibreHardwareMonitor.zip`、`CPU-Z.zip`、`GPU-Z.exe` | 随包第三方组件（点击“启用”按钮时才调用） |
| `MPL-2.0.txt`、`THIRD-PARTY-NOTICES.txt` | 第三方许可 |
| `附带素材_背景视频/` | 旧版交付包里的背景视频素材，程序不直接使用，可在“设置 → 个性化 → 导入图片 / 动画”导入 |
