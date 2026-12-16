"""Beta 6.7.3：全屏顶部状态栏、状态栏拖动排序与自动隐藏、窗口模式“功能”按钮、硬件工具合并。"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "web/index.html").read_text(encoding="utf-8")
JS = (ROOT / "web/app.js").read_text(encoding="utf-8")
CSS = (ROOT / "web/style.css").read_text(encoding="utf-8")


class StatusBarTests(unittest.TestCase):
    def test_status_bar_markup_and_styles(self):
        self.assertIn('id="sbar"', HTML)
        self.assertIn('id="sb-dock"', HTML)
        self.assertIn('id="sb-handle"', HTML)
        self.assertIn("body.sb-on #sbar", CSS)
        self.assertIn("body.sb-on.sb-open #sbar", CSS)         # 自动隐藏：鼠标到停靠边缘才滑出
        self.assertTrue((ROOT / "web/icons/pin.svg").is_file())

    def test_status_bar_logic(self):
        for name in ("function sbBuild", "function sbUpdate", "function sbArrange", "function sbDefaultOrder",
                     "function sbOpen", "function sbPin", "function sbDrop", "function sbShow"):
            self.assertIn(name, JS)
        self.assertIn("save({ sb_order: ids })", JS)            # 拖动后的顺序会保存
        self.assertIn("save({ sb_order: null })", JS)           # 双击徽章恢复跟随主界面
        self.assertIn("sbShow(on)", JS)                         # 进入 / 退出全屏时切换状态栏

    def test_settings_persist_status_bar(self):
        src = (ROOT / "server.py").read_text(encoding="utf-8")
        for key in ("sb_order", "sb_pin"):
            self.assertIn(key + "=", src)


class FunctionButtonTests(unittest.TestCase):
    def test_function_button_and_tray(self):
        self.assertIn('id="b-fn"', HTML)
        self.assertIn('id="fn-tray"', HTML)
        for bid in ("b-reset", "b-theme", "b-tools", "b-perf", "b-full", "b-settings"):
            self.assertIn(f'id="{bid}"', HTML)
        self.assertIn(".btns.fn-open .fn-tray", CSS)

    def test_tools_merged_into_dropdown(self):
        menu = re.search(r'<div class="tools-menu" id="tools-menu">(.*?)</div>', HTML, re.S).group(1)
        for tool in ("LHM", "CPU-Z", "GPU-Z"):
            self.assertIn(f'id="b-{tool}" data-tool="{tool}"', menu)
        self.assertNotIn('class="hbtn tool"', HTML)            # 三个独立按钮已移除
        self.assertIn('querySelectorAll(".trow.tool")', JS)


class VersionTests(unittest.TestCase):
    def test_version_is_673(self):
        cfg = (ROOT / "config.py").read_text(encoding="utf-8")
        self.assertRegex(cfg, r"APP_VERSION = \"6\.(7\.[3-9]|8\.\d|9\.\d)\"")
        self.assertRegex(HTML, r"Beta6\.7\.[3-9]")


if __name__ == "__main__":
    unittest.main()
