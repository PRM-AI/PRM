# 电脑资源监视器 PC Resource Monitor Beta 6.9.5F

WebView2 + Python 网页版资源监视器，内置 17 款 UI 皮肤（6.8.8 新增 Glimmer / LiquidG / Plasma / SoftUI，硬件交互皮肤是实时 3D 场景，6.9.3 起用 WebGPU 渲染、自动回退 WebGL2，带四款场景模版；中文皮肤顺序为液态玻璃第 1、硬件交互第 2）。版本变更见 `更新记录.md`。

## 节日特别版 6.9.5F
`PC_Resource_Monitor_Beta6.9.5.1.exe` 与 6.9.5 功能相同，增加启动动画：双击后立即出现，exe 解压、程序加载期间一直播放，主界面显示出数据后自动收尾。
- 画面按电脑日期自动选择：平日 1 套，元旦、春节（除夕到初七）、元宵、情人节、劳动节、端午、七夕、中秋、国庆、万圣节、圣诞（12/20 到 12/26）共 11 个节日。农历日期内置到 2050 年。
- 点一下动画可以跳过。快捷方式目标后加 `--no-splash` 可关闭动画，加 `--splash=spring` 可固定某一套。
- 双击 `预览节日动画.bat` 可逐套预览，不启动主程序。
- 动画由显卡显示，提前排好约 0.4 秒的画面；显卡不可用时自动改用普通窗口。快捷方式目标后加 `--splash-gdi` 可强制用普通窗口。
- 每次播放的流畅度记录在 `%APPDATA%\ResourceMonitor\splash_perf.log`。显卡方式（mode=gpu）看 screen_late，它是屏幕上真正晚到的次数，由系统统计；普通窗口方式（mode=layered）看 late。0 表示没有掉帧，na 表示系统没有提供统计。
- 6.9.5F 是界面上的名称，在线升级使用的数字版本号是 6.9.5.1。以后的版本如果不带启动动画，升级后动画会消失。

## 直接运行
双击 `PC_Resource_Monitor_Beta6.9.5.1.exe`（需要 Microsoft Edge WebView2 Runtime，Windows 10/11 一般已自带）。
WebView2 窗口打不开时，双击 `浏览器模式运行.bat`，改用 Edge 应用窗口显示。

## 运行源码
Windows 10/11 x64，Python 3.11+（推荐 3.13 x64）：双击 `运行源码.bat`，或
```bat
py -m pip install -r requirements.txt
py main.py
```

## 构建 EXE
- Windows：双击 `build_windows_fixed.bat`（标准 PyInstaller 构建），输出 `dist\PC_Resource_Monitor_Beta6.9.5.1.exe`。
- GitHub Actions：仓库根目录的 `.github/workflows/build-windows.yml`，在 Windows x64 runner 上用同样的 PyInstaller 参数构建。
- 启动动画：`build_windows_fixed.bat` 先生成 `dist\PRM_base.exe`，再自动生成 `dist\PC_Resource_Monitor_Beta6.9.5.1.exe`（由 `tools/repack_festival.py` 换上 `launcher/prm_launcher.exe`）。启动器对应 PyInstaller 6.22.3，构建脚本已固定这个版本。重新编译启动器见 `launcher/build_launcher.sh`。
- 其他系统（Linux / macOS）：`python3.13 tools/repack_exe.py --exe 旧版网页版.exe --app 源码目录 --out 新.exe`，以旧版网页版 exe 的启动器和运行库为底重新封装（6.8.6～6.9.3 用 Beta 6.8.2 的启动器和运行库为底）。只替换程序模块和数据文件，新增第三方库时必须改回 Windows 标准构建。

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
双击 `运行测试.bat`，或 `py -m unittest discover -s tests -v`（节日特别版交付环境实测 61 项通过）。

## 目录
| 路径 | 内容 |
|---|---|
| `main.py`、`server.py`、`collector.py`、`hardware.py`、`config.py`、`logging_setup.py` | 主程序、本机 HTTP 接口、采集 |
| `updater.py`、`tools/make_manifest.py` | 6.8.3：在线升级（检查、下载校验、替换和回滚）、生成版本清单 latest.json |
| `sensors/`、`process/` | 传感器读取、LHM / CPU-Z / GPU-Z 进程管理、后台线程池；6.8.0 的 EC 风扇读取（`sensors/ec_core.py`、`process/ec_helper.py`、`process/ec_bridge.py`） |
| `LpcACPIEC.bin`、`ec_profiles/` | 6.8.0：PawnIO 官方 EC 模块（取自附带的 LHM，原样未改）、内置机型配置（Intel NUC BELM13IBi516W） |
| `web/` | 界面：`index.html`、`app.js`、`style.css`、`themes.js`，背景 `bg/`、图标 `icons/`、许可 `licenses/`；6.8.6 的 3D 场景底图 `hardware_exploded_reference.jpg` |
| `tests/` | 自动化测试 |
| `LibreHardwareMonitor.zip`、`CPU-Z.zip`、`GPU-Z.exe` | 随包第三方组件（点击“启用”按钮时才调用） |
| `MPL-2.0.txt`、`THIRD-PARTY-NOTICES.txt` | 第三方许可 |

## 硬件交互 3D 场景（6.8.8 起，6.9.3 改为 WebGPU）
- `web/hw3d.bundle.js`：three.js r187（`three/webgpu` 构建，WebGPU + WebGL2 后端）+ 场景代码的离线打包文件，第一次切到“13 · 硬件交互”时由 `app.js` 动态加载。
- `tools/hw3d/src/hw3d.js`：场景源码（建模、材质、灯光、四款场景模版 THEMES、画质三档 QUALITY、交互与按需渲染）。
- 改了源码后重新打包：`cd tools/hw3d && npm install && npm run build`（`build.mjs` 用 esbuild 把 `three` 指向 `three.webgpu.js`）。
- 设置项：`hw_tpl`（huanlan / jianbai / rouhe / tongyong）、`hw_quality`（ultra / balance / eco）、6.9.3 新增 `hw_fps`（0 = 跟随显示器，或 240 / 165 / 144 / 120 / 60）、`hw_backend`（auto / webgl）。


## Beta 6.9.5 动效增强
- 硬件交互场景的部件悬停浮起采用阻尼弹簧积分，动画仅由 3D requestAnimationFrame 推进，不进入 Python 传感器采集线程。
- 硬件交互的模板、画质、部件快捷栏与玻璃参数卡片加入弹性反馈和入场转场；遵循减少动态效果系统设置。
- 「02 液态玻璃」对应 `liquid` 皮肤不应用本次新增动效规则，原皮肤 CSS 保持不变。
