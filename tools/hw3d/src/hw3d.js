// PRM Beta 6.9.3+ · 硬件交互 3D 场景（three.js r187 WebGPURenderer：优先 WebGPU，不支持时自动回退 WebGL2；esbuild 打包成 web/hw3d.bundle.js，离线可用）
// 设计参考顶级游戏引擎产品展示逻辑（Unreal/Unity 级流畅优化思路移植到 Web）：PBR 金属与玻璃材质 + 环境反射、实时阴影、辉光后处理、轨道相机、
// 悬停 0.4s 停留后浮起描边、单击镜头飞近并隔离部件、拆解 / 组装动画、风扇转速与 RGB 灯色跟随真实传感器。
// 流畅优化：自适应像素倍率、按需渲染、静止降帧/停帧、60 秒无操作完全停止；窗口隐藏 / 切走皮肤时停止；简白场景改为高级灰以降低过曝与后处理开销。
import * as THREE from "three/webgpu";
import { pass, uniform, reflector, vec3 } from "three/tsl";
import { bloom as bloomFx } from "three/examples/jsm/tsl/display/BloomNode.js";
import { outline as outlineFx } from "three/examples/jsm/tsl/display/OutlineNode.js";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";

const TAU = Math.PI * 2;
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const lerp = (a, b, t) => a + (b - a) * t;
const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

// ------------------------------------------------------------------ 场景模版（光照 / 材质预设）
export const THEMES = {
  huanlan: { name: "幻蓝", bg: ["#416fa5", "#172d50"], fog: "#263f60", fogD: [16, 42], floor: "#293f60", floorRough: 0.28, floorMetal: 0.85,
    ring: "#2f8dff", rim1: "#2a7bff", rim2: "#a24bff", key: 2.1, env: 0.75, bloom: [0.8, 0.55, 0.78], caseColor: "#11141c", caseGlass: "#7fb8ff", accent: "#3fa9ff", particles: "#7cc4ff", exposure: 1.05 },
  // 6.9.3+ 优化：简白 → 高级灰色（冷调中性灰，降低过曝与 bloom 开销，提升观感与流畅度）
  jianbai: { name: "简白", bg: ["#f1f5fb", "#b7c6d8"], fog: "#aebed0", fogD: [22, 55], floor: "#b6c4d4", floorRough: 0.38, floorMetal: 0.45,
    ring: null, rim1: "#c8cdd6", rim2: "#8a9bb8", key: 2.15, env: 0.85, bloom: [0.28, 0.42, 0.95], caseColor: "#e1e8f0", caseGlass: "#c6d9ec", accent: "#6485a5", particles: null, exposure: 0.98 },
  // 柔和（6.8.8 起）：黄昏城市落地窗前的工作台——木桌、书架、台灯、工具、全息蓝图与悬浮面板；黑色双层玻璃机箱 + 橙色光圈风扇 + 白色硬管水冷
  rouhe: { name: "柔和", office: true, start: "asm", bg: ["#776357", "#302d40"], fog: "#514858", fogD: [34, 80], floor: "#3b2a20", floorRough: 0.5, floorMetal: 0,
    ring: null, rim1: "#ff9a4d", rim2: "#8fd0ff", key: 2.6, keyPos: [-4, 10, -16], keyColor: "#ffb27a", env: 0.5, bloom: [0.85, 0.5, 0.62], caseColor: "#0d0e11", caseGlass: "#cfeaff",
    caseEdge: "#a8deff", accent: "#ff8a3d", gpuColor: "#e4e7ec", particles: null, exposure: 1.18,
    asmView: { pos: [4.6, 6.3, 14.2], target: [1.7, 2.5, -1.5] }, homeView: { pos: [-1.0, 7.4, 20.5], target: [0.8, 2.6, -0.6] } },
  tongyong: { name: "通用", bg: ["#536372", "#263443"], fog: "#354657", fogD: [16, 44], floor: "#334452", floorRough: 0.35, floorMetal: 0.6,
    ring: null, rim1: "#5fd1ff", rim2: "#ff9b54", key: 2.2, env: 0.8, bloom: [0.55, 0.5, 0.8], caseColor: "#1a1c20", caseGlass: "#cfe6ff", accent: "#5fd1ff", particles: null, exposure: 1.0 },
};
export const QUALITY = {
  ultra:   { name: "超清", pr: 2.0, shadow: 2048, bloom: true, outline: true, samples: 4, idleFps: 30, refl: 0.6 },
  balance: { name: "均衡", pr: 1.25, shadow: 1024, bloom: true, outline: true, samples: 2, idleFps: 15, refl: 0.4 },
  eco:     { name: "节能", pr: 1.0, shadow: 512, bloom: false, outline: false, samples: 0, idleFps: 0, refl: 0 },
};

// ------------------------------------------------------------------ 程序化贴图（Canvas）
function canvasTex(w, h, draw, srgb = true) {
  const c = document.createElement("canvas"); c.width = w; c.height = h;
  const g = c.getContext("2d"); draw(g, w, h);
  const t = new THREE.CanvasTexture(c); if (srgb) t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8; t.userData.canvas = c; t.userData.draw = draw; return t;
}
function rng(seed) { let s = seed >>> 0; return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296); }
function pcbTex(base = "#0f1419", trace = "#1f2a33", silk = "#9aa4ad", seed = 7, label = "") {
  return canvasTex(1024, 1024, (g, w, h) => {
    const r = rng(seed);
    g.fillStyle = base; g.fillRect(0, 0, w, h);
    g.strokeStyle = trace; g.lineWidth = 3; g.lineCap = "round";
    for (let i = 0; i < 260; i++) {
      let x = r() * w, y = r() * h; g.beginPath(); g.moveTo(x, y);
      for (let k = 0; k < 3; k++) { if (r() < 0.5) x += (r() - 0.5) * 260; else y += (r() - 0.5) * 260; if (r() < 0.3) { x += 40; y += 40; } g.lineTo(x, y); }
      g.stroke();
    }
    g.fillStyle = "#b8925a"; for (let i = 0; i < 500; i++) { g.beginPath(); g.arc(r() * w, r() * h, 2.2, 0, TAU); g.fill(); }
    g.strokeStyle = silk; g.lineWidth = 2; g.globalAlpha = 0.55;
    for (let i = 0; i < 40; i++) g.strokeRect(r() * w, r() * h, 20 + r() * 60, 10 + r() * 30);
    g.globalAlpha = 0.8; g.fillStyle = silk; g.font = "bold 36px Consolas, monospace"; if (label) g.fillText(label, 40, h - 50);
  });
}
function finTex(dark = "#1a1d22", light = "#3a3f47", vertical = false) {
  return canvasTex(512, 512, (g, w, h) => {
    g.fillStyle = dark; g.fillRect(0, 0, w, h);
    for (let i = 0; i < 64; i++) { g.fillStyle = i % 2 ? light : dark; vertical ? g.fillRect(i * 8, 0, 4, h) : g.fillRect(0, i * 8, w, 4); }
  });
}
function grillTex(color = "#0d0f12", hole = "#000") {
  return canvasTex(512, 512, (g, w, h) => {
    g.fillStyle = color; g.fillRect(0, 0, w, h); g.fillStyle = hole;
    for (let y = 0; y < 30; y++) for (let x = 0; x < 30; x++) { g.beginPath(); g.arc(x * 18 + (y % 2) * 9 + 6, y * 16 + 8, 5.5, 0, TAU); g.fill(); }
  });
}
function labelTex(text, sub = "", fg = "#e8eef8", bg = "rgba(0,0,0,0)", w = 1024, h = 256, font = "800 120px 'Segoe UI', 'Microsoft YaHei', sans-serif") {
  return canvasTex(w, h, (g) => {
    g.fillStyle = bg; g.fillRect(0, 0, w, h);
    g.fillStyle = fg; g.font = font; g.textBaseline = "middle"; g.fillText(text, 30, h * (sub ? 0.4 : 0.5));
    if (sub) { g.globalAlpha = 0.7; g.font = "600 52px Consolas, monospace"; g.fillText(sub, 34, h * 0.8); }
  });
}
function bgTex(c1, c2) {
  return canvasTex(1024, 1024, (g, w, h) => {
    const gr = g.createRadialGradient(w * 0.5, h * 0.42, 40, w * 0.5, h * 0.55, w * 0.75);
    gr.addColorStop(0, c1); gr.addColorStop(1, c2); g.fillStyle = gr; g.fillRect(0, 0, w, h);
  });
}

// ------------------------------------------------------------------ 材质
const M = {
  metal: (c, r = 0.32, extra = {}) => new THREE.MeshPhysicalMaterial({ color: c, metalness: 1, roughness: r, clearcoat: 0.3, clearcoatRoughness: 0.25, ...extra }),
  paint: (c, r = 0.45, extra = {}) => new THREE.MeshPhysicalMaterial({ color: c, metalness: 0.25, roughness: r, clearcoat: 0.6, clearcoatRoughness: 0.2, ...extra }),
  plastic: (c, r = 0.55, extra = {}) => new THREE.MeshStandardMaterial({ color: c, metalness: 0.05, roughness: r, ...extra }),
  glow: (c, i = 2.2) => new THREE.MeshStandardMaterial({ color: "#000", emissive: new THREE.Color(c), emissiveIntensity: i * 0.42, roughness: 0.4 }),
  glass: (c = "#9fd0ff") => new THREE.MeshPhysicalMaterial({ color: c, metalness: 0, roughness: 0.03, transmission: 0, transparent: true, opacity: 0.07, clearcoat: 1, clearcoatRoughness: 0.02, envMapIntensity: 1.6, side: THREE.DoubleSide, depthWrite: false }),
  gold: () => new THREE.MeshPhysicalMaterial({ color: "#d9a441", metalness: 1, roughness: 0.22 }),
  tex: (map, extra = {}) => new THREE.MeshStandardMaterial({ map, roughness: 0.6, metalness: 0.15, ...extra }),
};
const box = (w, h, d, mat, r = 0) => new THREE.Mesh(r ? new RoundedBoxGeometry(w, h, d, 3, r) : new THREE.BoxGeometry(w, h, d), mat);

// ------------------------------------------------------------------ 部件
function makeFan(size, { frame = "#16181d", blade = "#20232a", rgb = "#3fa9ff", blades = 9, ring = true } = {}) {
  const g = new THREE.Group(), s = size / 2, hole = s * 0.92;
  const sh = new THREE.Shape(); const r0 = s * 0.18;
  sh.moveTo(-s + r0, -s); sh.lineTo(s - r0, -s); sh.quadraticCurveTo(s, -s, s, -s + r0); sh.lineTo(s, s - r0); sh.quadraticCurveTo(s, s, s - r0, s);
  sh.lineTo(-s + r0, s); sh.quadraticCurveTo(-s, s, -s, s - r0); sh.lineTo(-s, -s + r0); sh.quadraticCurveTo(-s, -s, -s + r0, -s);
  const hp = new THREE.Path(); hp.absarc(0, 0, hole, 0, TAU, true); sh.holes.push(hp);
  const fr = new THREE.Mesh(new THREE.ExtrudeGeometry(sh, { depth: size * 0.22, bevelEnabled: true, bevelSize: size * 0.012, bevelThickness: size * 0.012, bevelSegments: 2, curveSegments: 48 }), M.paint(frame, 0.5));
  fr.position.z = -size * 0.11; g.add(fr);
  const rotor = new THREE.Group();
  const hub = new THREE.Mesh(new THREE.CylinderGeometry(s * 0.3, s * 0.3, size * 0.2, 40), M.paint(blade, 0.35)); hub.rotation.x = Math.PI / 2; rotor.add(hub);
  const cap = new THREE.Mesh(new THREE.CircleGeometry(s * 0.24, 40), M.metal("#4a505c", 0.35)); cap.position.z = size * 0.101; rotor.add(cap);
  const bs = new THREE.Shape(); bs.moveTo(0, 0); bs.bezierCurveTo(s * 0.35, s * 0.05, s * 0.62, s * 0.22, s * 0.86, s * 0.12); bs.bezierCurveTo(s * 0.7, s * 0.34, s * 0.32, s * 0.36, 0, s * 0.2);
  const bg = new THREE.ExtrudeGeometry(bs, { depth: size * 0.012, bevelEnabled: false, curveSegments: 16 });
  const bm = new THREE.MeshPhysicalMaterial({ color: blade, metalness: 0.1, roughness: 0.35, transparent: !!ring, opacity: ring ? 0.92 : 1, clearcoat: 0.5, side: THREE.DoubleSide });
  for (let i = 0; i < blades; i++) { const b = new THREE.Mesh(bg, bm); b.rotation.z = (i / blades) * TAU; b.rotation.y = 0.32; b.position.z = -size * 0.02; rotor.add(b); }
  g.add(rotor);
  let ringMat = null;
  if (ring) { ringMat = M.glow(rgb, 2.6); const rg = new THREE.Mesh(new THREE.TorusGeometry(hole * 0.985, size * 0.018, 12, 96), ringMat); rg.position.z = size * 0.1; g.add(rg);
    const rg2 = new THREE.Mesh(new THREE.TorusGeometry(hole * 0.985, size * 0.012, 12, 96), ringMat); rg2.position.z = -size * 0.1; g.add(rg2); }
  g.userData.rotor = rotor; g.userData.rgb = ringMat; return g;
}

