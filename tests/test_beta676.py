"""Beta 6.7.6：适配屏幕宽度稳定、徽章单击/双击/三击、卡片鼠标跟随、徽章右键菜单。"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
CSS = (ROOT / "web" / "style.css").read_text(encoding="utf-8")
MAIN = (ROOT / "main.py").read_text(encoding="utf-8")


class Beta676Tests(unittest.TestCase):
    def test_width_lock(self):
        self.assertIn("function sbLockW", JS)
        self.assertIn("sbLockW();", JS)
        self.assertIn(".sb-tx b span.num { display: inline-block; min-width: 2.4em; }", CSS)

    def test_logo_clicks(self):
        self.assertIn("单击：提示操作\\n双击：适配屏幕\\n三击：顺序随主\\n右击：菜单", JS)
        self.assertRegex(JS, r"if \(n >= 3\) \{ sbHelp\(false\); save\(\{ sb_order: null \}\)")
        self.assertIn("if (n === 1) sbHelp(); else { sbHelp(false); sbFitToggle(); }", JS)
        self.assertIn('class="sb-help"'.replace('class="sb-help"', 'sbHelpEl.className = "sb-help"'), JS)

    def test_hover_follow(self):
        for k in ("--mx", "--my", "--rx", "--ry"):
            self.assertIn(k, JS)
        self.assertIn(".sb-t.hov", CSS)
        self.assertIn("rotateX(var(--rx, 0deg)) rotateY(var(--ry, 0deg))", CSS)

    def test_context_menu(self):
        self.assertIn('sbFixed.logo.addEventListener("contextmenu"', JS)
        for act in ("hide", "settings", "max", "pin", "fit", "order", "help", "quit"):
            self.assertIn(f'"{act}"', JS)
        self.assertIn("act=mini_restore&max=1", JS)
        self.assertIn('act == "maximize"', MAIN)
        self.assertIn('act == "quit"', MAIN)
        self.assertIn("CombineRgn", MAIN)
        for ic in ("eye-off", "settings", "maximize", "order", "help", "power"):
            self.assertTrue((ROOT / "web" / "icons" / f"{ic}.svg").exists(), ic)


class Beta676FloatTests(unittest.TestCase):
    def test_float_mode(self):
        self.assertIn('"float"].includes(S.sb_edge)', JS)
        self.assertIn("const SB_SNAP = 96;", JS)
        self.assertIn('m.edge = "float"', JS)
        self.assertIn("sb_fx", JS)
        self.assertIn('if (ed === "float") return false;', JS)
        self.assertIn("const sbStay = () =>", JS)
        self.assertIn('#sb-handle[data-edge="float"]', CSS)
        self.assertIn('data-v="float"', (ROOT / "web" / "index.html").read_text(encoding="utf-8"))
        self.assertIn('edge == "float"', MAIN)
        self.assertIn("free: sbFloat()", JS)                       # 悬停模式拖动不吸附
        self.assertEqual(JS.count("dist <= SB_SNAP && !m.free"), 2)


if __name__ == "__main__":
    unittest.main()
