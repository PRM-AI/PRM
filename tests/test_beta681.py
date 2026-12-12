"""Beta 6.8.1：小状态栏原生拖动、长度连续跟手调整、拖动时暂停特效、风扇数值不让图块跳动。"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
JS = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
CSS = (ROOT / "web" / "style.css").read_text(encoding="utf-8")
MAIN = (ROOT / "main.py").read_text(encoding="utf-8")

import test_beta674 as t674                     # noqa: E402


def body(name, src=JS, n=4000):
    i = src.index(name)
    return src[i:i + n]


class NativeDragPythonTests(unittest.TestCase):
    setUp = t674.MiniWindowFlowTests.setUp
    _minimize = t674.MiniWindowFlowTests._minimize

    def tearDown(self):
        if hasattr(self, "_post0"):
            self.main._ui_post = self._post0
        t674.MiniWindowFlowTests.tearDown(self)

    def _post(self, window, fn):
        self.posted.append(fn)
        return True

    def test_json_imported(self):
        self.assertRegex(MAIN, r"(?m)^import json, logging")

    def test_routes(self):
        self.posted = []
        self._post0 = self.main._ui_post
        self.main._ui_post = self._post
        ctl = self.app.window_ctl
        self.assertEqual(ctl("mini_drag", {}), {"native": True, "drag": False})     # 没进入小状态栏：不拖
        self._minimize()
        ctl("mini_geo", {"w": "1000", "h": "80", "r": "20", "dpr": "1", "edge": "top", "t": "0.5", "hide": "0"})
        self.assertEqual(ctl("mini_drag", {}), {"native": True, "drag": True})
        self.assertEqual(ctl("mini_drag", {}), {"native": True, "drag": False})     # 正在拖：不重复进入
        self.assertEqual(len(self.posted), 1)
        # 调整长度：mini_span 一次放大窗口；mini_clip 合并，只执行最新一次
        self.posted.clear()
        self.assertEqual(ctl("mini_clip", {"w": "500", "h": "80", "r": "20"}), {"native": True})
        ctl("mini_clip", {"w": "480", "h": "80", "r": "20"})
        ctl("mini_clip", {"w": "470", "h": "80", "r": "20"})
        self.assertEqual(len(self.posted), 1)
        self.posted[0]()
        self.assertEqual(self.regions[-1], (470, 80, 20))
        ctl("mini_clip", {"w": "460", "h": "80", "r": "20"})
        self.assertEqual(len(self.posted), 2)                                        # 上一次执行完后可再投递

    def test_move_only_flags(self):
        i = MAIN.index("def _move_only")
        self.assertIn("SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNC", MAIN[i:i + 800])
        i = MAIN.index("def mini_move")
        self.assertIn("_move_only(hwnd, x, y)", MAIN[i:i + 800])
        self.assertNotIn("_ui_call", MAIN[i:i + 800])
        i = MAIN.index("def mini_drag")
        seg = MAIN[i:i + 2500]
        self.assertIn("u32.ReleaseCapture()", seg)
        self.assertIn("SendMessageW(hwnd, 0x00A1, 2, 0)", seg)
        self.assertIn("rm.miniDragEnd(%s)", seg)


class NativeDragFrontTests(unittest.TestCase):
    def test_request_and_fallback(self):
        seg = body("function miniNativeDrag(m, e)", n=900)
        self.assertIn("releasePointerCapture", seg)
        self.assertIn('post("/api/window?act=mini_drag")', seg)
        self.assertIn("if (r && r.drag) { m.native = true;", seg)
        self.assertIn("miniMovePump(m);", seg)                                    # 不可用时退回网页驱动
        self.assertIn("if (m.busy || m.raf || m.native || m.pending) return;", JS)
        self.assertIn("if (MINI) miniNativeDrag(m, e);", JS)

    def test_drag_end(self):
        self.assertIn("window.rm = { update, layout, miniDragEnd,", JS)
        seg = body("function miniDragEnd(d)", n=1200)
        self.assertIn("if (!m.free && dist <= SB_SNAP)", seg)
        self.assertIn('o = { edge: "float", fx: (d.wx - d.l) / W, fy: (d.wy - d.t) / H }', seg)
        self.assertIn("(d.wx + d.ww / 2 - d.l) / W", seg)                          # 贴边位置取窗口中心
        seg = JS[JS.index('addEventListener("pointerup", () => {\n    const m = sbMove;'):][:400]
        self.assertIn("if (m.native || m.pending) { m.up = true; return; }", seg)
        self.assertIn("sbMoveEnd(m, sbMoveResult(m));", seg)
        seg = body("function sbMoveEnd(m, o)", n=900)
        self.assertIn("miniGeo(true); sbUpdate();", seg)


class PauseEffectsTests(unittest.TestCase):
    def test_css(self):
        self.assertIn("backdrop-filter: none !important", CSS)
        self.assertIn("animation-play-state: paused !important; transition: none !important;", CSS)
        self.assertNotIn("body.sb-moving .sb-dock { box-shadow: 0 1.4em 3em", CSS)       # 大范围模糊阴影去掉

    def test_js_skips_heavy_work(self):
        seg = body("function sbUpdate()", n=900)
        self.assertIn("const busy = !!((sbMove && sbMove.on) || (sbSize && sbSize.on));", seg)
        self.assertIn("const sbSpark = busy ? () => {} : sbSparkDraw;", seg)
        self.assertIn("if (busy) return;\n    sbLockW();", JS)
        self.assertIn("if ((sbSize && sbSize.on) || (sbMove && sbMove.on)) return;", body("function sbClock(", n=900))


class ContinuousSizeTests(unittest.TestCase):
    def test_follow_and_anchor(self):
        self.assertNotIn("const k = sbFloat() ? 1 : 2", JS)                       # 不再有 2 倍灵敏度
        self.assertIn("sbApplyPartial(z, z.L0 + (p - z.p0))", JS)
        self.assertIn("if (sbSize && sbSize.on && !sbSize.scale) return;      // 6.8.1：调整长度中", JS)
        seg = body("function sbSizeBegin(z, p)", n=4000)
        self.assertNotIn("z.p0 = p", seg)                                         # 起点按按下位置，越过死区后直接追上鼠标

    def test_partial_tile(self):
        seg = body("function sbApplyPartial(z, L)", n=2000)
        self.assertIn('el.classList.toggle("sb-part", part)', seg)
        self.assertIn("el.style.opacity = f.toFixed(3)", seg)
        self.assertIn("z.spad[k][j][0] * f", seg)
        self.assertIn("#sbar .sb-part { box-sizing: border-box; overflow: hidden;", CSS)

    def test_release_snap_and_center(self):
        seg = body("function sbSizeEnd()", n=1800)
        self.assertIn("const n = z.f >= 0.5 ? z.i + 1 : z.i;", seg)
        self.assertIn("(screenX - screen.availLeft + Ln / 2) / screen.availWidth", seg)
        self.assertIn("(r.left + Ln / 2) / innerWidth", seg)
        self.assertIn("o.sb_t = +clamp(t, 0, 1).toFixed(4)", seg)

    def test_mini_span_clip_throttle(self):
        self.assertIn("/api/window?act=mini_span&w=", JS)
        self.assertIn("/api/window?act=mini_clip&w=", JS)
        seg = body("function miniSend(q)", n=400)
        self.assertIn("if (miniBusy) { miniPend = q; return; }", seg)

    def test_badge(self):
        self.assertIn("`显示 ${n - 1} / ${M} 个图块`", JS)

    def test_partial_math(self):
        """按 sbApplyPartial 的规则：长度 L 落在第 i 档和第 i+1 档之间，露出比例 f；松开 f ≥ 0.5 补全。"""
        need = [40, 120, 260, 380, 520]

        def apply(L):
            L = min(max(L, need[0]), need[-1])
            i = 0
            while i < len(need) - 1 and need[i + 1] <= L:
                i += 1
            f = 0 if i >= len(need) - 1 else (L - need[i]) / (need[i + 1] - need[i])
            return i, f
        self.assertEqual(apply(10), (0, 0))
        self.assertEqual(apply(260), (2, 0))
        i, f = apply(330)
        self.assertEqual(i, 2); self.assertAlmostEqual(f, 70 / 120)
        self.assertEqual(i + 1 if f >= 0.5 else i, 3)
        i, f = apply(300)
        self.assertEqual(i + 1 if f >= 0.5 else i, 2)
        self.assertEqual(apply(999), (4, 0))


class FanJitterTests(unittest.TestCase):
    def test_fixed_width_numbers(self):
        self.assertIn('const rpm4 = (v) => String(Math.round(v)).padStart(4, "\\u2007");', JS)
        self.assertIn("`${rpm4(v)}${v2} RPM${extra}`", JS)
        self.assertIn(".sb-tx, .sb-ring b, .sb-ring em { font-variant-numeric: tabular-nums; }", CSS)

    def test_hold_and_no_rebuild(self):
        self.assertIn("updateFans(fanKeep(d.fans || {}), g);", JS)
        self.assertIn("const FAN_HOLD = 5000", JS)
        self.assertNotRegex(JS, r"const sbKey = .*fanSig")
        seg = body("function sbLockW()", n=900)
        self.assertIn("sbMinW[key] = tx.dataset.mw;", seg)

    def test_spin_keeps_angle(self):
        seg = body("function setSpin(el, rpm)", n=900)
        self.assertIn("updatePlaybackRate", seg)
        self.assertEqual(len(re.findall(r'setProperty\("--spin", spinDur', JS)), 0)

    def test_mini_fit_check_uses_screen(self):
        self.assertIn("(MINI ? screen.availWidth : innerWidth) - 16", JS)


if __name__ == "__main__":
    unittest.main()