function makeGPU(T, name = "GRAPHICS") {
  const g = new THREE.Group(), L = 3.1, H = 1.25, D = 0.62;
  const shroud = box(L, H, D * 0.55, M.paint(T.gpuColor || "#1b1e24", 0.38, { clearcoat: 0.9 }), 0.08); shroud.position.z = D * 0.2; g.add(shroud);
  // 斜切装饰面板（金属拉丝）
  const trim = box(L * 0.98, H * 0.16, 0.05, M.metal("#9aa3b2", 0.28), 0.02); trim.position.set(0, -H * 0.43, D * 0.49); g.add(trim);
  const accent = box(L * 0.55, 0.03, 0.03, M.glow(T.accent, 3)); accent.position.set(L * 0.12, -H * 0.43, D * 0.53); g.add(accent);
  const fans = [];
  for (let i = 0; i < 3; i++) { const f = makeFan(0.92, { frame: "#14161b", blade: "#1d2027", rgb: T.accent, blades: 11, ring: false }); f.position.set((i - 1) * 0.98, 0.04, D * 0.5); g.add(f); fans.push(f); }
  const back = box(L, H, 0.05, M.metal(T.gpuColor ? "#c9ced6" : "#2b2f37", 0.4), 0.02); back.position.z = -D * 0.12; g.add(back);
  const pcb = box(L * 0.96, H * 0.95, 0.04, M.tex(pcbTex("#0d1a12", "#1d3324", "#7f9a86", 3))); pcb.position.z = -D * 0.03; g.add(pcb);
  const fins = box(L * 0.95, H * 0.9, D * 0.26, M.tex(finTex("#1c1f24", "#4a505a", true), { metalness: 0.8, roughness: 0.35 })); fins.position.z = D * 0.08; g.add(fins);
  const gold = box(0.95, 0.12, 0.03, M.gold()); gold.position.set(-0.55, -H * 0.53, -D * 0.03); g.add(gold);
  const bracket = box(0.06, H * 1.15, D * 1.05, M.metal("#c8ced8", 0.3)); bracket.position.set(-L * 0.52, -0.05, D * 0.15); g.add(bracket);
  const rgbBar = box(L * 0.6, 0.06, 0.12, M.glow(T.accent, 3)); rgbBar.position.set(0.2, H * 0.52, D * 0.25); g.add(rgbBar);
  const lab = new THREE.Mesh(new THREE.PlaneGeometry(1.5, 0.22), new THREE.MeshBasicMaterial({ map: labelTex(name, "", "#e9eef7", "rgba(0,0,0,0)", 1024, 150, "800 96px 'Segoe UI', sans-serif"), transparent: true }));
  lab.position.set(0.55, H * 0.52 + 0.001, D * 0.36); lab.rotation.x = -Math.PI / 2; g.add(lab);
  g.userData.fans = fans; g.userData.rgbMats = [accent.material, rgbBar.material]; g.userData.label = lab;
  return g;
}

function makeBoard(T) {
  const g = new THREE.Group(), W = 2.44, H = 3.05;
  const pcb = box(W, H, 0.06, M.tex(pcbTex("#111419", "#1c242d", "#8d97a3", 11, "PRM-Z790 ATX"), { roughness: 0.5, metalness: 0.3 })); g.add(pcb);
  // CPU 插槽
  const sock = box(0.62, 0.62, 0.05, M.metal("#b9c0cc", 0.3)); sock.position.set(0.15, 0.7, 0.05); g.add(sock);
  const sockIn = box(0.5, 0.5, 0.055, M.plastic("#1c1f24", 0.6)); sockIn.position.set(0.15, 0.7, 0.06); g.add(sockIn);
  // VRM 散热片
  const vrmMat = M.metal("#2a2e36", 0.35);
  const v1 = box(0.32, 1.25, 0.32, vrmMat, 0.04); v1.position.set(-0.75, 0.75, 0.18); g.add(v1);
  const v2 = box(1.0, 0.3, 0.3, vrmMat, 0.04); v2.position.set(0.1, 1.27, 0.17); g.add(v2);
  const vAcc = box(0.04, 1.1, 0.04, M.glow(T.accent, 2.4)); vAcc.position.set(-0.6, 0.75, 0.35); g.add(vAcc);
  // IO 罩
  const io = box(0.45, 0.95, 0.42, M.paint("#1a1d22", 0.4), 0.05); io.position.set(-1.0, 0.95, 0.24); g.add(io);
  const ioLine = box(0.03, 0.8, 0.03, M.glow(T.accent, 2.8)); ioLine.position.set(-0.78, 0.95, 0.46); g.add(ioLine);
  // 内存插槽
  for (let i = 0; i < 4; i++) { const s = box(0.06, 1.35, 0.1, M.plastic(i % 2 ? "#2a2d33" : "#3a3e46")); s.position.set(0.72 + i * 0.12, 0.62, 0.07); g.add(s); }
  // PCIe 插槽
  for (let i = 0; i < 3; i++) { const p = box(1.5, 0.08, 0.11, M.plastic("#25282e")); p.position.set(-0.25, -0.35 - i * 0.48, 0.07); g.add(p);
    if (i === 0) { const armor = box(1.52, 0.11, 0.12, M.metal("#c5ccd6", 0.25)); armor.position.set(-0.25, -0.35, 0.07); g.add(armor); } }
  // M.2 散热片
  const m2 = box(1.1, 0.26, 0.06, M.metal("#353a43", 0.3), 0.02); m2.position.set(-0.2, -0.6, 0.1); g.add(m2);
  // 芯片组
  const chip = box(0.6, 0.6, 0.12, M.metal("#2e323a", 0.3), 0.04); chip.position.set(0.55, -1.0, 0.1); g.add(chip);
  const chipLogo = box(0.3, 0.3, 0.01, M.glow(T.accent, 1.8)); chipLogo.position.set(0.55, -1.0, 0.165); g.add(chipLogo);
  // 24pin
  const atx = box(0.16, 0.6, 0.18, M.plastic("#16181c")); atx.position.set(1.12, 0.3, 0.1); g.add(atx);
  g.userData.rgbMats = [vAcc.material, ioLine.material, chipLogo.material]; g.userData.socket = new THREE.Vector3(0.15, 0.7, 0.1);
  return g;
}

function makeCPU() {
  const g = new THREE.Group();
  const sub = box(0.5, 0.5, 0.025, M.tex(pcbTex("#1e5a33", "#2c7a48", "#cfe8d6", 21), { roughness: 0.45 })); g.add(sub);
  const ihs = box(0.42, 0.4, 0.05, M.metal("#cfd5de", 0.2, { clearcoat: 0.8 }), 0.015); ihs.position.z = 0.035; g.add(ihs);
  const lab = new THREE.Mesh(new THREE.PlaneGeometry(0.36, 0.12), new THREE.MeshBasicMaterial({ map: labelTex("CORE", "PROCESSOR", "#4a5160", "rgba(0,0,0,0)", 512, 170, "800 84px 'Segoe UI', sans-serif"), transparent: true }));
  lab.position.z = 0.0611; g.add(lab);
  const pins = box(0.46, 0.46, 0.006, M.gold()); pins.position.z = -0.016; g.add(pins);
  return g;
}

function makeRAM(T) {
  const g = new THREE.Group(), mats = [];
  for (let i = 0; i < 2; i++) {
    const s = new THREE.Group();
    const pcb = box(1.33, 0.32, 0.02, M.tex(pcbTex("#0f2416", "#1d3a26", "#8fb39a", 40 + i))); s.add(pcb);
    const hs = box(1.3, 0.36, 0.08, M.metal("#2a2e36", 0.3, { clearcoat: 0.9 }), 0.02); hs.position.y = 0.04; s.add(hs);
    const cut = box(1.2, 0.05, 0.085, M.metal("#9aa3b2", 0.22)); cut.position.y = -0.06; s.add(cut);
    const bar = box(1.25, 0.07, 0.07, M.glow(T.accent, 3.2), 0.02); bar.position.y = 0.25; s.add(bar); mats.push(bar.material);
    const gold = box(1.2, 0.04, 0.025, M.gold()); gold.position.y = -0.17; s.add(gold);
    s.position.z = i * 0.16; s.rotation.z = Math.PI / 2; g.add(s);
  }
  g.userData.rgbMats = mats; return g;
}

function makeSSD(T) {
  const g = new THREE.Group();
  const pcb = box(0.8, 0.22, 0.02, M.tex(pcbTex("#0d1117", "#1b2430", "#8d97a3", 51))); g.add(pcb);
  const hs = box(0.64, 0.2, 0.05, M.metal("#1c2028", 0.28, { clearcoat: 1 }), 0.015); hs.position.set(0.05, 0, 0.035); g.add(hs);
  const stripe = box(0.6, 0.012, 0.052, M.glow(T.accent, 3)); stripe.position.set(0.05, -0.04, 0.036); g.add(stripe);
  const lab = new THREE.Mesh(new THREE.PlaneGeometry(0.4, 0.09), new THREE.MeshBasicMaterial({ map: labelTex("NVMe", "PCIe 4.0 · M.2", "#cfd8e6", "rgba(0,0,0,0)", 512, 120, "800 64px 'Segoe UI', sans-serif"), transparent: true }));
  lab.position.set(0.02, 0.03, 0.0611); g.add(lab);
  const gold = box(0.06, 0.2, 0.022, M.gold()); gold.position.x = -0.43; g.add(gold);
  g.userData.rgbMats = [stripe.material]; return g;
}

function makePSU(T) {
  const g = new THREE.Group(), W = 1.5, H = 0.86, D = 1.4;
  const body = box(W, H, D, M.paint("#15171b", 0.42, { clearcoat: 0.8 }), 0.05); g.add(body);
  const grill = new THREE.Mesh(new THREE.PlaneGeometry(1.1, 1.1), M.tex(grillTex("#1d2026", "#050607"), { metalness: 0.7, roughness: 0.35, transparent: true }));
  grill.rotation.x = -Math.PI / 2; grill.position.y = H / 2 + 0.002; g.add(grill);
  const fan = makeFan(1.0, { frame: "#111", blade: "#1b1d22", ring: false, blades: 9 }); fan.rotation.x = -Math.PI / 2; fan.position.y = H / 2 - 0.13; fan.scale.setScalar(0.95); g.add(fan);
  const side = new THREE.Mesh(new THREE.PlaneGeometry(1.2, 0.5), new THREE.MeshBasicMaterial({ map: labelTex("1000W", "80 PLUS PLATINUM", T.caseColor === "#e1e8f0" ? "#384b61" : "#e5ebf5", "rgba(0,0,0,0)", 1024, 300), transparent: true }));
  side.position.set(0, 0.05, D / 2 + 0.002); g.add(side);
  const strip = box(W * 0.9, 0.025, 0.02, M.glow(T.accent, 3)); strip.position.set(0, -H * 0.35, D / 2 + 0.01); g.add(strip);
  const back = new THREE.Mesh(new THREE.PlaneGeometry(1.3, 0.7), M.tex(grillTex("#16181c", "#000"), { metalness: 0.6 })); back.position.set(0, 0, -D / 2 - 0.002); back.rotation.y = Math.PI; g.add(back);
  g.userData.fans = [fan]; g.userData.rgbMats = [strip.material]; return g;
}

