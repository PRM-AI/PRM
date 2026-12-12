"""Beta 6.7.4：最小化切换独立小状态栏、任务栏图标隐藏、状态栏停靠边缘 / 大小 / 三击适配屏幕。"""
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "web/index.html").read_text(encoding="utf-8")
JS = (ROOT / "web/app.js").read_text(encoding="utf-8")
CSS = (ROOT / "web/style.css").read_text(encoding="utf-8")


class FrontendTests(unittest.TestCase):
    def test_settings_section(self):
        for i in ("st-sbmin", "st-sbtask", "st-sbauto", "st-sbedge", "st-sbsc", "st-sbfit", "st-sbreset"):
            self.assertIn(f'id="{i}"', HTML)
        for edge in ("top", "bottom", "left", "right"):
            self.assertIn(f'data-v="{edge}"', HTML)

    def test_logo_tip_and_clicks(self):
        # 6.7.6 起改为：单击提示操作 / 双击适配屏幕 / 三击顺序随主（见 test_beta676）
        self.assertIn("单击：提示操作\\n双击：适配屏幕\\n三击：顺序随主", JS)

    def test_edges_resize_fit_and_mini(self):
        for name in ("function sbPlace", "function nearestEdge", "function sbFitToggle", "function miniGeo", "function syncSbUI"):
            self.assertIn(name, JS)
        for edge in ("top", "bottom", "left", "right"):
            self.assertIn(f'#sbar[data-edge="{edge}"]', CSS)
        self.assertIn("body.sb-v .sb-dock", CSS)
        self.assertIn("html.mini", CSS)
        self.assertIn('has("mini")', JS)
        self.assertIn("act=mini_geo", JS)
        self.assertIn("act=mini_move", JS)
        self.assertIn("act=mini_restore", JS)

    def test_settings_persist(self):
        src = (ROOT / "server.py").read_text(encoding="utf-8")
        for key in ("sb_min", "sb_taskbar", "sb_edge", "sb_t", "sb_scale", "sb_fit"):
            self.assertIn(key + "=", src)
        self.assertIn('app.window_ctl(q.get("act", ""), q)', src)


class _Event:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, fn):
        self.handlers.append(fn)
        return self

    def fire(self):
        for fn in self.handlers:
            fn()


class _Win:
    def __init__(self, title, **kw):
        self.title, self.kw, self.uid = title, kw, title
        self.calls, self.js = [], []
        self.events = types.SimpleNamespace(minimized=_Event(), maximized=_Event(), restored=_Event(), closing=_Event())
        self.width = self.height = 100; self.x = self.y = 0

    def __getattr__(self, name):          # show / hide / restore / destroy / toggle_fullscreen ...
        return lambda *a, **k: self.calls.append(name)

    def evaluate_js(self, code):
        self.js.append(code)


