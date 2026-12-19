"""Beta 6.8.8：四款开源 UI 皮肤排最上面不编号；13 号改名“硬件交互”并重做为实时 3D 场景；四款新皮肤各有一套状态栏样式。"""
import re, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
HTML = (WEB / "index.html").read_text(encoding="utf-8")
APP = (WEB / "app.js").read_text(encoding="utf-8")
CSS = (WEB / "style.css").read_text(encoding="utf-8")
SRC = (ROOT / "tools/hw3d/src/hw3d.js").read_text(encoding="utf-8")
BUNDLE = (WEB / "hw3d.bundle.js").read_text(encoding="utf-8")
PARTS = ("board", "cpu", "gpu", "memory", "disk", "cooling", "fan", "psu", "case")
NEW = ("glimmer", "liquidg", "plasma", "softui")


def options():
    sel = re.search(r'<select id="st-skin"[^>]*>(.*?)</select>', HTML, re.S).group(1)
    return re.findall(r'<option value="([^"]+)">([^<]+)</option>', sel)


class Beta688Tests(unittest.TestCase):
    def test_four_new_skins_on_top_without_numbers(self):
        opts = options()
        self.assertEqual(opts[:4], [("glimmer", "Glimmer"), ("liquidg", "LiquidG"), ("plasma", "Plasma"), ("softui", "SoftUI")])
        self.assertEqual(opts[4], ("liquid", "01 · 液态玻璃（默认）"))
        self.assertEqual(len(opts), 17)
        self.assertEqual(len({k for k, _ in opts}), 17)
        for k in NEW:
            self.assertIn(f"    {k}:", APP)
            self.assertIn(f'body[data-ui-skin="{k}"]', CSS)

    def test_numbered_skins_sequential_and_hardware_renamed(self):
        nums = [lab for _, lab in options() if re.match(r"\d+ · ", lab)]
        self.assertEqual([int(x.split(" · ")[0]) for x in nums], list(range(1, 14)))
        self.assertIn('<option value="hardware3d">13 · 硬件交互</option>', HTML)

    def test_four_templates_named_as_requested(self):
        names = re.findall(r'\["(\w+)", "(\S+?)", "#', APP[APP.index("const HW_THEMES"):APP.index("const HW_QUALITY")])
        self.assertEqual([n for _, n in names], ["幻蓝", "简白", "柔和", "通用"])
        for k, _ in names:
            self.assertIn(f"  {k}: {{ name:", SRC)
        self.assertIn('id="hs-tpls"', HTML)

    def test_realtime_3d_scene_bundled_offline(self):
        self.assertGreater(len(BUNDLE), 300_000)
        self.assertIn("window.HW3D", SRC)
        self.assertIn("HW3D", BUNDLE)
        self.assertNotIn("https://", HTML[HTML.index('id="hardware-scene"'):HTML.index("<!-- 拖动分隔条 -->")])
        self.assertIn('s.src = "hw3d.bundle.js"', APP)          # 第一次进入皮肤时才加载
        self.assertNotIn("hw_templates.js", HTML)
        self.assertFalse((WEB / "hw").exists())
        for k in PARTS:
            self.assertIn(f'addPart("{k}"', SRC)
        for feat in ("reflector(", "bloomFx(", "outlineFx(", "PCFShadowMap", "RoomEnvironment", "OrbitControls", "toggleExplode", "tweenCam"):   # 6.9.2 起为 WebGPU 节点后处理
            self.assertIn(feat, SRC)

    def test_game_hud_quality_and_glass_card(self):
        for el in ('id="hs3d"', 'id="hs-q"', 'id="hs-explode"', 'id="hs-home"', 'id="hs-dock"', 'id="hs-card"', 'id="hs-tag"', 'id="hs-h-cpu"'):
            self.assertIn(el, HTML)
        self.assertNotIn("hs-hotspot", HTML + APP + CSS)
        self.assertNotIn('id="hs-hit"', HTML)
        self.assertIn("backdrop-filter: blur(20px)", CSS)
        for q in ("ultra", "balance", "eco"):
            self.assertIn(f"  {q}:", SRC)
        for g in ('R("硬件"', 'R("性能"', 'R("LHM"'):
            self.assertIn(g, APP)

    def test_low_overhead(self):
        self.assertIn('S.ui_skin === "hardware3d" && !MINI', APP)   # 跳过隐藏卡片的重绘
        self.assertIn("hs.eng.setActive(false)", APP)                # 切走皮肤停止渲染
        self.assertIn("document.hidden", SRC)                         # 窗口隐藏停止渲染
        self.assertIn("idleFps: 0", SRC)                              # 节能模式静止后完全停止
        start = CSS.index("Beta 6.8.8：13 · 硬件交互"); end = CSS.index("Beta 6.8.8：四款开源 UI 风格皮肤")
        self.assertNotIn("infinite", CSS[start:end])

    def test_new_skins_have_own_status_bar(self):
        start = CSS.index("Beta 6.8.8：四款新皮肤的状态栏")
        part = CSS[start:]
        for k in NEW:
            for sel in (".sb-dock", ".sb-t", ".sb-sep", ".sb-clock", "footer"):
                self.assertIn(f'body[data-ui-skin="{k}"] {sel}', part, (k, sel))
        self.assertNotIn("infinite", part)

    def test_settings_and_version(self):
        srv = (ROOT / "server.py").read_text(encoding="utf-8")
        self.assertIn('hw_tpl="huanlan"', srv)
        self.assertIn('hw_quality="balance"', srv)
        self.assertRegex((ROOT / "config.py").read_text(encoding="utf-8"), r'APP_VERSION = "6\.(8\.8|9\.\d+)"')   # 6.9.2 起版本号由 test_beta692 检查


if __name__ == "__main__":
    unittest.main()