function makeAIO(T) {
  // 冷排 + 三把 RGB 风扇 + 水管；水泵（带实时温度屏）单独一组，key=cpu 的“水冷头”放 cooling
  const g = new THREE.Group(), L = 3.6, H = 1.2, D = 0.27;
  const rad = box(L, H, D, M.tex(finTex("#15181d", "#2e333b"), { metalness: 0.7, roughness: 0.4 })); g.add(rad);
  const endA = box(0.18, H * 1.04, D * 1.2, M.paint("#1a1d22", 0.35), 0.03); endA.position.x = -L / 2 - 0.08; g.add(endA);
  const endB = endA.clone(); endB.position.x = L / 2 + 0.08; g.add(endB);
  const fans = [];
  for (let i = 0; i < 3; i++) { const f = makeFan(1.12, { frame: "#121418", blade: T.caseColor === "#e1e8f0" ? "#dfe5ee" : "#3b4352", rgb: T.accent, blades: 9, ring: true }); f.position.set((i - 1) * 1.18, 0, -D / 2 - 0.14); f.rotation.y = Math.PI; g.add(f); fans.push(f); }
  // 水泵
  const pump = new THREE.Group();
  const cyl = new THREE.Mesh(new THREE.CylinderGeometry(0.36, 0.38, 0.32, 64), M.paint("#16181d", 0.35, { clearcoat: 1 })); cyl.rotation.x = Math.PI / 2; pump.add(cyl);
  const ring = new THREE.Mesh(new THREE.TorusGeometry(0.34, 0.025, 12, 80), M.glow(T.accent, 3)); ring.position.z = 0.165; pump.add(ring);
  const screenTex = canvasTex(512, 512, (g2, w, h) => drawPumpScreen(g2, w, h, null, T.accent));
  const screen = new THREE.Mesh(new THREE.CircleGeometry(0.3, 64), new THREE.MeshBasicMaterial({ map: screenTex, toneMapped: false })); screen.position.z = 0.168; pump.add(screen);
  const plate = new THREE.Mesh(new THREE.CylinderGeometry(0.3, 0.3, 0.04, 48), M.metal("#c08a5a", 0.25)); plate.rotation.x = Math.PI / 2; plate.position.z = -0.18; pump.add(plate);
  g.userData.pump = pump; g.userData.screen = screenTex; g.userData.fans = fans; g.userData.rgbMats = [ring.material, ...fans.map((f) => f.userData.rgb)];
  return g;
}
function drawPumpScreen(g, w, h, temp, accent) {
  const gr = g.createRadialGradient(w / 2, h / 2, 10, w / 2, h / 2, w / 2); gr.addColorStop(0, "#0b1a33"); gr.addColorStop(1, "#02060f");
  g.fillStyle = gr; g.fillRect(0, 0, w, h);
  g.strokeStyle = accent; g.lineWidth = 18; g.globalAlpha = 0.25; g.beginPath(); g.arc(w / 2, h / 2, w * 0.4, 0.75 * Math.PI, 2.25 * Math.PI); g.stroke();
  const f = temp == null ? 0 : clamp(temp / 100, 0, 1);
  g.globalAlpha = 1; g.strokeStyle = accent; g.beginPath(); g.arc(w / 2, h / 2, w * 0.4, 0.75 * Math.PI, (0.75 + 1.5 * f) * Math.PI); g.stroke();
  g.fillStyle = "#eaf6ff"; g.textAlign = "center"; g.textBaseline = "middle"; g.font = "800 150px 'Segoe UI', sans-serif";
  g.fillText(temp == null ? "--" : String(Math.round(temp)), w / 2, h / 2 - 10);
  g.font = "600 46px 'Segoe UI', sans-serif"; g.globalAlpha = 0.75; g.fillText("CPU °C", w / 2, h / 2 + 95);
}

function makeCase(T) {
  const g = new THREE.Group(), L = 4.4, H = 4.8, D = 2.3, t = 0.07;
  const frame = M.paint(T.caseColor, 0.4, { clearcoat: 0.8 });
  const bars = [
    [L, t, t, 0, H / 2, D / 2], [L, t, t, 0, H / 2, -D / 2], [L, t, t, 0, -H / 2, D / 2], [L, t, t, 0, -H / 2, -D / 2],
    [t, H, t, L / 2, 0, D / 2], [t, H, t, L / 2, 0, -D / 2], [t, H, t, -L / 2, 0, D / 2], [t, H, t, -L / 2, 0, -D / 2],
    [t, t, D, L / 2, H / 2, 0], [t, t, D, -L / 2, H / 2, 0], [t, t, D, L / 2, -H / 2, 0], [t, t, D, -L / 2, -H / 2, 0],
  ];
  for (const [w, h, d, x, y, z] of bars) { const b = box(w, h, d, frame, 0.02); b.position.set(x, y, z); g.add(b); }
  const back = box(L, H, 0.04, M.paint(T.caseColor, 0.7, { clearcoat: 0.2, envMapIntensity: 0.35 })); back.position.z = -D / 2 + 0.02; g.add(back);
  const holes = new THREE.Mesh(new THREE.PlaneGeometry(L * 0.9, H * 0.9), M.tex(grillTex(T.caseColor, "rgba(0,0,0,.55)"), { transparent: true, roughness: 0.5 })); holes.position.z = -D / 2 + 0.045; g.add(holes);
  const shroud = box(L, 1.0, D, M.paint(T.caseColor, 0.45), 0.03); shroud.position.y = -H / 2 + 0.5; g.add(shroud);
  const sLogo = new THREE.Mesh(new THREE.PlaneGeometry(1.4, 0.32), new THREE.MeshBasicMaterial({ map: labelTex("PRM", "PERFORMANCE", T.caseColor === "#e1e8f0" ? "#3a4252" : "#dfe8f5", "rgba(0,0,0,0)", 1024, 240), transparent: true }));
  sLogo.position.set(-L * 0.25, -H / 2 + 0.5, D / 2 + 0.002); g.add(sLogo);
  const top = box(L, 0.05, D, M.tex(grillTex(T.caseColor, "#000"), { transparent: true, opacity: 0.9, metalness: 0.4 })); top.position.y = H / 2 + 0.03; g.add(top);
  const glow = box(L * 0.96, 0.03, 0.03, M.glow(T.accent, 2.6)); glow.position.set(0, H / 2 - 0.06, D / 2 - 0.05); g.add(glow);
  const glass = new THREE.Mesh(new THREE.PlaneGeometry(L * 0.98, H * 0.98), M.glass(T.caseGlass)); glass.position.z = D / 2 + 0.01; g.add(glass);
  const foot = (x, z) => { const f = box(0.4, 0.12, 0.3, M.plastic("#111"), 0.04); f.position.set(x, -H / 2 - 0.08, z); g.add(f); };
  foot(-L * 0.4, D * 0.35); foot(L * 0.4, D * 0.35); foot(-L * 0.4, -D * 0.35); foot(L * 0.4, -D * 0.35);
  if (T.caseEdge) {   // 双层玻璃：前侧弧形玻璃边 + 玻璃边缘冷光
    const em = M.glow(T.caseEdge, 1.1);
    for (const [w, h, d, x, y, z] of [[0.018, H * 0.98, 0.018, L / 2 - 0.02, 0, D / 2 + 0.03], [0.018, H * 0.98, 0.018, L / 2 + 0.16, 0, D / 2 - 0.12], [L * 0.98, 0.018, 0.018, 0, H / 2 + 0.01, D / 2 + 0.03], [L * 0.98, 0.018, 0.018, 0, -H / 2 - 0.01, D / 2 + 0.03]]) { const e = box(w, h, d, em); e.position.set(x, y, z); g.add(e); }
    const arc = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.22, H * 0.98, 24, 1, true, 0, Math.PI / 2), M.glass(T.caseGlass)); arc.position.set(L / 2 - 0.05, 0, D / 2 - 0.2); g.add(arc);
    const front = new THREE.Mesh(new THREE.PlaneGeometry(D * 0.9, H * 0.98), M.glass(T.caseGlass)); front.rotation.y = Math.PI / 2; front.position.set(L / 2 + 0.17, 0, -0.1); g.add(front);
    const plate = new THREE.Mesh(new THREE.PlaneGeometry(1.1, 0.42), new THREE.MeshBasicMaterial({ map: labelTex("PRM-HX", "LIQUID COOLED", "#ffb070", "rgba(20,12,6,.85)", 1024, 380), transparent: true }));
    plate.position.set(-L * 0.3, -H / 2 + 0.5, D / 2 + 0.004); g.add(plate); sLogo.visible = false;
  }
  g.userData.glass = glass; g.userData.rgbMats = [glow.material]; g.userData.dims = { L, H, D };
  return g;
}

// 白色硬管水冷（只在“柔和”场景）：水泵 → 冷排 / 显卡 / 内存旁的分水排；坐标是机箱内部坐标
function makeTubes(T) {
  const g = new THREE.Group(), mat = new THREE.MeshPhysicalMaterial({ color: "#d9dde3", roughness: 0.28, metalness: 0, clearcoat: 1, clearcoatRoughness: 0.08, transmission: 0, sheen: 0.3 });
  const fit = M.metal("#2a2d33", 0.3);
  const run = (pts, r = 0.07) => { const path = new THREE.CatmullRomCurve3(pts.map((p) => new THREE.Vector3(...p)), false, "catmullrom", 0.05);
    g.add(new THREE.Mesh(new THREE.TubeGeometry(path, 48, r, 16, false), mat));
    [pts[0], pts[pts.length - 1]].forEach((p) => { const f = new THREE.Mesh(new THREE.CylinderGeometry(r * 1.45, r * 1.45, 0.12, 16), fit); f.position.set(...p); f.rotation.x = Math.PI / 2; g.add(f); }); };
  run([[0.35, 1.15, -0.45], [0.35, 1.6, -0.45], [0.35, 1.78, -0.3], [-0.9, 1.78, -0.3], [-1.4, 1.78, -0.3]]);
  run([[0.6, 1.0, -0.45], [1.45, 1.0, -0.45], [1.6, 1.0, -0.2], [1.6, 1.75, -0.2]]);
  run([[0.6, 0.72, -0.45], [1.25, 0.72, -0.45]]); run([[0.6, 0.48, -0.45], [1.25, 0.48, -0.45]]);
  run([[1.6, 0.6, -0.2], [1.6, -0.15, -0.2], [1.2, -0.15, -0.2]]);
  run([[-1.6, 1.6, -0.3], [-1.6, 0.25, -0.3], [-1.6, 0.05, -0.1]]);
  const res = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.16, 1.1, 32), new THREE.MeshPhysicalMaterial({ color: "#ffe0c4", roughness: 0.05, transparent: true, opacity: 0.55, clearcoat: 1 }));
  res.position.set(1.6, 1.15, -0.2); g.add(res);
  const resGlow = new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.1, 0.95, 16), M.glow(T.accent, 1.8)); resGlow.position.copy(res.position); g.add(resGlow);
  g.userData.rgbMats = [resGlow.material]; return g;
}

function makeFanArray(T) {
  const g = new THREE.Group(), fans = [];
  for (let i = 0; i < 3; i++) { const f = makeFan(1.25, { frame: T.caseColor === "#e1e8f0" ? "#e8eaee" : "#121418", blade: T.caseColor === "#e1e8f0" ? "#dfe5ee" : "#3b4352", rgb: T.accent, blades: 9, ring: true }); f.position.y = (i - 1) * 1.38; fans.push(f); g.add(f); }
  g.userData.fans = fans; g.userData.rgbMats = fans.map((f) => f.userData.rgb); return g;
}