class MiniWindowFlowTests(unittest.TestCase):
    """6.7.5：最小化时主窗口自己切换成小状态栏（不再创建第二个网页窗口）。"""
    def setUp(self):
        self.created = []
        fake = types.ModuleType("webview")
        fake.create_window = lambda title, **kw: self.created.append(_Win(title, **kw)) or self.created[-1]
        fake.start = lambda **kw: None
        sys.modules["webview"] = fake
        import main
        import process.taskbar as tb
        self.main, self.tb = main, tb
        self.placed, self.regions, self.tabs, self.menus = [], [], [], []
        self._orig = (main._work_area, main._form_hwnd, main._place, main._ui_call, main._set_region,
                      tb._taskbar_call, tb.hide_tool_icons, tb.restore_tool_icons, main._move_only)
        self.moved = []
        main._move_only = lambda hwnd, x, y: self.moved.append((x, y))      # 6.8.1：mini_move 只移动位置
        main._work_area = lambda hwnd=None: (0, 0, 1920, 1040)
        main._form_hwnd = lambda window, box: 1234
        main._place = lambda hwnd, x, y, w, h: self.placed.append((x, y, w, h))
        main._set_region = lambda hwnd, w, h, r, ox=0, oy=0, extra=None: (self.regions.append((w, h, r)), self.menus.append((ox, oy, extra)))

        def ui_call(window, fn, fallback=None):
            try:
                fn()
            except ImportError:          # WinForms 只在 Windows 上有
                pass
        main._ui_call = ui_call
        tb._taskbar_call = lambda hwnds, m: self.tabs.append((tuple(hwnds), m))
        tb.hide_tool_icons = lambda: [777]
        tb.restore_tool_icons = lambda h: self.tabs.append((tuple(h), "restore"))
        settings = types.SimpleNamespace(data={"sb_min": True, "sb_taskbar": True}, update=lambda p: None)
        self.app = types.SimpleNamespace(settings=settings, window_ctl=None)
        self.main.run_webview(self.app, "http://127.0.0.1:1/")
        self.win = self.created[0]

    def tearDown(self):
        m, tb = self.main, self.tb
        (m._work_area, m._form_hwnd, m._place, m._ui_call, m._set_region,
         tb._taskbar_call, tb.hide_tool_icons, tb.restore_tool_icons, m._move_only) = self._orig
        sys.modules.pop("webview", None)

    def _minimize(self):
        import time
        self.win.events.minimized.fire()
        time.sleep(0.2)

    def test_only_one_window(self):
        self.assertEqual(len(self.created), 1)          # 不再另开透明 WebView2 窗口

    def test_minimize_enters_mini_and_hides_taskbar(self):
        self._minimize()
        self.assertIn("window.rm && void rm.enterMini()", self.win.js)
        self.assertIn(((1234,), 5), self.tabs)           # 主窗口任务栏按钮 DeleteTab

    def test_geometry_per_edge_and_hide(self):
        ctl = self.app.window_ctl
        ctl("mini_geo", {"w": "1000", "h": "80", "dpr": "1", "edge": "top", "t": "0.5", "hide": "0"})
        self.assertEqual(self.placed, [])                # 没进入小状态栏时不动窗口
        self._minimize()
        ctl("mini_geo", {"w": "1000", "h": "80", "r": "20", "dpr": "1", "edge": "top", "t": "0.5", "hide": "0"})
        self.assertEqual(self.placed[-1], (460.0, 0, 1000, 80))
        self.assertEqual(self.regions[-1], (1000, 80, 20))
        ctl("mini_geo", {"w": "1000", "h": "80", "dpr": "1", "edge": "top", "t": "0.5", "hide": "1"})
        self.assertEqual(self.placed[-1][1], -77)                       # 收起：只露出 3 像素
        ctl("mini_geo", {"w": "200", "h": "600", "dpr": "1.5", "edge": "right", "t": "0.5", "hide": "0"})
        x, y, w, h = self.placed[-1]
        self.assertEqual((w, h, x), (300, 900, 1920 - 300))
        self.assertEqual(y, 70.0)
        ctl("mini_geo", {"w": "1000", "h": "80", "dpr": "1", "edge": "bottom", "t": "0", "hide": "0"})
        self.assertEqual(self.placed[-1][:2], (0, 960))
        ctl("mini_move", {"x": "50", "y": "60"})
        self.assertEqual(self.moved[-1], (50, 60))                       # 6.8.1：只移动，不改尺寸

    def test_restore(self):
        import time
        self._minimize()
        self.app.window_ctl("mini_restore", {"settings": "1"})
        time.sleep(0.2)
        self.assertIn("window.rm && void rm.exitMini(); rm.openSettings()", self.win.js)
        self.assertIn(((1234,), 4), self.tabs)           # 主窗口任务栏按钮 AddTab
        self.assertIn(((777,), "restore"), self.tabs)    # 工具图标恢复

    def test_menu_enlarges_window_inward(self):
        self._minimize()
        ctl = self.app.window_ctl
        q = {"w": "1000", "h": "80", "r": "20", "dpr": "1", "t": "0.5", "hide": "0", "ex": "300", "mx": "10", "my": "88", "mw": "240", "mh": "290", "mr": "14"}
        ctl("mini_geo", dict(q, edge="top"))
        self.assertEqual(self.placed[-1], (460.0, 0, 1000, 380))           # 顶部：向下加大
        self.assertEqual(self.menus[-1], (0, 0, (10.0, 88.0, 240.0, 290.0, 14.0)))
        ctl("mini_geo", dict(q, edge="bottom"))
        self.assertEqual(self.placed[-1], (460.0, 660, 1000, 380))         # 底部：向上加大，状态栏下移 300
        self.assertEqual(self.menus[-1][:2], (0, 300))
        ctl("mini_geo", dict(q, edge="bottom", hide="1"))
        self.assertEqual(self.menus[-1], (0, 0, None))                     # 收起时不带菜单

    def test_float_anywhere(self):
        self._minimize()
        ctl = self.app.window_ctl
        ctl("mini_geo", {"w": "1000", "h": "80", "dpr": "1", "edge": "float", "fx": "0.25", "fy": "0.4", "hide": "1"})
        self.assertEqual(self.placed[-1], (480.0, 416.0, 1000, 80))          # 悬停：按比例放，收起参数无效
        ctl("mini_geo", {"w": "1000", "h": "80", "dpr": "1", "edge": "float", "fx": "0.9", "fy": "0.99", "hide": "0"})
        self.assertEqual(self.placed[-1], (920, 960, 1000, 80))              # 超出屏幕时贴着工作区边缘
        ctl("mini_geo", {"w": "1000", "h": "80", "dpr": "1", "edge": "float", "fx": "0.25", "fy": "0.7", "hide": "0",
                         "ex": "300", "mx": "0", "my": "0", "mw": "200", "mh": "290", "mr": "10", "mdir": "bottom"})
        self.assertEqual(self.placed[-1], (480.0, 428.0, 1000, 380))         # 下半屏：菜单向上，窗口向上加大
        self.assertEqual(self.menus[-1][:2], (0, 300))

    def test_repeat_minimize_ignored(self):
        self._minimize(); self._minimize()
        self.assertEqual(self.win.js.count("window.rm && void rm.enterMini()"), 1)


class FreezeSafetyTests(unittest.TestCase):
    def test_no_blocking_calls(self):
        src = (ROOT / "process" / "taskbar.py").read_text(encoding="utf-8")
        body = src[src.index("def set_toolwindow"):]
        self.assertNotIn("ShowWindow(", body)            # 改样式不再隐藏/显示主窗口
        self.assertIn("ShowWindowAsync(h, 0)", src)      # 工具窗口异步隐藏
        main = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("BeginInvoke", main)
        self.assertIn("WaitOne", main)


if __name__ == "__main__":
    unittest.main()
