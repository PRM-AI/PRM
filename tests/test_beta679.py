"""Beta 6.7.9：风扇 / 水泵转速、进程占用前 10、液态玻璃卡片层叠、小状态栏长度调整。"""
import re
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
JS = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
CSS = (ROOT / "web" / "style.css").read_text(encoding="utf-8")
HTML = (ROOT / "web" / "index.html").read_text(encoding="utf-8")


def _lhm_tree(cpu_name="CPU Fan", pump_name="AIO Pump"):
    fans = [{"Text": "Fan #1", "Type": "Fan", "RawValue": "0"},
            {"Text": cpu_name, "Type": "Fan", "RawValue": "1250"}]
    if pump_name:
        fans.append({"Text": pump_name, "Type": "Fan", "RawValue": "2800"})
    return {"Text": "Sensor", "Children": [{"Text": "PC", "Children": [
        {"Text": "ASUS ROG STRIX B650E-F", "HardwareId": "/motherboard", "Children": [
            {"Text": "Nuvoton NCT6799D", "HardwareId": "/lpc/nct6799d/0", "Children": [{"Text": "Fans", "Children": fans}]}]},
        {"Text": "NVIDIA GeForce RTX 4070", "HardwareId": "/gpu-nvidia/0", "Children": [{"Text": "Fans", "Children": [
            {"Text": "GPU Fan 1", "Type": "Fan", "RawValue": "1450"}, {"Text": "GPU Fan 2", "Type": "Fan", "RawValue": "1480"}]}]}]}]}


def _reader():
    from sensors.lhm_sensor import LhmHttpReader
    r = LhmHttpReader.__new__(LhmHttpReader)
    r._paths, r._path_meta = {}, {}
    return r


class FanSensorTests(unittest.TestCase):
    def test_named_fans(self):
        r = _reader()
        res = r._discover(_lhm_tree())
        self.assertEqual((res["fan_cpu"], res["fan_cpu_name"], res["fan_cpu_guess"]), (1250, "CPU Fan", False))
        self.assertEqual((res["fan_pump"], res["fan_pump_name"]), (2800, "AIO Pump"))
        self.assertEqual((res["fan_gpu"], res["fan_gpu_n"]), (1480, 2))
        cached = r._try_read_by_paths(_lhm_tree())          # 第二次走路径缓存，结果一样
        self.assertEqual(cached["fan_cpu"], 1250)
        self.assertEqual(cached["fan_pump"], 2800)

    def test_generic_fan_names_guess_cpu_no_pump(self):
        res = _reader()._discover(_lhm_tree(cpu_name="Fan #2", pump_name=None))
        self.assertEqual((res["fan_cpu"], res["fan_cpu_guess"]), (1250, True))   # 跳过转速为 0 的 Fan #1
        self.assertIsNone(res["fan_pump"])                                         # 没有水泵不编造数据

    def test_empty_snapshot_has_fan_keys(self):
        from sensors.lhm_sensor import LhmHttpReader
        snap = LhmHttpReader._empty_snapshot()
        for k in ("fan_cpu", "fan_pump", "fan_gpu"):
            self.assertIn(k, snap)


class TopProcsTests(unittest.TestCase):
    def test_group_and_sort(self):
        fake = types.ModuleType("psutil")

        class Error(Exception):
            pass

        class P:
            def __init__(self, pid, name, cpu, rss):
                self.pid, self.info, self._c, self._r = pid, {"name": name}, cpu, rss

            def cpu_percent(self, _):
                return self._c

            def memory_info(self):
                return types.SimpleNamespace(rss=self._r)

        procs = [P(0, "System Idle Process", 900, 0), P(1, "chrome.exe", 40, 300), P(2, "chrome.exe", 20, 200),
                 P(3, "game.exe", 50, 1000), P(4, "Code.exe", 8, 100)]
        fake.Error = Error
        fake.process_iter = lambda attrs=None: iter(procs)
        fake.virtual_memory = lambda: types.SimpleNamespace(total=2000)
        old = sys.modules.get("psutil")
        sys.modules["psutil"] = fake
        try:
            sys.modules.pop("collector", None)
            import collector
            c = collector.Collector.__new__(collector.Collector)
            c._top_cache, c._top_last, c.logical, c._tick = {}, dict(cpu=[], mem=[]), 2, 1
            c._top_procs()                       # 第一次只建立基准
            c._tick = 2
            r = c._top_procs()
        finally:
            sys.modules.pop("collector", None)
            if old is not None:
                sys.modules["psutil"] = old
            else:
                sys.modules.pop("psutil", None)
        self.assertEqual(r["cpu"][0], ["chrome.exe", 30.0, 2])        # 按进程名合并，按逻辑处理器数折算
        self.assertEqual(r["cpu"][1][0], "game.exe")
        self.assertNotIn("System Idle Process", [x[0] for x in r["cpu"]])
        self.assertEqual(r["mem"][0][:3], ["game.exe", 1000, 50.0])
        self.assertLessEqual(len(r["cpu"]), 10)


class FrontendTests(unittest.TestCase):
    def test_fan_ui(self):
        for f in ("fan.svg", "pump.svg", "list.svg"):
            self.assertTrue((ROOT / "web" / "icons" / f).exists())
        self.assertIn('id="cpu-fan"', HTML)
        self.assertIn("const FAN_SPECS", JS)
        self.assertIn('mkWidget("fan", "fan.svg"', JS)
        self.assertIn("@keyframes fanspin", CSS)

    def test_top_cards(self):
        self.assertIn('mkWidget("top-cpu"', JS)
        self.assertIn('mkWidget("top-mem"', JS)
        self.assertIn('const NEW_KEYS = ["fan", "top-cpu", "top-mem"]', JS)
        self.assertIn("grid-template-rows: repeat(10, minmax(0, 1fr))", CSS)

    def test_stacking(self):
        self.assertIn("function stackOK(rects)", JS)
        self.assertIn("function settleDrop(k, r0, z0)", JS)
        self.assertNotIn("function freeRegion", JS)       # 旧的“只能放进空白区域”逻辑已去掉

    def test_bar_length(self):
        self.assertIn("function sbApplyLen()", JS)
        self.assertIn("sb_len: S.sb_len ?? null", JS)
        self.assertIn('"fan:" + k', JS)
        import server
        self.assertIn("sb_len", server.DEFAULT_SETTINGS)


if __name__ == "__main__":
    unittest.main()


class NoFanTests(unittest.TestCase):
    """6.8.0：本机读不到的风扇自动隐藏。"""
    def test_auto_hide(self):
        self.assertIn("function applyFanHas()", JS)
        self.assertIn('NEW_KEYS.filter((k) => k !== "fan" || fanAny())', JS)
        self.assertIn("${+(fanHas.cpu || fanHas.pump)}${+fanHas.gpu}`", JS)      # 状态栏按风扇图块有无重建（6.8.1 起不含探测状态）
        self.assertIn("#main [hidden], .cpu-rows .row[hidden], .gg[hidden] { display: none !important; }", CSS)
