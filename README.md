# PRM 电脑资源监视器

[English](README_EN.md) | 简体中文

一款好看的开源 Windows 硬件监视器。17 款皮肤，外加一台可以旋转、拆解的 3D 主机。

**[下载最新版](https://github.com/PRM-AI/PRM/releases/latest)** · [更新记录](更新记录.md) · [反馈问题](https://github.com/PRM-AI/PRM/issues)

> ✅ **已获 TechPowerUp 官方授权，在 PRM 中附带 GPU-Z。**

![3D 硬件交互皮肤的四款场景](docs/images/hardware-3d.jpg)

![PRM 的 16 款仪表皮肤](docs/images/skins.jpg)

<sub>截图使用演示数据。</sub>

## 能做什么

- **实时监控**：CPU、GPU、内存、硬盘和风扇，包括占用率、温度、频率、电压和转速。能读到哪些取决于你的硬件。
- **17 款皮肤**：从极简商务到赛博朋克，也可以换成自己的背景。
- **3D 主机**：旋转、拆解、点击部件查看参数。优先使用 WebGPU，不支持时自动改用 WebGL2。
- **自由排版**：在液态玻璃和 Plasma 皮肤里，卡片可以拖动和调整大小。
- **小状态栏**：缩成一条贴在屏幕边缘的状态栏，不占地方。
- **屏保模式**：电脑空闲时全屏显示监控画面。
- **在线升级**：自动检查新版本，下载后核对 SHA256，启动失败会换回旧版本。可以在设置里关闭。

## 安装

1. 到 [Releases](https://github.com/PRM-AI/PRM/releases/latest) 下载 `PC_Resource_Monitor_Beta….exe`。
2. 双击运行，不需要安装。

需要 Windows 10/11 64 位和 Microsoft Edge WebView2 Runtime（系统一般已自带）。

## 常见问题

**Windows 提示“已保护你的电脑”？**
exe 目前没有数字签名，所以会有这个提示。请只从本仓库的 Releases 下载，并用下面的命令核对 SHA256，应与同一 Release 里 `latest.json` 的 `sha256` 一致：

```powershell
Get-FileHash .\PC_Resource_Monitor_Beta6.9.5.1.exe -Algorithm SHA256
```

核对无误后，点“更多信息”，再点“仍要运行”。

**温度、电压或风扇显示不出来？**
在程序里启用附带的 LibreHardwareMonitor。笔记本和迷你主机读不到风扇时，可以试试 设置 → 风扇探测（EC），它需要 PawnIO 驱动和一次管理员授权，只读取、不写入。

**程序会联网吗？**
在线升级会访问 GitHub 检查和下载新版本，可以在 设置 → 在线升级 里关闭。

**怎样关闭启动动画？**
在快捷方式的“目标”后面加 `--no-splash`。

## 从源码运行

需要 Python 3.11 以上（推荐 3.13 x64）：

```bat
py -m pip install -r requirements.txt
py main.py
```

构建、测试、发布流程和目录说明见 [开发文档](docs/DEVELOPMENT.md)。

## 参与

欢迎在 [Issues](https://github.com/PRM-AI/PRM/issues) 反馈问题，请写明 Windows 版本、CPU、显卡和主板型号。觉得好用的话，可以点个 Star。

## 许可与致谢

PRM 自己的源码以 [MIT 许可证](LICENSE)发布，附带的第三方组件各按其自己的许可。

传感器数据来自 [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor)（MPL-2.0），3D 场景使用 [three.js](https://threejs.org)。完整说明见 [THIRD-PARTY-NOTICES.txt](THIRD-PARTY-NOTICES.txt)。

安装包还附带两个未经修改的第三方工具，只在你点击对应的“启用”按钮时启动。它们不是开源软件，不适用 PRM 的许可证：

- **[GPU-Z](https://www.techpowerup.com/gpuz/)** 归 TechPowerUp 所有，经 TechPowerUp 许可随 PRM 免费附带。这份许可只给 PRM，如果你要发布修改版或把 PRM 用于商业软件包，请先移除 GPU-Z，或自行向 TechPowerUp 取得许可。
- **[CPU-Z](https://www.cpuid.com/softwares/cpu-z.html)** 归 CPUID 所有，按其最终用户许可协议分发，协议全文见 [web/licenses/CPU-Z.txt](web/licenses/CPU-Z.txt)。
