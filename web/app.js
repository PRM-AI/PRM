// 电脑资源监视器 Beta6.9.3 网页版 · 界面逻辑
// 数据：每秒 GET /api/data（Python 后台采集，逻辑同 5.75）；设置：GET/POST /api/settings。
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const NA = "—";
  const gb = (b) => (b / 2 ** 30).toFixed(1) + " GB";
  const fmtSize = (b) => { let s = b; for (const u of ["B", "KB", "MB", "GB"]) { if (s < 1024) return s.toFixed(1) + " " + u; s /= 1024; } return s.toFixed(2) + " TB"; };
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const post = (url, body) => fetch(url, { method: "POST", headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined }).then((r) => r.json()).catch(() => ({}));

  // 6.7.5 起：主程序最小化时主窗口自己切换成小状态栏（rm.enterMini / rm.exitMini）；?mini 仅用于在浏览器里预览
  let MINI = new URLSearchParams(location.search).has("mini");
  let S = {};                // 设置（与 Python 端 web_settings.json 同步）
  let D = null;              // 最近一次数据
  let theme = THEMES[0];
  let lastErrShown = 0;      // 错误提示去重时间戳
  const DEF_SPLIT = { v: 0.672, h1: 0.40, h2: 0.785, c: 0.575 };   // 同 5.75 config.py
  let split = { ...DEF_SPLIT };

  // ------------------------------------------------------------------ 环形仪表
  function mkRing(host, { span = 270, sw = 9, grid = false, grad = false, gridW } = {}) {
    const r = 50 - Math.max(sw, gridW || 0) / 2 - 0.5;
    const rot = span >= 360 ? -90 : 90 + (360 - span) / 2;
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 100 100");
    svg.setAttribute("class", "ring");
    svg.style.transform = `rotate(${rot}deg)`;
    const c = (cls, w, dash) => {
      const e = document.createElementNS(ns, "circle");
      e.setAttribute("cx", 50); e.setAttribute("cy", 50); e.setAttribute("r", r);
      e.setAttribute("pathLength", 360); e.setAttribute("class", cls);
      e.style.strokeWidth = w; if (dash) e.style.strokeDasharray = dash;
      svg.appendChild(e); return e;
    };
    if (grid) {     // 底色细格（5.75 CPU 大环的纹理）：只铺 span 角度
      const seg = []; for (let a = 0; a + 2.5 <= span; a += 4) seg.push(2.5, 1.5);
      seg[seg.length - 1] = 1.5 + (span - seg.reduce((s, x) => s + x, 0)) + (360 - span);
      c("grid", gridW || sw, seg.join(" "));
    } else c("track", sw, span >= 360 ? "" : `${span} 360`);
    const arc = c("arc" + (grad ? " grad" : ""), sw, "0 360");
    host.prepend(svg);
    return {
      set(frac, alarm) {
        if (frac == null) { arc.classList.add("na"); return; }
        arc.classList.remove("na");
        arc.style.strokeDasharray = `${(clamp(frac, 0, 1) * span).toFixed(2)} 360`;
        arc.classList.toggle("alarm", !!alarm);
      },
    };
  }

  // ------------------------------------------------------------------ 静态窗格
  const cpuRing = mkRing($("cpu-ring"), { span: 270, sw: 8, grid: true, gridW: 8, grad: true });
  const memRing = mkRing($("mem-ring"), { span: 360, sw: 8, grad: true });
  const GPU_SPECS = [["load", "使用率", "gauge.svg", "%"], ["temperature", "温度", "thermo_orange.png", "°C"],
    ["frequency", "频率", "clock.png", "MHz"], ["vram", "显存占用", "chip.png", "%"], ["voltage", "电压", "bolt.png", "V"]];
  const gpuG = {};
  function mkGG(key, label, icon, cls = "") {
    const g = document.createElement("div");
    g.className = "gg " + cls;
    g.innerHTML = `<div class="disc"></div><div class="gauge"><div class="ring-text">
      <i class="ic${key === "temperature" ? " warn" : ""}" style="--i:url(icons/${icon})"></i>
      <div class="gv num">--</div><div class="gl">${label}</div></div></div>`;
    return { el: g, ring: mkRing(g.querySelector(".gauge"), { span: 300, sw: 7, grad: true }),
      v: g.querySelector(".gv"), l: g.querySelector(".gl"), ic: g.querySelector(".ic"), label };
  }
  for (const [key, label, icon] of GPU_SPECS) {
    const o = mkGG(key, label, icon, key === "temperature" ? "temp" : "");
    o.el.dataset.tip = "gpu-" + key; $("gpu-body").appendChild(o.el); gpuG[key] = o;
  }
  // 6.7.9：风扇 / 水泵转速仪表。所有皮肤：GPU 风扇是 GPU 窗格的第 6 个仪表，CPU 风扇 / 水泵显示在 CPU 参数里；
  // 液态玻璃：三个仪表一起放进“风扇”卡片
  const FAN_SPECS = [["cpu", "CPU 风扇", "fan.svg", 2200], ["cpu2", "CPU 风扇 2", "fan.svg", 2200], ["pump", "水泵", "pump.svg", 3600], ["gpu", "GPU 风扇", "fan.svg", 3300]];
  const fanG = {}, fanHold = document.createElement("div");
  fanHold.hidden = true; document.body.appendChild(fanHold);
  // 6.8.0：风扇探测面板（读不到风扇时引导探测；探测中显示阶段、进度条和百分比）
  const fanMsg = document.createElement("div"); fanMsg.className = "fan-msg fan-probe"; fanMsg.hidden = true; fanHold.appendChild(fanMsg);
  const probeBtn = document.createElement("button"); probeBtn.type = "button"; probeBtn.className = "fan-probe-btn";
  probeBtn.innerHTML = `<i class="ic" style="--i:url(icons/radar.svg)"></i><span>风扇探测</span>`; probeBtn.hidden = true;
  for (const [key, label, icon, hi] of FAN_SPECS) {
    const o = mkGG("fan", label, icon, "fan"); o.el.dataset.tip = "fan-" + key; o.hi = hi; fanG[key] = o;
    (key === "gpu" ? $("gpu-body") : fanHold).appendChild(o.el);
  }

  // 核心小仪表：按核心数一次生成
  let cores = [];
  function buildCores(n) {
    const box = $("cores"); box.innerHTML = ""; cores = [];
    for (let i = 0; i < n; i++) {
      const d = document.createElement("div"); d.className = "core"; d.dataset.tip = "core-" + i;
      d.innerHTML = `<label>核心 ${i + 1}</label><div class="gauge"><div class="cv"><b class="num">--</b><i class="num"></i></div></div>`;
      box.appendChild(d);
      cores.push({ ring: mkRing(d.querySelector(".gauge"), { span: 270, sw: 13 }), b: d.querySelector("b"), t: d.querySelector("i") });
    }
    layoutCores();
  }

  // 磁盘卡片：按分区生成，分区变化时重建
  let diskKey = "", diskCards = {};
  function buildDisks(list) {
    const box = $("disks"); box.innerHTML = ""; diskCards = {};
    if (!list.length) { box.innerHTML = `<div class="empty">没有可读取的磁盘分区。</div>`; return; }
    for (const d of list) {
      const c = document.createElement("div"); c.className = "dcard"; c.dataset.tip = "disk-" + d.mount;
      c.innerHTML = `<div class="dt"><i class="ic" style="--i:url(icons/hdd.png)"></i><span></span></div>
        <div class="dm"></div><div class="dtemp"><i class="ic warn" style="--i:url(icons/thermo_orange.png)"></i><span class="num">--</span></div>
        <div class="gauge"><div class="ring-text"><div class="big-val num"><span>--</span><small>%</small></div><div class="cap">使用率</div></div></div>
        <div class="df"><span></span><span></span></div>`;
      box.appendChild(c);
      diskCards[d.mount] = { el: c, ring: mkRing(c.querySelector(".gauge"), { span: 270, sw: 9, grad: true }),
        title: c.querySelector(".dt span"), model: c.querySelector(".dm"), temp: c.querySelector(".dtemp"),
        tv: c.querySelector(".dtemp span"), pct: c.querySelector(".big-val span"),
        free: c.querySelector(".df span:first-child"), total: c.querySelector(".df span:last-child") };
    }
    diskGen++;
    if (layoutMode() === "free") layout(); else layoutDisks();
  }

  // ------------------------------------------------------------------ 布局（分隔比例同 5.75，可拖动）
  const panes = { cpu: $("p-cpu"), core: $("p-core"), gpu: $("p-gpu"), mem: $("p-mem"), disk: $("p-disk") };
  const sashes = {}; document.querySelectorAll(".sash").forEach((s) => (sashes[s.dataset.k] = s));
  const place = (el, x, y, w, h) => { el.style.left = x + "px"; el.style.top = y + "px"; el.style.width = Math.max(0, w) + "px"; el.style.height = Math.max(0, h) + "px"; };
  let geo = {};
  // 经典排版（同 5.75 分隔比例）：返回五个窗格的位置
  function classicRects(W, H, g) {
    const topH = Math.round((H - g) * split.v), cw = W - 2 * g;
    const x1 = Math.round(cw * split.h1), x2 = Math.round(x1 + g + cw * (split.h2 - split.h1));
    const cpuH = Math.round((topH - g) * split.c);
    return { topH, x1, x2, cpuH, r: {
      cpu: [0, 0, x1, cpuH], core: [0, cpuH + g, x1, topH - cpuH - g], gpu: [x1 + g, 0, x2 - x1 - g, topH],
      mem: [x2 + g, 0, W - x2 - g, topH], disk: [0, topH + g, W, H - topH - g] } };
  }
  // 未来世界 HUD 排版：CPU / 内存在左，核心居中，GPU / 磁盘在右
  function hudRects(W, H, g) {
    const side = Math.round((W - 2 * g) * 0.29), mid = W - 2 * side - 2 * g, h1 = Math.round((H - g) * 0.5);
    return { cpu: [0, 0, side, h1], mem: [0, h1 + g, side, H - h1 - g], core: [side + g, 0, mid, H],
      gpu: [side + mid + 2 * g, 0, side, h1], disk: [side + mid + 2 * g, h1 + g, side, H - h1 - g] };
  }
  function layoutMode() { return (SKINS[S.ui_skin] || SKINS.liquid).layout; }
  function layout() {
    if (MINI) return;                 // 小状态栏模式下窗口只有状态栏大小，主界面不重新排版
    const m = $("main"), W = m.clientWidth, H = m.clientHeight;
    const g = Math.round(parseFloat(getComputedStyle(document.documentElement).fontSize) * 0.65);
    document.documentElement.style.setProperty("--gap", g + "px");
    const c = classicRects(W, H, g), mode = layoutMode();
    geo = { W, H, g, topH: c.topH };
    document.body.dataset.layout = mode;
    let rects = c.r;
    if (mode !== "free") syncWidgets();
    if (mode === "hud") rects = hudRects(W, H, g);
    else if (mode === "free") rects = freeRects(W, H, g, c.r);
    for (const [k, r] of Object.entries(rects)) {
      const pe = paneEl(k); place(pe, ...r);
      const ratio = r[2] / Math.max(1, r[3]);      // 窗格形状：内容按形状自动换排列方式
      pe.dataset.shape = ratio < 0.85 ? "tall" : ratio > 1.6 ? "wide" : "box";
    }
    place(sashes.h1, c.x1, 0, g, c.topH);
    place(sashes.h2, c.x2, 0, g, c.topH);
    place(sashes.v, 0, c.topH, W, g);
    place(sashes.c, 0, c.cpuH, c.x1, g);
    // 标题栏：放不下时先收起状态条，再让按钮只显示图标
    const bc = document.body.classList, hdr = document.querySelector("header");
    bc.remove("narrow", "hud-l1", "hud-l2", "hud-off");
    const ttl = document.querySelector(".titles");
    const tight = () => hdr.scrollWidth > hdr.clientWidth + 1 || ttl.scrollWidth > ttl.clientWidth + 1;
    for (const lv of ["hud-l1", "hud-l2", "hud-off"]) { if (!tight()) break; bc.add(lv); }
    if (hdr.scrollWidth > hdr.clientWidth + 1 || $("btns").offsetLeft < 260) document.body.classList.add("narrow");
    sizeGauges();
  }
  function sizeGauges() {
    const cr = $("cpu-ring").getBoundingClientRect(), d = Math.min(cr.width, cr.height);
    const cs = $("cpu-ring").style;
    cs.setProperty("--fs", d * 0.25 + "px"); cs.setProperty("--cs", d * 0.075 + "px"); cs.setProperty("--ts", d * 0.085 + "px");
    const mr = $("mem-ring").getBoundingClientRect(), md = Math.min(mr.width, mr.height);
    $("mem-ring").style.setProperty("--fs", md * 0.26 + "px"); $("mem-ring").style.setProperty("--cs", md * 0.08 + "px");
    // GPU 五个仪表：按窗格形状选每行个数（宽窗格一行 5 个，窄高窗格 2 列），让仪表尽量大
    const gbox = $("gpu-body"), gcs = getComputedStyle(panes.gpu);
    const GW = panes.gpu.clientWidth - parseFloat(gcs.paddingLeft) - parseFloat(gcs.paddingRight), GH = gbox.clientHeight;
    let gbest = null;
    const gn = Math.max(1, [...gbox.children].filter((c) => !c.hidden).length);          // 6.7.9：加上 GPU 风扇共 6 个（液态玻璃下拆成小卡片后为 0）
    for (let cols = 1; cols <= gn; cols++) {
      const rows = Math.ceil(gn / cols), d = Math.min((GW * 0.96) / cols - 6, GH / rows - 6);
      if (!gbest || d > gbest.d + 0.5) gbest = { d, cols };
    }
    const gd = Math.max(40, gbest.d);
    gbox.style.setProperty("--gd", gd + "px");
    gbox.style.setProperty("--gw", (gd + 6) * gbest.cols + "px");
    if (widgetsOn) sizeWidgets();
    layoutCores(); layoutDisks(); drawTrends();
  }
  function layoutCores() {     // 同 5.75：按窗格大小决定每行个数，让每个小仪表尽量大
    const n = cores.length; if (!n) return;
    const box = $("cores"), W = box.clientWidth, H = box.clientHeight;
    let best = null;
    for (let cols = 1; cols <= n; cols++) {
      const rows = Math.ceil(n / cols), cw = W / cols, ch = H / rows;
      const lab = Math.max(8, Math.min(13, ch * 0.17));
      const d = Math.min(cw * 0.72, ch - lab * 1.25 - 2);
      if (!best || d > best.d + 0.5) best = { d, cols, lab };
    }
    box.style.gridTemplateColumns = `repeat(${best.cols}, 1fr)`;
    box.style.setProperty("--d", Math.max(16, best.d) + "px");
    box.style.setProperty("--lf", best.lab + "px");
  }
  function sizeWidgets() {
    // 6.7.9：风扇卡片里三个仪表按卡片形状选一行几个，仪表跟着卡片大小缩放
    const fb = widgets.fan?.querySelector(".wbody");
    if (fb) {
      const W = fb.clientWidth, H = fb.clientHeight - (fanMsg.hidden ? 0 : fanMsg.offsetHeight + 8), fn = Math.max(1, Object.values(fanG).filter((o) => !o.el.hidden).length); let best = null;
      for (let cols = 1; cols <= fn; cols++) { const rows = Math.ceil(fn / cols), d = Math.min(W / cols - 8, H / rows - 8); if (!best || d > best.d) best = { d, cols }; }
      fb.style.setProperty("--fc", best.cols);
      for (const o of Object.values(fanG)) o.el.style.setProperty("--gd", Math.max(48, best.d) + "px");
    }
    for (const k of ["cpu", "mem"]) {          // 前 10 列表：字号跟着卡片高度走，10 行刚好铺满
      const b = widgets["top-" + k]?.querySelector(".wbody"); if (!b) continue;
      tops[k].el.style.fontSize = clamp(b.clientHeight / 10 * 0.5, 9, 20) + "px";
    }
    for (const [key] of GPU_SPECS) {
      const b = widgets["g-" + key]?.querySelector(".wbody"); if (!b) continue;
      gpuG[key].el.style.setProperty("--gd", Math.max(40, Math.min(b.clientWidth, b.clientHeight) - 4) + "px");
    }
    for (const [m, d] of Object.entries(diskCards)) {
      const b = widgets["d-" + m]?.querySelector(".wbody"); if (!b) continue;
      const fs = parseFloat(getComputedStyle(b).fontSize), cw = b.clientWidth, ch = b.clientHeight;
      const dd = clamp(Math.min(ch - 3.3 * fs, ch * 0.66, cw * 0.34), 34, 150);
      d.el.style.setProperty("--dd", dd + "px"); d.el.style.setProperty("--dts", clamp(dd * 0.24, 13, 30) + "px");
    }
  }
  function layoutDisks() {
    const keys = Object.keys(diskCards), n = keys.length; if (!n || widgetsOn) return;
    const box = $("disks"), W = box.clientWidth, H = box.clientHeight, gap = 10;
    let best = null;
    for (let cols = 1; cols <= n; cols++) {
      const rows = Math.ceil(n / cols), cw = (W - gap * (cols - 1)) / cols, ch = (H - gap * (rows - 1)) / rows;
      if (cols > 1 && cw < 240) break;
      const s = Math.min(cw / 270, ch / 125);
      if (!best || s > best.s + 0.01) best = { s, cols, rows, cw, ch };
    }
    // 每列宽度比例：可用分区之间的分隔条左右拖动调整（按列数分别保存）
    if (!diskW || diskW.length !== best.cols) {
      const saved = S.disk_cols && S.disk_cols[best.cols];
      diskW = Array.isArray(saved) && saved.length === best.cols ? saved.slice() : Array(best.cols).fill(1);
    }
    box.style.gridTemplateColumns = diskW.map((w) => `minmax(0, ${w.toFixed(3)}fr)`).join(" ");
    box.style.gridTemplateRows = `repeat(${best.rows}, minmax(0, 1fr))`;
    placeDiskSashes(best.cols);
    const fs = parseFloat(getComputedStyle(box).fontSize);
    const dd = clamp(Math.min(best.ch - 3.3 * fs, best.ch * 0.66, best.cw * 0.34), 34, 150);
    box.style.setProperty("--dd", dd + "px");
    box.style.setProperty("--dts", clamp(dd * 0.24, 13, 30) + "px");
  }
  let diskW = null;
  function placeDiskSashes(cols) {
    const box = $("disks");
    box.querySelectorAll(".dsash").forEach((e) => e.remove());
    const cards = Object.values(diskCards).map((k) => k.el);
    if (cols < 2 || cards.length < 2) return;
    const br = box.getBoundingClientRect();
    for (let i = 0; i < cols - 1 && i + 1 < cards.length; i++) {
      const a = cards[i].getBoundingClientRect(), b = cards[i + 1].getBoundingClientRect();
      const sh = document.createElement("div");
      sh.className = "sash v dsash" + (drag === "d" + i ? " drag" : ""); sh.dataset.k = "d" + i; sh.dataset.tip = "dsash";
      place(sh, a.right - br.left, 0, b.left - a.right, box.clientHeight);
      box.appendChild(sh);
    }
  }
  function dragDisk(i, clientX) {
    const cards = Object.values(diskCards).map((k) => k.el);
    const a = cards[i].getBoundingClientRect(), b = cards[i + 1].getBoundingClientRect();
    const tot = diskW[i] + diskW[i + 1];
    const span = b.right - a.left, minW = Math.min(230, span * 0.45);    // 每张卡片至少约 230 像素宽，避免内容挤在一起
    const f = clamp((clientX - a.left) / span, minW / span, 1 - minW / span);
    diskW[i] = tot * f; diskW[i + 1] = tot * (1 - f);
    layoutDisks();
  }
  new ResizeObserver(() => layout()).observe($("main"));

  // 拖动分隔条
  let drag = null;
  document.addEventListener("mousedown", (e) => {
    const s = e.target.closest(".sash"); if (!s) return;
    e.preventDefault(); drag = s.dataset.k; s.classList.add("drag");
    document.body.classList.add("dragging", s.classList.contains("v") ? "dragging-v" : "dragging-h");
  });
  document.addEventListener("mousemove", (e) => {
    if (!drag) return;
    if (drag[0] === "d") { dragDisk(+drag.slice(1), e.clientX); return; }
    const r = $("main").getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, { g } = geo;
    if (drag === "v") split.v = clamp((y - g / 2) / (r.height - g), 0.35, 0.85);
    if (drag === "c") split.c = clamp((y - g / 2) / (geo.topH - g), 0.3, 0.78);
    if (drag === "h1") { split.h1 = clamp((x - g / 2) / (r.width - 2 * g), 0.2, 0.6); split.h2 = Math.max(split.h2, split.h1 + 0.15); }
    if (drag === "h2") split.h2 = clamp((x - 1.5 * g) / (r.width - 2 * g), split.h1 + 0.15, 0.9);
    layout();
  });
  document.addEventListener("mouseup", () => {
    if (!drag) return;
    document.querySelectorAll(".sash.drag").forEach((s) => s.classList.remove("drag"));
    document.body.classList.remove("dragging", "dragging-v", "dragging-h");
    if (drag[0] === "d") save({ disk_cols: { ...(S.disk_cols || {}), [diskW.length]: diskW.map((w) => +w.toFixed(3)) } });
    else save({ split });
    drag = null;
  });
  $("b-reset").onclick = () => {
    split = { ...DEF_SPLIT }; diskW = null; S.disk_cols = null; S.free_layout = null; S.free_z = null;
    layout(); save({ split: null, disk_cols: null, free_layout: null, free_z: null }); post("/api/window?act=reset");
  };

  // ------------------------------------------------------------------ 液态玻璃：卡片自由拖动 / 调整大小 / 边缘吸附
  // 位置按 main 区域的比例保存（free_layout），窗口大小变化时等比缩放；第一次使用时从经典排版开始。
  const PANE_KEYS = ["cpu", "core", "gpu", "mem", "disk"];
  const MIN_W = 150, MIN_H = 120, SNAP = 12;
  PANE_KEYS.forEach((k) => (panes[k].dataset.key = k));

  // 液态玻璃下把单个仪表拆成独立小卡片：CPU 仪表 / CPU 参数 / GPU 五个仪表 / GPU 趋势 / 每块磁盘
  // 元素只是换了父节点，数据更新仍写到同一批元素上；离开液态玻璃时放回原处。
  const widgets = {}, cpuRows = document.querySelector("#p-cpu .cpu-rows");
  let widgetsOn = false, widgetSig = "", diskGen = 0;
  const RZ_DIRS = ["n", "s", "e", "w", "ne", "nw", "se", "sw"];
  function mkWidget(key, icon, title, cls) {
    let w = widgets[key];
    if (!w) {
      w = document.createElement("section"); w.className = "pane widget " + (cls || ""); w.dataset.key = key;
      w.innerHTML = `<div class="ph small"><i class="ic" style="--i:url(icons/${icon})"></i><b></b></div><div class="wbody"></div>`;
      for (const d of RZ_DIRS) { const h = document.createElement("i"); h.className = "rz rz-" + d; h.dataset.dir = d; w.appendChild(h); }
      $("main").appendChild(w); widgets[key] = w;
    }
    w.querySelector(".ph b").textContent = title;
    return w.querySelector(".wbody");
  }
  const paneEl = (k) => panes[k] || widgets[k];
  const NEW_KEYS = ["fan", "top-cpu", "top-mem"];          // 6.7.9 液态玻璃新增的卡片
  // 6.7.9：进程占用前 10 列表（液态玻璃卡片）
  const tops = {};
  for (const k of ["cpu", "mem"]) {
    const ol = document.createElement("ol"); ol.className = "tops t-" + k;
    const rows = [];
    for (let i = 0; i < 10; i++) {
      const li = document.createElement("li");
      li.innerHTML = `<b class="rk num">${i + 1}</b><span class="nm"></span><i class="tb"><i></i></i><span class="tv num"></span>`;
      ol.appendChild(li);
      rows.push({ li, nm: li.querySelector(".nm"), bar: li.querySelector(".tb i"), v: li.querySelector(".tv") });
    }
    tops[k] = { el: ol, rows };
  }
  function freeKeys() {
    if (!widgetsOn) return PANE_KEYS;
    return ["cpu", "cpuinfo", "core", ...GPU_SPECS.map(([k]) => "g-" + k), "gpu", "mem", ...Object.keys(diskCards).map((m) => "d-" + m),
      ...NEW_KEYS.filter((k) => k !== "fan" || fanAny())];
  }
  function syncWidgets() {
    const on = layoutMode() === "free", sig = on ? "on" + diskGen : "off";
    if (sig === widgetSig) return;
    widgetSig = sig;
    document.body.classList.toggle("widgets", on);
    if (on) {
      mkWidget("cpuinfo", "wave.png", "CPU 参数").replaceChildren(cpuRows);
      for (const [key, label, icon] of GPU_SPECS) mkWidget("g-" + key, icon, "GPU " + label, "w-gpu").replaceChildren(gpuG[key].el);
      for (const [m, d] of Object.entries(diskCards)) mkWidget("d-" + m, "hdd.png", "磁盘 " + m.replace(/\\$/, ""), "w-disk").replaceChildren(d.el);
      mkWidget("fan", "fan.svg", "风扇 / 水泵", "w-fan").replaceChildren(fanG.cpu.el, fanG.cpu2.el, fanG.pump.el, fanG.gpu.el, fanMsg);
      if (!widgets.fan.querySelector(".ph .model")) { const sp = document.createElement("span"); sp.className = "model fan-src"; widgets.fan.querySelector(".ph").append(sp, probeBtn); }
      mkWidget("top-cpu", "list.svg", "CPU 占用前 10", "w-top").replaceChildren(tops.cpu.el);
      mkWidget("top-mem", "list.svg", "内存占用前 10", "w-top").replaceChildren(tops.mem.el);
      for (const k of Object.keys(widgets)) if (k.startsWith("d-") && !diskCards[k.slice(2)]) { widgets[k].remove(); delete widgets[k]; }
      widgetsOn = true;
    } else {
      document.querySelector("#p-cpu .cpu-body").appendChild(cpuRows);
      for (const [key] of GPU_SPECS) { gpuG[key].el.style.removeProperty("--gd"); $("gpu-body").appendChild(gpuG[key].el); }
      for (const d of Object.values(diskCards)) { d.el.style.removeProperty("--dd"); d.el.style.removeProperty("--dts"); $("disks").appendChild(d.el); }
      for (const o of Object.values(fanG)) o.el.style.removeProperty("--gd");
      fanHold.append(fanG.cpu.el, fanG.cpu2.el, fanG.pump.el, fanMsg); $("gpu-body").appendChild(fanG.gpu.el);
      for (const k of Object.keys(widgets)) { widgets[k].remove(); delete widgets[k]; }
      widgetsOn = false;
    }
  }
  // 默认的小卡片位置：从经典排版切出来，第一次打开时看起来和经典排版一样
  function widgetDefaults(base, g) {
    const out = {}, [cx, cy, cw, ch] = base.cpu, split_ = Math.round(cw * 0.56);
    out.cpu = [cx, cy, split_, ch]; out.cpuinfo = [cx + split_ + g, cy, cw - split_ - g, ch];
    out.core = base.core;
    // 6.7.9：内存一列上半是内存，下半是风扇卡片
    const [mx, my, mw, mh] = base.mem, mh1 = Math.round((mh - g) * 0.56);
    out.mem = [mx, my, mw, mh1]; out.fan = [mx, my + mh1 + g, mw, mh - mh1 - g];
    if (!fanAny()) out.mem = base.mem;          // 6.8.0：本机没有风扇数据时内存占满这一列
    const [gx, gy, gw, gh] = base.gpu, th = Math.round(gh * 0.2), rh = Math.round((gh - th - 2 * g) / 2), cwid = Math.round((gw - 2 * g) / 3);
    GPU_SPECS.forEach(([k], i) => {
      const row = i < 3 ? 0 : 1, col = i < 3 ? i : i - 3, off = row ? Math.round((cwid + g) / 2) : 0;
      out["g-" + k] = [gx + off + col * (cwid + g), gy + row * (rh + g), cwid, rh];
    });
    out.gpu = [gx, gy + 2 * (rh + g), gw, gh - 2 * (rh + g)];
    // 6.7.9：磁盘一行右边放 CPU / 内存占用前 10 两张列表卡片
    const [bx, by, bw, bh] = base.disk, tw = Math.round(Math.min(bw * 0.2, Math.max(260, bw * 0.17)));
    out["top-mem"] = [bx + bw - tw, by, tw, bh]; out["top-cpu"] = [bx + bw - 2 * tw - g, by, tw, bh];
    const ms = Object.keys(diskCards), [dx, dy, dw, dh] = [bx, by, bw - 2 * (tw + g), bh], n = Math.max(1, ms.length), dwid = Math.round((dw - (n - 1) * g) / n);
    ms.forEach((m, i) => (out["d-" + m] = [dx + i * (dwid + g), dy, i === n - 1 ? dw - i * (dwid + g) : dwid, dh]));
    return out;
  }
  function freeRects(W, H, g, base) {
    syncWidgets();
    const fl = S.free_layout || {}, out = {}, def = widgetsOn ? widgetDefaults(base, g) : base;
    for (const k of freeKeys()) {
      const f = fl[k];
      let r = f ? [f[0] * W, f[1] * H, f[2] * W, f[3] * H] : def[k].slice();
      r[2] = clamp(r[2], Math.min(MIN_W, W), W); r[3] = clamp(r[3], Math.min(MIN_H, H), H);
      r[0] = clamp(r[0], 0, W - r[2]); r[1] = clamp(r[1], 0, H - r[3]);
      out[k] = r.map(Math.round);
    }
    applyZ(); syncFanWidget();
    return out;
  }
  function syncFanWidget() { if (widgets.fan) widgets.fan.hidden = !fanAny(); }
  function applyZ() {
    const free = layoutMode() === "free", keys = freeKeys(), z = Array.isArray(S.free_z) ? S.free_z : [];
    PANE_KEYS.forEach((k) => (panes[k].style.zIndex = ""));
    if (free) keys.forEach((k) => { const e = paneEl(k); if (e) e.style.zIndex = 2 + (z.includes(k) ? keys.length + z.indexOf(k) : keys.indexOf(k)); });
  }
  function rectOf(k) { const e = paneEl(k); return [e.offsetLeft, e.offsetTop, e.offsetWidth, e.offsetHeight]; }
  // 在候选位置里找离 v 最近且在吸附距离内的
  function snapTo(v, cands) { let best = null; for (const c of cands) if (Math.abs(c - v) <= SNAP && (best === null || Math.abs(c - v) < Math.abs(best - v))) best = c; return best; }
  const guides = { x: document.createElement("div"), y: document.createElement("div") };
  guides.x.className = "snap-guide gx hidden"; guides.y.className = "snap-guide gy hidden";
  $("main").append(guides.x, guides.y);
  function showGuide(axis, pos) {
    const e = guides[axis]; if (pos === null) { e.classList.add("hidden"); return; }
    e.classList.remove("hidden"); if (axis === "x") e.style.left = pos + "px"; else e.style.top = pos + "px";
  }
  // 每个窗格加 8 个调整大小的把手（只在液态玻璃下显示）
  for (const k of PANE_KEYS) for (const d of ["n", "s", "e", "w", "ne", "nw", "se", "sw"]) {
    const h = document.createElement("i"); h.className = "rz rz-" + d; h.dataset.dir = d; panes[k].appendChild(h);
  }
  let fdrag = null;
  document.addEventListener("mousedown", (e) => {
    if (layoutMode() !== "free" || e.button !== 0) return;
    const pane = e.target.closest(".pane"); if (!pane) return;
    const rz = e.target.closest(".rz"), head = e.target.closest(".ph");
    if (!rz && !head) return;
    e.preventDefault();
    const k = pane.dataset.key, z0 = S.free_z;
    S.free_z = [...(Array.isArray(S.free_z) ? S.free_z : []).filter((x) => x !== k && freeKeys().includes(x)), k]; applyZ();
    fdrag = { k, dir: rz ? rz.dataset.dir : "move", x0: e.clientX, y0: e.clientY, r0: rectOf(k), z0 };
    pane.classList.add("moving"); document.body.classList.add("dragging", "free-dragging");
    tip.classList.add("hidden");
  });
  document.addEventListener("mousemove", (e) => {
    if (!fdrag) return;
    const { W, H, g } = geo, { k, dir, r0 } = fdrag, dx = e.clientX - fdrag.x0, dy = e.clientY - fdrag.y0;
    let [x, y, w, h] = r0;
    const others = freeKeys().filter((o) => o !== k).map(rectOf);
    const xs = [0, W], ys = [0, H];        // 吸附目标：窗口边缘、其他卡片的边（贴紧时留出间距）
    const P = peekPx();     // 6.7.9：也吸附到“错开一条边”的位置，方便整齐地层叠
    for (const [ox, oy, ow, oh] of others) { xs.push(ox, ox + ow, ox - g, ox + ow + g, ox + P, ox + ow - P); ys.push(oy, oy + oh, oy - g, oy + oh + g, oy + P, oy + oh - P); }
    let gx = null, gy = null, W_ = null;
    if (dir === "move") {
      x = clamp(x + dx, 0, W - w); y = clamp(y + dy, 0, H - h);
      const l = snapTo(x, xs), r = snapTo(x + w, xs);
      if (l !== null && (r === null || Math.abs(l - x) <= Math.abs(r - x - w))) { x = l; gx = l; } else if (r !== null) { x = r - w; gx = r; }
      const t = snapTo(y, ys), b = snapTo(y + h, ys);
      if (t !== null && (b === null || Math.abs(t - y) <= Math.abs(b - y - h))) { y = t; gy = t; } else if (b !== null) { y = b - h; gy = b; }
      x = clamp(x, 0, W - w); y = clamp(y, 0, H - h);
    } else {
      // 调整大小时不压到相邻卡片：只能拉到相邻卡片边缘（留出间距）
      const ov = (a0, a1, b0, b1) => a0 < b1 - 1 && b0 < a1 - 1;
      let lim = { l: 0, r: W, t: 0, b: H };
      for (const [ox, oy, ow, oh] of others) {
        if (ov(y, y + h, oy, oy + oh)) { if (ox >= x + w - 1) lim.r = Math.min(lim.r, ox - g); if (ox + ow <= x + 1) lim.l = Math.max(lim.l, ox + ow + g); }
        if (ov(x, x + w, ox, ox + ow)) { if (oy >= y + h - 1) lim.b = Math.min(lim.b, oy - g); if (oy + oh <= y + 1) lim.t = Math.max(lim.t, oy + oh + g); }
      }
      W_ = lim;
      if (dir.includes("e")) { let r = clamp(x + w + dx, x + MIN_W, Math.max(x + MIN_W, W_.r)); const s2 = snapTo(r, xs); if (s2 !== null && s2 - x >= MIN_W) { r = s2; gx = s2; } w = r - x; }
      if (dir.includes("w")) { let l = clamp(x + dx, Math.min(W_.l, x), x + w - MIN_W); const s2 = snapTo(l, xs); if (s2 !== null && x + w - s2 >= MIN_W) { l = s2; gx = s2; } w = x + w - l; x = l; }
      if (dir.includes("s")) { let b = clamp(y + h + dy, y + MIN_H, Math.max(y + MIN_H, W_.b)); const s2 = snapTo(b, ys); if (s2 !== null && s2 - y >= MIN_H) { b = s2; gy = s2; } h = b - y; }
      if (dir.includes("n")) { let t = clamp(y + dy, Math.min(W_.t, y), y + h - MIN_H); const s2 = snapTo(t, ys); if (s2 !== null && y + h - s2 >= MIN_H) { t = s2; gy = s2; } h = y + h - t; y = t; }
    }
    showGuide("x", gx); showGuide("y", gy);
    setFree(k, [x, y, w, h]); layout();
  });
  // 6.7.9：卡片可以重叠堆放，但不能完全盖住别的卡片——被压在下面的卡片至少要从某一边露出 PEEK 像素（错开的边缘）。
  // 露出的边缘可以点：点一下卡片就会被提到最上面。
  const peekPx = () => Math.round(Math.max(26, geo.g * 3));
  const zOf = (k) => +(paneEl(k)?.style.zIndex || 0);
  // b 被 a 压住时，b 从 a 四边各露出多少（负数 = 没露出）
  const sticks = (a, b) => [a[0] - b[0], b[0] + b[2] - a[0] - a[2], a[1] - b[1], b[1] + b[3] - a[1] - a[3]];
  const hits = (A, B) => A[0] < B[0] + B[2] && B[0] < A[0] + A[2] && A[1] < B[1] + B[3] && B[1] < A[1] + A[3];
  // 某张卡片露在最上层的面积占比（按 24×24 个点抽样，考虑所有在它上面的卡片）
  function visibleFrac(k, rects) {
    const r = rects[k], above = Object.keys(rects).filter((o) => o !== k && zOf(o) > zOf(k) && hits(rects[o], r)).map((o) => rects[o]);
    if (!above.length) return 1;
    let vis = 0; const N = 24;
    for (let i = 0; i < N; i++) for (let j = 0; j < N; j++) {
      const px = r[0] + (i + 0.5) * r[2] / N, py = r[1] + (j + 0.5) * r[3] / N;
      if (!above.some((a) => px >= a[0] && px < a[0] + a[2] && py >= a[1] && py < a[1] + a[3])) vis++;
    }
    return vis / (N * N);
  }
  function stackOK(rects) {
    const P = peekPx();
    for (const k of Object.keys(rects)) {
      for (const o of Object.keys(rects)) {          // 两两检查：下面的卡片要从上面的卡片某一边露出 PEEK
        if (o === k || zOf(o) <= zOf(k) || !hits(rects[o], rects[k])) continue;
        if (Math.max(...sticks(rects[o], rects[k])) < P - 1) return false;
      }
      if (visibleFrac(k, rects) < 0.06) return false;  // 被好几张卡片一起盖住也不行
    }
    return true;
  }
  function settleDrop(k, r0, z0) {
    const { W, H } = geo, P = peekPx(), keys = freeKeys(), rects = Object.fromEntries(keys.map((o) => [o, rectOf(o)]));
    let me = rects[k].slice();
    // 和下面的卡片没错开：把刚放下的卡片挪最少的距离，让下面的卡片露出 PEEK
    for (let pass = 0; pass < 4; pass++) {
      let moved = false;
      for (const o of keys) {
        if (o === k || !hits(me, rects[o])) continue;
        const b = rects[o], st = sticks(me, b);
        if (Math.max(...st) >= P - 1) continue;
        const opts = [
          [b[0] + P - me[0], 0], [b[0] + b[2] - P - me[2] - me[0], 0],
          [0, b[1] + P - me[1]], [0, b[1] + b[3] - P - me[3] - me[1]],
        ].filter(([dx, dy]) => me[0] + dx >= 0 && me[0] + dx + me[2] <= W && me[1] + dy >= 0 && me[1] + dy + me[3] <= H)
          .sort((p, q) => Math.hypot(...p) - Math.hypot(...q));
        if (!opts.length) continue;
        me = [me[0] + opts[0][0], me[1] + opts[0][1], me[2], me[3]]; moved = true;
      }
      if (!moved) break;
    }
    rects[k] = me;
    if (stackOK(rects)) { setFree(k, me); return true; }
    setFree(k, r0); S.free_z = z0; applyZ();
    toast("卡片不能完全盖住其他卡片：请留出错开的边缘"); return false;
  }
  // 点卡片任意位置（包括露在外面的边缘）：提到最上面
  document.addEventListener("pointerdown", (e) => {
    if (layoutMode() !== "free" || e.button !== 0) return;
    const pane = e.target.closest("#main > .pane"); if (!pane || e.target.closest(".ph, .rz")) return;
    const k = pane.dataset.key, z = Array.isArray(S.free_z) ? S.free_z : [];
    if (z[z.length - 1] === k) return;
    S.free_z = [...z.filter((x) => x !== k && freeKeys().includes(x)), k]; applyZ();
    // 提上来会把别的卡片整张盖住（例如小卡片叠在大卡片中间）：不提，保持原来的上下顺序
    if (!stackOK(Object.fromEntries(freeKeys().map((o) => [o, rectOf(o)])))) { S.free_z = z; applyZ(); return; }
    save({ free_z: S.free_z });
  }, true);
  document.addEventListener("mouseup", (e) => {
    if (!fdrag) return;
    if (fdrag.dir === "move") { settleDrop(fdrag.k, fdrag.r0, fdrag.z0); layout(); }
    else if (!stackOK(Object.fromEntries(freeKeys().map((o) => [o, rectOf(o)])))) { setFree(fdrag.k, fdrag.r0); S.free_z = fdrag.z0; applyZ(); layout(); toast("卡片不能完全盖住其他卡片：请留出错开的边缘"); }
    paneEl(fdrag.k).classList.remove("moving"); document.body.classList.remove("dragging", "free-dragging");
    showGuide("x", null); showGuide("y", null);
    fdrag = null; save({ free_layout: S.free_layout, free_z: S.free_z });
  });
  function setFree(k, [x, y, w, h]) {
    const { W, H } = geo, fl = { ...(S.free_layout || {}) };
    for (const o of freeKeys()) if (!fl[o]) { const r = rectOf(o); fl[o] = [r[0] / W, r[1] / H, r[2] / W, r[3] / H]; }
    fl[k] = [x / W, y / H, w / W, h / H].map((v) => +v.toFixed(4)); S.free_layout = fl;
  }
  // 双击卡片标题：向四周扩展，铺满所在的空白区域（碰到其他卡片或窗口边缘为止）
  document.addEventListener("dblclick", (e) => {
    if (layoutMode() !== "free") return;
    const head = e.target.closest(".pane .ph"); if (!head) return;
    const k = head.parentElement.dataset.key, { W, H, g } = geo;
    let [x, y, w, h] = rectOf(k);
    const others = freeKeys().filter((o) => o !== k).map(rectOf);
    const ov = (a0, a1, b0, b1) => a0 < b1 && b0 < a1;
    let l = 0, r = W, t = 0, b = H;
    for (const [ox, oy, ow, oh] of others) if (ov(y, y + h, oy, oy + oh)) { if (ox + ow <= x) l = Math.max(l, ox + ow + g); if (ox >= x + w) r = Math.min(r, ox - g); }
    x = l; w = r - l;
    for (const [ox, oy, ow, oh] of others) if (ov(x, x + w, ox, ox + ow)) { if (oy + oh <= y) t = Math.max(t, oy + oh + g); if (oy >= y + h) b = Math.min(b, oy - g); }
    y = t; h = b - t;
    setFree(k, [x, y, w, h]); layout(); save({ free_layout: S.free_layout });
  });

  // ------------------------------------------------------------------ 主题 / 仪表颜色 / 透明度 / 背景
  const hex2rgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const mix = (a, b, t) => "#" + hex2rgb(a).map((x, i) => Math.round(x + (hex2rgb(b)[i] - x) * t).toString(16).padStart(2, "0")).join("");
  // 皮肤：layout = classic（分隔条排版）/ hud（未来世界中心排版）/ free（液态玻璃自由排版）
  // theme = 切换到该皮肤时同时换上的背景主题；tags = 窗格右上角的装饰标签；state = 状态指示文字（正常 / 告警）
  const SKINS = {
    // Beta 6.8.8：四款开源 UI 风格皮肤（Glimmer UI / Liquid Glass UI / Plasma UI / SoftUI，均为 MIT 授权，按其视觉语言用纯 CSS 重写，未引入其库与 WebGL）
    // 6.9.3 源码包修订：硬件交互为第二款中文皮肤；英文风格置顶，液态玻璃仍为默认中文皮肤
    glimmer:     { layout: "classic", theme: "classic", tags: null, state: ["极光流动 · 正常", "极光流动 · 告警"] },
    liquidg:     { layout: "classic", theme: "classic", tags: null, state: ["Glass · Online", "Glass · High Load"] },
    plasma:      { layout: "free",    theme: "classic", tags: null, state: ["PLASMA · STABLE", "PLASMA · SURGE"] },
    softui:      { layout: "classic", theme: "classic", tags: null, state: ["运行正常", "负载偏高"] },
    liquid:      { layout: "free",    theme: null,       tags: null, state: ["运行正常", "负载偏高"] },
    hardware3d:  { layout: "classic", theme: "deepblue", tags: null, state: ["HARDWARE ONLINE", "HARDWARE ALERT"] },
    cyberpunk:   { layout: "classic", theme: "classic",  tags: ["NODE-01 // CPU", "NODE-02 // CORES", "NODE-03 // GPU", "NODE-04 // RAM", "NODE-05 // STORAGE"], state: ["SYS://ONLINE", "SYS://OVERLOAD"] },
    future:      { layout: "hud",     theme: "deepblue", tags: ["CPU · 01", "CORE MATRIX", "GPU · 02", "MEMORY · 03", "STORAGE · 04"], state: ["SYSTEM ONLINE", "WARNING"] },
    tactical:    { layout: "classic", theme: "classic",  tags: ["SECTOR A1", "SECTOR A2", "SECTOR B1", "SECTOR C1", "SECTOR D1"], state: ["STATUS: GREEN", "STATUS: RED"] },
    blackgold:   { layout: "classic", theme: "classic",  tags: ["№ 01", "№ 02", "№ 03", "№ 04", "№ 05"], state: ["运行稳定", "负载告警"] },
    aerospace:   { layout: "classic", theme: "deepblue", tags: ["TLM-01 · CPU", "TLM-02 · CORES", "TLM-03 · GPU", "TLM-04 · MEM", "TLM-05 · DISK"], state: ["NOMINAL", "CAUTION"] },
    holographic: { layout: "classic", theme: "classic",  tags: ["HOLO-01", "HOLO-02", "HOLO-03", "HOLO-04", "HOLO-05"], state: ["投影稳定", "信号告警"] },
    workstation: { layout: "classic", theme: "classic",  tags: ["01", "02", "03", "04", "05"], state: ["Ready", "High Load"] },
    galaxy:      { layout: "classic", theme: "galaxy",   tags: null, state: ["星际航行中", "引擎过载"] },
    minimal:     { layout: "classic", theme: "classic",  tags: null, state: ["运行正常", "负载偏高"] },
    esports:     { layout: "classic", theme: "esports",  tags: ["01 CPU", "02 CORES", "03 GPU", "04 RAM", "05 SSD"], state: ["READY", "OVERHEAT"] },
    jelly:       { layout: "classic", theme: "jelly", tags: ["JELLY · CPU", "JELLY · CORE", "JELLY · GPU", "JELLY · RAM", "JELLY · SSD"], state: ["软糖模式 · 正常", "软糖模式 · 告警"] },
  };
  const SKIN_IDS = Object.keys(SKINS);
  // ------------------------------------------------------------------ 硬件交互（Beta 6.9.3 重做）
  // Beta 6.9.3+：实时 3D 硬件展示台（hw3d.bundle.js，three.js WebGPU，自动回退 WebGL2；帧率跟随显示器，可设上限）。
  // 鼠标在部件/名称按钮停留 ≥0.4s 后高光 3D 浮起；单击：镜头飞近、其他部件淡出，右侧弹出玻璃信息卡（硬件 / 性能 / LHM）。
  // 四个模版 = 四套灯光与材质场景（简白已优化为高级灰）。按需渲染 + 自适应分辨率：静止时降帧或停止，切走皮肤 / 窗口隐藏时完全停止。
  const scene = $("hardware-scene");
  const HW_LABELS = { board: "主板", cpu: "CPU 处理器", gpu: "GPU 显卡", memory: "内存", disk: "SSD / 磁盘", fan: "风扇", cooling: "水冷散热", psu: "电源", case: "机箱" };
  const HW_EN = { board: "MOTHERBOARD", cpu: "PROCESSOR", gpu: "GRAPHICS", memory: "MEMORY", disk: "STORAGE", fan: "FANS", cooling: "LIQUID COOLING", psu: "POWER SUPPLY", case: "CHASSIS" };
  const esc = (v) => String(v).replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[ch]));
  const nv = (v, f) => (v == null || (typeof v === "number" && !Number.isFinite(v)) ? "N/A" : f(v));
  function hwData(key) {
    const d = D || {}, c = d.cpu || {}, g = d.gpu || {}, m = d.mem || {}, disks = d.disks || [], fans = d.fans || {}, tools = d.tools || {};
    const fanVals = ["cpu", "cpu2", "gpu", "pump"].map((k) => fans[k]).filter((v) => typeof v === "number" && v > 0);
    const lhm = d.lhm_connected ? "已连接" : (tools.LHM === "on" ? "已启动，等待数据" : "未连接（功能 → 启用 LHM）");
    const src = fans.src || {};
    const R = (name, rows) => ({ name, rows });
    if (key === "cpu") return { model: c.model || "N/A", status: c.load == null ? "N/A" : (c.load >= 80 ? "高负载" : "运行正常"), groups: [
      R("硬件", [["核心 / 线程", c.physical ? `${c.physical} 核 / ${c.logical} 线程` : "N/A"], ["频率", nv(c.mhz, (v) => Math.round(v) + " MHz")]]),
      R("性能", [["使用率", nv(c.load, (v) => Math.round(v) + "%")], ["温度", nv(c.temp, (v) => v + "°C")], ["核心电压", nv(c.volt, (v) => v.toFixed(3) + " V")], ["封装功耗", nv(c.power, (v) => v.toFixed(1) + " W")]]),
      R("LHM", [["连接", lhm], ["温度来源", c.temp_src || "N/A"], ["电压来源", c.mv_status || "N/A"], ["功耗来源", c.power_src || "N/A"]])] };
    if (key === "gpu") return { model: g.name || "N/A", status: g.connected ? (g.load >= 80 ? "高负载" : "运行正常") : "LHM 未连接", groups: [
      R("性能", [["使用率", nv(g.load, (v) => Math.round(v) + "%")], ["温度", nv(g.temperature, (v) => v + "°C")], ["显存占用", nv(g.vram, (v) => Math.round(v) + "%")], ["核心频率", nv(g.frequency, (v) => Math.round(v) + " MHz")], ["核心电压", nv(g.voltage, (v) => (v / 1000).toFixed(3) + " V")], ["风扇", nv(g.fan, (v) => v + " RPM")]]),
      R("LHM", [["连接", lhm], ["数据来源", g.connected ? "LHM GPU 传感器" : "N/A"]])] };
    if (key === "memory") return { model: m.model || "N/A", status: m.percent == null ? "N/A" : (m.percent >= 80 ? "占用偏高" : "运行正常"), groups: [
      R("硬件", [["模组", m.modules || "N/A"], ["总量", nv(m.total, gb)]]),
      R("性能", [["使用率", nv(m.percent, (v) => Math.round(v) + "%")], ["已用", nv(m.used, gb)], ["可用", nv(m.available, gb)]]),
      R("LHM", [["连接", lhm], ["数据来源", "Windows 内存计数器"]])] };
    if (key === "disk") { const rows = disks.slice(0, 4).map((x) => [x.mount || "磁盘", `${nv(x.percent, (v) => Math.round(v) + "%")} · ${nv(x.temp, (v) => v + "°C")}`]);
      return { model: (disks[0] || {}).model || "N/A", status: disks.length ? `${disks.length} 个分区` : "未发现磁盘", groups: [
        R("性能", rows.length ? rows : [["分区", "N/A"]]),
        R("硬件", disks.slice(0, 2).map((x) => [x.mount || "型号", x.model || "N/A"])),
        R("LHM", [["连接", lhm], ["温度来源", (disks.find((x) => x.temp_src) || {}).temp_src || "N/A"]])] }; }
    if (key === "fan") return { model: fans.cpu_name || "风扇 / 水泵", status: fanVals.length ? `${fanVals.length} 路已识别` : "未识别 / N/A", groups: [
      R("性能", [["CPU 风扇", nv(fans.cpu, (v) => v + " RPM")], ["CPU 风扇 2", nv(fans.cpu2, (v) => v + " RPM")], ["GPU 风扇", nv(fans.gpu, (v) => v + " RPM")], ["水泵", nv(fans.pump, (v) => v + " RPM")]]),
      R("LHM", [["连接", lhm], ["数据来源", Object.keys(src).length ? Object.entries(src).map(([k, v]) => `${k}:${v}`).join(" · ") : "N/A"]])] };
    if (key === "cooling") return { model: fans.pump_name || "水冷散热系统", status: fans.pump != null ? "水泵转速已读取" : "冷却传感器数据有限", groups: [
      R("性能", [["水泵转速", nv(fans.pump, (v) => v + " RPM")], ["CPU 温度", nv(c.temp, (v) => v + "°C")], ["CPU 风扇", nv(fans.cpu, (v) => v + " RPM")], ["冷却液温度", "N/A（无独立传感器数据）"]]),
      R("LHM", [["连接", lhm]])] };
    if (key === "psu") return { model: "N/A（未发现可用遥测）", status: "电源遥测取决于电源型号", groups: [
      R("性能", [["输出功率", "N/A"], ["电压", "N/A"], ["风扇转速", "N/A"], ["CPU 封装功耗", nv(c.power, (v) => v.toFixed(1) + " W")]]),
      R("LHM", [["连接", lhm], ["说明", "普通电源无数字接口，LHM 读不到"]])] };
    if (key === "case") return { model: d.computer_model || "N/A", status: "机箱结构", groups: [
      R("硬件", [["系统型号", d.computer_model || "N/A"], ["操作系统", d.os || "N/A"]]),
      R("性能", [["机箱温度", "N/A（无独立传感器）"], ["已识别风扇", fanVals.length ? fanVals.length + " 路" : "N/A"]]),
      R("LHM", [["连接", lhm]])] };
    return { model: d.computer_model || "N/A", status: "系统信息已读取", groups: [   // board
      R("硬件", [["电脑型号", d.computer_model || "N/A"], ["处理器", c.model || "N/A"], ["系统", d.os || "N/A"]]),
      R("性能", [["CPU", nv(c.load, (v) => Math.round(v) + "%")], ["内存", nv(m.percent, (v) => Math.round(v) + "%")], ["GPU", nv(g.load, (v) => Math.round(v) + "%")]]),
      R("LHM", [["连接", lhm], ["传感器链路", d.lhm_connected ? "LHM HTTP" : "基础采集（psutil / 性能计数器）"], ["数据时间", (d.updated || "N/A").replace(/^.*最近更新\s*/, "")]])] };
  }
  const HW_THEMES = [["huanlan", "幻蓝", "#3fa9ff"], ["jianbai", "简白", "#8aa0c8"], ["rouhe", "柔和", "#4fc3ff"], ["tongyong", "通用", "#ff9b54"]];
  const HW_QUALITY = [["ultra", "超清"], ["balance", "均衡"], ["eco", "节能"]];
  const HW_ORDER = ["cpu", "gpu", "memory", "board", "disk", "cooling", "fan", "psu", "case"];
  const hs = { eng: null, loading: false, hover: null, open: null, tagK: null, realtime: false };
  const hsTheme = () => (HW_THEMES.some((t) => t[0] === S.hw_tpl) ? S.hw_tpl : "huanlan");
  const hsQuality = () => (HW_QUALITY.some((q) => q[0] === S.hw_quality) ? S.hw_quality : "balance");
  // 3D 引擎（three.js 打包文件，约 0.8 MB）只在第一次切到“硬件交互”时才加载，其他皮肤完全不占资源
  function hsEnsure() {
    if (hs.eng || hs.loading) return;
    const boot = () => {
      hs.loading = false; if (!window.HW3D) { $("hs3d").innerHTML = '<div class="hs3d-nogl">3D 引擎加载失败</div>'; return; }
      $("hs3d").innerHTML = "";
      const forceGL = S.hw_backend === "webgl" || hs.glFallback;
      hs.eng = window.HW3D.create($("hs3d"), { theme: hsTheme(), quality: hsQuality(), maxFps: +S.hw_fps || 0, forceWebGL: forceGL, realtime: hs.realtime,
        onHover: hsSetHover, onPick: (k) => (k ? hsOpen(k) : hsClose(true)), onFrame: hsTagPos, onReady: () => hsHud(),
        onLost: () => { if (forceGL) return; hs.glFallback = true; hsReboot(); } });   // WebGPU 设备丢失：自动改用 WebGL2 重新建场景
      scene.classList.toggle("nogl", !hs.eng.ok);
      window.__hw3d = hs.eng;   // 便于在开发者工具里调试 / 截图
      if (D) hs.eng.setData(D);
      hs.eng.setActive(S.ui_skin === "hardware3d");
      scene.classList.add("ready");
    };
    if (window.HW3D) return boot();
    hs.loading = true; const s = document.createElement("script"); s.src = "hw3d.bundle.js"; s.onload = boot; s.onerror = () => { hs.loading = false; delete window.HW3D; boot(); }; document.head.appendChild(s);
  }
  function hsReboot() {
    if (hs.eng) { try { hs.eng.dispose(); } catch (e) {} hs.eng = null; }
    $("hs3d").innerHTML = '<div class="hs3d-load"><i></i>正在切换渲染后端…</div>'; hsEnsure();
  }
  function hsSetHover(k) {
    hs.hover = k; hs.tagK = k || hs.open;
    $("hs-dock").querySelectorAll("button[data-hw]").forEach((b) => b.classList.toggle("hot", b.dataset.hw === k));
    const tag = $("hs-tag");
    if (hs.tagK) { tag.innerHTML = `<b>${esc(HW_LABELS[hs.tagK])}</b><small>${esc(HW_EN[hs.tagK])}</small>`; tag.hidden = false; hsTagPos(); } else tag.hidden = true;
  }
  function hsTagPos() {   // 每帧由 3D 引擎回调：把标签钉在部件上方
    if (!hs.tagK || !hs.eng) return; const p = hs.eng.project(hs.tagK); if (!p) return;
    const tag = $("hs-tag"); tag.style.left = (p.x * 100).toFixed(2) + "%"; tag.style.top = (Math.max(0.06, p.top) * 100).toFixed(2) + "%";
  }
  function hsFill() {
    const k = hs.open; if (!k) return;
    const info = hwData(k);
    $("hs-card-kicker").textContent = `${HW_EN[k] || "COMPONENT"} · ${info.status}`;
    $("hs-card-title").textContent = HW_LABELS[k] || "硬件";
    $("hs-card-model").textContent = info.model;
    $("hs-card-body").innerHTML = info.groups.filter((g) => g.rows.length).map((g) =>
      `<section><h4>${esc(g.name)}</h4>${g.rows.map(([a, v]) => `<div><small>${esc(a)}</small><b>${esc(v)}</b></div>`).join("")}</section>`).join("");
  }
  function hsOpen(k) {
    hs.open = k; hsFill(); hsSetHover(hs.hover);
    const card = $("hs-card"); card.hidden = false; card.classList.remove("in"); void card.offsetWidth; card.classList.add("in");
    scene.classList.add("focus");
    $("hs-dock").querySelectorAll("button[data-hw]").forEach((b) => b.classList.toggle("sel", b.dataset.hw === k));
  }
  function hsClose(fromEngine) {
    if (!hs.open && fromEngine !== true) return;
    hs.open = null; const card = $("hs-card"); if (card) card.hidden = true;
    if (scene) { scene.classList.remove("focus"); $("hs-dock").querySelectorAll("button.sel").forEach((b) => b.classList.remove("sel")); }
    hsSetHover(hs.hover);
    if (fromEngine !== true && hs.eng && hs.eng.selected) hs.eng.back();
  }
  function hsHud() {
    const d = D || {}, c = d.cpu || {}, g = d.gpu || {}, m = d.mem || {};
    const put = (id, v) => { const el = $(id); if (el && el.textContent !== v) el.textContent = v; };
    put("hs-h-cpu", nv(c.load, (v) => Math.round(v) + "%")); put("hs-h-cput", nv(c.temp, (v) => v + "°"));
    put("hs-h-gpu", nv(g.load, (v) => Math.round(v) + "%")); put("hs-h-gput", nv(g.temperature, (v) => v + "°"));
    put("hs-h-mem", nv(m.percent, (v) => Math.round(v) + "%"));
    put("hs-link", d.lhm_connected ? "LHM LIVE" : "BASIC SENSOR");
    if (hs.eng && hs.eng.backend) put("hs-h-gfx", `${hs.eng.backend} · ${hs.eng.fps ? hs.eng.fps + " FPS" : "待机"}${hs.eng.dynScale < 0.999 ? " · " + Math.round(hs.eng.dynScale * 100) + "%" : ""}`);
  }
  function hsSync() {
    $("hs-tpls").querySelectorAll("button").forEach((b) => b.setAttribute("aria-selected", b.dataset.tpl === hsTheme() ? "true" : "false"));
    $("hs-q").querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.q === hsQuality() ? "true" : "false"));
    $("hs-realtime").checked = hs.realtime;
    $("hs-fps").value = String(+S.hw_fps || 0); $("hs-gl").value = S.hw_backend === "webgl" ? "webgl" : "auto";
    if (hs.eng) $("hs-explode").textContent = hs.eng.exploded ? "组装" : "拆解";
    scene.dataset.tpl = hsTheme();
  }
  function renderHardwareScene() {
    if (!scene) return;
    const active = S.ui_skin === "hardware3d";
    scene.hidden = !active;
    document.body.classList.toggle("hardware3d-active", active);
    if (!active) { if (hs.open) hsClose(); if (hs.eng) hs.eng.setActive(false); return; }
    hsSync(); hsHud(); hsEnsure();
    if (hs.eng) { hs.eng.setActive(true); hs.eng.setTheme(hsTheme()); hs.eng.setQuality(hsQuality()); if (D) hs.eng.setData(D); }
    if (hs.open && D) hsFill();
  }
  if (scene) {
    const header = scene.querySelector(".hs-bar");
    if (header) new ResizeObserver(() => {
      scene.style.setProperty("--hs-bar-height", header.offsetHeight + "px");
    }).observe(header);
    const realtimeSwitch = $("hs-realtime"), renderConfirm = $("hs-render-confirm");
    realtimeSwitch.addEventListener("change", () => {
      if (!realtimeSwitch.checked) {
        hs.realtime = false;
        if (hs.eng) hs.eng.setRealtime(false);
        return;
      }
      realtimeSwitch.checked = false;
      renderConfirm.returnValue = "";
      renderConfirm.showModal();
    });
    renderConfirm.addEventListener("close", () => {
      hs.realtime = renderConfirm.returnValue === "confirm";
      realtimeSwitch.checked = hs.realtime;
      if (hs.eng) hs.eng.setRealtime(hs.realtime);
    });
    $("hs-tpls").innerHTML = HW_THEMES.map(([k, n, c]) => `<button type="button" role="tab" data-tpl="${k}"><i style="background:${c}"></i>${n}</button>`).join("");
    $("hs-q").innerHTML = HW_QUALITY.map(([k, n]) => `<button type="button" data-q="${k}">${n}</button>`).join("");
    $("hs-dock").innerHTML = HW_ORDER.map((k, i) => `<button type="button" data-hw="${k}" title="${HW_LABELS[k]}（${i + 1}）"><kbd>${i + 1}</kbd><span>${HW_LABELS[k].replace(" 处理器", "").replace(" 显卡", "").replace(" / 磁盘", "")}</span></button>`).join("");
    $("hs-tpls").addEventListener("click", (e) => { const b = e.target.closest("button[data-tpl]"); if (!b) return; S.hw_tpl = b.dataset.tpl; save({ hw_tpl: S.hw_tpl }); if (hs.eng) hs.eng.setTheme(S.hw_tpl); hsSync(); });
    $("hs-q").addEventListener("click", (e) => { const b = e.target.closest("button[data-q]"); if (!b) return; S.hw_quality = b.dataset.q; save({ hw_quality: S.hw_quality }); hsSync(); if (hs.eng) hs.eng.setQuality(S.hw_quality); });
    $("hs-dock").addEventListener("click", (e) => { const b = e.target.closest("button[data-hw]"); if (b && hs.eng) hs.eng.select(b.dataset.hw); });
    // 6.9.3+：名称按钮停留 ≥0.4s 才触发 3D 高光浮起，与场景内悬停逻辑一致
    let _hsDockTimer = 0, _hsDockKey = null;
    $("hs-dock").addEventListener("pointerover", (e) => {
      const b = e.target.closest("button[data-hw]"); const k = b && b.dataset.hw;
      if (k === _hsDockKey) return;
      clearTimeout(_hsDockTimer); _hsDockKey = k;
      if (!k) { if (hs.eng) hs.eng.highlight(null); return; }
      _hsDockTimer = setTimeout(() => { if (_hsDockKey === k && hs.eng) hs.eng.highlight(k); }, 400);
    });
    $("hs-dock").addEventListener("pointerleave", () => {
      clearTimeout(_hsDockTimer); _hsDockKey = null; if (hs.eng) hs.eng.highlight(null);
    });
    $("hs-fps").addEventListener("change", (e) => { S.hw_fps = +e.target.value || 0; save({ hw_fps: S.hw_fps }); if (hs.eng) hs.eng.setMaxFps(S.hw_fps); });
    $("hs-gl").addEventListener("change", (e) => { S.hw_backend = e.target.value; save({ hw_backend: S.hw_backend }); hs.glFallback = false; if (hs.eng) hsReboot(); });
    $("hs-explode").addEventListener("click", () => { if (!hs.eng) return; const ex = hs.eng.toggleExplode(); $("hs-explode").textContent = ex ? "组装" : "拆解"; });
    $("hs-home").addEventListener("click", () => { hsClose(); if (hs.eng) hs.eng.back(); });
    $("hs-card-x").addEventListener("click", () => hsClose());
    document.addEventListener("keydown", (e) => {
      if (S.ui_skin !== "hardware3d" || e.target.closest("input,select,textarea")) return;
      if (e.key === "Escape" && hs.open) hsClose();
      else if (/^[1-9]$/.test(e.key) && hs.eng) hs.eng.select(HW_ORDER[+e.key - 1]);
      else if ((e.key === "e" || e.key === "E") && hs.eng) $("hs-explode").click();
    });
  }
  function applySkin(changed) {
    const skin = SKIN_IDS.includes(S.ui_skin) ? S.ui_skin : "liquid", cfg = SKINS[skin];
    S.ui_skin = skin;
    document.body.dataset.uiSkin = skin;
    document.documentElement.dataset.uiSkin = skin;
    const picker = $("st-skin");
    if (picker && picker.value !== skin) picker.value = skin;
    document.body.classList.toggle("has-tags", !!cfg.tags);
    PANE_KEYS.forEach((k, i) => { if (cfg.tags) panes[k].dataset.tag = cfg.tags[i]; else delete panes[k].dataset.tag; });
    if (changed && cfg.theme && !S.custom_bg && S.theme !== cfg.theme) { S.theme = cfg.theme; save({ theme: S.theme }); applyTheme(); }
    else applyGaugeOverride();
    applyZ(); hudTick(); renderHardwareScene();
  }
  const skinPicker = $("st-skin");
  if (skinPicker) skinPicker.addEventListener("change", () => {
    S.ui_skin = SKIN_IDS.includes(skinPicker.value) ? skinPicker.value : "liquid";
    applySkin(true); layout(); save({ ui_skin: S.ui_skin }); syncFoldVals();
    if (D && S.ui_skin !== "hardware3d") update(D);     // 6.8.8：从硬件交互切回时立即补画监控卡片
  });
  // 皮肤会覆盖配色；用户在设置里选了仪表颜色时，仪表颜色仍以用户选择为准
  function applyGaugeOverride() {
    const bs = document.body.style;
    for (const v of ["--accent", "--accent-lo", "--accent-hi"]) bs.removeProperty(v);
    if (!S.gauge_color) return;
    bs.setProperty("--accent", S.gauge_color);
    bs.setProperty("--accent-lo", mix(S.gauge_color, "#000000", 0.38));
    bs.setProperty("--accent-hi", mix(S.gauge_color, "#ffffff", 0.55));
  }

  // ------------------------------------------------------------------ 标题栏状态条（时钟 / 运行时间 / 状态 / 三项占用）
  const T_START = Date.now();
  const pad2 = (n) => String(n).padStart(2, "0");
  function hudTick() {
    const now = new Date(), cfg = SKINS[S.ui_skin] || SKINS.liquid;
    $("hud-clock").textContent = `${pad2(now.getHours())}:${pad2(now.getMinutes())}:${pad2(now.getSeconds())}`;
    $("hud-date").textContent = `${now.getFullYear()}-${pad2(now.getMonth() + 1)}-${pad2(now.getDate())}`;
    const up = Math.floor((Date.now() - T_START) / 1000);
    $("hud-up").textContent = `${pad2(Math.floor(up / 3600))}:${pad2(Math.floor(up / 60) % 60)}:${pad2(up % 60)}`;
    let alarm = false;
    if (D && D.cpu) {
      const c = D.cpu, g = D.gpu || {}, m = D.mem || {};
      alarm = c.load >= 80 || (c.temp != null && c.temp >= 80) || m.percent >= 80 || (g.connected && ((g.temperature ?? 0) >= 80 || (g.load ?? 0) >= 80));
      $("hud-cpu").textContent = Math.round(c.load) + "%";
      $("hud-gpu").textContent = g.connected && g.load != null ? Math.round(g.load) + "%" : NA;
      $("hud-mem").textContent = Math.round(m.percent) + "%";
    }
    const st = $("hud-state"); st.classList.toggle("alarm", alarm);
    st.querySelector("span").textContent = cfg.state[alarm ? 1 : 0];
    sbClock(alarm, cfg.state[alarm ? 1 : 0], $("hud-up").textContent);
  }
  setInterval(hudTick, 1000);

  // ------------------------------------------------------------------ 全屏顶部状态栏（Beta6.7.2）
  // 全屏时在顶部显示一条胶囊状态栏：图块按主界面窗格的排列顺序（先上后下、从左到右）生成，
  // 每块是对应窗格的微缩版；点击图块让主界面对应窗格闪一下，悬停显示详情。
  const WEEK = "日一二三四五六";
  const sb = { key: "", tiles: {}, order: "" };
  const sbDock = $("sb-dock");
  function sbTile(id, cls, html, tipKey, target) {
    const t = document.createElement("div");
    t.className = "sb-t " + cls; t.dataset.sb = id; t.innerHTML = html;
    if (tipKey) t.dataset.tip = tipKey;
    if (target) t.onclick = () => { const el = target(); if (!el) return; el.classList.remove("sb-flash"); void el.offsetWidth; el.classList.add("sb-flash"); };
    return t;
  }
  const paneOf = (id) => () => { const e = $(id); return e && (e.closest(".pane") || e); };
  const sparkSvg = () => `<svg class="sb-spark" viewBox="0 0 60 20" preserveAspectRatio="none"><path class="fill"/><path class="line"/></svg>`;
  function sbBuild() {
    const d = D || {}, c = d.cpu || {}, disks = d.disks || [];
    sb.tiles = {}; sbDock.innerHTML = "";
    const add = (id, t, ring) => { sb.tiles[id] = { el: t, ring }; return t; };
    const ringTile = (id, cls, inner, tip, target, opt, extra = "") => {
      const t = sbTile(id, cls, `<div class="sb-ring">${inner}</div>${extra}`, tip, target);
      return add(id, t, mkRing(t.querySelector(".sb-ring"), opt));
    };
    ringTile("cpu", "sb-cpu", `<b class="num">--</b>`, "sb-cpu", paneOf("cpu-ring"), { span: 270, sw: 11, grad: true },
      `<div class="sb-tx"><b>CPU<span class="num">--</span></b><small class="num">--</small></div>${sparkSvg()}`);
    const n = (c.cores || []).length;
    add("core", sbTile("core", "sb-core", `<div class="sb-bars">${"<i></i>".repeat(n)}</div><div class="sb-tx"><b>核心</b><small class="num">${c.physical ?? "-"}C/${c.logical ?? "-"}T</small></div>`,
      "sb-core", paneOf("cores")));
    ringTile("gpu", "sb-gpu", `<b class="num">--</b>`, "sb-gpu", () => gpuG.load.el.closest(".pane") || gpuG.load.el, { span: 270, sw: 11, grad: true },
      `<div class="sb-tx"><b>GPU<span class="num">--</span></b><small class="num">--</small></div>${sparkSvg()}`);
    ringTile("mem", "sb-mem", `<b class="num">--</b>`, "mem", paneOf("mem-ring"), { span: 360, sw: 11, grad: true },
      `<div class="sb-tx"><b>内存<span class="num">--</span></b><small class="num">--</small></div>${sparkSvg()}`);
    // 6.7.9：CPU 风扇（含水泵）/ GPU 风扇图块，风扇图标按转速旋转
    for (const [k, lab] of [["cpu", "CPU 风扇"], ["gpu", "GPU 风扇"]].filter(([k]) => (k === "cpu" ? fanHas.cpu || fanHas.pump : fanHas.gpu)))
      ringTile("fan:" + k, "sb-fan", `<i class="ic spin" style="--i:url(icons/fan.svg)"></i>`, "sb-fan-" + k,
        () => { const e = k === "gpu" || widgetsOn ? fanG[k].el : $("cpu-fan"); return e && (e.closest(".pane") || e); }, { span: 300, sw: 11, grad: true },
        `<div class="sb-tx"><b>${lab}</b><small class="num">--</small></div>`);
    for (const x of disks) {
      const card = () => diskCards[x.mount] && diskCards[x.mount].el;
      ringTile("disk:" + x.mount, "sq sb-disk", `<b class="num"><span>${x.mount.replace(/[\\/]$/, "")}</span><em>--</em></b>`, "disk-" + x.mount,
        () => { const e = card(); return e && (e.closest(".pane") || e); }, { span: 270, sw: 12, grad: true });
    }
    sb.key = sbKey(); sb.order = ""; sbArrange(); sbUpdate();
  }
  // 6.7.6：卡片文字区宽度只增不减，数值位数变化（如 9% → 100%）不再让卡片忽宽忽窄；适配屏幕时也不会来回晃动
  // 6.8.1：锁定的宽度按图块记住，状态栏重建（风扇 / 磁盘增减）后沿用，不会先变窄再变宽
  const sbMinW = {};
  function sbLockW() {
    for (const tx of sbDock.querySelectorAll(".sb-t:not(.sb-lift) .sb-tx")) {
      if (!tx.offsetParent) continue;
      const id = tx.closest(".sb-t").dataset.sb, lv = document.body.classList.contains("sb-l1") ? 1 : 0, key = id + "|" + lv;
      if (!tx.dataset.mw && sbMinW[key]) { tx.dataset.mw = sbMinW[key]; tx.style.minWidth = sbMinW[key] + "em"; }
      const em = parseFloat(getComputedStyle(tx).fontSize) || 16, w = tx.scrollWidth / em;
      if (w > (+tx.dataset.mw || 0) + 0.02) { tx.dataset.mw = w.toFixed(3); tx.style.minWidth = w.toFixed(3) + "em"; }
      sbMinW[key] = tx.dataset.mw;
    }
  }
  // 6.8.1：状态栏只关心有没有 CPU / GPU 风扇图块；探测进度、第二风扇有无等变化不再触发整条状态栏重建
  const sbKey = () => D ? `${(D.cpu?.cores || []).length}|${(D.disks || []).map((x) => x.mount).join(",")}|${+(fanHas.cpu || fanHas.pump)}${+fanHas.gpu}` : "";
  // 6.8.1：转速按 4 位等宽显示（不足 4 位前面补数字宽度的空格 U+2007），998 ↔ 1002 RPM 时文字宽度不变
  const rpm4 = (v) => String(Math.round(v)).padStart(4, "\u2007");
  // 固定图块：左侧徽章、右侧分隔线与退出全屏；状态、时钟和窗格图块一样可以拖动
  const sbFixed = (() => {
    const logo = sbTile("logo", "sq sb-logo", `<i></i><em>PRM</em>`, "sb-logo", null);   // 6.7.8：图标下方加“PRM”
    // 单击 / 双击 / 三击由下面徽章的 click 监听统一区分（等 0.3 秒看是否还有下一击）
    const sep = document.createElement("div"); sep.className = "sb-sep";
    const state = sbTile("state", "sb-state", `<div class="led"></div><div class="sb-tx"><b>运行正常</b><small class="num">已运行 00:00:00</small></div>`, "hud-state", null);
    const clock = sbTile("clock", "sb-clock", `<b class="num">--:--</b><small>--</small>`, null, null);
    const pin = sbTile("pin", "sq sb-pin", `<i class="ic" style="--i:url(icons/pin.svg)"></i>`, "sb-pin", null);
    pin.onclick = () => sbPin(!S.sb_pin);
    const exit = sbTile("exit", "sq sb-exit", `<i class="ic" style="--i:url(icons/exitfull.svg)"></i>`, "b-full", null);
    exit.onclick = () => MINI ? post("/api/window?act=mini_restore") : toggleFull(false);
    return { logo, sep, state, clock, pin, exit };
  })();
  // 可拖动的图块：窗格微缩图块 + 状态 + 时钟
  const sbMovable = () => ({ ...Object.fromEntries(Object.entries(sb.tiles).map(([k, v]) => [k, v.el])), state: sbFixed.state, clock: sbFixed.clock });
  // 默认顺序按主界面实际位置：窗格顶边相差不到屏幕高度 15% 的算同一行，行内从左到右；
  // 用户拖动过（sb_order）就按用户的顺序，新出现的图块（例如新插入的硬盘）按默认顺序补在后面
  function sbDefaultOrder() {
    const H = innerHeight, items = [];
    for (const id of Object.keys(sb.tiles)) {
      const src = { cpu: () => $("cpu-ring"), core: () => $("cores"), gpu: () => gpuG.load.el, mem: () => $("mem-ring"),
        "fan:cpu": () => (widgetsOn ? fanG.cpu.el : $("cpu-fan")), "fan:gpu": () => fanG.gpu.el }[id]
        || (() => diskCards[id.slice(5)] && diskCards[id.slice(5)].el);
      const e = src(), pane = e && (e.closest(".pane") || e);
      const r = e ? e.getBoundingClientRect() : { left: 1e6, width: 0 }, pr = pane ? pane.getBoundingClientRect() : { top: 1e6 };
      items.push({ id, top: pr.top, x: r.left + r.width / 2 });
    }
    items.sort((a, b) => a.top - b.top);
    let row = 0, rowTop = items.length ? items[0].top : 0;
    for (const it of items) { if (it.top - rowTop > H * 0.15) { row++; rowTop = it.top; } it.row = row; }
    items.sort((a, b) => a.row - b.row || a.x - b.x);
    return [...items.map((i) => i.id), "state", "clock"];
  }
  function sbArrange() {
    if (sbDrag) return;
    const def = sbDefaultOrder(), saved = Array.isArray(S.sb_order) ? S.sb_order : null;
    let ids = def;
    if (saved) ids = [...saved.filter((k) => def.includes(k)), ...def.filter((k) => !saved.includes(k))];
    const order = ids.join("|");
    if (order === sb.order && sbDock.childElementCount) return;
    sb.order = order;
    const m = sbMovable();
    sbDock.replaceChildren(sbFixed.logo, ...(sbQuick && sbQuick.isConnected ? [sbQuick] : []), ...ids.map((k) => m[k]), sbFixed.sep, sbFixed.pin, sbFixed.exit, sbGrip);
    sbPlace();
  }

  // ---- 拖动换位置：按住图块拖动，原位置留下虚线空位，空位随鼠标在图块间移动（其余图块平滑让位），松开后图块吸附进空位
  let sbDrag = null;
  function sbFlip(els, mutate) {
    const V = sbVertical(), pos = (e) => V ? e.getBoundingClientRect().top : e.getBoundingClientRect().left;
    const before = new Map(els.map((e) => [e, pos(e)]));
    mutate();
    for (const e of els) {
      const dx = before.get(e) - pos(e); if (!dx) continue;
      e.animate([{ transform: V ? `translateY(${dx}px)` : `translateX(${dx}px)` }, { transform: "none" }], { duration: 180, easing: "cubic-bezier(.2,.8,.3,1)" });
    }
  }
  sbDock.addEventListener("pointerdown", (e) => {
    const t = e.target.closest(".sb-t"); if (!t || e.button !== 0) return;
    const id = t.dataset.sb; if (!(id in sbMovable())) return;
    sbDrag = { t, id, x0: e.clientX, y0: e.clientY, on: false, pid: e.pointerId };
  });
  addEventListener("pointermove", (e) => {
    const d = sbDrag; if (!d) return;
    if (!d.on) {
      if (Math.hypot(e.clientX - d.x0, e.clientY - d.y0) < 5) return;
      const r = d.t.getBoundingClientRect();
      d.on = true; d.dx = d.x0 - r.left; d.dy = d.y0 - r.top;
      d.ghost = document.createElement("div"); d.ghost.className = "sb-ghost";
      d.ghost.style.width = r.width + "px"; d.ghost.style.height = r.height + "px";
      d.t.replaceWith(d.ghost);
      d.t.classList.add("sb-lift"); d.t.style.width = r.width + "px"; d.t.style.height = r.height + "px";
      document.body.appendChild(d.t); d.t.style.fontSize = getComputedStyle(sbDock).fontSize; document.body.classList.add("sb-dragging");
      tip.classList.add("hidden");
    }
    const dockR = sbDock.getBoundingClientRect(), V = sbVertical();
    // 只能沿状态栏方向移动，另一个方向留一点手感
    const x = V ? clamp(e.clientX - d.dx, dockR.left - 14, dockR.left + 18) : clamp(e.clientX - d.dx, 4, innerWidth - d.t.offsetWidth - 4);
    const y = V ? clamp(e.clientY - d.dy, 4, innerHeight - d.t.offsetHeight - 4) : clamp(e.clientY - d.dy, dockR.top - 14, dockR.top + 18);
    d.t.style.left = x + "px"; d.t.style.top = y + "px";
    // 找插入位置：图块中心越过某个可移动图块的中线就把空位挪过去
    const cx = V ? y + d.t.offsetHeight / 2 : x + d.t.offsetWidth / 2, mv = [...sbDock.children].filter((c) => c !== d.ghost && c.dataset.sb in sbMovable());
    let before = null;
    for (const c of mv) { const r = c.getBoundingClientRect(); if (cx < (V ? r.top + r.height / 2 : r.left + r.width / 2)) { before = c; break; } }
    const ref = before || sbFixed.sep;
    if (d.ghost.nextElementSibling !== ref) sbFlip(mv, () => sbDock.insertBefore(d.ghost, ref));
  });
  function sbDrop() {
    const d = sbDrag; if (!d) return;
    sbDrag = null;
    if (!d.on) return;
    const g = d.ghost.getBoundingClientRect(), r = d.t.getBoundingClientRect();
    d.t.animate([{ transform: `translate(${r.left - g.left}px, ${r.top - g.top}px) scale(1.1)` }, { transform: "none" }],
      { duration: 220, easing: "cubic-bezier(.3,1.4,.5,1)" });        // 吸附进空位的回弹
    d.t.classList.remove("sb-lift"); d.t.style.left = d.t.style.top = d.t.style.width = d.t.style.height = d.t.style.fontSize = "";
    d.ghost.replaceWith(d.t); document.body.classList.remove("sb-dragging");
    d.t.onclickCapture = null; d.t.dataset.justDragged = "1"; setTimeout(() => delete d.t.dataset.justDragged, 0);
    const ids = [...sbDock.children].map((c) => c.dataset.sb).filter((k) => k in sbMovable());
    sb.order = ids.join("|"); save({ sb_order: ids });
  }
  addEventListener("pointerup", sbDrop); addEventListener("pointercancel", sbDrop);
  // 拖动结束时不要触发图块的单击（定位窗格）
  sbDock.addEventListener("click", (e) => { const t = e.target.closest(".sb-t"); if (t && t.dataset.justDragged) e.stopImmediatePropagation(); }, true);

  // ---- 6.7.4：停靠边缘、大小、适配屏幕
  // sb_edge：top / bottom / left / right；sb_t：状态栏中心在这条边上的位置（0～1）；sb_scale：大小 0.7～1.6；sb_fit：适配屏幕
  const SB_M = 8;                                   // 离屏幕边缘的距离（px）
  // 6.7.6：sb_edge = "float" 时状态栏悬停在任意位置（sb_fx / sb_fy：左上角占屏幕宽高的比例），不自动隐藏
  const sbEdge = () => (["top", "bottom", "left", "right", "float"].includes(S.sb_edge) ? S.sb_edge : "top");
  const sbFloat = () => sbEdge() === "float";
  const sbStay = () => !!S.sb_pin || sbFloat();        // 固定或悬停：一直显示
  const SB_SNAP = 96;                                  // 拖动时鼠标离屏幕边缘多近才吸附（px）
  // 菜单 / 小窗口加大的方向：悬停时按状态栏在屏幕上半还是下半决定
  const sbMenuEdge = () => (sbFloat() ? ((+S.sb_fy || 0) > 0.5 ? "bottom" : "top") : sbEdge());
  const sbVertical = () => sbEdge() === "left" || sbEdge() === "right";
  let sbFitScale = 1;
  const sbScale = () => (S.sb_fit ? sbFitScale : clamp(+S.sb_scale || 1, 0.7, 1.6));
  const sbGrip = document.createElement("div");
  sbGrip.className = "sb-grip"; sbGrip.dataset.tip = "sb-grip";
  const sbBar = $("sbar");
  // ---- 6.7.4 起：独立小状态栏窗口（?mini）。窗口大小 = 状态栏大小 + 四周留白；位置、自动隐藏由 Python 端摆放窗口实现
  const MINI_PAD = 0;               // 窗口按状态栏圆角裁剪，四周不留白
  let miniLast = "";
  function miniGeo(force) {
    if (!MINI) return;
    // 6.8.0 修复：拖动小状态栏窗口时不发送窗口摆放。每秒的数据刷新（图块文字变宽、风扇图块增减）会触发 sbPlace → miniGeo，
    // Python 端按“上次保存的” fx / fy 摆放窗口，把正在拖动的窗口拉回原处，表现为卡顿、不跟手。松开后 pointerup 会强制重新摆放。
    if (sbMove && sbMove.on) return;
    // 6.8.1：调整长度时窗口已一次性放大，只更新裁剪区域；松开后再摆放
    if (sbSize && sbSize.on && !sbSize.scale) return;
    const dpr = devicePixelRatio || 1;
    const w = Math.ceil(sbDock.offsetWidth + MINI_PAD * 2), h = Math.ceil(sbDock.offsetHeight + MINI_PAD * 2);
    const hide = !document.body.classList.contains("sb-open") && !sbStay() && !sbMove && !sbSize && !sbDrag && !sbMenuOpen();
    const rad = parseFloat(getComputedStyle(sbDock).borderTopLeftRadius) || 0;
    let q = `w=${w}&h=${h}&r=${rad.toFixed(1)}&dpr=${dpr}&edge=${sbEdge()}&t=${clamp(S.sb_t ?? 0.5, 0, 1)}&hide=${hide ? 1 : 0}`;
    if (sbFloat()) q += `&fx=${clamp(+S.sb_fx || 0, 0, 1).toFixed(4)}&fy=${clamp(+S.sb_fy || 0, 0, 1).toFixed(4)}&mdir=${sbMenuEdge()}`;
    if (sbMenuEx && sbMenuOpen()) {            // 菜单区域：窗口加大的尺寸 + 菜单在窗口里的位置（裁剪区域 = 状态栏 ∪ 菜单）
      // 用布局尺寸（不受弹出动画的缩放影响）
      const mx = sbBar.offsetLeft + sbMenu.offsetLeft, my = sbBar.offsetTop + sbMenu.offsetTop;
      q += `&ex=${sbMenuEx}&mx=${Math.max(0, mx)}&my=${Math.max(0, my)}&mw=${sbMenu.offsetWidth}&mh=${sbMenu.offsetHeight}&mr=${parseFloat(getComputedStyle(sbMenu).borderTopLeftRadius) || 0}`;
    }
    if (q === miniLast && !force) return;
    miniLast = q; miniSend(q);
  }
  // 6.8.1：窗口摆放请求同一时间只发一个；忙时只保留最新的一次，完成后再发（拖动 / 缩放中不堆积、不乱序）
  let miniBusy = false, miniPend = null;
  function miniSend(q) {
    if (miniBusy) { miniPend = q; return; }
    miniBusy = true;
    post("/api/window?act=mini_geo&" + q).finally(() => { miniBusy = false; if (miniPend) { const n = miniPend; miniPend = null; miniSend(n); } });
  }
  // 6.7.9：状态栏长度（sb_len）：0 = 只留 PRM 徽章；1 = 徽章 + 图钉 / 退出；1 + k = 再加前 k 个图块；null = 全部显示
  function sbApplyLen() {
    const mv = [...sbDock.children].filter((c) => c.dataset.sb in sbMovable()), M = mv.length;
    const n = S.sb_len == null ? M + 1 : clamp(Math.round(S.sb_len), 0, M + 1);
    mv.forEach((t, i) => t.classList.toggle("sb-hide", i >= n - 1));
    for (const e of [sbFixed.sep, sbFixed.pin, sbFixed.exit]) e.classList.toggle("sb-hide", n < 1);
    const hid = M + 1 - n;
    if (hid > 0) sbGrip.dataset.more = "+" + (n < 1 ? M : M - (n - 1)); else delete sbGrip.dataset.more;
    document.body.classList.toggle("sb-logo-only", n < 1);
    return { n, M };
  }
  function sbPlace() {
    if (!document.body.classList.contains("sb-on")) return;
    if (sbSize && sbSize.on && !sbSize.scale) return;      // 6.8.1：调整长度中由 sbApplyPartial 控制，不重新排版
    sbApplyLen();
    const edge = sbEdge(), V = sbVertical();
    // 独立小状态栏窗口按整个屏幕（工作区）计算适配尺寸；窗口本身的位置由 Python 端按停靠边摆放
    const W = MINI ? screen.availWidth : innerWidth, H = MINI ? screen.availHeight : innerHeight;
    document.body.classList.toggle("sb-v", V);
    sbBar.dataset.edge = edge;
    // 适配屏幕：先按 1 倍量出自然尺寸，再放大到刚好铺满这条边（最大 1.8 倍），剩余空间由宽图块分摊
    sbDock.classList.remove("fit"); sbDock.style.width = sbDock.style.height = "";
    if (S.sb_fit) {
      sbBar.style.fontSize = "1rem";
      const nat = V ? sbDock.offsetHeight : sbDock.offsetWidth, avail = (V ? H : W) - SB_M * 2;
      sbFitScale = clamp(avail / Math.max(1, nat), 0.6, V ? 1.35 : 1.8);     // 竖排时限制放大，免得太宽挡住主界面
      sbBar.style.fontSize = sbFitScale + "rem";
      sbDock.classList.add("fit");
      const em = parseFloat(getComputedStyle(sbBar).fontSize);
      if (V) sbDock.style.height = avail / em + "em"; else sbDock.style.width = avail / em + "em";
    } else sbBar.style.fontSize = sbScale() + "rem";
    const w = sbDock.offsetWidth, h = sbDock.offsetHeight, t = clamp(S.sb_t ?? 0.5, 0, 1);
    let x, y;
    if (edge === "float") { x = clamp((+S.sb_fx || 0) * W, 0, W - w); y = clamp((+S.sb_fy || 0) * H, 0, H - h); }
    else if (V) { y = clamp(t * H - h / 2, SB_M, H - h - SB_M); x = edge === "left" ? SB_M : W - w - SB_M; }
    else { x = clamp(t * W - w / 2, SB_M, W - w - SB_M); y = edge === "top" ? SB_M : H - h - SB_M; }
    if (MINI) {                         // 右键菜单打开时窗口朝屏幕内侧加大：停靠底部 / 右侧时状态栏要往后挪
      const me = sbMenuEdge();
      sbBar.style.left = (me === "right" ? sbMenuEx : 0) + "px"; sbBar.style.top = (me === "bottom" ? sbMenuEx : 0) + "px";
      miniGeo(); syncSbUI(); return;
    }
    if (!sbMove || !sbMove.on) { sbBar.style.left = x + "px"; sbBar.style.top = y + "px"; }
    // 收起时露在边缘的小把手，跟着状态栏的位置
    const hd = $("sb-handle"); hd.dataset.edge = edge;
    if (V) { hd.style.top = y + h / 2 + "px"; hd.style.left = edge === "left" ? "0" : ""; hd.style.right = edge === "right" ? "0" : ""; hd.style.bottom = ""; }
    else { hd.style.left = x + w / 2 + "px"; hd.style.top = edge === "top" ? "0" : ""; hd.style.bottom = edge === "bottom" ? "0" : ""; hd.style.right = ""; }
    syncSbUI();
  }
  addEventListener("resize", () => { if (!(sbSize && sbSize.on && !sbSize.scale)) sbPlace(); });

  // ---- 自动隐藏：鼠标碰到停靠的屏幕边缘时滑出，离开状态栏后收起；单击边缘小把手或状态栏里的图钉可固定
  let sbHideTimer = 0;
  function sbOpen(on) {
    clearTimeout(sbHideTimer); sbHideTimer = 0;
    document.body.classList.toggle("sb-open", on || sbStay());
    miniGeo();
  }
  // 小状态栏窗口：收起时窗口只在屏幕边缘露出 3 像素，鼠标碰到即滑出；离开窗口 0.45 秒后收起
  {
    document.documentElement.addEventListener("mouseenter", () => MINI && sbOpen(true));
    document.documentElement.addEventListener("mouseleave", () => {
      if (!MINI || sbStay() || sbDrag || sbMove || sbSize || sbMenuOpen()) return;
      clearTimeout(sbHideTimer);
      sbHideTimer = setTimeout(() => { sbHideTimer = 0; document.body.classList.remove("sb-open"); miniGeo(); }, 450);
    });
  }
  function sbPin(on) {
    save({ sb_pin: !!on }); document.body.classList.toggle("sb-pinned", !!on); sbOpen(true); syncSbUI();
  }
  function sbAtEdge(e) {
    const ed = sbEdge();
    if (ed === "float") return false;
    return ed === "top" ? e.clientY <= 6 : ed === "bottom" ? e.clientY >= innerHeight - 7 : ed === "left" ? e.clientX <= 6 : e.clientX >= innerWidth - 7;
  }
  addEventListener("mousemove", (e) => {
    const bc = document.body.classList;
    if (!bc.contains("sb-on") || sbMove || sbSize || MINI) return;
    if (sbAtEdge(e)) return sbOpen(true);
    if (!bc.contains("sb-open") || sbStay() || sbDrag) return;
    const r = sbDock.getBoundingClientRect();
    const near = e.clientY > r.top - 36 && e.clientY < r.bottom + 36 && e.clientX > r.left - 36 && e.clientX < r.right + 36;
    if (near) { clearTimeout(sbHideTimer); sbHideTimer = 0; }
    else if (!sbHideTimer) sbHideTimer = setTimeout(() => { sbHideTimer = 0; if (!sbStay() && !sbDrag) bc.remove("sb-open"); }, 450);
  });
  document.documentElement.addEventListener("mouseleave", (e) => { if (document.body.classList.contains("sb-on") && sbAtEdge(e)) sbOpen(true); });
  $("sb-handle").onclick = () => sbPin(!S.sb_pin);

  // ---- 移动：按住左侧徽章拖动，状态栏跟着鼠标走；松开后吸附到最近的屏幕边缘（上 / 下 / 左 / 右）
  let sbMove = null;
  const sbSnap = $("sb-snap"), sbBadge = $("sb-badge");
  const EDGE_NAME = { top: "顶部", bottom: "底部", left: "左侧", right: "右侧", float: "悬停" };
  function nearestEdge(cx, cy, W = innerWidth, H = innerHeight) {
    const d = { top: cy / H, bottom: 1 - cy / H, left: cx / W, right: 1 - cx / W };
    return Object.entries(d).sort((a, b) => a[1] - b[1])[0][0];
  }
  function miniMovePump(m) {
    if (m.busy || m.raf || m.native || m.pending) return;
    m.raf = requestAnimationFrame(() => {
      m.raf = 0;
      if (m.native || m.pending || (m.nx === m.sentX && m.ny === m.sentY)) return;
      m.sentX = m.nx; m.sentY = m.ny; m.busy = true;
      post(`/api/window?act=mini_move&x=${m.sentX}&y=${m.sentY}`).finally(() => { m.busy = false; if (m.nx !== m.sentX || m.ny !== m.sentY) miniMovePump(m); });
    });
  }
  // 6.8.1：小状态栏窗口优先用 Windows 原生拖动（和拖标题栏一样由系统移动窗口，完全跟手、不经过网页和 HTTP）。
  // 鼠标按住徽章移动超过 6 像素后请求 mini_drag；Python 端进入系统拖动循环，松开后调用 rm.miniDragEnd 交回位置。
  // 原生拖动不可用（浏览器预览、请求失败）时退回网页驱动的 mini_move（只移动、不改尺寸、异步）。
  function miniNativeDrag(m, e) {
    try { sbFixed.logo.releasePointerCapture(e.pointerId); } catch (_) {}
    m.pending = true;
    post("/api/window?act=mini_drag").then((r) => {
      if (sbMove !== m) return;                    // 已经收尾（miniDragEnd 先到了）
      m.pending = false;
      if (r && r.drag) { m.native = true; m.nt = performance.now(); return; }
      if (m.up) return sbMoveEnd(m, sbMoveResult(m));
      miniMovePump(m);
    });
  }
  const sbMoveResult = (m) => (m.edge === "float" ? { edge: "float", fx: m.fx, fy: m.fy } : m.edge ? { edge: m.edge, t: m.t } : {});
  // 拖动收尾：保存停靠边 / 悬停位置，恢复动画，重新摆放并刷新一次图块（拖动中暂停了曲线和动画）
  function sbMoveEnd(m, o) {
    if (sbMove === m) sbMove = null;
    if (m && m.raf) cancelAnimationFrame(m.raf);
    document.body.classList.remove("sb-moving", "sb-floathint");
    sbFixed.logo.dataset.justDragged = "1"; setTimeout(() => delete sbFixed.logo.dataset.justDragged, 0);
    if (o.edge === "float") save({ sb_edge: "float", sb_fx: +clamp(o.fx || 0, 0, 1).toFixed(4), sb_fy: +clamp(o.fy || 0, 0, 1).toFixed(4) });
    else if (o.edge) save({ sb_edge: o.edge, sb_t: +clamp(o.t, 0, 1).toFixed(4) });
    sb.order = ""; sbArrange(); sbPlace(); sbOpen(true); miniGeo(true); sbUpdate();
  }
  // 原生拖动结束（Python 端调用）。d：窗口左上角 wx / wy、尺寸 ww / wh、鼠标 cx / cy、工作区 l / t / r / b，均为物理像素
  function miniDragEnd(d) {
    const m = sbMove && sbMove.on ? sbMove : null;
    if (!m || !d) { if (m) sbMoveEnd(m, {}); return; }
    const dpr = devicePixelRatio || 1, W = Math.max(1, d.r - d.l), H = Math.max(1, d.b - d.t);
    const px = d.cx - d.l, py = d.cy - d.t, dist = Math.min(px, py, W - px, H - py) / dpr;
    let o;
    if (!m.free && dist <= SB_SNAP) {
      const ed = nearestEdge(px, py, W, H);   // 沿这条边的位置取窗口中心：松开后状态栏只是平移贴边，不跳到鼠标处
      o = { edge: ed, t: ed === "left" || ed === "right" ? (d.wy + d.wh / 2 - d.t) / H : (d.wx + d.ww / 2 - d.l) / W };
    } else o = { edge: "float", fx: (d.wx - d.l) / W, fy: (d.wy - d.t) / H };
    sbMoveEnd(m, o);
  }
  sbFixed.logo.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    const r = sbBar.getBoundingClientRect();
    sbMove = { x0: e.clientX, y0: e.clientY, dx: e.clientX - r.left, dy: e.clientY - r.top, on: false, free: sbFloat(),   // 6.7.7：free = 悬停模式，拖到哪停到哪，不吸附边缘
      sx: e.screenX - screenX, sy: e.screenY - screenY };          // 小状态栏窗口：鼠标相对窗口左上角的位置
    if (MINI) sbFixed.logo.setPointerCapture(e.pointerId);         // 鼠标移出窗口也能继续拖
    e.stopPropagation();
  });
  addEventListener("pointermove", (e) => {
    const m = sbMove; if (!m) return;
    if (!m.on) {
      if (Math.hypot(e.clientX - m.x0, e.clientY - m.y0) < 6) return;
      m.on = true; document.body.classList.add("sb-moving"); tip.classList.add("hidden");
      sbHovOff();
      if (MINI) miniNativeDrag(m, e);
    }
    if (MINI) {
      // 原生拖动中网页收不到鼠标事件；拖动循环结束后若迟迟没有收尾（例如 evaluate_js 失败），鼠标已松开就按当前窗口位置收尾
      if (m.native) {
        if (!e.buttons && performance.now() - m.nt > 800)
          sbMoveEnd(m, m.free || sbFloat() ? { edge: "float", fx: (screenX - screen.availLeft) / screen.availWidth, fy: (screenY - screen.availTop) / screen.availHeight } : {});
        return;
      }
      // 退回方式：整个小窗口跟着鼠标走（按物理像素发给 Python）；松开时：靠近屏幕边缘吸附，否则悬停在松开的位置
      const dpr = devicePixelRatio || 1, AW = screen.availWidth, AH = screen.availHeight;
      const px = e.screenX - screen.availLeft, py = e.screenY - screen.availTop, ed = nearestEdge(px, py, AW, AH);
      const dist = Math.min(px, py, AW - px, AH - py);
      if (dist <= SB_SNAP && !m.free) { m.edge = ed; m.t = ed === "left" || ed === "right" ? py / AH : px / AW; }
      else { m.edge = "float"; m.fx = (px - m.sx) / AW; m.fy = (py - m.sy) / AH; }
      // 只记最新坐标，上一个请求完成后再发最新的（不并发、不乱序）
      m.nx = Math.round((e.screenX - m.sx) * dpr); m.ny = Math.round((e.screenY - m.sy) * dpr);
      miniMovePump(m);
      return;
    }
    const x = clamp(e.clientX - m.dx, 0, innerWidth - sbBar.offsetWidth), y = clamp(e.clientY - m.dy, 0, innerHeight - sbBar.offsetHeight);
    sbBar.style.left = x + "px"; sbBar.style.top = y + "px";
    // 6.7.6 起：鼠标离屏幕边缘 96px 以内 → 吸附到这条边（保留靠边自动隐藏）；否则松开后悬停在当前位置
    const ed = nearestEdge(e.clientX, e.clientY), dist = Math.min(e.clientX, e.clientY, innerWidth - e.clientX, innerHeight - e.clientY);
    if (dist <= SB_SNAP && !m.free) {
      m.edge = ed; m.t = ed === "left" || ed === "right" ? e.clientY / innerHeight : e.clientX / innerWidth;
      sbSnap.dataset.edge = ed;
      const sp = sbSnap.querySelector("span"); sp.textContent = "松开吸附到屏幕" + EDGE_NAME[ed] + "（自动隐藏）";
      // 左右两侧：提示文字放在鼠标上方或下方，不被拖动中的状态栏挡住
      sp.style.top = ed === "left" || ed === "right" ? (e.clientY > innerHeight / 2 ? e.clientY - 200 : e.clientY + 200) + "px" : "";
      document.body.classList.remove("sb-floathint");
    } else {
      m.edge = "float"; m.fx = x / innerWidth; m.fy = y / innerHeight;
      sbSnap.dataset.edge = "none";
      document.body.classList.add("sb-floathint");
      sbBadge.textContent = m.free ? "悬停模式：松开后停在此处 · 不吸附边缘" : "松开后悬停在此处 · 拖到屏幕边缘可吸附";
      // 提示跟着鼠标，靠近屏幕下边 / 右边时放到鼠标上方 / 左边，免得跑出屏幕
      sbBadge.style.left = Math.min(e.clientX + 18, innerWidth - sbBadge.offsetWidth - 8) + "px";
      const br = sbDock.getBoundingClientRect();         // 放在状态栏下方；状态栏在屏幕下半部时放到上方
      sbBadge.style.top = (br.top > innerHeight / 2 ? br.top - sbBadge.offsetHeight - 10 : br.bottom + 10) + "px";
    }
  });
  addEventListener("pointerup", () => {
    const m = sbMove; if (!m) return;
    if (!m.on) { sbMove = null; return; }
    if (m.native || m.pending) { m.up = true; return; }      // 原生拖动由 miniDragEnd 收尾；请求还没回来时等回复
    sbMoveEnd(m, sbMoveResult(m));
  });

  // ---- 调整长度（6.7.9）：拖动末端把手收起 / 展开图块，最短只留 PRM 徽章；按住 Shift 拖动 = 调整整体大小（70%～160%）
  let sbSize = null;
  // 6.8.0 修复“刚按下把手，状态栏突然收缩”：改用屏幕坐标、拖动超过 4 像素才开始、小窗口里 setPointerCapture。
  // 6.8.1：长度连续跟随鼠标（1:1），不再按整块跳档：
  //  ① 起点一端固定不动（停靠时不再以中心定位，没有 2 倍灵敏度），把手正好跟着鼠标；
  //  ② 最后一块按露出比例逐渐展开 / 淡入，松开时露出 ≥ 50% 的补全，否则收起；
  //  ③ 小状态栏窗口：开始时一次性把窗口放大到最长，拖动中只改裁剪区域，松开后再按新长度摆放窗口；
  //  ④ 松开后改写 sb_t，使状态栏留在原处（固定的一端不动）。
  const sbGripPos = (e, V) => (MINI ? (V ? e.screenY : e.screenX) : (V ? e.clientY : e.clientX));
  const sbSizing = () => !!(sbSize && sbSize.on && !sbSize.scale);
  sbGrip.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return; e.stopPropagation();
    const V = sbVertical();
    sbSize = { p0: sbGripPos(e, V), V, scale: e.shiftKey, on: false };
    if (MINI) sbGrip.setPointerCapture(e.pointerId);
  });
  // 每一档对应的元素：第 1 档 = 分隔线 / 图钉 / 退出，第 1 + k 档 = 第 k 个图块
  const sbSteps = () => [[sbFixed.sep, sbFixed.pin, sbFixed.exit], ...[...sbDock.children].filter((c) => c.dataset.sb in sbMovable()).map((t) => [t])];
  function sbSizeBegin(z, p) {
    if (sbQuick.isConnected) { clearTimeout(sbQuickT); sbQuick.remove(); }
    const V = z.V, len = (el) => (V ? el.offsetHeight : el.offsetWidth);
    z.s0 = sbScale();
    z.L0 = len(sbDock);
    tip.classList.add("hidden");
    if (!z.scale) {
      // 适配屏幕：保持当前的视觉大小（sb_scale = 适配时的缩放），只是不再铺满
      z.wasFit = !!S.sb_fit;
      if (z.wasFit) { S.sb_fit = false; S.sb_scale = Math.round(clamp(sbFitScale, 0.7, 1.6) * 100) / 100; sbBar.style.fontSize = S.sb_scale + "rem"; }
      sbDock.classList.remove("fit"); sbDock.style.width = sbDock.style.height = "";
      // 全部展开量一遍每一档需要的长度
      const keep = S.sb_len; S.sb_len = null; sbApplyLen();
      const cs = getComputedStyle(sbDock), gap = parseFloat(V ? cs.rowGap : cs.columnGap) || 0;
      const pad = V ? parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom) : parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight);
      z.steps = sbSteps(); z.M = z.steps.length - 1; z.gap = gap;
      z.slen = z.steps.map((g) => g.map((el) => len(el)));
      // 内边距也按比例缩小，否则露出很少时图块仍有内边距那么宽，把手停住不跟手
      z.spad = z.steps.map((g) => g.map((el) => { const c = getComputedStyle(el); return V ? [parseFloat(c.paddingTop) || 0, parseFloat(c.paddingBottom) || 0] : [parseFloat(c.paddingLeft) || 0, parseFloat(c.paddingRight) || 0]; }));
      const need = [pad + len(sbFixed.logo) + len(sbGrip) + gap];
      z.slen.forEach((g) => need.push(need[need.length - 1] + g.reduce((a, v) => a + v + gap, 0)));
      z.need = need;
      const cur = keep == null ? z.M + 1 : clamp(Math.round(keep), 0, z.M + 1);
      z.L0 = z.wasFit ? need[z.M + 1] : need[cur];          // 起点 = 当前档位的长度，刚开始拖动不会跳
      z.on = true;                 // 起点仍按按下时的位置算（z.p0 不变），越过 4 像素死区后把手直接追上鼠标，不落后
      document.body.classList.add("sb-sizing");
      document.body.classList.remove("sb-logo-only");
      // 固定起点一端：页面内保持状态栏左上角不动；小窗口里窗口左上角不动，一次性放大到最长
      if (MINI) {
        const dpr = devicePixelRatio || 1, rad = parseFloat(getComputedStyle(sbDock).borderTopLeftRadius) || 0;
        const max = need[z.M + 1] + 2, cross = V ? sbDock.offsetWidth : sbDock.offsetHeight;
        sbApplyPartial(z, z.L0);
        const cw = sbDock.offsetWidth, ch = sbDock.offsetHeight;
        post(`/api/window?act=mini_span&w=${Math.ceil((V ? cross : max) * dpr)}&h=${Math.ceil((V ? max : cross) * dpr)}` +
          `&cw=${Math.ceil(cw * dpr)}&ch=${Math.ceil(ch * dpr)}&r=${(rad * dpr).toFixed(1)}`);
      } else sbApplyPartial(z, z.L0);
      return;
    }
    if (S.sb_fit) { S.sb_scale = Math.round(clamp(sbFitScale, 0.7, 1.6) * 100) / 100; S.sb_fit = false; save({ sb_fit: false, sb_scale: S.sb_scale }); sbPlace(); z.s0 = S.sb_scale; z.L0 = len(sbDock); }
    z.on = true;
    document.body.classList.add("sb-sizing");
  }
  // 按长度 L 显示：前 i 档完整，第 i + 1 档按比例 f 露出（宽度 × f、透明度 f），其余隐藏
  function sbApplyPartial(z, L) {
    const need = z.need, top = z.M + 1;
    L = clamp(L, need[0], need[top]);
    let i = 0; while (i < top && need[i + 1] <= L) i++;
    const f = i >= top ? 0 : clamp((L - need[i]) / Math.max(1, need[i + 1] - need[i]), 0, 1);
    const V = z.V, prop = V ? "maxHeight" : "maxWidth", mEnd = V ? "marginBottom" : "marginRight";
    const pS = V ? "paddingTop" : "paddingLeft", pE = V ? "paddingBottom" : "paddingRight";
    z.steps.forEach((g, k) => g.forEach((el, j) => {
      const s = k + 1, full = s <= i, part = s === i + 1 && f > 0;
      el.classList.toggle("sb-hide", !full && !part);
      el.classList.toggle("sb-part", part);
      if (part) {
        el.style[prop] = (z.slen[k][j] * f).toFixed(2) + "px"; el.style.opacity = f.toFixed(3);
        el.style[mEnd] = (-(1 - f) * z.gap).toFixed(2) + "px";
        el.style[pS] = (z.spad[k][j][0] * f).toFixed(2) + "px"; el.style[pE] = (z.spad[k][j][1] * f).toFixed(2) + "px";
      } else { el.style[prop] = el.style.opacity = el.style[mEnd] = el.style[pS] = el.style[pE] = ""; }
    }));
    delete sbGrip.dataset.more;
    z.L = L; z.i = i; z.f = f;
    return { i, f };
  }
  function sbClearPartial(z) {
    for (const g of z.steps || []) for (const el of g) { el.classList.remove("sb-part"); el.style.maxWidth = el.style.maxHeight = el.style.opacity = el.style.marginRight = el.style.marginBottom = el.style.paddingLeft = el.style.paddingRight = el.style.paddingTop = el.style.paddingBottom = ""; }
  }
  // 小窗口：拖动中只更新裁剪区域（每帧最多一次，Python 端再合并）
  function miniClip(z) {
    if (!MINI || z.clipRaf) return;
    z.clipRaf = requestAnimationFrame(() => {
      z.clipRaf = 0; if (sbSize !== z) return;
      const dpr = devicePixelRatio || 1, rad = parseFloat(getComputedStyle(sbDock).borderTopLeftRadius) || 0;
      post(`/api/window?act=mini_clip&w=${Math.ceil(sbDock.offsetWidth * dpr)}&h=${Math.ceil(sbDock.offsetHeight * dpr)}&r=${(rad * dpr).toFixed(1)}`);
    });
  }
  const sbLenText = (n, M) => (n === 0 ? "只留 PRM 徽章" : n >= M + 1 ? `全部图块（${M} 个）` : `显示 ${n - 1} / ${M} 个图块`);
  addEventListener("pointermove", (e) => {
    const z = sbSize; if (!z) return;
    const p = sbGripPos(e, z.V);
    if (!z.on) { if (Math.abs(p - z.p0) < 4) return; sbSizeBegin(z, p); }
    if (z.scale) {
      const sc = clamp(z.s0 * (z.L0 + (p - z.p0)) / z.L0, 0.7, 1.6);
      S.sb_scale = Math.round(sc * 100) / 100; sbPlace();
      sbBadge.textContent = "大小 " + Math.round(S.sb_scale * 100) + "%";
    } else {
      const { i, f } = sbApplyPartial(z, z.L0 + (p - z.p0));
      const n = f >= 0.5 ? i + 1 : i;
      sbBadge.textContent = sbLenText(n, z.M) + (f > 0 && f < 1 ? (f >= 0.5 ? " · 松开补全" : " · 松开收起") : "");
      miniClip(z);
    }
    const r2 = sbDock.getBoundingClientRect();
    sbBadge.style.left = (z.V ? r2.right + 10 : Math.max(8, r2.right - 70)) + "px"; sbBadge.style.top = (z.V ? r2.bottom - 30 : r2.bottom + 10) + "px";
  });
  function sbSizeEnd() {
    const z = sbSize; if (!z) return; sbSize = null;
    if (!z.on) return;                  // 只是点了一下把手：什么都不改
    if (z.clipRaf) cancelAnimationFrame(z.clipRaf);
    document.body.classList.remove("sb-sizing");
    if (z.scale) { save({ sb_scale: S.sb_scale }); miniGeo(true); return; }
    // 松开吸附到整块：露出 ≥ 50% 补全，否则收起
    const n = z.f >= 0.5 ? z.i + 1 : z.i;
    sbClearPartial(z);
    S.sb_len = n >= z.M + 1 ? null : n;
    sbApplyLen();
    // 固定起点一端：按新长度换算状态栏中心在停靠边上的位置
    const o = { sb_len: S.sb_len ?? null };
    if (z.wasFit) { o.sb_fit = false; o.sb_scale = S.sb_scale; }
    if (!sbFloat()) {
      const V = z.V, Ln = V ? sbDock.offsetHeight : sbDock.offsetWidth;
      let t;
      if (MINI) t = V ? (screenY - screen.availTop + Ln / 2) / screen.availHeight : (screenX - screen.availLeft + Ln / 2) / screen.availWidth;
      else { const r = sbBar.getBoundingClientRect(); t = V ? (r.top + Ln / 2) / innerHeight : (r.left + Ln / 2) / innerWidth; }
      if (isFinite(t)) o.sb_t = +clamp(t, 0, 1).toFixed(4);
    }
    save(o);
    sbPlace(); miniGeo(true); sbUpdate();
  }
  addEventListener("pointerup", sbSizeEnd); addEventListener("pointercancel", sbSizeEnd);

  // ---- 卡片鼠标跟随（6.7.6）：高光跟着鼠标走，卡片朝鼠标方向倾斜并 3D 浮出，离开时恢复
  let sbHov = null;
  function sbHovOff() { if (!sbHov) return; sbHov.classList.remove("hov"); for (const k of ["--mx", "--my", "--rx", "--ry"]) sbHov.style.removeProperty(k); sbHov = null; }
  sbDock.addEventListener("pointermove", (e) => {
    const t = e.target.closest(".sb-t");
    if (!t || !sbDock.contains(t) || sbDrag || sbMove || sbSize || t.classList.contains("sb-lift")) return sbHovOff();
    if (t !== sbHov) { sbHovOff(); sbHov = t; t.classList.add("hov"); }
    const r = t.getBoundingClientRect(), mx = clamp((e.clientX - r.left) / r.width, 0, 1), my = clamp((e.clientY - r.top) / r.height, 0, 1);
    t.style.setProperty("--mx", (mx * 100).toFixed(1) + "%"); t.style.setProperty("--my", (my * 100).toFixed(1) + "%");
    t.style.setProperty("--rx", ((0.5 - my) * 22).toFixed(2) + "deg"); t.style.setProperty("--ry", ((mx - 0.5) * (t.classList.contains("sq") ? 22 : 12)).toFixed(2) + "deg");
  });
  sbDock.addEventListener("pointerleave", sbHovOff);
  addEventListener("pointerdown", () => sbHovOff(), true);

  // ---- 徽章（6.7.6）：单击提示操作、双击适配屏幕、三击顺序随主（等 0.3 秒确认没有下一击再执行）
  let sbClickT = 0;
  sbFixed.logo.addEventListener("click", (e) => {
    if (sbFixed.logo.dataset.justDragged) return;
    clearTimeout(sbClickT);
    const n = e.detail;
    if (n >= 3) { sbHelp(false); save({ sb_order: null }); sb.order = ""; sbArrange(); toast("状态栏顺序已恢复为跟随主界面"); return; }
    if (sbLogoOnly() || sbQuick.isConnected) {          // 6.8.2：最小图标时单击 = 简短提示，双击 = 快捷操作
      sbClickT = setTimeout(() => { const k = n === 1 ? "tip" : "act"; sbQuickShow(sbQuick.dataset.k === k && sbQuick.isConnected ? null : k); }, 300);
      return;
    }
    sbClickT = setTimeout(() => { if (n === 1) sbHelp(); else { sbHelp(false); sbFitToggle(); } }, 300);
  });
  // 6.8.2：只留徽章（最小图标）时，提示 / 菜单盖在状态栏里放不下。改为在徽章旁边临时展开一小段：
  //   单击 = 小字号的主要操作提示；双击 / 右击 = 快捷操作（隐藏 / 弹出全部图块 / 最大化）。状态栏跟着变宽，小窗口随之加大，松开后收回。
  var sbQuick = document.createElement("div");     // var：sbArrange 初始化时就可能用到
  sbQuick.className = "sb-quick";
  let sbQuickT = 0;
  const sbLogoOnly = () => document.body.classList.contains("sb-logo-only");
  function sbQuickShow(kind) {
    clearTimeout(sbQuickT);
    if (!kind) { if (sbQuick.isConnected) { sbQuick.remove(); sbPlace(); miniGeo(true); } return; }
    const ic = (n) => `<i class="ic" style="--i:url(icons/${n}.svg)"></i>`;
    sbQuick.dataset.k = kind;
    sbQuick.innerHTML = kind === "tip"
      ? `<span><kbd>双击</kbd>快捷操作</span><span><kbd>拖动</kbd>移动</span><span><kbd>拖把手</kbd>展开图块</span><span><kbd>右击</kbd>快捷操作</span>`
      : `<button type="button" data-q="hide">${ic("eye-off")}<span>隐藏</span></button>` +
        `<button type="button" data-q="all">${ic("expand")}<span>弹出</span></button>` +
        `<button type="button" data-q="max">${ic("maximize")}<span>最大化</span></button>`;
    sbHelp(false); sbMenuShow(false);
    sbFixed.logo.after(sbQuick);
    sbOpen(true); sbPlace(); miniGeo(true);
    sbQuickT = setTimeout(() => sbQuickShow(null), kind === "tip" ? 4000 : 6000);
  }
  sbQuick.addEventListener("pointerdown", (e) => e.stopPropagation());
  sbQuick.addEventListener("click", (e) => {
    e.stopPropagation();
    const b = e.target.closest("[data-q]");
    if (!b) return sbQuickShow(null);
    const q = b.dataset.q;
    sbQuickShow(null);
    if (q === "all") { save({ sb_len: null }); sbPlace(); sbOpen(true); miniGeo(true); }
    else sbAct(q);
  });
  addEventListener("pointerdown", (e) => { if (sbQuick.isConnected && !sbQuick.contains(e.target) && !sbFixed.logo.contains(e.target)) sbQuickShow(null); }, true);
  // 操作提示：盖在状态栏上显示全部鼠标操作，6 秒后或单击任意处收起（小状态栏窗口里同样显示在状态栏范围内）
  const sbHelpEl = document.createElement("div");
  sbHelpEl.className = "sb-help";
  let sbHelpT = 0;
  function sbHelp(on) {
    clearTimeout(sbHelpT);
    if (on === undefined) on = !sbHelpEl.classList.contains("on");
    if (!on) { sbHelpEl.classList.remove("on"); return; }
    const last = MINI ? "还原主窗口" : "退出全屏";
    const rows = [["单击", "徽章", "提示操作"], ["双击", "徽章", S.sb_fit ? "恢复原大小" : "适配屏幕"], ["三击", "徽章", "顺序随主"],
      ["按住拖动", "徽章", "靠边吸附 / 其他位置悬停"], ["拖动", "卡片", "调整顺序"], ["单击", "卡片", "定位主界面窗格"],
      ["拖动", "末端把手", "调整长度（Shift+拖 = 大小）"], ["右击", "徽章", "菜单"], ["单击", "图钉", "固定 / 自动隐藏"], ["单击", "最右按钮", last]];
    sbHelpEl.innerHTML = `<div class="sb-help-h"><i></i>鼠标操作</div>` +
      rows.map(([k, w, d]) => `<div class="sb-help-r"><kbd>${k}</kbd><span>${w}</span><b>${d}</b></div>`).join("");
    if (sbHelpEl.parentNode !== sbDock) sbDock.appendChild(sbHelpEl);
    sbOpen(true); sbHelpEl.classList.add("on");
    sbHelpT = setTimeout(() => sbHelp(false), 6000);
  }
  sbHelpEl.addEventListener("click", (e) => { e.stopPropagation(); sbHelp(false); });

  // ---- 徽章右键菜单（6.7.6）。小状态栏窗口里打开菜单时，窗口朝屏幕内侧临时加大，菜单不会被裁掉
  var sbMenuEl = document.createElement("div");     // var：前面的 sbPlace / miniGeo 初始化时就可能用到
  const sbMenu = sbMenuEl;
  sbMenu.className = "sb-menu"; sbMenu.tabIndex = -1;
  sbBar.appendChild(sbMenu);
  var sbMenuEx = 0, sbQuitArm = 0;
  const EDGE_SHORT = { top: "顶部", bottom: "底部", left: "左侧", right: "右侧", float: "悬停" };
  function sbMenuOpen() { return !!sbMenuEl && sbMenuEl.classList.contains("on"); }
  function sbMenuBuild() {
    const tool = (n) => { const b = $("b-" + n); return `<button class="chip${b && b.classList.contains("on") ? " on" : ""}" data-tool="${n}"><i></i>${n}</button>`; };
    const item = (act, ic, label, key = "", cls = "") => `<button class="mi ${cls}" data-act="${act}"><i class="ic" style="--i:url(icons/${ic}.svg)"></i><span>${label}</span><kbd>${key}</kbd></button>`;
    const chk = (act, on, label, key = "") => `<button class="mi chk${on ? " on" : ""}" data-act="${act}"><i class="ck"></i><span>${label}</span><kbd>${key}</kbd></button>`;
    sbMenu.innerHTML =
      `<div class="mh"><i></i><b>电脑资源监视器</b><small>${MINI ? "小状态栏" : "全屏状态栏"}</small></div>` +
      item("hide", "eye-off", "隐藏", sbFloat() ? "收到最近边缘" : "碰边缘滑出") + item("settings", "settings", "设置", "最大化并打开") + item("max", "maximize", "最大化") +
      `<hr>` + chk("pin", !!S.sb_pin, "固定状态栏") + chk("fit", !!S.sb_fit, "适配屏幕", "双击") + item("order", "order", "顺序随主", "三击") +
      `<div class="mrow"><span>停靠位置</span><div class="seg">${["top", "bottom", "left", "right", "float"].map((v) => `<button data-dock="${v}"${sbEdge() === v ? ' class="on"' : ""}>${EDGE_SHORT[v]}</button>`).join("")}</div></div>` +
      `<div class="mrow"><span>硬件工具</span><div class="chips">${tool("LHM")}${tool("CPU-Z")}${tool("GPU-Z")}</div></div>` +
      `<hr>` + item("help", "help", "操作提示", "单击") + item("quit", "emergency-exit", sbQuitArm ? "再点一次确认退出" : "退出程序", "", "danger" + (sbQuitArm ? " armed" : ""));
  }
  function sbMenuPos() {
    const e = sbMenuEdge(), d = sbDock.getBoundingClientRect(), lg = sbFixed.logo.getBoundingClientRect(), b = sbBar.getBoundingClientRect(), g = 8;
    sbMenu.dataset.edge = e;
    const st = sbMenu.style; st.left = st.top = st.right = st.bottom = "";
    if (e === "top") { st.top = d.height + g + "px"; st.left = lg.left - b.left + "px"; }
    else if (e === "bottom") { st.bottom = d.height + g + "px"; st.left = lg.left - b.left + "px"; }
    else if (e === "left") { st.left = d.width + g + "px"; st.top = lg.top - b.top + "px"; }
    else { st.right = d.width + g + "px"; st.top = lg.top - b.top + "px"; }
  }
  function sbMenuShow(on) {
    if (!on) {
      if (!sbMenuOpen()) return;
      sbMenu.classList.remove("on"); sbQuitArm = 0; sbMenuEx = 0;
      if (MINI) { sbPlace(); miniGeo(true); }
      return;
    }
    sbHelp(false); sbHovOff(); sbOpen(true); sbMenuBuild();
    // 小状态栏窗口：菜单直接盖在状态栏里面显示，窗口大小不变（6.7.6 修订：不再临时加大窗口，避免加大部分出现白底留白）
    sbMenu.classList.toggle("inbar", MINI);
    sbMenu.classList.add("on");
    if (MINI) { const st = sbMenu.style; st.left = st.top = st.right = st.bottom = ""; sbMenu.dataset.edge = sbEdge(); }
    else sbMenuPos();
    sbMenu.focus({ preventScroll: true });
  }
  sbFixed.logo.addEventListener("contextmenu", (e) => { e.preventDefault(); e.stopPropagation();
    if (MINI && (sbLogoOnly() || sbQuick.isConnected)) return sbQuickShow(sbQuick.dataset.k === "act" && sbQuick.isConnected ? null : "act");   // 6.8.2：最小图标时菜单放不下，改为快捷操作
    sbMenuShow(!sbMenuOpen()); });
  sbDock.addEventListener("contextmenu", (e) => e.preventDefault());
  sbMenu.addEventListener("contextmenu", (e) => { e.preventDefault(); sbMenuShow(false); });
  sbMenu.addEventListener("click", (e) => { if (e.target.closest(".mh")) sbMenuShow(false); });
  addEventListener("pointerdown", (e) => { if (sbMenuOpen() && !sbMenu.contains(e.target) && !sbFixed.logo.contains(e.target)) sbMenuShow(false); }, true);
  addEventListener("keydown", (e) => { if (e.key === "Escape" && sbMenuOpen()) { e.stopPropagation(); sbMenuShow(false); } }, true);
  addEventListener("blur", () => MINI && sbMenuShow(false));
  async function sbMain(settings) {             // 打开主窗口并最大化；settings=true 时再打开设置
    if (MINI) return post("/api/window?act=mini_restore&max=1" + (settings ? "&settings=1" : ""));
    if (document.body.classList.contains("is-full")) await toggleFull(false);
    await post("/api/window?act=maximize");
    if (settings) setTimeout(() => window.rm.openSettings(), 250);
  }
  // 停靠位置：选“悬停”时放到屏幕中间偏上
  function sbDockTo(v) {
    if (v === "float") {
      const W = MINI ? screen.availWidth : innerWidth, H = MINI ? screen.availHeight : innerHeight;
      save({ sb_edge: "float", sb_fx: +clamp((W - sbDock.offsetWidth) / 2 / W, 0, 1).toFixed(4), sb_fy: 0.18 });
    } else save({ sb_edge: v });
    sb.order = ""; sbArrange(); sbPlace(); sbOpen(true); syncSbUI(); miniGeo(true);
  }
  sbMenu.addEventListener("click", async (e) => {
    const chip = e.target.closest("[data-tool]"), seg = e.target.closest("[data-dock]"), mi = e.target.closest(".mi");
    if (chip) { const b = $("b-" + chip.dataset.tool); if (b) b.click(); setTimeout(sbMenuBuild, 400); return; }
    if (seg) { sbMenuShow(false); sbDockTo(seg.dataset.dock); return; }
    if (!mi) return;
    const act = mi.dataset.act;
    if (act === "quit") {
      if (!sbQuitArm) { sbQuitArm = 1; sbMenuBuild(); setTimeout(() => { if (sbQuitArm) { sbQuitArm = 0; sbMenuOpen() && sbMenuBuild(); } }, 3000); return; }
      sbMenuShow(false); return post("/api/window?act=quit");
    }
    sbMenuShow(false); sbAct(act);
  });
  function sbAct(act) {
    if (act === "hide") {
      if (sbFloat()) {                         // 悬停时：先收到离状态栏最近的屏幕边缘，再隐藏
        const r = sbDock.getBoundingClientRect(), W = MINI ? screen.availWidth : innerWidth, H = MINI ? screen.availHeight : innerHeight;
        const cx = MINI ? (+S.sb_fx || 0) * W + r.width / 2 : r.left + r.width / 2, cy = MINI ? (+S.sb_fy || 0) * H + r.height / 2 : r.top + r.height / 2;
        const ed = nearestEdge(cx, cy, W, H);
        save({ sb_edge: ed, sb_t: +clamp(ed === "left" || ed === "right" ? cy / H : cx / W, 0, 1).toFixed(4) }); sb.order = ""; sbArrange(); sbPlace();
      }
      if (S.sb_pin) sbPin(false);
      document.body.classList.remove("sb-open"); miniGeo();
      if (!MINI) toast(`状态栏已隐藏，鼠标碰到屏幕${EDGE_SHORT[sbEdge()]}边缘即可滑出`);
    } else if (act === "settings") sbMain(true);
    else if (act === "max") sbMain(false);
    else if (act === "pin") sbPin(!S.sb_pin);
    else if (act === "fit") sbFitToggle();
    else if (act === "order") { save({ sb_order: null }); sb.order = ""; sbArrange(); toast("状态栏顺序已恢复为跟随主界面"); }
    else if (act === "help") sbHelp(true);
  }
  function sbFitToggle(on) {
    save({ sb_fit: on === undefined ? !S.sb_fit : !!on }); sbPlace(); sbOpen(true);
    sbDock.animate([{ transform: "scale(.96)" }, { transform: "scale(1.02)" }, { transform: "none" }], { duration: 320, easing: "ease-out" });
    toast(S.sb_fit ? "状态栏已适配屏幕（再双击恢复原大小）" : "状态栏已恢复原大小");
  }

  // ---- 设置 → 状态栏
  function syncSbUI() {
    if (!$("st-sbmin")) return;
    $("st-sbmin").checked = S.sb_min !== false; $("st-sbtask").checked = S.sb_taskbar !== false;
    $("st-sbauto").checked = !S.sb_pin; $("st-sbfit").checked = !!S.sb_fit;
    const sc = Math.round(clamp(+S.sb_scale || 1, 0.7, 1.6) * 100);
    $("st-sbsc").value = sc; $("st-sbsc-v").textContent = sc + "%";
    document.querySelectorAll("#st-sbedge button").forEach((b) => b.classList.toggle("on", b.dataset.v === sbEdge()));
    $("st-sb-v").textContent = `${EDGE_NAME[sbEdge()]} · ${S.sb_fit ? "适配屏幕" : sc + "%"}${S.sb_pin ? " · 固定" : ""}`;
  }
  $("st-sbmin").onchange = (e) => { save({ sb_min: e.target.checked }); syncSbUI(); };
  $("st-sbtask").onchange = (e) => { save({ sb_taskbar: e.target.checked }); syncSbUI(); };
  $("st-sbauto").onchange = (e) => sbPin(!e.target.checked);
  $("st-sbfit").onchange = (e) => sbFitToggle(e.target.checked);
  $("st-sbsc").oninput = (e) => { S.sb_scale = +e.target.value / 100; save({ sb_scale: S.sb_scale, sb_fit: false }); sbPlace(); syncSbUI(); };
  document.querySelectorAll("#st-sbedge button").forEach((b) => (b.onclick = () => { if (b.dataset.v === "float") return sbDockTo("float"); save({ sb_edge: b.dataset.v, sb_t: 0.5 }); sbPlace(); syncSbUI(); }));
  $("st-sbreset").onclick = () => { save({ sb_edge: "top", sb_t: 0.5, sb_scale: 1, sb_fit: false }); sbPlace(); syncSbUI(); };
  function sbSparkDraw(t, a) {
    const svg = t.querySelector(".sb-spark"); if (!svg) return;
    if (a.length < 2) return;
    const pts = a.slice(-60).map((v, i, arr) => `${(i / (arr.length - 1) * 60).toFixed(1)},${(20 - clamp(v, 0, 100) / 100 * 18 - 1).toFixed(1)}`);
    svg.querySelector(".line").setAttribute("d", "M" + pts.join("L"));
    svg.querySelector(".fill").setAttribute("d", "M0,20L" + pts.join("L") + "L60,20Z");
  }
  function sbUpdate() {
    if (!document.body.classList.contains("sb-on") || !D || !D.cpu) return;
    // 6.8.1：拖动 / 调整长度时只更新文字，暂停曲线重绘、宽度锁定和重建；松开后刷新一次
    const busy = !!((sbMove && sbMove.on) || (sbSize && sbSize.on));
    if (sbKey() !== sb.key) { if (busy) return; return sbBuild(); }
    const sbSpark = busy ? () => {} : sbSparkDraw;
    const c = D.cpu, g = D.gpu || {}, m = D.mem || {}, T = sb.tiles, set = (t, sel, v) => { const e = t.el.querySelector(sel); if (e) e.innerHTML = v; };
    // CPU
    T.cpu.ring.set(c.load / 100, c.load >= 80);
    set(T.cpu, ".sb-ring b", `${Math.round(c.load)}<small>%</small>`); set(T.cpu, ".sb-tx span", Math.round(c.load) + "%");
    set(T.cpu, ".sb-tx small", [c.temp != null ? c.temp + "°C" : null, c.mhz != null ? (c.mhz / 1000).toFixed(2) + " GHz" : null, c.power != null ? c.power.toFixed(0) + " W" : null].filter(Boolean).join(" · ") || NA);
    T.cpu.el.classList.toggle("alarm", c.load >= 80 || (c.temp ?? 0) >= 80); sbSpark(T.cpu.el, hist.cpu || []);
    // 核心
    const bars = T.core.el.querySelectorAll(".sb-bars i"); let hot = false;
    c.cores.forEach(([l, tp], i) => { const b = bars[i]; if (!b) return; b.style.setProperty("--h", clamp(l, 0, 100) + "%"); const h = l >= 80 || (tp ?? 0) >= 80; b.classList.toggle("hot", h); hot ||= h; });
    T.core.el.classList.toggle("alarm", hot);
    // GPU
    const on = g.connected && g.load != null;
    T.gpu.el.classList.toggle("na", !on);
    T.gpu.ring.set(on ? g.load / 100 : null, on && g.load >= 80);
    set(T.gpu, ".sb-ring b", on ? `${Math.round(g.load)}<small>%</small>` : NA); set(T.gpu, ".sb-tx span", on ? Math.round(g.load) + "%" : "");
    set(T.gpu, ".sb-tx small", on ? [g.temperature != null ? Math.round(g.temperature) + "°C" : null, g.vram != null ? "显存 " + Math.round(g.vram) + "%" : null].filter(Boolean).join(" · ") : "LHM 未连接");
    T.gpu.el.classList.toggle("alarm", on && (g.load >= 80 || (g.temperature ?? 0) >= 80)); if (on) sbSpark(T.gpu.el, hist.gpu || []);
    // 内存
    T.mem.ring.set(m.percent / 100, m.percent >= 80);
    set(T.mem, ".sb-ring b", `${Math.round(m.percent)}<small>%</small>`); set(T.mem, ".sb-tx span", Math.round(m.percent) + "%");
    set(T.mem, ".sb-tx small", `${(m.used / 2 ** 30).toFixed(1)} / ${(m.total / 2 ** 30).toFixed(0)} GB`);
    T.mem.el.classList.toggle("alarm", m.percent >= 80); sbSpark(T.mem.el, hist.mem || []);
    // 风扇
    const f = D.fans || {};
    for (const k of ["cpu", "gpu"]) {
      const t = T["fan:" + k]; if (!t) continue;
      const v = f.connected ? (k === "gpu" ? f.gpu ?? g.fan : f.cpu) : null;
      t.el.classList.toggle("na", v == null);
      t.ring.set(v == null ? null : v / fanG[k].hi, false);
      setSpin(t.el.querySelector(".spin"), v || 0);
      const extra = k === "cpu" && f.connected && f.pump != null ? ` · 泵 ${rpm4(f.pump)}` : "";
      const v2 = k === "cpu" && f.connected && f.cpu2 != null ? ` / ${rpm4(f.cpu2)}` : "";
      set(t, ".sb-tx small", v == null ? ((f.probe || {}).state === "running" ? `探测中 ${Math.round(f.probe.pct || 0)}%` : f.connected ? "未检测到" : "LHM 未连接") : `${rpm4(v)}${v2} RPM${extra}`);
    }
    // 磁盘
    for (const x of D.disks || []) {
      const t = T["disk:" + x.mount]; if (!t) continue;
      t.ring.set(x.percent / 100, x.percent >= 90);
      set(t, ".sb-ring em", x.temp != null ? x.temp + "°C" : Math.round(x.percent) + "%");
      t.el.classList.toggle("alarm", x.percent >= 90 || (x.temp ?? 0) >= 80);
    }
    if (busy) return;
    sbLockW();
    sbArrange();
  }
  function sbClock(alarm, stateText, upText) {
    if (!document.body.classList.contains("sb-on")) return;
    const now = new Date();
    sbFixed.clock.querySelector("b").textContent = `${pad2(now.getHours())}:${pad2(now.getMinutes())}`;
    sbFixed.clock.querySelector("small").textContent = `${now.getMonth() + 1}月${now.getDate()}日 周${WEEK[now.getDay()]}`;
    sbFixed.state.classList.toggle("alarm", alarm);
    sbFixed.state.querySelector("b").textContent = stateText;
    sbFixed.state.querySelector("small").textContent = "已运行 " + upText;
    // 屏幕放不下时逐级收起文字（竖排和适配屏幕时不收）
    if ((sbSize && sbSize.on) || (sbMove && sbMove.on)) return;      // 6.8.1：拖动 / 调整中不重新排版
    const body = document.body; body.classList.remove("sb-l1", "sb-l2");
    if (!sbVertical() && !S.sb_fit) {
      // 6.8.1：小状态栏窗口按屏幕宽度判断（窗口本身和状态栏一样宽，按窗口宽度判断永远“放不下”）
      const fits = () => sbDock.offsetWidth <= (MINI ? screen.availWidth : innerWidth) - 16;
      if (!fits()) { body.classList.add("sb-l1"); if (!fits()) body.classList.add("sb-l2"); }
    }
    sbPlace();
  }
  function sbShow(on) {
    const bc = document.body.classList;
    bc.toggle("is-full", on && !MINI); bc.toggle("sb-on", on || MINI); bc.toggle("sb-pinned", !!S.sb_pin);
    if (on || MINI) { sbBuild(); hudTick(); sbOpen(true); sbHideTimer = setTimeout(() => { sbHideTimer = 0; if (!sbStay() && !sbMove && !sbDrag) bc.remove("sb-open"); }, 2500); }   // 先亮 2.5 秒提示位置
    else bc.remove("sb-open");
    closeFn(true); if (!MINI) layout();
  }

  // ------------------------------------------------------------------ 60 秒趋势曲线（CPU / GPU / 内存）
  const HIST = 60, hist = { cpu: [], gpu: [], mem: [] };
  function pushHist(k, v) { const a = hist[k]; a.push(v); if (a.length > HIST) a.shift(); }
  function drawTrends() {
    const cs = getComputedStyle(document.body);
    const col = cs.getPropertyValue("--accent").trim() || "#a98bff", grid = cs.getPropertyValue("--border").trim() || "#444";
    for (const k of ["cpu", "gpu", "mem"]) {
      const cv = $("tr-" + k); if (!cv || !cv.offsetWidth) continue;
      const dpr = devicePixelRatio || 1, w = cv.offsetWidth, h = cv.offsetHeight;
      if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
      const x = cv.getContext("2d"); x.setTransform(dpr, 0, 0, dpr, 0, 0); x.clearRect(0, 0, w, h);
      x.strokeStyle = grid; x.globalAlpha = 0.5; x.lineWidth = 1; x.setLineDash([2, 3]);
      for (const f of [0.25, 0.5, 0.75]) { x.beginPath(); x.moveTo(0, Math.round(h * f) + 0.5); x.lineTo(w, Math.round(h * f) + 0.5); x.stroke(); }
      x.setLineDash([]); x.globalAlpha = 1;
      const a = hist[k]; if (a.length < 2) continue;
      const px = (i) => w - (a.length - 1 - i) * (w / (HIST - 1)), py = (v) => h - 1.5 - clamp(v, 0, 100) / 100 * (h - 3);
      x.beginPath(); a.forEach((v, i) => (i ? x.lineTo(px(i), py(v)) : x.moveTo(px(i), py(v))));
      const fill = x.createLinearGradient(0, 0, 0, h); fill.addColorStop(0, col + "66"); fill.addColorStop(1, col + "00");
      x.lineWidth = 1.6; x.strokeStyle = col; x.lineJoin = "round"; x.stroke();
      x.lineTo(px(a.length - 1), h); x.lineTo(px(0), h); x.closePath(); x.fillStyle = fill; x.fill();
    }
  }

  function applyTheme() {
    theme = THEMES.find((t) => t.key === S.theme) || THEMES[0];
    const t = { ...theme };
    if (S.gauge_color) {          // 同 5.75 with_gauge_color
      t.accent = S.gauge_color; t.accent_lo = mix(S.gauge_color, "#000000", 0.38); t.accent_hi = mix(S.gauge_color, "#ffffff", 0.55);
    }
    const st = document.documentElement.style;
    const map = { base: "--base", button: "--button", border: "--border", border_hi: "--border-hi", text: "--text", muted: "--muted",
      dim: "--dim", track: "--track", accent: "--accent", accent_lo: "--accent-lo", accent_hi: "--accent-hi", warn: "--warn",
      red: "--red", ok: "--ok", off: "--off", tooltip: "--tooltip", tooltip_border: "--tooltip-border", icon: "--icon" };
    for (const [k, v] of Object.entries(map)) st.setProperty(v, t[k]);
    st.setProperty("--tint", hex2rgb(t.tint).join(","));
    st.setProperty("--logo", `url(${t.logo})`);
    st.setProperty("--pane-alpha", (1 - (S.panel_transparency ?? 44) / 100).toFixed(3));
    $("theme-name").textContent = t.name;
    applyGaugeOverride();
    applyBackground();
  }
  const video = $("bg-video"), img = $("bg-img");
  let bgDesc = "";
  function customItem() { return (S.backgrounds || []).find((b) => b.file === S.custom_bg) || null; }
  function setVideo(src) {
    img.classList.add("hidden"); video.classList.remove("hidden");
    if (video.dataset.src !== src) { video.dataset.src = src; video.src = src; }
    video.playbackRate = Number(S.bg_speed) || 1;
    if (S.anim && !document.hidden) video.play().catch(() => {}); else video.pause();
  }
  function setImage(src) {
    video.pause(); video.classList.add("hidden");
    if (video.dataset.src) { video.removeAttribute("src"); video.dataset.src = ""; video.load(); }
    if (src) { img.classList.remove("hidden"); if (img.dataset.src !== src) { img.dataset.src = src; img.src = src; } }
    else img.classList.add("hidden");
  }
  function applyBackground() {
    const st = document.documentElement.style;
    st.setProperty("--fit", S.bg_fit || "cover");
    st.setProperty("--dim-op", ((S.bg_dim || 0) / 100).toFixed(2));
    const c = customItem();
    if (c) {
      const src = "/media/" + encodeURIComponent(c.file);
      if (c.type === "video") { setVideo(src); bgDesc = `自定义动画「${c.name}」`; } else { setImage(src); bgDesc = `自定义图片「${c.name}」`; }
    } else if (S.anim && theme.video) { setVideo(theme.video); bgDesc = `${theme.name} · 动态`; }
    else { setImage(theme.bg); bgDesc = theme.bg ? `${theme.name} · 静态图` : `${theme.name} · 纯色`; }
    syncSettingsUI();
  }
  function hasAnim() { const c = customItem(); return c ? c.type === "video" : !!theme.video; }
  function toggleAnim() {
    if (S.anim) S.anim = false;
    else { S.anim = true; if (!hasAnim()) { S.theme = "galaxy"; applyTheme(); } }   // 同 5.75：当前主题没有动画时切回银河背景
    applyBackground(); save({ anim: S.anim, theme: S.theme });
  }
  $("logo").ondblclick = toggleAnim;
  $("b-theme").onclick = () => {
    const i = THEMES.findIndex((t) => t.key === theme.key);
    S.theme = THEMES[(i + 1) % THEMES.length].key; applyTheme(); save({ theme: S.theme });
  };
  document.addEventListener("visibilitychange", () => { if (!video.classList.contains("hidden")) { if (S.anim && !document.hidden) video.play().catch(() => {}); else video.pause(); } });

  // 保存设置（合并后 0.4 秒内只发一次）
  let pending = {}, saveTimer = null;
  function save(patch) {
    Object.assign(S, patch); Object.assign(pending, patch);
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => { const p = pending; pending = {}; post("/api/settings", p); }, 400);
  }

  // ------------------------------------------------------------------ 外部模块按钮
  document.querySelectorAll(".trow.tool").forEach((b) => (b.onclick = (e) => {
    e.stopPropagation();
    if (b.classList.contains("busy")) return;
    b.classList.add("busy"); b.querySelector(".st").textContent = "处理中…";
    post("/api/toggle?name=" + encodeURIComponent(b.dataset.tool));
  }));
  // 硬件工具：单击向下弹出三个开关，再单击空白处收起
  const toolsWrap = document.querySelector(".tools-wrap");
  $("b-tools").onclick = (e) => { e.stopPropagation(); toolsWrap.classList.toggle("open"); $("btns").classList.toggle("fn-open", true); };
  document.addEventListener("click", (e) => { if (!e.target.closest(".tools-wrap")) toolsWrap.classList.remove("open"); });
  // 功能：窗口模式下鼠标移到“功能”上，按钮从右向左依次弹出；移开 0.45 秒后收起（硬件工具菜单打开时不收）
  const btns = $("btns"); let fnTimer = 0;
  function closeFn(now) {
    clearTimeout(fnTimer);
    const go = () => { if (!toolsWrap.classList.contains("open") || now === true) { btns.classList.remove("fn-open"); toolsWrap.classList.remove("open"); } };
    now === true ? go() : (fnTimer = setTimeout(go, 450));
  }
  // 6.8.2：鼠标只是经过“功能”按钮（例如移向右上角的最小化 / 关闭）时不弹出：停留 0.28 秒才展开。
  // 以前一碰到就展开，展开时左边的状态条（运行正常 / 时间 / CPU…）淡出，移开 0.45 秒后又淡入，看起来像透明度忽明忽暗。
  let fnHover = 0;
  $("b-fn").addEventListener("mouseenter", () => { clearTimeout(fnTimer); clearTimeout(fnHover); fnHover = setTimeout(() => btns.classList.add("fn-open"), 280); });
  $("b-fn").addEventListener("mouseleave", () => clearTimeout(fnHover));
  $("b-fn").onclick = () => { clearTimeout(fnHover); btns.classList.contains("fn-open") ? closeFn(true) : btns.classList.add("fn-open"); };
  btns.addEventListener("mouseenter", () => clearTimeout(fnTimer));
  btns.addEventListener("mouseleave", closeFn);
  function syncTools(tools) {
    for (const [name, st] of Object.entries(tools || {})) {
      const b = $("b-" + name); if (!b) continue;
      b.classList.toggle("on", st === "on" || (name === "LHM" && D.lhm_connected && st !== "busy"));
      b.classList.toggle("busy", st === "busy");
      const on = b.classList.contains("on");
      b.querySelector(".st").textContent = st === "busy" ? "处理中…" : on ? "已开启" : "已关闭";
      const dot = document.querySelector(`#b-tools .dot[data-d="${name}"]`);
      if (dot) { dot.classList.toggle("on", on); dot.classList.toggle("busy", st === "busy"); }
    }
  }

  // ------------------------------------------------------------------ 每秒更新
  function update(d) {
    D = d;
    // 将后台 errors 以 console + 短暂 title 提示暴露（不打断主界面）
    if (Array.isArray(d.errors) && d.errors.length && performance.now() - lastErrShown > 8000) {
      lastErrShown = performance.now();
      console.warn("[ResourceMonitor]", d.errors.join(" | "));
      try {
        const btn = $("b-LHM");
        if (btn && d.errors.some((e) => /LHM/i.test(e))) btn.title = d.errors.filter((e) => /LHM/i.test(e)).join("；");
      } catch (_) {}
    }

    if (!d || !d.cpu) return;
    D = d;
    renderHardwareScene();
    // 6.8.8：硬件交互皮肤下监控卡片全部隐藏，跳过卡片仪表 / 核心 / 磁盘 / 趋势图的重绘，只保留状态栏、工具状态和后台占用统计
    if (S.ui_skin === "hardware3d" && !MINI) {
      const g0 = d.gpu || {};
      const sub = $("subtitle");
      if (sub) sub.textContent = d.subtitle || d.computer_model || "";
      pushHist("cpu", d.cpu.load); pushHist("mem", (d.mem || {}).percent || 0); pushHist("gpu", g0.connected && g0.load != null ? g0.load : 0);
      if (d.update) syncUpd(d.update);
      hudTick(); sbUpdate(); syncTools(d.tools);
      $("updated").textContent = d.updated || "";
      (d.errors || []).forEach(toast);
      perfTick(d.perf || {});
      return;
    }
    document.body.classList.toggle("blink");          // 告警（≥80）每秒闪烁一次
    const c = d.cpu;
    $("subtitle").textContent = d.subtitle || "";
    // CPU
    $("cpu-model").textContent = c.model || "";
    $("cpu-load").textContent = Math.round(c.load);
    cpuRing.set(c.load / 100, c.load >= 80);
    $("cpu-load").parentElement.classList.toggle("alarm-blink", c.load >= 80);
    $("cpu-temp").textContent = c.temp == null ? NA : `${c.temp}°C`;
    $("cpu-temp").classList.toggle("alarm-blink", c.temp != null && c.temp >= 80);
    $("cpu-freq").textContent = c.mhz == null ? NA : `${c.mhz} MHz`;
    $("cpu-volt").textContent = c.volt == null ? NA : `${c.volt.toFixed(3)} V`;
    $("cpu-power").textContent = c.power == null ? NA : `${c.power.toFixed(1)} W`;
    // 核心
    $("core-sub").textContent = `${c.physical} 核 / ${c.logical} 线程`;
    if (cores.length !== c.cores.length) buildCores(c.cores.length);
    c.cores.forEach(([load, temp], i) => {
      const k = cores[i]; k.ring.set(load / 100, load >= 80);
      k.b.innerHTML = `${Math.round(load)}<small>%</small>`; k.b.classList.toggle("alarm-blink", load >= 80);
      k.t.textContent = temp == null ? "" : `${temp}°C`; k.t.classList.toggle("alarm-blink", temp != null && temp >= 80);
    });
    // GPU
    const g = d.gpu || {};
    $("gpu-name").textContent = g.name || (g.connected ? "等待 LHM 数据" : "LHM 未连接 · 点击“启用LHM”读取");
    for (const [key, , , unit] of GPU_SPECS) {
      const o = gpuG[key], val = g.connected ? g[key] : null;
      o.el.classList.toggle("na", val == null);
      if (val == null) { o.ring.set(null); o.v.textContent = NA; o.l.textContent = g.connected ? `${o.label}·不可用` : o.label; continue; }
      const alarm = ["load", "vram", "temperature"].includes(key) && val >= 80;
      let frac, num, u = unit;
      if (key === "frequency") { frac = val / Math.max(1, g.freq_hi || 4000); num = Math.round(val); }
      else if (key === "voltage") { frac = (val - 500) / 1500; num = (val / 1000).toFixed(3); }
      else { frac = val / 100; num = Math.round(val); }
      o.ring.set(frac, alarm);
      o.v.innerHTML = `${num}<small>${u}</small>`; o.v.classList.toggle("alarm-blink", alarm);
      o.l.textContent = o.label;
    }
    updateFans(fanKeep(d.fans || {}), g);
    updateTops(d.procs);
    if (d.update) syncUpd(d.update);           // 6.8.3：在线升级状态
    // 内存
    const m = d.mem;
    $("mem-pct").textContent = Math.round(m.percent);
    memRing.set(m.percent / 100, m.percent >= 80);
    $("mem-pct").parentElement.classList.toggle("alarm-blink", m.percent >= 80);
    $("mem-sub").textContent = `使用中 / ${gb(m.total)}`;
    $("mem-used").textContent = gb(m.used); $("mem-avail").textContent = gb(m.available);
    $("mem-bar").style.transform = `scaleX(${m.percent / 100})`;
    $("mem-modules").textContent = m.modules || ""; $("mem-model").textContent = "型号：" + (m.model || NA);
    // 磁盘
    const disks = d.disks || [], key = disks.map((x) => x.mount).join("|");
    if (key !== diskKey && (disks.length || diskKey)) { diskKey = key; buildDisks(disks); }
    for (const x of disks) {
      const k = diskCards[x.mount]; if (!k) continue;
      k.title.textContent = x.title; k.model.textContent = x.model || "";
      k.ring.set(x.percent / 100, x.percent >= 90); k.pct.textContent = Math.round(x.percent);
      const hot = x.temp != null && x.temp >= 80;
      k.temp.classList.toggle("na", x.temp == null);
      k.tv.textContent = x.temp == null ? "--°C" : `${x.temp}°C`; k.tv.classList.toggle("alarm-blink", hot);
      k.free.textContent = "可用: " + gb(x.free); k.total.textContent = "总计: " + (x.total >= 2 ** 40 ? (x.total / 2 ** 40).toFixed(2) + " TB" : gb(x.total));
    }
    pushHist("cpu", c.load); pushHist("mem", m.percent); pushHist("gpu", g.connected && g.load != null ? g.load : 0);
    drawTrends(); hudTick(); sbUpdate();
    syncTools(d.tools);
    $("updated").textContent = d.updated || "";
    (d.errors || []).forEach(toast);
    perfTick(d.perf || {});
    if (tipEl) showTip(tipEl);
  }

  // 6.7.9：风扇 / 水泵转速
  const fanTxt = (v) => (v == null ? NA : `${v} RPM`);
  const spinDur = (rpm) => (rpm > 0 ? clamp(900 / rpm, 0.18, 3).toFixed(2) + "s" : "0s");
  // 6.8.1：风扇图标转速平滑变化。以前每次转速变化都改 animation-duration，动画进度按新时长重算，图标角度突然跳一下；
  // 现在动画时长固定 1 秒，只改播放速度（playbackRate），当前角度保持不变；变化小于 2% 不更新。
  function setSpin(el, rpm) {
    if (!el) return;
    if (!(rpm > 0)) { el.style.setProperty("--spin", "0s"); return; }
    const dur = clamp(900 / rpm, 0.18, 3);
    el.style.setProperty("--spin", "1s");
    const a = el.getAnimations ? el.getAnimations().find((x) => x.animationName === "fanspin") : null;
    if (!a) { el.style.setProperty("--spin", dur.toFixed(2) + "s"); return; }
    if (!a.rmDur || Math.abs(a.rmDur - dur) / dur > 0.02) {
      a.rmDur = dur;
      if (a.updatePlaybackRate) a.updatePlaybackRate(1 / dur); else a.playbackRate = 1 / dur;
    }
  }
  // 6.8.1：风扇读数偶尔一次读不到（EC 忙、LHM 刷新间隙）时沿用 5 秒内的上一个值，
  // 不让风扇图块 / 风扇行在“有值 / 未检测到”之间闪烁，也不触发状态栏重建（图块宽度、窗口大小跟着跳）。
  const FAN_HOLD = 5000, fanLast = {};
  function fanKeep(f) {
    if (!f || !f.connected) return f;
    const now = Date.now();
    for (const k of ["cpu", "cpu2", "pump", "gpu"]) {
      if (f[k] != null) fanLast[k] = { v: f[k], at: now };
      else if (fanLast[k] && now - fanLast[k].at < FAN_HOLD) f[k] = fanLast[k].v;
    }
    return f;
  }
  // 6.8.0：本机读不到的风扇自动隐藏（笔记本 / 核显 / 主板没有监控芯片时 LHM 不提供风扇传感器）。
  // LHM 未连接时不知道有没有，先全部显示并提示启用 LHM；连上后按实际数据显示或隐藏。
  const fanHas = { cpu: true, cpu2: false, pump: true, gpu: true, msg: false };
  let fanSig = "", probeUi = "", probeConfirm = false, probeSeen = null, lastFan = null;
  const fanAny = () => fanHas.cpu || fanHas.pump || fanHas.gpu || fanHas.msg;
  function applyFanHas() {
    for (const k of ["cpu", "cpu2", "pump", "gpu"]) fanG[k].el.hidden = !fanHas[k];
    fanMsg.hidden = !fanHas.msg;
    $("cpu-fan").closest(".row").hidden = !(fanHas.cpu || fanHas.pump);
    document.body.classList.toggle("no-fans", !fanAny());
    layout();
  }
  // 6.8.0：EC 风扇探测。后端按“机型配置文件”读 EC；没有配置时在风扇卡片上点“风扇探测”自动生成
  const PROBE_PHASES = [["idle", "空闲"], ["load", "满载"], ["cool", "冷却"]];
  const mmss = (s) => { s = Math.max(0, Math.round(s)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
  const probeRedraw = () => { probeUi = ""; if (lastFan) updateFans(lastFan.f, lastFan.g); };
  function probeAct(act) {
    probeConfirm = false;
    fetch("/api/fan_probe?act=" + act, { method: "POST" }).catch(() => {});
    if (lastFan) { lastFan.f.probe = { ...(lastFan.f.probe || {}), state: act === "start" ? "running" : "idle", phase: "idle", pct: 0 }; }
    probeRedraw();
  }
  probeBtn.onclick = () => { probeConfirm = true; probeRedraw(); };
  function renderProbe(f, hasFans) {
    const ec = f.ec || {}, pr = f.probe || { state: "idle" };
    let view = "";
    if (pr.state === "running") view = "run";
    else if (probeConfirm) view = "confirm";
    else if (pr.state === "done" && probeSeen !== pr.id) view = "done";
    else if (pr.state === "failed" && probeSeen !== pr.id) view = "fail";
    // 6.8.2：已有本机配置时不再提示“开始风扇探测”：启动后自动按配置读取，等待中显示上次读数；授权被取消时给“授权读取”
    else if (!hasFans && ec.profile && ec.driver === "ok") view = ec.auth === "declined" || ec.auth === "off" ? "ecauth" : "ecwait";
    else if (!hasFans && (f.connected || ec.driver === "ok")) view = ec.driver === "ok" ? "start" : ec.driver ? "nodrv" : "";
    probeBtn.hidden = !(ec.driver === "ok" && hasFans && view === "");
    probeBtn.title = ec.profile ? `已有本机配置（${ec.profile.board || "本机"}），重新探测会覆盖` : "自动找出本机风扇转速在 EC 里的位置";
    const last = ec.last && ec.last.fans && ec.last.fans.length ? `${ec.last.fans.map(rpm4).join(" / ")} RPM` : "";
    const key = view === "run" ? "run" : view + (pr.id || "") + (view.startsWith("ec") ? last + (ec.last && ec.last.at) : "");
    if (key !== probeUi) {
      probeUi = key;
      const steps = `<ol class="fp-steps">${PROBE_PHASES.map(([k, t], i) => `<li data-k="${k}"><b>${i + 1}</b>${t}</li>`).join("")}</ol>`;
      fanMsg.dataset.view = view;
      fanMsg.innerHTML =
        view === "start" ? `<b>读不到风扇转速</b><span>笔记本 / 迷你主机的风扇由 EC 芯片控制。运行一次风扇探测，自动找出本机风扇转速的位置，以后直接读取。</span>
          <div class="fp-btns"><button type="button" class="fp-go"><i class="ic" style="--i:url(icons/radar.svg)"></i>开始风扇探测</button></div><em>约 2.5 分钟 · 只读 EC，不写入</em>`
        : view === "confirm" ? `<b>开始风扇探测？</b><span>约 2.5 分钟：空闲 30 秒 → <u>CPU 满载 70 秒，风扇会变响</u> → 冷却 50 秒。请插着电源，期间不要运行大型程序。</span>
          <div class="fp-btns"><button type="button" class="fp-go">开始</button><button type="button" class="fp-no">取消</button></div>`
        : view === "run" ? `<div class="fp-head"><b>风扇探测中</b><span class="fp-pct num"></span></div>${steps}
          <div class="fp-bar"><i></i></div><div class="fp-info"><span class="fp-txt"></span><button type="button" class="fp-no">取消</button></div>`
        : view === "done" ? `<b class="ok">探测完成</b><span class="fp-res"></span><div class="fp-btns"><button type="button" class="fp-ok">好的</button></div>`
        : view === "fail" ? `<b>没有找到风扇转速</b><span class="fp-res"></span><div class="fp-btns"><button type="button" class="fp-go">重新探测</button>${hasFans ? `<button type="button" class="fp-ok">关闭</button>` : ""}</div>`
        : view === "ecwait" ? `<b class="ok">正在读取本机风扇</b><span>已找到本机配置（${ec.profile.board || "本机"} · ${ec.profile.fans} 个风扇），${ec.autorun ? "正在自动启动 EC 读取，无需授权" : "正在启动 EC 读取，请在弹出的授权窗口点“是”"}。</span>
          ${last ? `<div class="fp-last"><small>上次读数</small><b class="num">${last}</b><small>${ec.last.at || ""}</small></div>` : ""}<em>配置已自动保存，重启程序无需重新探测</em>`
        : view === "ecauth" ? `<b>${ec.auth === "off" ? "未自动读取 EC" : "需要管理员授权"}</b><span>本机配置已保存（${ec.profile.board || "本机"} · ${ec.profile.fans} 个风扇），${ec.auth === "off" ? "设置里已关闭“启动时自动读取”" : "授权窗口被取消，暂时读不到 EC"}。</span>
          ${last ? `<div class="fp-last"><small>上次读数</small><b class="num">${last}</b><small>${ec.last.at || ""}</small></div>` : ""}
          <div class="fp-btns"><button type="button" class="fp-auth"><i class="ic" style="--i:url(icons/radar.svg)"></i>授权读取</button><button type="button" class="fp-go2">重新探测</button></div>
          <em>授权一次后自动开启“免授权自动读取”，以后启动不再弹窗</em>`
        : view === "nodrv" ? `<b>需要 PawnIO 驱动</b><span>读取 EC 需要 PawnIO 驱动：以管理员身份运行一次附带的 LibreHardwareMonitor，提示安装 PawnIO 时点“是”，装完重启电脑。</span>`
        : "";
      const go = fanMsg.querySelector(".fp-go"), no = fanMsg.querySelector(".fp-no"), ok = fanMsg.querySelector(".fp-ok");
      if (go) go.onclick = () => { if (view === "confirm") probeAct("start"); else { probeConfirm = true; probeRedraw(); } };
      if (no) no.onclick = () => { if (view === "run") probeAct("cancel"); else { probeConfirm = false; probeRedraw(); } };
      if (ok) ok.onclick = () => { probeSeen = pr.id; probeRedraw(); };
      const au = fanMsg.querySelector(".fp-auth"), g2 = fanMsg.querySelector(".fp-go2");
      if (au) au.onclick = () => probeAct("auth");
      if (g2) g2.onclick = () => { probeConfirm = true; probeRedraw(); };
    }
    if (view === "run") {
      const pct = clamp(pr.pct || 0, 0, 100), cur = PROBE_PHASES.findIndex(([k]) => k === pr.phase);
      fanMsg.querySelector(".fp-pct").textContent = pct.toFixed(0) + "%";
      fanMsg.querySelector(".fp-bar i").style.transform = `scaleX(${pct / 100})`;
      fanMsg.querySelectorAll(".fp-steps li").forEach((li, i) => { li.classList.toggle("on", i === cur); li.classList.toggle("done", i < cur); });
      const tip = pr.phase === "load" ? "CPU 满载中，风扇会变响" : pr.phase === "cool" ? "已停止负载，等待风扇降速" : "记录空闲数据";
      fanMsg.querySelector(".fp-txt").textContent = `${tip} · ${pr.round || 0}/${pr.rounds || "--"} 轮 · 剩余 ${mmss(pr.eta || 0)}`;
    }
    const r = fanMsg.querySelector(".fp-res");
    if (r) r.textContent = pr.msg || "";
    return view !== "";
  }
  // 6.8.0：设置面板里的“风扇探测”入口（所有皮肤都能用；液态玻璃的风扇卡片上也有）
  let stProbeArm = false;
  function syncProbeSettings(f) {
    const ec = f.ec || {}, pr = f.probe || { state: "idle" }, m = ec.machine || {}, run = pr.state === "running";
    $("st-fp-board").textContent = [m.vendor, m.board || m.product].filter(Boolean).join(" ") || "无法读取";
    $("st-fp-prof").textContent = ec.profile ? `已配置 · ${ec.profile.fans} 个风扇${ec.profile.created ? "（" + ec.profile.created.slice(0, 10) + "）" : ""}` : "未配置";
    const ecFans = Object.entries(f.src || {}).filter(([, v]) => v === "EC").map(([k]) => f[k]).filter((v) => v != null);
    const lastTxt = ec.last && ec.last.fans && ec.last.fans.length ? `上次 ${ec.last.fans.join(" / ")} RPM` : "";
    $("st-fp-now").textContent = ecFans.length ? ecFans.join(" / ") + " RPM" : ec.profile ? (ec.running ? "读取中…" : ec.auth === "declined" || ec.auth === "off" ? (ec.auth === "off" ? "未自动读取" : "未授权") + (lastTxt ? " · " + lastTxt : "") : lastTxt || "未启动（LHM 已能读到风扇）") : "--";
    // 6.8.2：启动时自动读取（配置文件自动保存、启动自动加载）；免授权 = 已注册计划任务，启动时不再弹 UAC
    $("st-fp-auto").checked = S.ec_auto !== false;
    $("st-fp-auto").disabled = !ec.profile;
    $("st-fp-autov").textContent = !ec.profile ? "探测后可用" : S.ec_auto === false ? "已关闭" : ec.autorun ? "已开启 · 免授权" : "已开启 · 首次需授权";
    $("st-fp-path").textContent = ec.profile && ec.profile.path ? ec.profile.path : "--";
    $("st-fp-path").title = $("st-fp-path").textContent;
    $("st-fp-auth").hidden = !(ec.profile && (ec.auth === "declined" || ec.auth === "off") && !run);
    $("st-fp-v").textContent = run ? `探测中 ${Math.round(pr.pct || 0)}%` : ec.driver === "missing" ? "未安装 PawnIO" : ec.profile ? "已配置 · " + (ec.profile.board || "本机") : ec.driver === "ok" ? "未配置" : "不可用";
    $("st-fp-run").hidden = !run;
    if (run) {
      const pct = clamp(pr.pct || 0, 0, 100), cur = PROBE_PHASES.findIndex(([k]) => k === pr.phase);
      $("st-fp-pct").textContent = pct.toFixed(0) + "%";
      $("st-fp-bar").style.transform = `scaleX(${pct / 100})`;
      document.querySelectorAll("#st-fp-run .fp-steps li").forEach((li, i) => { li.classList.toggle("on", i === cur); li.classList.toggle("done", i < cur); });
      $("st-fp-txt").textContent = `${pr.round || 0}/${pr.rounds || "--"} 轮 · 剩余 ${mmss(pr.eta || 0)}`;
    }
    const msg = $("st-fp-msg");
    const showMsg = !run && (pr.state === "done" || pr.state === "failed") && pr.msg;
    msg.hidden = !showMsg; msg.className = "st-fp-msg " + (pr.state === "done" ? "ok" : "bad");
    if (showMsg) msg.textContent = pr.msg;
    if (ec.driver === "missing" && !run) { msg.hidden = false; msg.className = "st-fp-msg bad"; msg.textContent = "没有安装 PawnIO 驱动：以管理员身份运行一次附带的 LibreHardwareMonitor，提示安装 PawnIO 时点“是”，装完重启电脑。"; }
    const go = $("st-fp-go");
    go.hidden = run; go.disabled = ec.driver !== "ok";
    go.querySelector("span").textContent = stProbeArm ? "确认开始（CPU 将满载 70 秒）" : ec.profile ? "重新探测" : "开始风扇探测";
    go.classList.toggle("arm", stProbeArm);
    $("st-fp-no").hidden = !(run || stProbeArm);
  }
  $("st-fp-auto").onchange = (e) => { save({ ec_auto: e.target.checked }); post("/api/fan_probe?act=" + (e.target.checked ? "auto_on" : "auto_off")); if (lastFan) syncProbeSettings(lastFan.f); };
  $("st-fp-auth").onclick = () => probeAct("auth");
  $("st-fp-go").onclick = () => {
    if (!stProbeArm) { stProbeArm = true; } else { stProbeArm = false; probeAct("start"); }
    if (lastFan) syncProbeSettings(lastFan.f);
  };
  $("st-fp-no").onclick = () => {
    if (stProbeArm) stProbeArm = false; else probeAct("cancel");
    if (lastFan) syncProbeSettings(lastFan.f);
  };
  function updateFans(f, g) {
    lastFan = { f, g };
    syncProbeSettings(f);
    const vals = { cpu: f.cpu, cpu2: f.cpu2, pump: f.pump, gpu: f.gpu ?? (g && g.fan) };
    for (const k of ["cpu", "pump", "gpu"]) fanHas[k] = !f.connected || vals[k] != null;
    fanHas.cpu2 = !!f.connected && vals.cpu2 != null;
    fanHas.msg = renderProbe(f, !!f.connected && (vals.cpu != null || vals.pump != null || vals.gpu != null));
    const sig = ["cpu", "cpu2", "pump", "gpu", "msg"].map((k) => +fanHas[k]).join("") + fanMsg.dataset.view;
    if (sig !== fanSig) { fanSig = sig; applyFanHas(); }
    for (const [key, label] of FAN_SPECS) {
      const o = fanG[key], v = f.connected ? vals[key] : null;
      o.el.classList.toggle("na", v == null);
      setSpin(o.ic, v || 0);
      if (v == null) {
        o.ring.set(null); o.v.textContent = NA;
        o.l.textContent = !f.connected ? label : key === "pump" ? "水泵·未检测到" : label + "·不可用"; continue;
      }
      o.hi = Math.max(o.hi, v * 1.1);
      o.ring.set(v / o.hi, false);
      o.v.innerHTML = `${v}<small>RPM</small>`;
      o.l.textContent = key === "gpu" && v === 0 ? "GPU 风扇·停转" : key === "cpu" && f.cpu_guess ? "CPU 风扇*" : key === "cpu" && fanHas.cpu2 ? "CPU 风扇 1" : label;
    }
    const srcTag = widgets.fan && widgets.fan.querySelector(".fan-src");
    if (srcTag) {
      const srcs = Object.values(f.src || {}), ec = srcs.includes("EC"), lhm = srcs.includes("LHM");
      const board = f.ec && f.ec.profile && f.ec.profile.board;
      srcTag.textContent = ec && lhm ? "LHM + EC" : ec ? "EC" + (board ? " · " + board : "") : lhm ? "LHM" : "";
    }
    const cpuTxt = f.connected && f.cpu != null ? `CPU ${f.cpu}${f.cpu2 != null ? " / " + f.cpu2 : ""}` : null;
    const parts = [cpuTxt, f.connected && f.pump != null ? `泵 ${f.pump}` : null].filter(Boolean);
    $("cpu-fan").textContent = parts.length ? parts.join(" · ") : (f.connected ? "未检测到" : NA);
    setSpin($("cpu-fan-ic"), f.connected ? f.cpu || 0 : 0);
  }
  // 6.7.9：进程占用前 10
  function updateTops(p) {
    if (!widgetsOn || !p) return;
    const fmtMem = (b) => (b >= 2 ** 30 ? (b / 2 ** 30).toFixed(2) + " GB" : Math.round(b / 2 ** 20) + " MB");
    for (const k of ["cpu", "mem"]) {
      const list = p[k] || [], T = tops[k], top = list.length ? (k === "cpu" ? list[0][1] : list[0][1]) : 1;
      T.rows.forEach((r, i) => {
        const it = list[i];
        r.li.classList.toggle("empty", !it);
        if (!it) { r.nm.textContent = ""; r.v.textContent = ""; r.bar.style.transform = "scaleX(0)"; return; }
        const [name, val] = it, cnt = k === "cpu" ? it[2] : it[3];
        r.nm.innerHTML = ""; r.nm.textContent = name.replace(/\.exe$/i, "");
        if (cnt > 1) { const em = document.createElement("em"); em.textContent = "×" + cnt; r.nm.appendChild(em); }
        r.nm.title = name;
        r.v.textContent = k === "cpu" ? val.toFixed(1) + "%" : fmtMem(val);
        r.bar.style.transform = `scaleX(${clamp(val / Math.max(k === "cpu" ? 5 : 1, top), 0, 1)})`;
        r.li.classList.toggle("hot", k === "cpu" ? val >= 50 : it[2] >= 20);
      });
    }
  }

  function toast(msg, ms = 5000) {
    const t = $("toast"); t.textContent = msg; t.classList.remove("hidden");
    clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.add("hidden"), ms);
  }

  // ------------------------------------------------------------------ 6.8.3 在线升级
  // 状态随 /api/data 每秒下发（d.update）；按钮调用 POST /api/update?act=check / download / cancel / skip / ack / apply
  let U = null, updNoticeDone = false, updNotesSrc = null;
  const UPD_HAS = ["available", "downloading", "ready", "applying"];
  const updMB = (b) => (b / 2 ** 20).toFixed(1) + " MB";
  const updNotes = (s) => String(s || "").replace(/\r\n/g, "\n").replace(/\*\*/g, "").replace(/`/g, "").replace(/^#{1,6}\s*/gm, "").trim();
  async function updAct(act) {
    const r = await post("/api/update?act=" + act);
    if (r && r.update) syncUpd(r.update);
    return r || {};
  }
  function syncUpd(u) {
    if (!u || !$("b-upd")) return;
    U = u;
    const st = u.state, ver = u.latest, has = !!ver && UPD_HAS.includes(st), dl = st === "downloading", ready = st === "ready";
    const pct = u.total ? clamp(Math.round((u.done / u.total) * 100), 0, 100) : 0;
    // 标题栏：有新版本时显示小红点 + 版本号；下载好后变成“重启升级”
    const pill = $("b-upd"), showPill = has && !u.skipped;
    pill.hidden = !showPill; pill.classList.toggle("ready", ready);
    if (showPill) $("b-upd-t").textContent = st === "applying" ? "正在升级…" : ready ? `重启升级到 ${ver}` : dl ? `新版本 ${ver} · ${pct}%` : `新版本 ${ver}`;
    $("st-upd-dot").hidden = !showPill;
    document.querySelectorAll("header .ver").forEach((e) => (e.textContent = "Beta" + (u.label || u.current)));
    // 设置 → 在线升级
    $("st-upd-cur").textContent = "Beta " + (u.label || u.current);
    $("st-upd-new").textContent = ver ? `Beta ${ver}${u.date ? "（" + u.date + "）" : ""}` : st === "checking" ? "检查中…" : "--";
    $("st-upd-v").textContent = st === "checking" ? "正在检查…" : dl ? `下载中 ${pct}%` : ready ? `${ver} 已下载` : st === "available" ? `发现新版本 ${ver}`
      : st === "applying" ? "正在升级…" : st === "latest" ? "已是最新" : st === "error" ? "检查失败" : { auto: "自动下载", notify: "只提醒", off: "已关闭" }[u.mode] || "--";
    document.querySelectorAll("#st-upd-mode button").forEach((b) => b.classList.toggle("on", b.dataset.v === u.mode));
    $("st-upd-run").hidden = !dl;
    if (dl) {
      $("st-upd-runt").textContent = `正在下载 ${ver}` + (u.total ? ` · ${updMB(u.done)} / ${updMB(u.total)}` : u.done ? ` · ${updMB(u.done)}` : "");
      $("st-upd-pct").textContent = pct + "%";
      $("st-upd-bar").style.transform = `scaleX(${pct / 100})`;
    }
    const msg = $("st-upd-msg"), t = u.last_check ? new Date(u.last_check * 1000).toTimeString().slice(0, 5) : "";
    let m = "", ok = true;
    if (st === "error") { m = "检查 / 下载失败：" + (u.error || "未知错误") + "。可以稍后再试，或到发布页面手动下载。"; ok = false; }
    else if (has && u.failed) { m = `上次升级到 ${ver} 没有成功，已自动换回当前版本。可以再试一次，或到发布页面手动下载。`; ok = false; }
    else if (has && !u.frozen) { m = "当前是源码运行，不能自动替换程序：请到发布页面下载新版本，或用 git 拉取最新源码。"; ok = false; }
    else if (ready) m = "新版本已下载并通过 SHA256 校验。点“重启并升级”：程序会关闭、替换后自动重新打开，设置和布局都会保留。";
    else if (st === "latest") m = `已是最新版本${t ? "（" + t + " 检查）" : ""}。`;
    else if (st === "available" && u.skipped) m = `已跳过 ${ver}，有更新的版本时再提醒。`;
    msg.hidden = !m; msg.className = "st-fp-msg " + (ok ? "ok" : "bad"); msg.textContent = m;
    const notes = has ? updNotes(u.notes) : "";
    $("st-upd-notes").hidden = !notes;
    if (notes !== updNotesSrc) { updNotesSrc = notes; $("st-upd-notes-t").textContent = notes; }
    const go = $("st-upd-go");
    go.disabled = st === "checking" || dl || st === "applying";
    go.querySelector("span").textContent = st === "checking" ? "正在检查…" : dl ? "下载中…" : st === "applying" ? "正在升级…"
      : ready ? "重启并升级" : st === "available" && u.frozen ? "下载新版本" : "检查更新";
    go.classList.toggle("ready", ready);
    $("st-upd-cancel").hidden = !dl;
    $("st-upd-skip").hidden = !(has && !dl && st !== "applying" && !u.skipped);
    // 升级完成 / 失败回滚后的提示（只显示一次）
    if (u.notice && !updNoticeDone) {
      updNoticeDone = true;
      const n = u.notice;
      if (n.kind === "updated") toast(`已升级到 Beta ${n.version}${n.frm ? "（原 " + n.frm + "）" : ""}，设置和布局都已保留。更新内容见 设置 → 在线升级。`, 9000);
      else toast(`升级到 Beta ${n.version} 没有成功，已自动换回 Beta ${n.frm}。${n.msg ? "原因：" + n.msg : ""}`, 12000);
      if (n.kind === "updated" && n.notes) { updNotesSrc = updNotes(n.notes); $("st-upd-notes-t").textContent = updNotesSrc; $("st-upd-notes").hidden = false; }
      updAct("ack");
    }
  }
  async function updApply() {
    const r = await updAct("apply");
    toast(r.msg || (r.ok ? "正在升级…" : "升级没有开始"), 8000);
  }
  function openUpdSettings() {
    if ($("settings").classList.contains("hidden")) $("b-settings").click();
    const f = $("st-upd-fold"); f.open = true;
    setTimeout(() => f.scrollIntoView({ block: "start", behavior: "smooth" }), 50);
  }
  $("b-upd").onclick = (e) => { e.stopPropagation(); if (U && U.state === "ready" && U.frozen) updApply(); else openUpdSettings(); };
  $("st-upd-go").onclick = () => {
    if (U && U.state === "ready") return updApply();
    if (U && U.state === "available" && U.frozen) return updAct("download");
    updAct("check");
  };
  $("st-upd-cancel").onclick = () => updAct("cancel");
  $("st-upd-skip").onclick = () => updAct("skip");
  $("st-upd-page").onclick = () => post("/api/open_url?url=" + encodeURIComponent((U && U.page) || "https://github.com/PRM-AI/PRM/releases"));
  document.querySelectorAll("#st-upd-mode button").forEach((b) => (b.onclick = () => {
    save({ update_mode: b.dataset.v });
    if (U) { U.mode = b.dataset.v; syncUpd(U); }
    if (b.dataset.v !== "off" && U && (U.state === "idle" || U.state === "error")) updAct("check");
  }));

  // ------------------------------------------------------------------ 性能面板（原型保留）
  let rafFrames = 0, vFrames = 0, rfps = 0, vfps = 0, rafOn = false;
  let rafId = 0, videoFrameId = 0, perfTimer = 0, perfLastT = 0;
  const raf = () => { rafFrames++; if (rafOn) rafId = requestAnimationFrame(raf); };
  const videoFrame = () => {
    if (!rafOn || video.paused || video.classList.contains("hidden")) return;
    vFrames++;
    if (video.requestVideoFrameCallback) videoFrameId = video.requestVideoFrameCallback(videoFrame);
  };
  function stopPerfCounters() {
    rafOn = false;
    if (rafId) cancelAnimationFrame(rafId);
    if (videoFrameId && video.cancelVideoFrameCallback) video.cancelVideoFrameCallback(videoFrameId);
    if (perfTimer) clearInterval(perfTimer);
    rafId = videoFrameId = perfTimer = 0;
    rafFrames = vFrames = 0;
  }
  function startPerfCounters() {
    if (rafOn || document.hidden || $("perf-panel").classList.contains("hidden")) return;
    rafOn = true; perfLastT = performance.now();
    rafId = requestAnimationFrame(raf);
    if (video.requestVideoFrameCallback && !video.paused && !video.classList.contains("hidden"))
      videoFrameId = video.requestVideoFrameCallback(videoFrame);
    perfTimer = setInterval(() => {
      const now = performance.now(), dt = Math.max(0.001, (now - perfLastT) / 1000);
      perfLastT = now; rfps = rafFrames / dt; vfps = vFrames / dt;
      rafFrames = vFrames = 0; window.__perf = { rfps, vfps };
    }, 1000);
  }
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stopPerfCounters();
    else if (!$("perf-panel").classList.contains("hidden")) startPerfCounters();
  });
  const playing = () => !video.classList.contains("hidden") && !video.paused;
  video.addEventListener("play", () => {
    if (rafOn && video.requestVideoFrameCallback && !videoFrameId) videoFrameId = video.requestVideoFrameCallback(videoFrame);
  });
  video.addEventListener("pause", () => {
    if (videoFrameId && video.cancelVideoFrameCallback) video.cancelVideoFrameCallback(videoFrameId);
    videoFrameId = 0;
  });
  function perfTick(p) {
    $("perf-line").textContent = `背景 ${playing() ? (rafOn ? vfps.toFixed(0) + " fps" : "监测面板关闭") : "静态"} · 界面 CPU ${p.ui_cpu ?? "-"}% · 后台 CPU ${p.py_cpu ?? "-"}%`;
    if ($("perf-panel").classList.contains("hidden")) return;
    const q = video.getVideoPlaybackQuality ? video.getVideoPlaybackQuality() : null;
    $("pp-vfps").textContent = playing() ? `${vfps.toFixed(1)} fps` : "未播放";
    $("pp-rfps").textContent = `${rfps.toFixed(0)} fps`;
    $("pp-dec").textContent = playing() ? `${bgDesc} · ${video.videoWidth}×${video.videoHeight}` : bgDesc;
    $("pp-drop").textContent = q ? `${q.droppedVideoFrames} / ${q.totalVideoFrames}` : NA;
    $("pp-size").textContent = `${innerWidth}×${innerHeight}（缩放 ${devicePixelRatio}）`;
    $("pp-py").textContent = `${p.py_cpu ?? "-"}% / ${p.py_mem ?? "-"} MB`;
    $("pp-ui").textContent = p.ui_procs ? `${p.ui_cpu}% / ${p.ui_mem} MB（${p.ui_procs} 个进程）` : "未检测到（浏览器模式）";
    $("pp-total").textContent = `${((p.py_cpu || 0) + (p.ui_cpu || 0)).toFixed(1)}% / ${(p.py_mem || 0) + (p.ui_mem || 0)} MB`;
  }
  function togglePopup(id, btn) {
    const el = $(id), show = el.classList.contains("hidden");
    document.querySelectorAll(".popup").forEach((p) => p.classList.add("hidden"));
    document.querySelectorAll(".hbtn.active").forEach((b) => b.classList.remove("active"));
    if (show) { el.classList.remove("hidden"); btn.classList.add("active"); }
    if (show && id === "perf-panel") startPerfCounters();
    else if (id === "perf-panel") stopPerfCounters();
    if (show && id === "perf-panel" && D) perfTick(D.perf || {});
  }
  // 全屏：WebView2 窗口由 Python 切换为无边框全屏（按当前屏幕分辨率铺满）；浏览器模式用网页全屏接口
  let isFull = false;
  function setFullUI(on) {
    isFull = on;
    const b = $("b-full");
    b.querySelector("span").textContent = on ? "退出全屏" : "全屏";
    b.querySelector(".ic").style.setProperty("--i", `url(icons/${on ? "exitfull" : "fullscreen"}.svg)`);
    b.classList.toggle("active", on);
    sbShow(on);
  }
  async function toggleFull(want) {
    if (want === undefined) want = !isFull;
    if (want === isFull) return;
    const r = await post("/api/window?act=" + (want ? "fullscreen" : "exit_fullscreen"));
    if (r && r.native) { setFullUI(!!r.full); return; }
    try {
      if (want) await document.documentElement.requestFullscreen(); else if (document.fullscreenElement) await document.exitFullscreen();
    } catch (e) { toast("无法进入全屏：" + e.message); }
  }
  document.addEventListener("fullscreenchange", () => setFullUI(!!document.fullscreenElement));
  $("b-full").onclick = () => toggleFull();
  document.addEventListener("keydown", (e) => {
    if (e.key === "F11") { e.preventDefault(); toggleFull(); }
    else if (e.key === "Escape" && isFull && !document.querySelector(".popup:not(.hidden)")) toggleFull(false);
  });
  $("b-perf").onclick = () => togglePopup("perf-panel", $("b-perf"));
  $("b-settings").onclick = () => togglePopup("settings", $("b-settings"));
  $("st-close").onclick = $("st-done").onclick = () => togglePopup("settings", $("b-settings"));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") { document.querySelectorAll(".popup").forEach((p) => p.classList.add("hidden")); $("about-mask").classList.add("hidden"); } });

  // ------------------------------------------------------------------ 关于
  function showAbout(on) {
    $("about").classList.toggle("hidden", !on); $("about-mask").classList.toggle("hidden", !on);
  }
  $("st-about").onclick = () => showAbout(true);
  $("ab-close").onclick = $("ab-ok").onclick = $("about-mask").onclick = () => showAbout(false);
  document.querySelectorAll(".ab-lic").forEach((d) => d.addEventListener("toggle", async () => {
    const pre = d.querySelector(".ab-text");
    if (!d.open || pre.dataset.ok) return;
    try {
      const buf = await fetch(d.dataset.file, { cache: "no-store" }).then((r) => r.arrayBuffer());
      pre.textContent = new TextDecoder("utf-8").decode(buf).replace(/\r\n/g, "\n"); pre.dataset.ok = 1;
    } catch { pre.textContent = "读取失败"; }
  }));

  // ------------------------------------------------------------------ 屏保模式
  // WebView2 窗口：Python 用系统级空闲时间（GetLastInputInfo）判断，到时间后全屏并调用 rm.saver(true)，
  //               有操作时 Python 也会检测到并退出（窗口没焦点时也能退出）。
  // 浏览器模式：网页自己按页面内的操作计时（只能在页面内隐藏按钮和鼠标）。
  let saverOn = false, saverT0 = 0, sx = null, sy = null, lastAct = Date.now(), nativeSaver = false;
  function setSaver(on) {
    if (on === saverOn) return;
    saverOn = on; saverT0 = performance.now(); sx = sy = null;
    document.documentElement.classList.toggle("saver", on);
    if (on) { document.querySelectorAll(".popup").forEach((p) => p.classList.add("hidden")); $("about-mask").classList.add("hidden");
      document.querySelectorAll(".hbtn.active").forEach((b) => b.id !== "b-full" && b.classList.remove("active")); }
    layout();
  }
  function quitSaver() {
    if (!saverOn || performance.now() - saverT0 < 1000) return;
    setSaver(false); lastAct = Date.now();
    post("/api/window?act=saver_off");
  }
  addEventListener("mousemove", (e) => {
    lastAct = Date.now();
    if (!saverOn) return;
    if (sx === null) { sx = e.screenX; sy = e.screenY; return; }
    if (Math.abs(e.screenX - sx) + Math.abs(e.screenY - sy) > 12) quitSaver();
  }, true);
  for (const ev of ["mousedown", "keydown", "wheel", "touchstart", "contextmenu"])
    addEventListener(ev, (e) => { lastAct = Date.now(); if (saverOn) { e.preventDefault(); e.stopPropagation(); quitSaver(); } }, { capture: true, passive: false });
  setInterval(() => {   // 浏览器模式的页面内计时
    if (nativeSaver || saverOn || !S.saver_on) return;
    if (Date.now() - lastAct >= (S.saver_min || 10) * 60000) setSaver(true);
  }, 5000);
  async function startSaver() {
    const r = await post("/api/window?act=saver_on");
    nativeSaver = !!(r && r.native);
    setSaver(true);
  }
  function syncSaverUI() {
    const m = S.saver_min || 10;
    $("st-sv").checked = !!S.saver_on; $("st-svm").value = m; $("st-svm-v").textContent = m + " 分钟";
    document.querySelector(".st-saver").classList.toggle("off", !S.saver_on);
    if (typeof syncFoldVals === "function") syncFoldVals();
  }
  $("st-sv").onchange = (e) => { save({ saver_on: e.target.checked }); syncSaverUI(); };
  $("st-svm").oninput = (e) => { S.saver_min = +e.target.value; $("st-svm-v").textContent = e.target.value + " 分钟"; };
  $("st-svm").onchange = (e) => { save({ saver_min: +e.target.value }); syncFoldVals(); };
  $("st-svtest").onclick = () => startSaver();
  $("st-fold").addEventListener("toggle", (e) => save({ st_fold_open: e.target.open }));
  // 6.7.8：所有设置分组都能折叠，记住各组的展开状态（“个性化设置”沿用 st_fold_open）
  let foldSync = false;
  document.querySelectorAll("details.st-fold[data-k]").forEach((d) => {
    if (d.dataset.k === "custom") return;
    d.addEventListener("toggle", () => {
      if (foldSync) return;
      const f = { ...(S.st_folds || {}) }; f[d.dataset.k] = d.open; S.st_folds = f; save({ st_folds: f });
    });
  });
  function syncFolds() {
    foldSync = true;
    const f = S.st_folds || {};
    document.querySelectorAll("details.st-fold[data-k]").forEach((d) => {
      if (d.dataset.k !== "custom") d.open = f[d.dataset.k] !== undefined ? !!f[d.dataset.k] : d.dataset.k === "skin";
    });
    setTimeout(() => (foldSync = false));
  }
  function syncFoldVals() {
    const sk = $("st-skin"), o = sk && sk.selectedOptions[0];
    if ($("st-skin-v") && o) $("st-skin-v").textContent = o.textContent.trim();
    if ($("st-sv-v")) $("st-sv-v").textContent = S.saver_on ? `已开启 · ${S.saver_min || 10} 分钟` : "已关闭";
  }
  // 6.7.8：状态栏徽章自定义图片 / GIF
  function applySbLogo() {
    const v = S.sb_logo ? `url("/media/${encodeURIComponent(S.sb_logo)}")` : "var(--logo)";
    document.documentElement.style.setProperty("--sb-logo", v);
    if ($("st-logo-reset")) $("st-logo-reset").disabled = !S.sb_logo;
  }
  $("st-logo-pick").onclick = () => $("st-logo-file").click();
  $("st-logo-file").onchange = async (e) => {
    const f = e.target.files[0]; e.target.value = ""; if (!f) return;
    const msg = $("st-logo-msg"), old = msg.dataset.tip || (msg.dataset.tip = msg.textContent);
    msg.textContent = `正在设置徽章图标 ${f.name}（${fmtSize(f.size)}）…`;
    try {
      const r = await fetch("/api/upload_logo?name=" + encodeURIComponent(f.name), { method: "POST", body: f }).then((x) => x.json());
      if (r.error) throw new Error(r.error);
      S.sb_logo = r.file; applySbLogo(); msg.textContent = `徽章图标已换成：${f.name}`;
    } catch (err) { msg.textContent = "设置失败：" + err.message; }
    setTimeout(() => (msg.textContent = old), 4000);
  };
  $("st-logo-reset").onclick = async () => { await post("/api/reset_logo"); S.sb_logo = null; applySbLogo(); };

  // ------------------------------------------------------------------ 设置页
  function syncSettingsUI() {
    syncSaverUI(); $("st-fold").open = !!S.st_fold_open; syncFolds(); syncFoldVals(); applySbLogo();
    $("st-tr").value = S.panel_transparency ?? 44; $("st-tr-v").textContent = S.panel_transparency ?? 44;
    // 仪表颜色
    const box = $("swatches"); box.innerHTML = "";
    const cur = (S.gauge_color || "").toLowerCase();
    const opts = [["跟随主题", null, theme.accent], ...GAUGE_PRESETS.map(([n, c]) => [n, c, c])];
    for (const [name, val, show] of opts) {
      const b = document.createElement("button"); b.className = "sw" + (val ? "" : " follow"); b.title = name; b.style.background = show;
      if ((!val && !cur) || (val && val === cur)) b.classList.add("sel");
      b.onclick = () => { save({ gauge_color: val }); applyTheme(); };
      box.appendChild(b);
    }
    const custom = cur && !opts.some(([, v]) => v === cur);
    const cb = document.createElement("label"); cb.className = "sw custom" + (custom ? " sel" : ""); cb.title = "自定义颜色";
    if (custom) cb.style.background = cur;
    cb.innerHTML = `+<input type="color" value="${cur || theme.accent}">`;
    cb.querySelector("input").oninput = (e) => { save({ gauge_color: e.target.value.toLowerCase() }); applyTheme(); };
    box.appendChild(cb);
    $("st-gc-v").textContent = !cur ? "跟随主题" : (opts.find(([, v]) => v === cur) || ["自定义 " + cur])[0];
    // 背景列表
    const list = $("bg-list"); list.innerHTML = "";
    const add = (file, name, type, thumb) => {
      const it = document.createElement("div"); it.className = "bgi" + ((S.custom_bg || null) === file ? " sel" : "");
      it.title = name;
      if (type === "video" && file) it.innerHTML = `<video src="${thumb}#t=0.5" muted preload="metadata"></video>`;
      else if (thumb) it.style.backgroundImage = `url("${thumb}")`;
      it.innerHTML += `<span>${name}</span>` + (type === "video" ? "<em>动画</em>" : "");
      it.onclick = () => { save({ custom_bg: file, ...(type === "video" ? { anim: true } : {}) }); applyBackground(); };
      list.appendChild(it);
    };
    add(null, `主题自带（${theme.name}）`, theme.video ? "video-theme" : "image", theme.bg);
    for (const b of S.backgrounds || []) add(b.file, b.name, b.type, "/media/" + encodeURIComponent(b.file));
    $("st-delbg").disabled = !S.custom_bg;
    $("st-bg-v").textContent = bgDesc;
    $("st-fit").value = S.bg_fit || "cover";
    $("st-dim").value = S.bg_dim || 0; $("st-dim-v").textContent = S.bg_dim || 0;
    $("st-speed").value = String(S.bg_speed || 1);
    $("st-anim").checked = !!S.anim;
  }
  $("st-tr").oninput = (e) => { const v = +e.target.value; $("st-tr-v").textContent = v; S.panel_transparency = v;
    document.documentElement.style.setProperty("--pane-alpha", (1 - v / 100).toFixed(3)); save({ panel_transparency: v }); };
  $("st-fit").onchange = (e) => { save({ bg_fit: e.target.value }); applyBackground(); };
  $("st-dim").oninput = (e) => { save({ bg_dim: +e.target.value }); $("st-dim-v").textContent = e.target.value;
    document.documentElement.style.setProperty("--dim-op", (e.target.value / 100).toFixed(2)); };
  $("st-speed").onchange = (e) => { save({ bg_speed: +e.target.value }); video.playbackRate = +e.target.value; };
  $("st-anim").onchange = () => toggleAnim();
  $("st-default").onclick = () => {
    save({ panel_transparency: 44, gauge_color: null, custom_bg: null, bg_fit: "cover", bg_dim: 0, bg_speed: 1 });
    applyTheme();
  };
  $("st-import").onclick = () => $("st-file").click();
  $("st-file").onchange = async (e) => {
    const f = e.target.files[0]; e.target.value = ""; if (!f) return;
    const msg = $("st-up-msg"), old = msg.textContent;
    msg.textContent = `正在导入 ${f.name}（${fmtSize(f.size)}）…`;
    try {
      const r = await fetch("/api/upload?name=" + encodeURIComponent(f.name), { method: "POST", body: f }).then((x) => x.json());
      if (r.error) throw new Error(r.error);
      S.backgrounds = [...(S.backgrounds || []), r];
      save({ custom_bg: r.file, ...(r.type === "video" ? { anim: true } : {}) });
      applyBackground(); msg.textContent = `已导入：${r.name}`;
      setTimeout(() => (msg.textContent = old), 4000);
    } catch (err) { msg.textContent = "导入失败：" + err.message; }
  };
  $("st-delbg").onclick = async () => {
    const c = customItem(); if (!c) return;
    await post("/api/delete_bg?file=" + encodeURIComponent(c.file));
    S.backgrounds = (S.backgrounds || []).filter((b) => b.file !== c.file); S.custom_bg = null; applyBackground();
  };

  // ------------------------------------------------------------------ 悬停提示（内容同 5.75）
  const tip = $("tip"); let tipEl = null, tipXY = [0, 0];
  const src = (s) => `数据来源：${s}`;
  function tipText(key) {
    const c = D && D.cpu, g = (D && D.gpu) || {}, m = D && D.mem;
    if (key === "logo") return "双击图标：" + (S.anim ? "关闭" : "开启") + "动态背景" + (!S.anim && !hasAnim() ? "（当前主题没有动画，将切回银河背景）" : "");
    if (key === "b-reset") return "恢复默认的窗格比例、磁盘卡片宽度和窗口大小";
    if (key === "dsash") return "左右拖动调整磁盘卡片宽度";
    if (key === "b-theme") return `切换主题（配色和背景）\n当前：${theme.name}` + (customItem() ? "\n正在使用自定义背景，主题只改变配色" : "");
    if (key === "b-perf") return "显示背景帧率和各进程的 CPU、内存占用";
    if (key === "b-upd") return U && U.state === "ready" ? `新版本 ${U.latest} 已下载并校验\n单击：关闭程序、替换后自动重新打开（设置和布局保留）` : "有新版本\n单击：打开 设置 → 在线升级，查看更新内容并下载";
    if (key === "b-full") return isFull ? "退出全屏（Esc 或 F11）" : "全屏显示，按屏幕分辨率自动排版（F11 切换，Esc 退出）";
    if (key.startsWith("b-")) { const n = key.slice(2); return { LHM: "LibreHardwareMonitor：读取温度、电压、功耗和 GPU 数据\n启动时需要管理员授权", "CPU-Z": "打开 CPU-Z（需要管理员授权）", "GPU-Z": "打开 GPU-Z（需要管理员授权）" }[n]; }
    if (key === "sb-cpu" && c) return `CPU 使用率：${Math.round(c.load)}%\n温度：${c.temp ?? NA}°C　频率：${c.mhz ?? NA} MHz\n功耗：${c.power == null ? NA : c.power.toFixed(1) + " W"}\n单击：在主界面定位 CPU 窗格　拖动：调整顺序`;
    if (key === "sb-core" && c) return `${c.physical} 核 / ${c.logical} 线程\n最高核心：${Math.max(...c.cores.map((x) => x[0])).toFixed(0)}%　平均：${(c.cores.reduce((a, x) => a + x[0], 0) / c.cores.length).toFixed(0)}%\n点击：在主界面定位核心详情`;
    if (key === "sb-gpu") return g.connected ? `${g.name || "GPU"}\n使用率 ${Math.round(g.load ?? 0)}%　温度 ${g.temperature ?? NA}°C\n频率 ${Math.round(g.frequency ?? 0)} MHz　显存 ${Math.round(g.vram ?? 0)}%` : "GPU：LHM 未连接\n请点击“启用LHM”";
    if (key === "b-tools") return "LHM / CPU-Z / GPU-Z\n单击展开开关；绿点为已开启";
    if (key === "sb-logo") return "单击：提示操作\n双击：适配屏幕\n三击：顺序随主\n右击：菜单";
    if (key === "sb-grip") { const h = sbDock.querySelectorAll(".sb-t.sb-hide").length; return "拖动：调整状态栏长度（收起 / 展开图块，最小只留 PRM 徽章）\n按住 Shift 拖动：调整整体大小" + (h ? `\n已收起 ${h} 个图块` : ""); }
    if (key.startsWith("fan-") || key.startsWith("sb-fan-") || key === "cpu-fan") {
      const f = (D && D.fans) || {};
      if (!f.connected) return "风扇转速：LHM 未连接\n请点击“启用LHM”";
      const sname = (k) => ((f.src || {})[k] === "EC" ? "EC" : "LHM");
      const ln = (lab, v, nm, extra = "", k = "") => `${lab}：${v == null ? "未检测到" : v + " RPM"}${v != null && nm ? `（${sname(k)}：${nm}）` : ""}${extra}`;
      const cpu2L = f.cpu2 != null ? "\n" + ln("CPU 风扇 2", f.cpu2, f.cpu2_name, "", "cpu2") : "";
      const cpuL = ln(f.cpu2 != null ? "CPU 风扇 1" : "CPU 风扇", f.cpu, f.cpu_name, f.cpu_guess ? "\n* 主板没有标出哪一路是 CPU 风扇，按第一路有转速的风扇显示" : "", "cpu") + cpu2L;
      const pumpL = ln("水泵", f.pump, f.pump_name, f.pump == null ? "（没有水冷或主板未标出水泵接口）" : "", "pump");
      const gpuL = ln("GPU 风扇", f.gpu, "", f.gpu === 0 ? "（停转：显卡低温时风扇停转属正常）" : f.gpu_n > 1 ? `（${f.gpu_n} 个风扇中转速最高的）` : "");
      const k = key.replace(/^sb-/, "");
      const srcs = [...new Set(Object.values(f.src || {}))].map((x) => (x === "LHM" ? "LibreHardwareMonitor" : "EC（机型配置 " + ((f.ec && f.ec.profile && f.ec.profile.board) || "本机") + "）"));
      return (k === "fan-gpu" ? gpuL : k === "fan-pump" ? pumpL : k === "fan-cpu" && key.startsWith("sb-") ? cpuL + "\n" + pumpL : k === "fan-cpu" ? cpuL : cpuL + "\n" + pumpL) + "\n数据来源：" + (srcs.join(" + ") || "LibreHardwareMonitor");
    }
    if (key === "sb-restore") return "还原主窗口";
    if (key === "sb-pin") return S.sb_pin ? "已固定：状态栏一直显示\n单击取消固定（鼠标离开后自动收起）" : "单击固定状态栏\n不固定时：鼠标碰到停靠的屏幕边缘滑出，离开后收起";
    if (key === "hud-up") return "本次启动后已运行的时间";
    if (key === "hud-state") return "按 CPU / GPU 使用率、温度和内存占用判断\n任意一项 ≥80 时显示告警";
    if (key.startsWith("trend-")) {
      const k = key.slice(6), a = hist[k] || [], name = { cpu: "CPU 使用率", gpu: "GPU 使用率", mem: "内存占用" }[k];
      if (!a.length) return name + "：等待数据";
      return `${name}（最近 ${a.length} 秒）\n平均：${(a.reduce((x, y) => x + y, 0) / a.length).toFixed(0)}%　最高：${Math.max(...a).toFixed(0)}%　最低：${Math.min(...a).toFixed(0)}%`;
    }
    if (!D) return "";
    if (key === "title") return `电脑型号：${D.computer_model}\n操作系统：${D.os}\n${D.updated}`;
    if (key === "cpu-model") return `CPU 型号：${c.model}\n物理核心：${c.physical} 个\n逻辑处理器：${c.logical} 个`;
    if (key === "cpu-load") return `处理器总使用率：${c.load.toFixed(0)}%`;
    if (key === "cpu-temp") return `CPU 温度：${c.temp == null ? "无法读取" : c.temp + "°C"}\n${src(c.temp_src)}`;
    if (key === "cpu-freq") return `CPU 频率：${c.mhz == null ? "无法读取" : c.mhz + " MHz"}\n${src(c.f_src)}`;
    if (key === "cpu-volt") return `CPU Core 电压：${c.volt == null ? NA : c.volt.toFixed(3) + " V"}\n${src(c.mv_status)}`;
    if (key === "cpu-power") return `CPU 封装功耗：${c.power == null ? NA : c.power.toFixed(1) + " W"}\n${src(c.power_src)}`;
    if (key.startsWith("core-")) {
      const i = +key.slice(5), [l, t, phys] = c.cores[i] || [];
      return `逻辑处理器 ${i + 1}：${l?.toFixed(0)}%\n温度：` + (t == null ? "LHM 未提供该核心温度" : `${t}°C（LHM Core #${phys}）`);
    }
    if (key === "gpu-name") return "GPU 型号：" + (g.name || "等待 LHM 数据") + "\n数据来源：LibreHardwareMonitor";
    if (key.startsWith("gpu-")) {
      const k = key.slice(4), label = { load: "GPU 使用率", temperature: "GPU 温度", frequency: "GPU 核心频率", vram: "显存占用率", voltage: "GPU 电压" }[k];
      if (!g.connected) return `${label}：LHM 未连接\n请点击“启用LHM”`;
      const v = g[k];
      const txt = v == null ? "不可用（LHM 未提供）" : k === "voltage" ? (v / 1000).toFixed(3) + " V" : k === "frequency" ? Math.round(v) + " MHz" : k === "temperature" ? Math.round(v) + "°C" : Math.round(v) + "%";
      return `${label}：${txt}\n数据来源：LibreHardwareMonitor`;
    }
    if (key === "mem") return `内存型号：${m.model}\n${m.modules}\n总容量：${fmtSize(m.total)}`;
    if (key.startsWith("disk-")) {
      const x = (D.disks || []).find((d) => d.mount === key.slice(5)); if (!x) return "";
      return `分区：${x.mount}\n硬盘型号：${x.model || "未识别"}\n当前温度：${x.temp == null ? "无数据" : x.temp + "°C"}` +
        (x.temp != null && x.temp >= 80 ? "（≥80°C 高温告警）" : "") +
        `\n温度来源：${x.temp_src || "请点击“启用LHM”或以管理员身份运行"}\n已用：${gb(x.used)} / 总计：${gb(x.total)}（${Math.round(x.percent)}%）`;
    }
    return "";
  }
  function showTip(el) {
    const txt = tipText(el.dataset.tip);
    if (!txt) { tip.classList.add("hidden"); return; }
    tip.textContent = txt; tip.classList.remove("hidden"); moveTip();
  }
  function moveTip() {
    const [cx, cy] = tipXY, w = tip.offsetWidth, h = tip.offsetHeight;
    let x = cx + 14, y = cy + 18;
    if (x + w > innerWidth - 4) x = cx - w - 10;
    if (y + h > innerHeight - 4) y = cy - h - 12;
    tip.style.transform = `translate(${Math.max(4, x)}px, ${Math.max(4, y)}px)`;
  }
  let tipTimer = null;
  document.addEventListener("mouseover", (e) => {
    const el = drag || fdrag ? null : e.target.closest("[data-tip]");
    if (el === tipEl) return;
    tipEl = el; clearTimeout(tipTimer);
    if (!el) { tip.classList.add("hidden"); return; }
    if (!tip.classList.contains("hidden")) showTip(el); else tipTimer = setTimeout(() => tipEl === el && showTip(el), 350);
  });
  document.addEventListener("mousemove", (e) => { tipXY = [e.clientX, e.clientY]; if (tipEl && !tip.classList.contains("hidden")) moveTip(); });
  document.documentElement.addEventListener("mouseleave", () => { tipEl = null; tip.classList.add("hidden"); });

  // ------------------------------------------------------------------ 启动
  // 6.9.5F 节日特别版：第一批数据画到屏幕上后通知启动动画收尾；“硬件交互”皮肤多等 3D 场景建好（最多 4 秒）
  let splashT0 = 0;
  function splashReady(d) {
    if (splashT0 < 0) return;
    if (!splashT0) splashT0 = performance.now();
    const waited = performance.now() - splashT0;
    if (!(d && d.updated) && waited < 3000) return;
    splashT0 = -1;
    const go = () => requestAnimationFrame(() => requestAnimationFrame(() => fetch("/api/splash_ready", { method: "POST" }).catch(() => {})));
    const wait3d = () => (S.ui_skin === "hardware3d" && !hs.eng && performance.now() - t0 < 4000 ? setTimeout(wait3d, 120) : go());
    const t0 = performance.now(); wait3d();
  }
  async function start() {
    try { S = await fetch("/api/settings", { cache: "no-store" }).then((r) => r.json()); } catch { S = {}; }
    if (S.split && typeof S.split === "object") split = { ...DEF_SPLIT, ...S.split };
    applySkin(); applyTheme(); layout(); applySbLogo();
    if (MINI) enterMini();
    // 固定 setInterval 会在慢请求时产生重叠请求；改为完成后再安排下一次轮询。
    // 页面隐藏时彻底停止请求，恢复可见时立即取一次最新快照。
    let pollTimer = 0, pollBusy = false, pollAbort = null;
    const poll = async () => {
      if (document.hidden || pollBusy) return;
      pollBusy = true;
      pollAbort = new AbortController();
      try {
        const response = await fetch("/api/data", { cache: "no-store", signal: pollAbort.signal });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const d = await response.json();
        if (!document.hidden) { window.rm.update(d); splashReady(d); }
      } catch (e) {
        if (e.name !== "AbortError") console.debug("数据轮询暂时失败", e);
      } finally {
        pollBusy = false; pollAbort = null;
        if (!document.hidden) pollTimer = setTimeout(poll, 1000);
      }
    };
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        clearTimeout(pollTimer);
        if (pollAbort) pollAbort.abort();
      } else {
        clearTimeout(pollTimer); poll();
      }
    });
    poll();
  }
  // 设置可能在另一个窗口（主窗口 / 小状态栏）里改过：Python 切换窗口时让页面重新读取
  async function reloadSettings() {
    try { const s2 = await fetch("/api/settings", { cache: "no-store" }).then((r) => r.json()); Object.assign(S, s2); } catch {}
    applySbLogo(); document.body.classList.toggle("sb-pinned", !!S.sb_pin); sb.order = ""; sbArrange(); sbPlace(); syncSbUI();
  }
  function enterMini() {
    MINI = true; miniLast = "";
    document.documentElement.classList.add("mini");
    document.querySelectorAll(".popup").forEach((p) => p.classList.add("hidden"));
    sbFixed.exit.querySelector(".ic").style.setProperty("--i", "url(icons/monitor.svg)"); sbFixed.exit.dataset.tip = "sb-restore";
    sbShow(true);
  }
  function exitMini() {
    MINI = false; miniLast = "";
    document.documentElement.classList.remove("mini");
    sbFixed.exit.querySelector(".ic").style.setProperty("--i", "url(icons/exitfull.svg)"); sbFixed.exit.dataset.tip = "b-full";
    sbShow(isFull); layout();
  }
  window.rm = { update, layout, miniDragEnd, enterMini: async () => { enterMini(); await window.rm.miniShow(); }, exitMini, saver: (on) => { nativeSaver = true; on ? setSaver(true) : (saverOn && setSaver(false)); },
    reloadSettings, miniShow: async () => { await reloadSettings(); sbOpen(true); miniGeo(true);
      sbHideTimer = setTimeout(() => { sbHideTimer = 0; if (!sbStay()) { document.body.classList.remove("sb-open"); miniGeo(); } }, 2500); },
    openSettings: () => { const st = $("settings"); if (st.classList.contains("hidden")) $("b-settings").click(); } };
  start();
})();