// ------------------------------------------------------------------ “柔和”布景：黄昏城市工作台（全部程序建模 + 程序贴图）
function skyTex() {
  return canvasTex(2048, 1024, (g, w, h) => {
    const r = rng(314);
    const sky = g.createLinearGradient(0, 0, 0, h);
    sky.addColorStop(0, "#232838"); sky.addColorStop(0.35, "#4b4357"); sky.addColorStop(0.58, "#9a6b6a"); sky.addColorStop(0.7, "#e69a6a"); sky.addColorStop(0.78, "#f6c08a"); sky.addColorStop(1, "#8a6a66");
    g.fillStyle = sky; g.fillRect(0, 0, w, h);
    const sun = g.createRadialGradient(w * 0.74, h * 0.74, 4, w * 0.74, h * 0.74, w * 0.32);
    sun.addColorStop(0, "rgba(255,240,205,1)"); sun.addColorStop(0.05, "rgba(255,214,150,.9)"); sun.addColorStop(0.3, "rgba(255,160,100,.35)"); sun.addColorStop(1, "rgba(255,140,90,0)");
    g.fillStyle = sun; g.fillRect(0, 0, w, h);
    for (let i = 0; i < 26; i++) {           // 云层：低饱和的紫灰云带
      const y = h * (0.12 + r() * 0.5), x = r() * w, cw = 260 + r() * 620, ch = 18 + r() * 46;
      const cg = g.createRadialGradient(x, y, 2, x, y, cw / 2); const a = 0.18 + r() * 0.25;
      cg.addColorStop(0, `rgba(${70 + r() * 40},${60 + r() * 30},${80 + r() * 30},${a})`); cg.addColorStop(1, "rgba(60,50,70,0)");
      g.save(); g.translate(x, y); g.scale(1, ch / cw * 2.2); g.translate(-x, -y); g.fillStyle = cg; g.beginPath(); g.arc(x, y, cw / 2, 0, TAU); g.fill(); g.restore();
    }
    const base = h * 0.8;                    // 天际线：远处楼群（雾里偏蓝紫）+ 近处高楼（剪影）
    for (const [col, hmax, wmin, alpha, n, lit] of [["#7a6a78", 0.08, 14, 0.6, 110, 0], ["#4a4252", 0.14, 18, 0.85, 80, 0.15], ["#3a3440", 0.24, 22, 1, 40, 0.3]]) {
      for (let i = 0; i < n; i++) { const bw = wmin + r() * 40, bh = h * (0.02 + r() * hmax), bx = r() * w;
        g.globalAlpha = alpha; g.fillStyle = col; g.fillRect(bx, base - bh, bw, bh + h); if (r() < 0.25) g.fillRect(bx + bw * 0.45, base - bh - 18, 2, 18);
        if (lit) { g.globalAlpha = 1; for (let k = 0; k < bh * bw / 260 * lit; k++) { g.fillStyle = r() < 0.75 ? "rgba(255,196,130,.8)" : "rgba(200,220,255,.55)"; g.fillRect(bx + 2 + r() * (bw - 5), base - bh + 4 + r() * (bh - 6), 2, 3); } } }
    }
    g.globalAlpha = 1;
    const haze = g.createLinearGradient(0, base - h * 0.2, 0, h); haze.addColorStop(0, "rgba(240,160,110,0)"); haze.addColorStop(0.45, "rgba(225,150,115,.5)"); haze.addColorStop(1, "rgba(60,40,50,.9)");
    g.fillStyle = haze; g.fillRect(0, base - h * 0.2, w, h);
  });
}
function woodTex() {
  return canvasTex(2048, 1024, (g, w, h) => {
    const r = rng(77); g.fillStyle = "#4a2f20"; g.fillRect(0, 0, w, h);
    for (let i = 0; i < 900; i++) { const y = r() * h; g.strokeStyle = `rgba(${80 + r() * 40},${50 + r() * 25},${30 + r() * 15},${0.08 + r() * 0.16})`; g.lineWidth = 1 + r() * 3;
      g.beginPath(); g.moveTo(0, y); for (let x = 0; x <= w; x += 128) g.lineTo(x, y + Math.sin(x / 300 + i) * 6 + (r() - 0.5) * 3); g.stroke(); }
    for (let i = 0; i < 8; i++) { const x = r() * w, y = r() * h; const kg = g.createRadialGradient(x, y, 2, x, y, 40); kg.addColorStop(0, "rgba(40,22,12,.6)"); kg.addColorStop(1, "rgba(40,22,12,0)"); g.fillStyle = kg; g.fillRect(x - 60, y - 40, 120, 80); }
  });
}
function holoTex(kind) {
  const W = kind === "panel" ? 640 : 2048, H = kind === "panel" ? 1024 : 900;
  return canvasTex(W, H, (g, w, h) => {
    const r = rng(kind === "panel" ? 9 : 5); g.clearRect(0, 0, w, h);
    const line = (a) => { g.strokeStyle = `rgba(150,225,255,${a})`; };
    g.lineWidth = 3; line(0.9); g.strokeRect(6, 6, w - 12, h - 12);
    if (kind === "panel") {
      g.fillStyle = "rgba(120,200,255,.10)"; g.fillRect(6, 6, w - 12, h - 12);
      g.fillStyle = "rgba(200,240,255,.95)"; g.font = "700 40px Consolas, monospace"; g.fillText("PRM · SPEC SHEET", 36, 70);
      g.font = "26px Consolas, monospace"; for (let i = 0; i < 9; i++) { g.globalAlpha = 0.75; g.fillText(["CPU  i7-12700H", "GPU  RTX 4060", "MEM  32 GB DDR5", "SSD  980 PRO 1TB", "LOOP 360 / HARDLINE", "PSU  1000W PLAT", "FANS 3+3+1 ARGB", "TEMP NOMINAL", "LHM  LINKED"][i], 36, 130 + i * 40); }
      g.globalAlpha = 1; line(0.9); g.lineWidth = 2; const cx = w * 0.5, cy = h * 0.74;   // 机箱线框
      g.strokeRect(cx - 150, cy - 150, 240, 280); g.beginPath(); g.moveTo(cx - 150, cy - 150); g.lineTo(cx - 90, cy - 200); g.lineTo(cx + 150, cy - 200); g.lineTo(cx + 90, cy - 150);
      g.moveTo(cx + 150, cy - 200); g.lineTo(cx + 150, cy + 80); g.lineTo(cx + 90, cy + 130); g.stroke();
      for (let i = 0; i < 3; i++) { g.beginPath(); g.arc(cx + 60, cy - 90 + i * 80, 30, 0, TAU); g.stroke(); }
      for (let i = 0; i < 14; i++) { line(0.45); g.beginPath(); g.moveTo(30, h - 60 - i * 4); g.lineTo(30 + r() * 200, h - 60 - i * 4); g.stroke(); }
    } else {
      const cx = w * 0.42, cy = h * 0.5;    // 蓝图：同心圆 + 刻度 + 部件框 + 标注
      line(0.95); g.lineWidth = 4; for (const rr of [70, 130, 190, 250]) { g.beginPath(); g.arc(cx, cy, rr, 0, TAU); g.stroke(); }
      g.lineWidth = 2; line(0.7); for (let i = 0; i < 72; i++) { const a = i / 72 * TAU, r1 = 262, r2 = i % 6 ? 276 : 296; g.beginPath(); g.moveTo(cx + Math.cos(a) * r1, cy + Math.sin(a) * r1); g.lineTo(cx + Math.cos(a) * r2, cy + Math.sin(a) * r2); g.stroke(); }
      g.beginPath(); g.ellipse(cx, cy, 380, 150, 0, 0, TAU); g.stroke();
      line(0.85); g.lineWidth = 3; g.strokeRect(w * 0.72, h * 0.18, 380, 220); g.strokeRect(w * 0.76, h * 0.6, 260, 160); g.strokeRect(w * 0.05, h * 0.62, 300, 200);
      g.fillStyle = "rgba(190,240,255,.85)"; g.font = "600 34px Consolas, monospace";
      for (let i = 0; i < 6; i++) g.fillText(["COOLING LOOP", "FLOW 1.2 L/min", "Δt 6.4°C", "PUMP 2860", "RAD 360", "FAN ×6"][i], w * 0.73 + 18, h * 0.18 + 50 + i * 30);
      for (let i = 0; i < 18; i++) { line(0.4); g.beginPath(); g.moveTo(w * 0.05, h * 0.1 + i * 12); g.lineTo(w * 0.05 + 120 + r() * 260, h * 0.1 + i * 12); g.stroke(); }
      line(0.6); g.setLineDash([12, 10]); g.beginPath(); g.moveTo(cx + 250, cy); g.lineTo(w * 0.72, h * 0.3); g.moveTo(cx - 250, cy + 60); g.lineTo(w * 0.05 + 300, h * 0.7); g.stroke(); g.setLineDash([]);
    }
  });
}
function holoMat(tex, op = 0.9) { return new THREE.MeshBasicMaterial({ map: tex, color: "#bfeaff", transparent: true, opacity: op, blending: THREE.AdditiveBlending, depthWrite: false, side: THREE.DoubleSide }); }
function makeOffice() {
  const g = new THREE.Group(); const meshes = [];
  const add = (m, x, y, z, rx = 0, ry = 0, rz = 0, cast = true) => { m.position.set(x, y, z); m.rotation.set(rx, ry, rz); m.castShadow = cast; m.receiveShadow = true; g.add(m); return m; };
  const wall = new THREE.MeshStandardMaterial({ color: "#1b1c22", roughness: 0.9, metalness: 0 });
  const frame = new THREE.MeshStandardMaterial({ color: "#121318", roughness: 0.5, metalness: 0.4 });
  // 房间：后墙（落地窗）、左墙、天花、地面
  const sky = new THREE.Mesh(new THREE.PlaneGeometry(90, 40), new THREE.MeshBasicMaterial({ map: skyTex(), toneMapped: true, fog: false })); add(sky, 7, 9, -30, 0, 0, 0, false);
  add(new THREE.Mesh(new THREE.BoxGeometry(14, 16, 0.4), wall), -12.5, 5, -12, 0, 0, 0, false);
  add(new THREE.Mesh(new THREE.BoxGeometry(40, 3, 0.4), wall), 8, 13.6, -12, 0, 0, 0, false);
  add(new THREE.Mesh(new THREE.BoxGeometry(40, 3.2, 0.5), wall), 8, -1.9, -12, 0, 0, 0, false);
  for (const x of [-5.6, 5.4, 16.4]) add(new THREE.Mesh(new THREE.BoxGeometry(0.45, 12.4, 0.6), frame), x, 6, -11.9, 0, 0, 0, false);
  add(new THREE.Mesh(new THREE.BoxGeometry(22.5, 0.35, 0.8), frame), 5.4, -0.15, -11.8, 0, 0, 0, false);
  add(new THREE.Mesh(new THREE.BoxGeometry(22.5, 0.3, 0.6), frame), 5.4, 12.1, -11.9, 0, 0, 0, false);
  const glassW = new THREE.Mesh(new THREE.PlaneGeometry(22, 12.4), new THREE.MeshPhysicalMaterial({ color: "#a0b4c8", transparent: true, opacity: 0.06, roughness: 0.02, clearcoat: 1, depthWrite: false })); add(glassW, 5.4, 6, -11.95, 0, 0, 0, false);
  add(new THREE.Mesh(new THREE.PlaneGeometry(30, 18), wall), -16, 5, 0, 0, Math.PI / 2, 0, false);
  add(new THREE.Mesh(new THREE.PlaneGeometry(60, 40), wall), 4, 15, 0, Math.PI / 2, 0, 0, false);
  add(new THREE.Mesh(new THREE.PlaneGeometry(60, 40), new THREE.MeshStandardMaterial({ color: "#0f0f13", roughness: 0.8 })), 4, -3.2, 0, -Math.PI / 2, 0, 0, false);
  // 木桌：桌面（上面盖清漆、下面是实时镜面倒影）+ 桌边
  const wood = woodTex(); wood.wrapS = wood.wrapT = THREE.RepeatWrapping;
  const deskTop = new THREE.Mesh(new THREE.PlaneGeometry(26, 13), new THREE.MeshPhysicalNodeMaterial({ map: wood, roughness: 0.42, metalness: 0, clearcoat: 0.8, clearcoatRoughness: 0.25 }));
  add(deskTop, 2, 0.004, 0.6, -Math.PI / 2, 0, 0, false);
  const edge = new THREE.Mesh(new THREE.BoxGeometry(26, 0.5, 13), new THREE.MeshStandardMaterial({ map: wood, color: "#8a6a55", roughness: 0.55 })); add(edge, 2, -0.25, 0.6, 0, 0, 0, false);
  // 左侧书架 + 文件夹 + 盒子
  const shelfM = new THREE.MeshStandardMaterial({ color: "#2a2620", roughness: 0.7 });
  for (const y of [2.2, 4.6, 7.0]) add(new THREE.Mesh(new THREE.BoxGeometry(6, 0.18, 2.2), shelfM), -11.5, y, -9.6);
  add(new THREE.Mesh(new THREE.BoxGeometry(0.2, 8, 2.2), shelfM), -14.4, 4.4, -9.6); add(new THREE.Mesh(new THREE.BoxGeometry(0.2, 8, 2.2), shelfM), -8.6, 4.4, -9.6);
  const r = rng(12);
  for (let i = 0; i < 9; i++) add(new THREE.Mesh(new THREE.BoxGeometry(0.42, 1.7, 1.5), new THREE.MeshStandardMaterial({ color: ["#e8e6e0", "#2b2e35", "#d9d5cc", "#3a3d44"][i % 4], roughness: 0.6 })), -13.8 + i * 0.5, 3.15, -9.5, 0, 0, i === 8 ? 0.22 : 0);
  for (let i = 0; i < 3; i++) add(new THREE.Mesh(new THREE.BoxGeometry(1.4 + r(), 0.9, 1.3), new THREE.MeshStandardMaterial({ color: "#3a3631", roughness: 0.8 })), -13 + i * 1.8, 5.15, -9.5);
  add(new THREE.Mesh(new THREE.BoxGeometry(2.2, 0.7, 1.4), new THREE.MeshStandardMaterial({ color: "#d8d4cc", roughness: 0.7 })), -11, 7.45, -9.5);
  // 台灯（暖光）
  const lampM = new THREE.MeshStandardMaterial({ color: "#16171b", roughness: 0.35, metalness: 0.7 });
  add(new THREE.Mesh(new THREE.CylinderGeometry(0.55, 0.65, 0.16, 32), lampM), -8.2, 0.08, -4.5);
  add(new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.06, 3.6, 12), lampM), -8.2, 1.85, -4.5, 0, 0, 0.18);
  add(new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.06, 2.8, 12), lampM), -7.4, 4.0, -4.5, 0, 0, -1.0);
  const shade = add(new THREE.Mesh(new THREE.ConeGeometry(0.85, 1.1, 32, 1, true), new THREE.MeshStandardMaterial({ color: "#1a1b1f", roughness: 0.4, metalness: 0.6, side: THREE.DoubleSide })), -6.1, 4.55, -4.5, 0, 0, -0.75);
  const bulb = add(new THREE.Mesh(new THREE.CircleGeometry(0.62, 32), new THREE.MeshStandardMaterial({ color: "#000", emissive: "#ffcf8a", emissiveIntensity: 2.4, side: THREE.DoubleSide })), -5.75, 4.17, -4.5, Math.PI / 2 - 0.75, 0, 0, false);
  bulb.rotation.set(0, 0, 0); bulb.lookAt(-4.6, 2.6, -4.5);
  const lampLight = new THREE.SpotLight("#ffc27a", 42, 20, 0.8, 0.7, 1.5); lampLight.position.set(-5.8, 4.2, -4.5); lampLight.target.position.set(-3.2, 0, -3.0); g.add(lampLight, lampLight.target);
  // 左前：书本两本
  add(new THREE.Mesh(new RoundedBoxGeometry(3.2, 0.5, 2.3, 2, 0.04), new THREE.MeshStandardMaterial({ color: "#2b2b2e", roughness: 0.7 })), -8.6, 0.25, 2.2, 0, 0.12, 0);
  add(new THREE.Mesh(new RoundedBoxGeometry(3.0, 0.45, 2.1, 2, 0.04), new THREE.MeshStandardMaterial({ color: "#222226", roughness: 0.65 })), -8.5, 0.73, 2.1, 0, 0.2, 0);
  add(new THREE.Mesh(new THREE.CylinderGeometry(0.35, 0.32, 0.65, 24), new THREE.MeshStandardMaterial({ color: "#6b6259", roughness: 0.6 })), -7.6, 0.33, -1.5);
  // 工具：螺丝刀 ×2、钳子、线缆、平板
  const driver = (x, z, ry) => { const d = new THREE.Group(); const hm = new THREE.MeshStandardMaterial({ color: "#9c1c22", roughness: 0.45 }), bm = new THREE.MeshStandardMaterial({ color: "#16161a", roughness: 0.5 });
    const h1 = new THREE.Mesh(new THREE.CylinderGeometry(0.17, 0.2, 0.9, 20), hm); h1.rotation.z = Math.PI / 2; h1.position.x = 0.45; d.add(h1);
    const h2 = new THREE.Mesh(new THREE.CylinderGeometry(0.2, 0.2, 0.5, 20), bm); h2.rotation.z = Math.PI / 2; h2.position.x = 1.15; d.add(h2);
    const sh = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.04, 2.0, 10), M.metal("#cfd4dc", 0.2)); sh.rotation.z = Math.PI / 2; sh.position.x = -0.9; d.add(sh);
    d.traverse((o) => { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } }); d.position.set(x, 0.2, z); d.rotation.y = ry; g.add(d); };
  driver(-5.2, 4.6, 0.25); driver(9.6, 4.4, -0.15);
  const pl = new THREE.Group(); const grip = new THREE.MeshStandardMaterial({ color: "#151518", roughness: 0.6 });
  for (const s of [1, -1]) { const hd = new THREE.Mesh(new RoundedBoxGeometry(2.0, 0.16, 0.28, 2, 0.06), grip); hd.position.set(0.9, 0.1, s * 0.32); hd.rotation.y = s * 0.28; pl.add(hd);
    const jw = new THREE.Mesh(new THREE.BoxGeometry(0.8, 0.12, 0.16), M.metal("#9aa0a8", 0.3)); jw.position.set(-0.45, 0.1, s * 0.06); jw.rotation.y = -s * 0.12; pl.add(jw); }
  pl.traverse((o) => { if (o.isMesh) { o.castShadow = true; } }); pl.position.set(5.6, 0.05, 4.6); pl.rotation.y = 0.3; g.add(pl);
  add(new THREE.Mesh(new THREE.TorusGeometry(0.75, 0.09, 12, 48), new THREE.MeshStandardMaterial({ color: "#121215", roughness: 0.5 })), 11.6, 0.1, 3.4, Math.PI / 2, 0, 0);
  add(new THREE.Mesh(new RoundedBoxGeometry(3.4, 0.12, 2.4, 2, 0.08), new THREE.MeshStandardMaterial({ color: "#141518", roughness: 0.3, metalness: 0.5 })), 12.4, 0.07, 5.6, 0, -0.25, 0);
  // 全息：桌面蓝图 + 右侧悬浮规格面板（发光、加法混合）
  const bp = new THREE.Mesh(new THREE.PlaneGeometry(7.4, 3.25), holoMat(holoTex("bp"), 0.9)); add(bp, -1.2, 0.03, 4.0, -Math.PI / 2, 0, 0.12, false);
  const panel = new THREE.Mesh(new THREE.PlaneGeometry(1.7, 2.72), holoMat(holoTex("panel"), 0.8)); add(panel, 8.4, 2.9, -2.4, 0, -0.75, 0, false);
  const stem = new THREE.Mesh(new THREE.PlaneGeometry(0.03, 1.2), holoMat(null, 0.5)); stem.material.color.set("#9fe6ff"); add(stem, 8.4, 0.8, -2.4, 0, -0.75, 0, false);
  g.userData = { deskTop, holo: [bp.material, panel.material], lampLight };
  return g;
}

