// 内置主题：配色沿用 5.75 theme.py；“红黑动感”取自 5.75 示例主题包。
// bg：背景图；video：动态背景（双击左上角图标开关）；icon：图标颜色；logo：标题徽章。
window.THEMES = [
  { key: "galaxy", name: "银河背景", bg: "bg/galaxy.jpg", video: "bg/galaxy.mp4", logo: "icons/logo.png", icon: "#ffffff",
    tint: "#1d1838", base: "#030208", panel: "#100d20", button: "#141030", border: "#3a3262", border_hi: "#7a62d6",
    text: "#f4f1ff", muted: "#c2bbdf", dim: "#7f78a3", track: "#2b2550", accent: "#a98bff", accent_lo: "#6d4fe0",
    accent_hi: "#dccdff", warn: "#ffab4d", red: "#ff5d6c", ok: "#58d68d", off: "#3a3a4a", tooltip: "#1b1636", tooltip_border: "#7c5cf0" },
  { key: "deepblue", name: "深空蓝", bg: "bg/deepblue.jpg", logo: "icons/logo.png", icon: "#ffffff",
    tint: "#14203a", base: "#020409", panel: "#0b1222", button: "#0f1a30", border: "#2c3d62", border_hi: "#5d8ee0",
    text: "#f1f6ff", muted: "#b7c6e3", dim: "#7487a8", track: "#1f2d4c", accent: "#6aa8ff", accent_lo: "#3d6fe0",
    accent_hi: "#cfe3ff", warn: "#ffab4d", red: "#ff5d6c", ok: "#58d68d", off: "#363c4a", tooltip: "#121c33", tooltip_border: "#4f86e8" },
  { key: "aurora", name: "极光绿", bg: "bg/aurora.jpg", logo: "icons/logo.png", icon: "#ffffff",
    tint: "#11282a", base: "#010505", panel: "#091617", button: "#0c1f21", border: "#24484a", border_hi: "#3fd0a6",
    text: "#effffa", muted: "#b3d8cf", dim: "#6f9890", track: "#173734", accent: "#3fe0b0", accent_lo: "#1a9e7e",
    accent_hi: "#c8fff0", warn: "#ffab4d", red: "#ff5d6c", ok: "#58d68d", off: "#34403e", tooltip: "#0f2224", tooltip_border: "#2fbf96" },
  { key: "classic", name: "经典暗色", bg: null, logo: "icons/logo.png", icon: "#ffffff",
    tint: "#19222e", base: "#10151d", panel: "#19222e", button: "#19222e", border: "#34465a", border_hi: "#64b5f6",
    text: "#edf2f7", muted: "#a9b7c7", dim: "#6a7a8a", track: "#2a3646", accent: "#64b5f6", accent_lo: "#3a83c9",
    accent_hi: "#c8e4ff", warn: "#ffbf69", red: "#f2626b", ok: "#4cd28a", off: "#3a4350", tooltip: "#232f3d", tooltip_border: "#64b5f6" },
  { key: "esports", name: "红黑动感", bg: "bg/esports.jpg", video: "bg/esports.mp4", logo: "icons/logo_esports.png", icon: "#ffd9dd",
    tint: "#2c2526", base: "#060505", panel: "#191415", button: "#1b1616", border: "#4f4546", border_hi: "#fa3043",
    text: "#f9f6f6", muted: "#d0c8c9", dim: "#938b8b", track: "#3f3637", accent: "#ff2b3f", accent_lo: "#9e1b27",
    accent_hi: "#ffa0a9", warn: "#ffab4d", red: "#ff6a3d", ok: "#58d68d", off: "#444141", tooltip: "#2a2324", tooltip_border: "#ff2b3f" },
  { key: "jelly", name: "粉色果冻", bg: null, logo: "icons/logo.png", icon: "#fff0f8",
    tint: "#3a1830", base: "#170b18", panel: "#291329", button: "#351a32", border: "#75405f", border_hi: "#ed8fc2",
    text: "#fff0f8", muted: "#e8bfd7", dim: "#b27f9e", track: "#4b2842", accent: "#ff91cc", accent_lo: "#d94f9d",
    accent_hi: "#ffe0f1", warn: "#ffc36b", red: "#ff647e", ok: "#70e0ae", off: "#56394d", tooltip: "#32182e", tooltip_border: "#ed8fc2" },
];
// 设置 → 仪表颜色预设（同 5.75）
window.GAUGE_PRESETS = [["紫", "#a98bff"], ["蓝", "#6aa8ff"], ["青", "#3fd6e0"], ["绿", "#4fd68f"],
  ["金", "#ffc85c"], ["粉", "#ff80c0"], ["红", "#ff2b3f"], ["白", "#e8e8f0"]];
