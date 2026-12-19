# 硬件交互 3D 场景源码

`src/hw3d.js` 是“13 · 硬件交互”皮肤的实时 3D 场景（three.js r187）。程序运行时只加载打包好的 `web/hw3d.bundle.js`，不需要联网。

改动源码后重新打包：

```
cd 源码/tools/hw3d
npm install
npm run build
```

对外接口：`window.HW3D.create(容器, { theme, quality, onHover, onPick, onFrame })`，返回
`setActive / setTheme / setQuality / setData / select / back / highlight / toggleExplode / project / resize / dispose`。