// ------------------------------------------------------------------ 主场景
export function create(container, opts = {}) {
  const st = { theme: opts.theme || "huanlan", quality: opts.quality || "balance", active: false, realtime: !!opts.realtime, hover: null, sel: null,
    exploded: true, explodeT: 1, lastInput: performance.now(), tweens: [], data: null, onPick: opts.onPick || (() => {}), onHover: opts.onHover || (() => {}),
    onFrame: opts.onFrame || (() => {}), onReady: opts.onReady || (() => {}), raf: 0, lastT: 0, lastRender: 0, needs: true, autoRotate: true, ok: true,
    ready: false, backend: "", dyn: 1, raw: [], maxFps: opts.maxFps || 0, adaptive: opts.adaptive !== false, ft: [], hz: 60, fps: 0 };
  let renderer;
  try { renderer = new THREE.WebGPURenderer({ antialias: false, alpha: false, powerPreference: "high-performance", forceWebGL: !!opts.forceWebGL }); }
  catch (e) { st.ok = false; container.innerHTML = '<div class="hs3d-nogl">当前显卡或驱动不支持 WebGL，无法显示 3D 场景</div>'; return { ok: false, setRealtime() {}, setActive() {}, setTheme() {}, setQuality() {}, setData() {}, resize() {}, select() {}, back() {}, toggleExplode() {}, dispose() {} }; }
  renderer.onDeviceLost = (info) => { console.warn("WebGPU device lost", info && info.message); st.ok = false; st.active = false; (opts.onLost || (() => {}))(info); };
  renderer.outputColorSpace = THREE.SRGBColorSpace; renderer.toneMapping = THREE.NeutralToneMapping;
  renderer.shadowMap.enabled = st.realtime; renderer.shadowMap.type = THREE.PCFShadowMap;
  container.appendChild(renderer.domElement); renderer.domElement.className = "hs3d-canvas";
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(32, 16 / 9, 0.1, 120);
  const HOME = { pos: new THREE.Vector3(1.2, 6.1, 18.2), target: new THREE.Vector3(0.3, 2.85, 0) };
  camera.position.copy(HOME.pos);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.copy(HOME.target); controls.enableDamping = true; controls.dampingFactor = 0.08; controls.enablePan = false;
  controls.minDistance = 5; controls.maxDistance = 26; controls.minPolarAngle = 0.35; controls.maxPolarAngle = 1.48;
  controls.autoRotateSpeed = 0.35; controls.update();
  controls.addEventListener("start", () => { st.lastInput = performance.now(); st.autoRotate = false; kick(); });
  controls.addEventListener("change", () => kick());


  // 灯光
  const hemi = new THREE.HemisphereLight("#cfe3ff", "#0b0f18", 0.35); scene.add(hemi);
  const key = new THREE.DirectionalLight("#ffffff", 2); key.position.set(5, 11, 7); key.castShadow = true;
  key.shadow.camera.left = -9; key.shadow.camera.right = 9; key.shadow.camera.top = 9; key.shadow.camera.bottom = -9; key.shadow.camera.far = 40; key.shadow.bias = -0.0004; key.shadow.normalBias = 0.02;
  scene.add(key);
  const rim1 = new THREE.SpotLight("#2a7bff", 60, 30, 0.6, 0.6, 1.6); rim1.position.set(-8, 7, -6); scene.add(rim1);
  const rim2 = new THREE.SpotLight("#a24bff", 50, 30, 0.6, 0.6, 1.6); rim2.position.set(8, 5, -7); scene.add(rim2);
  const fill = new THREE.PointLight("#ffffff", 8, 25, 2); fill.position.set(0, 3, 9); scene.add(fill);

  // 地台
  const stage = new THREE.Group(); scene.add(stage);
  const floorMat = new THREE.MeshStandardMaterial({ color: "#0a1430", roughness: 0.8, metalness: 0.2 });
  const floor = new THREE.Mesh(new THREE.CircleGeometry(40, 96), floorMat); floor.rotation.x = -Math.PI / 2; floor.receiveShadow = true; stage.add(floor);
  const disc = new THREE.Mesh(new THREE.CylinderGeometry(7.2, 7.4, 0.24, 128), new THREE.MeshPhysicalMaterial({ color: "#0e1220", roughness: 0.22, metalness: 0.9, clearcoat: 1 }));
  disc.position.y = 0.12; disc.receiveShadow = true; stage.add(disc);
  // 镜面地台：Reflector 实时反射 + 半透明清漆层（游戏展台常用的“湿地面”做法）
  let mirror = null, office = null;
  const gloss = new THREE.Mesh(new THREE.CircleGeometry(7.18, 128), new THREE.MeshPhysicalNodeMaterial({ color: "#0e1220", roughness: 0.35, metalness: 0.2, clearcoat: 1, clearcoatRoughness: 0.15, envMapIntensity: 0.4 }));
  gloss.rotation.x = -Math.PI / 2; gloss.position.y = 0.243; gloss.receiveShadow = true; stage.add(gloss);
  // 实时倒影：ReflectorNode 渲染镜像视图，作为自发光叠加到地台 / 桌面材质上（底色照常受光，倒影不受光照影响）
  const reflK = uniform(0.6);
  function setupMirror() {
    const Q = QUALITY[st.quality], T = THEMES[st.theme], off = !!T.office;
    if (mirror) { mirror.target.removeFromParent(); mirror.dispose && mirror.dispose(); mirror = null; }
    const host = off ? (office && office.userData.deskTop) : gloss;
    [gloss, office && office.userData.deskTop].forEach((m) => { if (m && m.material.emissiveNode) { m.material.emissiveNode = null; m.material.needsUpdate = true; } });
    if (!st.realtime || !Q.refl || !host) return;
    mirror = reflector({ resolutionScale: Q.refl, bounces: false });
    mirror.target.rotation.x = -Math.PI / 2; mirror.target.position.set(0, off ? 0.004 : 0.2415, 0); stage.add(mirror.target);
    reflK.value = off ? 0.07 : (st.theme === "jianbai" ? 0.12 : 0.18);
    host.material.emissiveNode = mirror.rgb.mul(reflK); host.material.needsUpdate = true;
  }
  const ringMats = []; const rings = new THREE.Group(); stage.add(rings);
  [7.25, 6.2, 4.6].forEach((r, i) => { const m = M.glow("#2f8dff", i === 0 ? 2.6 : 1.4); ringMats.push(m); const t = new THREE.Mesh(new THREE.TorusGeometry(r, i === 0 ? 0.035 : 0.018, 10, 200), m); t.rotation.x = Math.PI / 2; t.position.y = 0.25; rings.add(t); });
  // 粒子
  const pGeo = new THREE.BufferGeometry(); const pN = 600; const pPos = new Float32Array(pN * 3); const r0 = rng(99);
  for (let i = 0; i < pN; i++) { pPos[i * 3] = (r0() - 0.5) * 30; pPos[i * 3 + 1] = r0() * 12; pPos[i * 3 + 2] = (r0() - 0.5) * 30 - 4; }
  pGeo.setAttribute("position", new THREE.BufferAttribute(pPos, 3));
  const pMat = new THREE.PointsMaterial({ color: "#7cc4ff", size: 0.05, transparent: true, opacity: 0.7, depthWrite: false, blending: THREE.AdditiveBlending });
  const points = new THREE.Points(pGeo, pMat); points.visible = st.realtime; scene.add(points);

  // 部件：exploded = 拆解展示位置；assembled = 装进机箱的位置
  const rig = new THREE.Group(); scene.add(rig);
  const parts = {};
  function addPart(key, obj, ex, as) { obj.userData.hw = key; obj.traverse((o) => { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; o.userData.hw = key; } });
    const holder = new THREE.Group(); holder.add(obj); holder.userData = { hw: key, ex, as, lift: 0, liftT: 0, liftV: 0, dim: 0, dimT: 0 }; rig.add(holder); parts[key] = holder; return holder; }
  const P = (x, y, z, rx = 0, ry = 0, rz = 0, s = 1) => ({ p: new THREE.Vector3(x, y, z), r: new THREE.Euler(rx, ry, rz), s });
  // Adjust the actual model materials for each component. Keep labels and glass intact.
  const componentColors = {
    cpu: "#dfad59", gpu: "#459fbe", memory: "#9a84d0", board: "#438e86",
    disk: "#d28958", cooling: "#69adce", pump: "#69adce", fan: "#718dbd",
    psu: "#c59655", case: "#607e9e", tubes: "#69adce"
  };
  function finishModel(key, holder, T) {
    const white = st.theme === "jianbai";
    const tint = new THREE.Color(componentColors[key] || "#7298b5");
    if (st.theme === "rouhe") tint.lerp(new THREE.Color("#e8a36c"), 0.28);
    if (st.theme === "tongyong") tint.lerp(new THREE.Color("#78b7aa"), 0.22);
    const edgeMat = new THREE.LineBasicMaterial({ color: white ? "#657c95" : "#9bb7d2", transparent: true, opacity: white ? 0.58 : 0.34, depthWrite: false });
    const textures = new Set(), meshes = [];
    holder.traverse((o) => { if (o.isMesh) meshes.push(o); });
    for (const o of meshes) {
      const mats = Array.isArray(o.material) ? o.material : [o.material];
      for (const m of mats) {
        if (!m || !m.color || m.isMeshBasicMaterial || (m.transparent && !m.map)) continue;
        if (m.emissive && m.emissive.getHex() !== 0) {
          if (white) m.emissive.set("#b9d6ef");
          continue;
        }
        const luminance = 0.2126 * m.color.r + 0.7152 * m.color.g + 0.0722 * m.color.b;
        if (white) {
          m.color.lerp(new THREE.Color("#e4ebf3"), luminance < 0.22 ? 0.90 : 0.72);
          if (m.map && m.map.userData.canvas && !textures.has(m.map)) {
            const canvas = m.map.userData.canvas, ctx = canvas.getContext("2d");
            const img = ctx.getImageData(0, 0, canvas.width, canvas.height), d = img.data;
            for (let i = 0; i < d.length; i += 4) {
              const y = (d[i] * 0.2126 + d[i+1] * 0.7152 + d[i+2] * 0.0722) / 255;
              d[i] = 166 + 82 * y; d[i+1] = 179 + 70 * y; d[i+2] = 192 + 62 * y;
            }
            ctx.putImageData(img, 0, 0); m.map.needsUpdate = true; textures.add(m.map);
            m.color.set("#ffffff");
          }
        } else {
          m.color.lerp(tint, luminance < 0.12 ? 0.56 : 0.28);
          m.color.lerp(new THREE.Color("#b8c9dc"), 0.14);
          if (m.map && m.map.userData.canvas && !textures.has(m.map)) {
            const canvas = m.map.userData.canvas, ctx = canvas.getContext("2d");
            const img = ctx.getImageData(0, 0, canvas.width, canvas.height), d = img.data;
            const hex = parseInt((componentColors[key] || "#7298b5").slice(1), 16);
            const rgb = [(hex >> 16) & 255, (hex >> 8) & 255, hex & 255];
            for (let i = 0; i < d.length; i += 4) {
              for (let c = 0; c < 3; c++) d[i+c] = Math.min(255, 24 + d[i+c] * 0.72 + rgb[c] * 0.18);
            }
            ctx.putImageData(img, 0, 0); m.map.needsUpdate = true; textures.add(m.map);
            m.color.set("#ffffff");
          }
        }
        m.metalness = Math.min(m.metalness || 0, 0.34);
        m.roughness = Math.max(m.roughness || 0, 0.32);
      }
      if (!o.geometry || mats.some((m) => !m || m.transparent) || o.geometry.type === "PlaneGeometry") continue;
      o.geometry.computeBoundingBox();
      const size = o.geometry.boundingBox.getSize(new THREE.Vector3());
      if (Math.max(size.x, size.y, size.z) < 0.48) continue;
      const edges = new THREE.EdgesGeometry(o.geometry, 38);
      const lines = new THREE.LineSegments(edges, edgeMat);
      lines.userData.prmEdge = true;
      o.add(lines);
    }
  }
  function build() {
    const edgeMaterials = new Set();
    rig.traverse((o) => { if (o.userData.prmEdge) { o.geometry.dispose(); edgeMaterials.add(o.material); } });
    edgeMaterials.forEach((m) => m.dispose());
    rig.clear(); for (const k in parts) delete parts[k];
    const T = THEMES[st.theme];
    const C = P(2.2, 2.75, -1.6, 0, -0.42, 0);            // 机箱位置（两种状态相同）
    const cs = makeCase(T); addPart("case", cs, C, C);
    const inCase = (x, y, z, rx = 0, ry = 0, rz = 0, sc = 1) => { const v = new THREE.Vector3(x, y, z).applyEuler(C.r).add(C.p); return P(v.x, v.y, v.z, rx, ry + C.r.y, rz, sc); };
    addPart("board", makeBoard(T), P(-3.2, 3.15, -0.9, 0, 0.42, 0), inCase(0.2, 0.45, -0.95, 0, 0, 0));
    addPart("cpu", makeCPU(), P(-2.2, 4.75, 0.6, -0.3, 0.5, 0.25, 1.35), inCase(0.35, 1.15, -0.85, 0, 0, 0, 1));
    addPart("memory", makeRAM(T), P(-0.85, 4.2, -0.25, 0.1, -0.35, 0.12), inCase(1.0, 1.07, -0.75, 0, 0, 0));
    const gpu = makeGPU(T, (st.data && shortGPU(st.data.gpu && st.data.gpu.name)) || "GRAPHICS"); addPart("gpu", gpu, P(-1.7, 1.25, 2.1, -0.08, 0.38, 0.03), inCase(-0.05, -0.15, -0.35, 0, 0, 0));
    addPart("disk", makeSSD(T), P(0.6, 0.62, 3.1, -1.1, 0, 0.18, 1.6), inCase(0.0, -0.17, -0.85, 0, 0, 0));
    const aio = makeAIO(T); const pump = aio.userData.pump; aio.remove(pump);
    addPart("cooling", aio, P(-0.6, 5.75, -2.2, 0.12, Math.PI + 0.08, 0), inCase(0, 2.0, 0, -Math.PI / 2, 0, 0));
    const pumpWrap = new THREE.Group(); pumpWrap.add(pump); pump.userData.screen = aio.userData.screen;
    addPart("pump", pumpWrap, P(-1.2, 4.65, 1.25, -0.15, 0.55, 0, 1.15), inCase(0.35, 1.15, -0.62, 0, 0, 0, 1));
    parts.pump.userData.alias = "cooling";
    if (T.office) { addPart("tubes", makeTubes(T), inCase(0, 0, 0, 0, 0, 0, 0.001), inCase(0, 0, 0)); parts.tubes.userData.alias = "cooling"; }
    addPart("fan", makeFanArray(T), P(4.95, 2.85, 0.6, 0, -0.9, 0), inCase(1.92, 0.35, 0, 0, Math.PI / 2, 0));
    addPart("psu", makePSU(T), P(3.0, 0.68, 2.6, 0, -0.55, 0), inCase(1.2, -1.85, 0, 0, 0, 0));
    // 管子（只在拆解状态显示，连接水泵和冷排）
    for (const k in parts) { finishModel(k, parts[k], T); applyPose(parts[k], st.explodeT); }
    st.fans = []; st.rgb = [];
    for (const k in parts) { const o = parts[k].children[0]; (o.userData.fans || []).forEach((f) => st.fans.push({ f, k })); (o.userData.rgbMats || []).forEach((m) => m && st.rgb.push(m)); }
    applyThemeLights(); applyData(); updateOutline(); kick();
  }
  const ak = (p) => (parts[p] && parts[p].userData.alias) || p;      // 附属件（水泵、水管）归到主部件
  const group = (k) => Object.keys(parts).filter((p) => ak(p) === k && parts[p].scale.x > 0.05).map((p) => parts[p]);
  function shortGPU(n) { if (!n) return ""; const m = String(n).match(/(RTX|GTX|RX|ARC)\s*[A-Z]?\s*\d{3,4}\s*(TI|SUPER|XT|XTX)?/i); return m ? m[0].toUpperCase().replace(/\s+/g, " ") : "GRAPHICS"; }
  function applyPose(h, t) {
    const u = h.userData, e = ease(t), a = u.as, x = u.ex;
    h.position.lerpVectors(a.p, x.p, e); h.position.y += u.lift;
    h.rotation.set(lerp(a.r.x, x.r.x, e), lerp(a.r.y, x.r.y, e), lerp(a.r.z, x.r.z, e), "YXZ");
    const s = lerp(a.s, x.s, e) * (1 + u.lift * 0.18); h.scale.setScalar(s);
  }
  function applyThemeLights() {
    const T = THEMES[st.theme];
    scene.background = bgTex(T.bg[0], T.bg[1]); scene.fog = new THREE.Fog(T.fog, T.fogD[0], T.fogD[1]);
    floorMat.color.set(T.fog); floorMat.roughness = 0.85; floorMat.metalness = 0.1;
    disc.material.color.set(st.theme === "jianbai" ? "#c6d2df" : "#354862"); disc.material.metalness = st.theme === "jianbai" ? 0.15 : 0.9;
    gloss.material.color.set(st.theme === "jianbai" ? "#d1dce8" : T.floor); floorMat.envMapIntensity = st.theme === "jianbai" ? 0.32 : 0.22; disc.material.envMapIntensity = st.theme === "jianbai" ? 0.36 : 0.35;
    setupMirror();
    rings.visible = !!T.ring; ringMats.forEach((m) => m.emissive.set(T.ring || "#000"));
    rim1.color.set(T.rim1); rim2.color.set(T.rim2); key.intensity = T.key * 1.2; scene.environmentIntensity = T.env;
    key.position.set(...(T.keyPos || [5, 11, 7])); key.color.set(T.keyColor || "#ffffff");
    if (T.office) { rim1.position.set(-9, 9, -9); rim1.intensity = 40; rim2.position.set(11, 10, -10); rim2.intensity = 18; } else { rim1.position.set(-8, 7, -6); rim1.intensity = 60; rim2.position.set(8, 5, -7); rim2.intensity = 50; }
    const off = !!T.office;
    if (off && !office) {
      office = makeOffice();
      office.traverse((o) => {
        if (!o.isMesh || !o.material || Array.isArray(o.material)) return;
        const m = o.material;
        if (!m.color || m.isMeshBasicMaterial || m.transparent || (m.emissive && m.emissive.getHex())) return;
        m.color.lerp(new THREE.Color("#b8a290"), 0.22);
        m.metalness = Math.min(m.metalness || 0, 0.3);
      });
      scene.add(office);
    }
    if (office) office.visible = off;
    [floor, disc, gloss].forEach((m) => (m.visible = !off));
    if (off) { scene.background = bgTex(T.bg[0], T.bg[1]); fill.intensity = 20; fill.color.set("#ffe2c9"); } else { fill.intensity = 8; fill.color.set("#ffffff"); }
    hemi.intensity = st.theme === "jianbai" ? 1.25 : (T.office ? 1.4 : 1.05); hemi.color.set(T.office ? "#ffd2b0" : "#cfe3ff"); hemi.groundColor.set(st.theme === "jianbai" ? "#c9ced6" : (T.office ? "#2a1c14" : "#0b0f18"));
    points.visible = st.realtime && !!T.particles; if (T.particles) pMat.color.set(T.particles);
    // Estimate overlapping illumination at the scene center. Point and spot
    // lights use inverse-square attenuation. Normalize the combined budget.
    const center = new THREE.Vector3(0, 2.8, 0);
    const contribution = (light) => light.intensity / Math.max(16, light.position.distanceToSquared(center));
    const direct = key.intensity + hemi.intensity * 0.55 +
      contribution(rim1) + contribution(rim2) + contribution(fill);
    const budget = st.realtime ? 3.4 : 3.8;
    const gain = Math.min(1, budget / Math.max(direct, 0.001));
    [key, hemi, rim1, rim2, fill].forEach((light) => { light.intensity *= gain; });
    scene.environmentIntensity = Math.min(T.env, st.realtime ? 0.48 : 0);
    renderer.toneMappingExposure = Math.min(0.90, T.exposure * gain);
    if (bloom) {
      bloom.strength.value = Math.min(0.22, T.bloom[0] * gain * 0.3);
      bloom.radius.value = Math.min(0.4, T.bloom[1]);
      bloom.threshold.value = Math.max(1.15, T.bloom[2]);
    }
    edgeColor.value.set(T.accent);
  }

  // 后处理
  let pipeline = null, bloom = null, outline = null;
  const edgeColor = uniform(new THREE.Color("#3fa9ff")), edgeStrength = uniform(4.0);
  function setupPost() {
    const Q = QUALITY[st.quality];
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, Q.pr) * st.dyn);
    key.shadow.mapSize.set(Q.shadow, Q.shadow); if (key.shadow.map) { key.shadow.map.dispose(); key.shadow.map = null; }
    if (pipeline) { pipeline.dispose(); pipeline = null; }
    outline = null; bloom = null;
    if (!st.realtime) { applyThemeLights(); updateOutline(); kick(); return; }
    if (Q.bloom || Q.outline || Q.samples) {
      const scenePass = pass(scene, camera, { samples: Q.samples });
      const col = scenePass.getTextureNode("output");
      let out = col;
      if (Q.outline) { outline = outlineFx(scene, camera, { selectedObjects: [], edgeThickness: uniform(1.5), edgeGlow: uniform(0.6) });
        out = out.add(outline.visibleEdge.add(outline.hiddenEdge.mul(0.35)).mul(edgeColor).mul(edgeStrength)); }
      if (Q.bloom) { bloom = bloomFx(col, 0.8, 0.5, 0.6); out = out.add(bloom); }
      pipeline = new THREE.RenderPipeline(renderer); pipeline.outputNode = out;
    }
    applyThemeLights(); updateOutline(); kick();
  }
  function resize() {
    const w = container.clientWidth, h = container.clientHeight; if (!w || !h) return;
    camera.aspect = w / h; camera.updateProjectionMatrix(); renderer.setSize(w, h, false); renderer.domElement.style.width = "100%"; renderer.domElement.style.height = "100%";
    kick();
  }
  const ro = new ResizeObserver(resize); ro.observe(container);

  // 交互：悬停 / 单击（6.9.3+：鼠标在部件上停留 ≥0.4s 才触发高光 3D 浮起，减少误触与抖动，提升流畅感）
  const ray = new THREE.Raycaster(), mouse = new THREE.Vector2(); let pending = null;
  const HOVER_DWELL_MS = 400;
  let hoverCandidate = null, hoverTimer = 0, hoverArmed = null;
  function pick(ev) {
    const r = renderer.domElement.getBoundingClientRect(); mouse.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(mouse, camera);
    const hits = ray.intersectObjects(rig.children, true);
    for (const h of hits) { let k = h.object.userData.hw; if (!k) continue; if (k === "case" && h.object === parts.case.children[0].userData.glass) continue; return ak(k); }
    return null;
  }
  let downAt = null;
  function clearDwell() {
    pending = null; hoverCandidate = null; hoverArmed = null; hoverTimer = 0;
    setHover(null);
  }
  function endDrag() {
    const wasDragging = st.dragging;
    downAt = null; st.dragging = false;
    if (wasDragging) { syncLiftTargets(); updateOutline(); kick(); }
    return wasDragging;
  }
  renderer.domElement.addEventListener("pointermove", (ev) => {
    st.lastInput = performance.now();
    if (downAt && Math.hypot(ev.clientX - downAt[0], ev.clientY - downAt[1]) > 5) {
      if (!st.dragging) {
        st.dragging = true; clearDwell(); syncLiftTargets(); updateOutline();
        renderer.domElement.style.cursor = "grabbing";
      }
    }
    if (!st.dragging) pending = ev;
    kick();
  });
  renderer.domElement.addEventListener("pointerleave", () => { clearDwell(); });
  renderer.domElement.addEventListener("pointerdown", (ev) => {
    if (ev.button === 0 || ev.pointerType === "touch") downAt = [ev.clientX, ev.clientY];
  });
  renderer.domElement.addEventListener("pointercancel", () => { endDrag(); clearDwell(); });
  renderer.domElement.addEventListener("lostpointercapture", () => { if (downAt) { endDrag(); clearDwell(); } });
  renderer.domElement.addEventListener("pointerup", (ev) => {
    if (!downAt) return;
    const moved = st.dragging || Math.hypot(ev.clientX - downAt[0], ev.clientY - downAt[1]) > 5;
    endDrag();
    if (moved) { pending = ev; kick(); return; }
    const k = pick(ev); if (k) select(k); else if (st.sel) back();
  });
  function syncLiftTargets() {
    const active = st.dragging ? null : (st.sel || st.hover);
    for (const p in parts) parts[p].userData.liftT = ak(p) === active ? 1 : 0;
  }
  function setHover(k) {
    if (st.dragging && k) return;
    if (st.hover === k) return; st.hover = k; renderer.domElement.style.cursor = k ? "pointer" : "grab";
    syncLiftTargets();
    st.lastInput = performance.now(); updateOutline(); st.onHover(k); kick();
  }
  // 在渲染循环里调用：根据候选目标与停留时间决定是否真正高光浮起
  function processHoverDwell(now, candidate) {
    if (candidate !== hoverCandidate) {
      hoverCandidate = candidate;
      hoverTimer = now;
      hoverArmed = null;
      // 离开部件立即取消高光；进入新部件需重新计时
      if (!candidate && st.hover) setHover(null);
      return;
    }
    if (candidate && hoverArmed !== candidate && (now - hoverTimer) >= HOVER_DWELL_MS) {
      hoverArmed = candidate;
      setHover(candidate);
    }
  }
  function updateOutline() {
    // Static mode uses material emission for selection without a post-processing pass.
    for (const p in parts) {
      const h = parts[p], lit = !st.dragging && !st.realtime && (ak(p) === st.sel || ak(p) === st.hover);
      h.traverse((o) => {
        if (!o.isMesh || !o.material) return;
        const mats = Array.isArray(o.material) ? o.material : [o.material];
        if (lit && !o.userData.hiMats) {
          const clones = mats.map((m) => {
            if (!m.emissive) return m;
            const c = m.clone();
            c.userData.hiBase = c.emissive.getHex();
            c.userData.hiIntensity = c.emissiveIntensity;
            return c;
          });
          o.userData.hiMats = clones;
          o.material = Array.isArray(o.material) ? clones : clones[0];
        }
        if (o.userData.hiMats) o.userData.hiMats.forEach((m) => {
          if (m.userData.hiBase == null) return;
          m.emissive.setHex(lit ? 0x17659b : m.userData.hiBase);
          m.emissiveIntensity = lit ? 0.8 : m.userData.hiIntensity;
        });
      });
    }
    if (!outline) return;
    const objs = []; (st.dragging ? [] : [st.hover, st.sel]).filter(Boolean).forEach((k) => objs.push(...group(k)));
    outline.selectedObjects = objs;
  }
  function tweenCam(pos, target, dur = 1.1) {
    const p0 = camera.position.clone(), t0 = controls.target.clone(), start = performance.now();
    st.tweens = [{ step(now) { const t = clamp((now - start) / (dur * 1000), 0, 1), e = ease(t); camera.position.lerpVectors(p0, pos, e); controls.target.lerpVectors(t0, target, e); return t >= 1; } }];
    kick();
  }
  function select(k) {
    if (!parts[k]) return;
    k = ak(k);
    if (st.sel === k) return;
    st.sel = k; st.autoRotate = false; st.lastInput = performance.now();
    const objs = group(k);
    const b = new THREE.Box3(); objs.forEach((o) => b.expandByObject(o)); const c = b.getCenter(new THREE.Vector3()); const r = b.getSize(new THREE.Vector3()).length() / 2;
    const dir = camera.position.clone().sub(controls.target).normalize(); dir.y = clamp(dir.y, 0.12, 0.45); dir.normalize();
    const dist = clamp(r / Math.tan((camera.fov * Math.PI) / 360) * 1.25, 4.6, 14);
    // 卡片在右侧：目标点稍微向右偏移，让部件落在画面左中
    const right = new THREE.Vector3().crossVectors(dir, new THREE.Vector3(0, 1, 0)).normalize();
    tweenCam(c.clone().addScaledVector(dir, dist).addScaledVector(right, -r * 0.55), c.clone().addScaledVector(right, -r * 0.55));
    for (const p in parts) { const hk = ak(p); parts[p].userData.dimT = hk === k ? 0 : 1; }
    syncLiftTargets();
    updateOutline(); st.onPick(k); kick();
  }
  function back() {
    st.sel = null; st.lastInput = performance.now(); tweenCam(homeView().pos.clone(), homeView().target.clone());
    for (const p in parts) parts[p].userData.dimT = 0;
    syncLiftTargets();
    updateOutline(); st.onPick(null); kick();
  }
  const ASM = { pos: new THREE.Vector3(3.4, 5.4, 12.6), target: new THREE.Vector3(2.0, 2.75, -1.4) };   // 组装后：镜头对准机箱
  const V = (v) => ({ pos: new THREE.Vector3(...v.pos), target: new THREE.Vector3(...v.target) });
  const homeView = () => { const T = THEMES[st.theme]; return st.exploded ? (T.homeView ? V(T.homeView) : HOME) : (T.asmView ? V(T.asmView) : ASM); };
  function toggleExplode(v) {
    st.exploded = v == null ? !st.exploded : !!v; st.lastInput = performance.now();
    if (!st.sel) { const h = homeView(); tweenCam(h.pos.clone(), h.target.clone(), 1.4); }
    kick(); return st.exploded;
  }

  // 数据：风扇转速、RGB 灯色（温度映射）、水泵屏幕
  function tempColor(t, base) { const c = new THREE.Color(base); if (t == null) return c; const hot = new THREE.Color("#ff8a2b"), red = new THREE.Color("#ff3048");
    if (t < 60) return c; if (t < 80) return c.lerp(hot, (t - 60) / 20); return hot.lerp(red, clamp((t - 80) / 15, 0, 1)); }
  let lastScreen = "";
  function applyData() {
    const d = st.data || {}, T = THEMES[st.theme]; if (!parts.case) return;
    const cpuT = d.cpu && d.cpu.temp, gpuT = d.gpu && d.gpu.temperature;
    const col = tempColor(Math.max(cpuT || 0, gpuT || 0) || null, T.accent);
    let changed = false;
    st.rgb.forEach((m) => { if (!m.emissive.equals(col)) { m.emissive.copy(col); changed = true; } });
    const fans = d.fans || {};
    st.fanRate = { gpu: rpm(d.gpu && d.gpu.fan, 1800), cooling: rpm(fans.pump || fans.cpu, 1500), fan: rpm(fans.cpu, 1200), psu: 600 };
    const scr = parts.pump && parts.pump.children[0].children[0].userData.screen;
    const key2 = String(cpuT) + st.theme;
    if (scr && key2 !== lastScreen) { lastScreen = key2; const c = scr.userData.canvas; drawPumpScreen(c.getContext("2d"), c.width, c.height, cpuT, T.accent); scr.needsUpdate = true; changed = true; }
    if (changed) kick();            // 读数没有引起画面变化时不重画
  }
  const rpm = (v, dflt) => (typeof v === "number" && v > 0 ? v : dflt);

  // 渲染循环（按需）
  function kick() { st.needs = true; if (!st.raf && st.active && !document.hidden) st.raf = requestAnimationFrame(loop); }
  function busy(now) { return st.tweens.length || (st.realtime && now - st.lastInput < 2500) ||
    (hoverCandidate && hoverArmed !== hoverCandidate) || Math.abs((st.exploded ? 1 : 0) - st.explodeT) > 0.001 ||
    Object.values(parts).some((h) => Math.abs(h.userData.lift - h.userData.liftT * 0.32) > 0.002 || Math.abs(h.userData.dim - h.userData.dimT) > 0.01); }
  // 自适应分辨率：操作中按最近 40 帧的平均帧间隔调整像素倍率（0.6～1.0 倍），帧率跟不上显示器刷新率时先降分辨率保流畅
  function adapt(gap) {
    st.ft.push(gap); if (st.ft.length < 40) return;
    const avg = st.ft.reduce((a, b) => a + b, 0) / st.ft.length; st.ft = []; st.fps = Math.round(1000 / avg);
    const sorted = st.raw.slice().sort((a, b) => a - b); if (sorted.length > 20) st.hz = Math.round(1000 / Math.max(2, sorted[Math.floor(sorted.length * 0.1)]));
    if (!st.adaptive) return;
    const target = 1000 / Math.min(st.hz, st.maxFps || 1000);
    let d = st.dyn; if (avg > target * 1.3 && d > 0.6) d = Math.max(0.6, d - 0.1); else if (avg < target * 1.08 && d < 1) d = Math.min(1, d + 0.05);
    if (d !== st.dyn) { st.dyn = d; renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, QUALITY[st.quality].pr) * d); }
  }
  function loop(now) {
    st.raf = 0; if (!st.active || document.hidden || !st.ready) return;
    const dt = Math.min(0.25, (now - (st.lastT || now)) / 1000); st.lastT = now;
    if (pending) { const ev = pending; pending = null; processHoverDwell(now, pick(ev)); }
    else if (hoverCandidate && hoverArmed !== hoverCandidate) processHoverDwell(now, hoverCandidate);
    const isBusy = busy(now), Q = QUALITY[st.quality];
    const idleFps = !st.realtime || now - st.lastInput > 60000 ? 0 : Q.idleFps, minGap = isBusy ? (st.maxFps ? 1000 / st.maxFps : 0) : (idleFps ? 1000 / idleFps : Infinity);
    st.raw.push(dt * 1000); if (st.raw.length > 90) st.raw.shift();
    if (!st.needs && !isBusy && idleFps === 0) return;          // 节能：静止后完全停止
    if (now - st.lastRender >= minGap - 1 || st.needs) {
      const step = isBusy ? dt : Math.max(dt, (now - st.lastRender) / 1000);
      st.tweens = st.tweens.filter((t) => !t.step(now));
      st.explodeT = clamp(st.explodeT + (st.exploded ? 1 : -1) * step * 1.1, 0, 1);
      if (st.realtime && st.autoRotate && !st.sel && now - st.lastInput > 8000 && idleFps) controls.autoRotate = true; else controls.autoRotate = false;
      controls.update(Math.min(step, 0.1));
      for (const k in parts) {
        const u = parts[k].userData;
        // Exact critically damped spring solution for a constant target.
        // Stable for long frames and after an idle interval.
        const target = u.liftT * 0.32, omega = 17;
        const elapsed = Math.max(0, step);
        const displacement = u.lift - target;
        const velocityTerm = u.liftV + omega * displacement;
        const decay = Math.exp(-omega * elapsed);
        u.lift = target + (displacement + velocityTerm * elapsed) * decay;
        u.liftV = (u.liftV - omega * velocityTerm * elapsed) * decay;
        if (Math.abs(target - u.lift) < 0.0008 && Math.abs(u.liftV) < 0.004) {
          u.lift = target; u.liftV = 0;
        }
        u.dim = lerp(u.dim, u.dimT, 1 - Math.pow(0.002, step));
        applyPose(parts[k], st.explodeT);
        const op = 1 - u.dim * 0.82;
        if (u._op !== op) { u._op = op; parts[k].traverse((o) => { if (o.isMesh && o.material) { const ms = Array.isArray(o.material) ? o.material : [o.material]; ms.forEach((m) => { if (m.userData.baseOp == null) { m.userData.baseOp = m.opacity; m.userData.baseTr = m.transparent; } m.opacity = m.userData.baseOp * op; const tr = op < 0.999 || m.userData.baseTr, dw = op > 0.6 && !m.userData.baseTr; if (m.transparent !== tr || m.depthWrite !== dw) { m.transparent = tr; m.depthWrite = dw; m.needsUpdate = true; } }); } }); }
      }
      if (st.realtime && (idleFps || isBusy)) for (const { f, k } of st.fans) f.userData.rotor.rotation.z -= ((st.fanRate && st.fanRate[k]) || 900) / 60 * TAU * step * 0.12;
      if (st.realtime) points.rotation.y += step * 0.01;
      if (pipeline) pipeline.render(); else renderer.render(scene, camera);
      if (st.realtime && isBusy && st.lastRender) adapt(now - st.lastRender);
      st.onFrame(); st.lastRender = now; st.needs = false;
    }
    if (isBusy || idleFps) st.raf = requestAnimationFrame(loop);
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden) kick(); });

  function project(k) { // 部件中心在画布上的位置（0..1）
    if (!parts[k]) return null; const objs = group(k);
    const b = new THREE.Box3(); objs.forEach((o) => b.expandByObject(o)); const c = b.getCenter(new THREE.Vector3()).project(camera);
    const top = new THREE.Vector3(c.x, b.max.y, 0); const t = new THREE.Vector3(b.getCenter(new THREE.Vector3()).x, b.max.y, b.getCenter(new THREE.Vector3()).z).project(camera);
    return { x: (c.x + 1) / 2, y: (1 - c.y) / 2, top: (1 - t.y) / 2 };
  }

  st.exploded = THEMES[st.theme].start !== "asm"; st.explodeT = st.exploded ? 1 : 0;
  { const h = homeView(); camera.position.copy(h.pos); controls.target.copy(h.target); controls.update(); }
  // WebGPURenderer 需要异步初始化（选择 WebGPU 或 WebGL2 后端），完成后再建环境贴图、后处理和场景
  let environment = null, environmentGenerator = null, environmentRoom = null;
  function syncRealtime() {
    renderer.shadowMap.enabled = st.realtime;
    renderer.shadowMap.needsUpdate = true;
    points.visible = st.realtime;
    if (st.realtime && st.ready && !environment) {
      environmentGenerator = new THREE.PMREMGenerator(renderer);
      environmentRoom = new RoomEnvironment();
      environment = environmentGenerator.fromScene(environmentRoom, 0.04);
    }
    scene.environment = st.realtime && environment ? environment.texture : null;
    if (st.ready) { setupPost(); kick(); }
  }
  renderer.init().then(() => {
    st.backend = renderer.backend && renderer.backend.isWebGPUBackend ? "WebGPU" : "WebGL2";
    st.ready = true; syncRealtime();
    build(); updateOutline(); resize(); st.onReady(st.backend); kick();
  }).catch((e) => { st.ok = false; console.error(e); if (!opts.forceWebGL && opts.onLost) return opts.onLost(e); container.innerHTML = '<div class="hs3d-nogl">当前显卡或驱动不支持 WebGPU / WebGL2，无法显示 3D 场景</div>'; });
  return {
    ok: true, THREE, scene, camera, renderer,
    setRealtime(v) { if (!!v === st.realtime) return; st.realtime = !!v; st.lastT = 0; st.lastRender = 0; controls.autoRotate = false; syncRealtime(); },
    get realtime() { return st.realtime; },
    setActive(v) { v = !!v; if (v === st.active) return; st.active = v; if (v) st.lastInput = performance.now(); if (v) { resize(); kick(); } else if (st.raf) { cancelAnimationFrame(st.raf); st.raf = 0; } },
    setTheme(k) { if (!THEMES[k] || k === st.theme) return; st.theme = k; st.exploded = THEMES[k].start !== "asm"; build(); if (!st.sel) { const h = homeView(); tweenCam(h.pos.clone(), h.target.clone(), 1.2); } },
    setQuality(q) { if (!QUALITY[q] || q === st.quality) return; st.quality = q; setupPost(); resize(); },
    setData(d) { const n0 = st.data && st.data.gpu && st.data.gpu.name; st.data = d; if (d && d.gpu && d.gpu.name !== n0 && parts.gpu) { const lab = parts.gpu.children[0].userData.label; const nt = labelTex(shortGPU(d.gpu.name) || "GRAPHICS", "", "#e9eef7", "rgba(0,0,0,0)", 1024, 150, "800 96px 'Segoe UI', sans-serif"); lab.material.map.dispose(); lab.material.map = nt; } applyData(); },
    select, back, toggleExplode, project, resize, kick, highlight(k) { setHover(k || null); },
    setMaxFps(n) { st.maxFps = +n || 0; kick(); }, setAdaptive(v) { st.adaptive = !!v; if (!v && st.dyn !== 1) { st.dyn = 1; renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, QUALITY[st.quality].pr)); } },
    get backend() { return st.backend; }, get fps() { return st.fps; }, get hz() { return st.hz; }, get dynScale() { return st.dyn; },
    get selected() { return st.sel; }, get hovered() { return st.hover; }, get exploded() { return st.exploded; },
    dispose() {
      ro.disconnect();
      if (st.raf) cancelAnimationFrame(st.raf);
      if (mirror) { mirror.target && mirror.target.removeFromParent(); mirror.dispose && mirror.dispose(); mirror = null; }
      try {
        scene.traverse((obj) => {
          if (obj.geometry && obj.geometry.dispose) obj.geometry.dispose();
          const mats = obj.material ? (Array.isArray(obj.material) ? obj.material : [obj.material]) : [];
          mats.forEach((m) => {
            if (!m) return;
            for (const k of ["map", "normalMap", "roughnessMap", "metalnessMap", "emissiveMap", "envMap", "aoMap"]) {
              if (m[k] && m[k].dispose) m[k].dispose();
            }
            if (m.dispose) m.dispose();
          });
        });
      } catch (_) {}
      if (pipeline) pipeline.dispose();
      if (environment) environment.dispose();
      if (environmentRoom && environmentRoom.dispose) environmentRoom.dispose();
      if (environmentGenerator) environmentGenerator.dispose();
      renderer.dispose();
    },
  };
}
window.HW3D = { create, THEMES, QUALITY };
