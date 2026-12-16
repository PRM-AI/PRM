# 电脑资源监视器 PC Resource Monitor Beta 6.9.1

WebView2 + Rust + Python 资源监视器，内置 13 款 UI 皮肤（含粉色果冻与 3D 硬件交互）。CPU / 内存快照由 Rust Core sidecar 采集（不可用时自动回退 psutil）。版本变更见 `更新记录.md`。

## 直接运行
双击 `PC_Resource_Monitor_Beta6.9.1.exe`（需要 Microsoft Edge WebView2 Runtime，Windows 10/11 一般已自带）。
WebView2 窗口打不开时，双击 `浏览器模式运行.bat`，改用 Edge 应用窗口显示。

## 运行源码
Windows 10/11 x64，Python 3.11+（推荐 3.13 x64）：双击 `运行源码.bat`，或
```bat
py -m pip install -r requirements.txt
py main.py
```

## 构建 EXE
- Windows：双击 `build_windows.bat`（标准 PyInstaller 构建），输出 `dist\PC_Resource_Monitor_Beta6.9.1.exe`。
- 其他系统：先 `cargo build --release --target x86_64-pc-windows-gnu`（需 mingw-w64）交叉编译 Rust Core，再用 `tools/repack_exe.py --exe 旧版网页版.exe --app . --rust prm-rust-core.exe --out 新.exe`（以旧版 exe 的 Python 3.13 运行库为底重新封装，需 Python 3.13）。

## 笔记本 / 迷你主机的风扇转速（6.8.0）
LHM 读不到风扇时，打开 设置 → 风扇探测（EC），或液态玻璃皮肤风扇卡片上的“风扇探测”，约 2.5 分钟自动找出本机风扇在 EC 里的位置。需要 PawnIO 驱动（以管理员身份运行一次附带的 LibreHardwareMonitor，按提示安装）和一次 UAC 授权。只读取 EC，不写入。
探测结果自动保存为本机配置（`%APPDATA%\ResourceMonitor\ec_profiles`），以后启动自动读取（6.8.2）：第一次授权（UAC）后注册一个只由本程序按需启动的计划任务，之后启动不再弹出授权窗口；可在 设置 → 风扇探测（EC）→ 启动时自动读取 关闭。

## 小状态栏（6.8.1 / 6.8.2）
按住左侧 PRM 徽章拖动：小窗口用 Windows 原生拖动，松开时靠近屏幕边缘就吸附，否则悬停在松开的位置。拖动末端把手调整长度，把手跟着鼠标走，最后一个图块按露出比例淡入，松开时露出过半就补全；按住 Shift 拖动调整整体大小。只留徽章（最小图标）时：单击显示简短操作提示，双击或右击显示快捷操作（隐藏 / 弹出全部图块 / 最大化）。

## 在线升级（6.8.3）
从 6.8.3 起程序会自己检查新版本（启动 20 秒后一次，之后每 6 小时一次）。有新版本时右上角“功能”左边出现小红点和版本号；默认在后台下载并核对 SHA256，下载好后点“重启升级到 x.y.z”，程序关闭、替换后自动重新打开。新版本启动失败会自动换回旧版本。设置 → 在线升级 可选“自动下载 / 只提醒 / 关闭”，也可以跳过某个版本。
- 升级后 exe 文件名不变（快捷方式照常可用），旧版本改名为 `.bak` 留在原文件夹，需要时可手动换回。
- 设置、布局、背景、风扇 EC 配置都在 `%APPDATA%\ResourceMonitor`，升级不影响。
- 6.8.2 及更早版本没有这个功能，需要手动换成 6.8.3 一次。

## 发布新版本（维护者）
1. 改 `config.py` 的 `APP_VERSION`，在 `更新记录.md` 顶部加“## Beta x.y.z”一节，构建 exe。
2. 生成版本清单：`py tools\make_manifest.py --exe dist\PC_Resource_Monitor_Betax.y.z.exe`（输出 `latest.json`，更新内容取自 `更新记录.md`）。
3. 在 GitHub Releases 新建 `vx.y.z`，上传 exe 和 `latest.json` 两个附件，**不要勾选 Pre-release**。用户的程序读取 `releases/latest/download/latest.json`。

## 测试
双击 `运行测试.bat`，或 `py -m unittest discover -s tests -v`。

## 目录
| 路径 | 内容 |
|---|---|
| `main.py`、`server.py`、`collector.py`、`hardware.py`、`config.py`、`logging_setup.py` | 主程序、本机 HTTP 接口、采集 |
| `updater.py`、`tools/make_manifest.py` | 6.8.3：在线升级（检查、下载校验、替换和回滚）、生成版本清单 latest.json |
| `sensors/`、`process/` | 传感器读取、LHM / CPU-Z / GPU-Z 进程管理、后台线程池；6.8.0 的 EC 风扇读取（`sensors/ec_core.py`、`process/ec_helper.py`、`process/ec_bridge.py`） |
| `LpcACPIEC.bin`、`ec_profiles/` | 6.8.0：PawnIO 官方 EC 模块（取自附带的 LHM，原样未改）、内置机型配置（Intel NUC BELM13IBi516W） |
| `web/` | 界面：`index.html`、`app.js`、`style.css`、`themes.js`，背景 `bg/`、图标 `icons/`、许可 `licenses/` |
| `tests/` | 自动化测试 |
| `LibreHardwareMonitor.zip`、`CPU-Z.zip`、`GPU-Z.exe` | 随包第三方组件（点击“启用”按钮时才调用） |
| `MPL-2.0.txt`、`THIRD-PARTY-NOTICES.txt` | 第三方许可 |
| `rust_core/`、`rust_core_bridge.py` | 6.9.0：Rust Core sidecar（CPU 每核心 / 内存快照）及 Python 桥接 |


## Rust Core（6.9.0 / 6.9.1）
- Rust sidecar：`rust_core/`（sysinfo 0.30，`Cargo.lock` 固定依赖）；Python 桥接：`rust_core_bridge.py`。
- sidecar 每秒输出一行 JSON（协议号 `protocol: 1`），提供每核心 CPU 和内存快照；不存在 / 退出 / 数据过期时自动回退 psutil，意外退出会自动重启（最多 3 次）。
- 主程序退出时 sidecar 跟着退出（stdin 管道关闭即退出），不残留进程。
- 设置 → 关于 →“数据引擎”显示当前数据来源和 Rust Core 状态。
- Windows 构建前须安装 Rust stable（MSVC 工具链需 VS Build Tools 的 C++ 组件）；`build_windows.bat` 先 `cargo test` / `cargo build --locked --release`，再打包 exe。
