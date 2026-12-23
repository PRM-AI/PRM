# PRM – PC Resource Monitor

English | [简体中文](README.md)

A good-looking, open-source hardware monitor for Windows, with 17 skins and a 3D PC you can rotate and take apart.

**[Download](https://github.com/PRM-AI/PRM/releases/latest)** · [Report an issue](https://github.com/PRM-AI/PRM/issues)

> ✅ **GPU-Z is bundled with official permission from TechPowerUp.**

> The app's interface is currently in Chinese only.

![Four scenes of the interactive 3D skin](docs/images/hardware-3d.jpg)

![Sixteen dashboard skins](docs/images/skins.jpg)

<sub>Screenshots use demo data.</sub>

## Features

- **Live monitoring** of CPU, GPU, memory, disks and fans: load, temperature, clock, voltage and fan speed. What you see depends on your hardware.
- **17 skins**, from plain and light to cyberpunk, plus your own background.
- **Interactive 3D PC**: rotate it, take it apart, click a part to see its readings. Uses WebGPU and falls back to WebGL2.
- **Free layout**: drag and resize cards in the Liquid Glass and Plasma skins.
- **Mini status bar** that docks to a screen edge.
- **Screensaver mode** that shows the dashboard full screen when the PC is idle.
- **Online updates** with SHA256 checks and automatic rollback if a new version fails to start. You can turn them off.

## Install

1. Download `PC_Resource_Monitor_Beta….exe` from [Releases](https://github.com/PRM-AI/PRM/releases/latest).
2. Run it. There is no installer.

Requires 64-bit Windows 10/11 and the Microsoft Edge WebView2 Runtime, which most systems already have.

## FAQ

**Why does Windows show a SmartScreen warning?**
The exe is not code-signed yet. Download it only from this repository's Releases and compare its SHA256 with the `sha256` value in `latest.json` from the same release:

```powershell
Get-FileHash .\PC_Resource_Monitor_Beta6.9.5.1.exe -Algorithm SHA256
```

**Temperature, voltage or fan speed is missing?**
Enable the bundled LibreHardwareMonitor inside the app.

**Does it go online?**
The updater contacts GitHub to check for and download new versions. You can turn it off in Settings.

## Run from source

Python 3.11 or later (3.13 x64 recommended):

```bat
py -m pip install -r requirements.txt
py main.py
```

## License and credits

PRM's own source code is released under the [MIT License](LICENSE). Bundled third-party components keep their own licenses.

Sensor data comes from [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) (MPL-2.0). The 3D scene uses [three.js](https://threejs.org). See [THIRD-PARTY-NOTICES.txt](THIRD-PARTY-NOTICES.txt).

PRM also bundles two unmodified third-party tools, which start only when you click their Enable button. They are not open source and are not covered by PRM's license:

- **[GPU-Z](https://www.techpowerup.com/gpuz/)** belongs to TechPowerUp and is included free of charge with TechPowerUp's permission. That permission covers PRM only. If you publish a modified version or use PRM in a commercial package, remove GPU-Z or ask TechPowerUp for your own permission.
- **[CPU-Z](https://www.cpuid.com/softwares/cpu-z.html)** belongs to CPUID and is distributed under its end-user license agreement: [web/licenses/CPU-Z.txt](web/licenses/CPU-Z.txt).
