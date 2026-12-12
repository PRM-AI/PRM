"""Beta 6.7.8：紧急出口图标、徽章自定义图片/GIF + PRM、所有设置分组可折叠、设置项都能存盘。"""
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
JS = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
CSS = (ROOT / "web" / "style.css").read_text(encoding="utf-8")
HTML = (ROOT / "web" / "index.html").read_text(encoding="utf-8")


class Beta678Tests(unittest.TestCase):
    def test_emergency_exit_icon(self):
        svg = ROOT / "web" / "icons" / "emergency-exit.svg"
        self.assertTrue(svg.exists())
        self.assertIn("<svg", svg.read_text(encoding="utf-8"))
        self.assertIn('item("quit", "emergency-exit"', JS)
        self.assertIn(".sb-menu .mi[data-act=quit] .ic", CSS)

    def test_logo_prm(self):
        self.assertIn("<i></i><em>PRM</em>", JS)
        self.assertIn("var(--sb-logo, var(--logo))", CSS)
        for i in ("st-logo-pick", "st-logo-reset", "st-logo-file", "st-logo-pv"):
            self.assertIn(f'id="{i}"', HTML)
        self.assertIn("/api/upload_logo?name=", JS)
        self.assertIn("/api/reset_logo", JS)

    def test_all_groups_fold(self):
        keys = re.findall(r'<details class="st-fold"[^>]*data-k="(\w+)"', HTML)
        self.assertEqual(keys, ["skin", "tr", "custom", "sbar", "fanprobe", "saver", "update"])   # 6.8.3 新增“在线升级”，6.8.4 调整顺序
        self.assertEqual(HTML.count("<details"), HTML.count("</details>"))
        self.assertIn("save({ st_folds: f })", JS)

    def test_saved_keys_known_to_server(self):
        """前端 save({...}) 里出现的键都必须在 DEFAULT_SETTINGS 里，否则真机后端会丢掉（6.7.6 悬停位置不保存就是这个原因）。"""
        import server
        keys = set()
        for body in re.findall(r"save\(\{([^}]*)\}", JS):
            keys.update(re.findall(r"(?:^|[,{]\s*)([a-z_][a-z0-9_]*)\s*:", body))
            keys.update(re.findall(r"(?:^|,)\s*([a-z_][a-z0-9_]*)\s*(?=,|$)", body))
        keys.discard("")
        missing = sorted(k for k in keys if k not in server.DEFAULT_SETTINGS)
        self.assertEqual(missing, [])
        for k in ("sb_fx", "sb_fy", "sb_logo", "st_folds"):
            self.assertIn(k, server.DEFAULT_SETTINGS)

    def test_logo_roundtrip(self):
        import server
        tmp = tempfile.mkdtemp()
        old_media, old_file = server.MEDIA_DIR, server.SETTINGS_PATH
        try:
            server.MEDIA_DIR = os.path.join(tmp, "media")
            server.SETTINGS_PATH = os.path.join(tmp, "s.json")
            st = server.Settings()
            src = os.path.join(tmp, "a.gif"); Path(src).write_bytes(b"GIF89a")
            r1 = st.set_logo("a.gif", src)
            self.assertTrue(r1["file"].startswith("logo_") and r1["file"].endswith(".gif"))
            f1 = os.path.join(server.MEDIA_DIR, r1["file"]); self.assertTrue(os.path.exists(f1))
            src2 = os.path.join(tmp, "b.png"); Path(src2).write_bytes(b"\x89PNG")
            r2 = st.set_logo("b.png", src2)
            self.assertFalse(os.path.exists(f1))  # 换图后旧图删掉
            st.reset_logo()
            self.assertIsNone(st.data["sb_logo"])
            self.assertFalse(os.path.exists(os.path.join(server.MEDIA_DIR, r2["file"])))
        finally:
            server.MEDIA_DIR = old_media
            server.SETTINGS_PATH = old_file
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
