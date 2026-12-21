# PRM 6.9.5 动效增强与验证说明

本次基于用户上传的 PRM-6.9.5 源码包继续开发，未提交 GitHub。

## 6.9.5 新增内容
- Three.js 硬件部件 hover 浮起改为阻尼弹簧积分，悬浮更有弹性和自然减速。
- 3D 场景控件、部件 Dock、玻璃参数卡片增加 Magic-Animator 风格交互反馈。
- 参数卡片淡入、轻微位移/缩放/模糊过渡；LIVE 状态灯低频呼吸。
- 新增规则通过 `body:not([data-ui-skin="liquid"])` 限定，02「液态玻璃」不参与；原液态玻璃 CSS 规则未编辑。
- 动画逻辑仅在既有 3D `requestAnimationFrame` 循环运行，不增加 Python 采集线程或传感器轮询。

## 修改文件
- `tools/hw3d/src/hw3d.js`
- `web/hw3d.bundle.js`
- `web/style.css`
- `README.md`
- `更新记录.md`
- `tests/test_beta695.py`
- `PRM_6.9.5_测试与交付报告.md`

## 测试
- Python unittest：49/49 通过。
- Node `--check`：3D 源码与离线 bundle 均通过。
- 原始 ZIP CRC 检查通过。
- Windows EXE / WebView2 / GPU FPS / 实际传感器稳定性尚未在目标 Windows 硬件上验证；没有把静态检查冒充为实机测试。
- npm 依赖安装在本运行环境中未能完成，因此没有执行标准 `npm run build`。本次离线 bundle 对应的弹簧逻辑已同步修改并通过语法检查。

## 构建 Windows EXE
在 Windows 10/11 x64、Python 3.11+ 环境中运行 `build_windows_fixed.bat`，成功后 EXE 位于 `dist/PC_Resource_Monitor_Beta6.9.5.exe`。
