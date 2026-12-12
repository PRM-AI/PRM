"""Beta 6.8.0：EC 风扇读取（机型配置文件）、风扇探测、设置入口；移除 HWiNFO。"""
import json
import os
import random
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
JS = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
CSS = (ROOT / "web" / "style.css").read_text(encoding="utf-8")
HTML = (ROOT / "web" / "index.html").read_text(encoding="utf-8")

from sensors import ec_core                  # noqa: E402
from process.ec_bridge import EcBridge       # noqa: E402


class FakeEC:
    """模拟 ACPI EC：0x80 读命令 → 写寄存器号 → OBF 置位 → 读数据口。记录所有写操作。"""
    def __init__(self):
        random.seed(7)
        self.regs = [random.randrange(256) for _ in range(256)]
        self.obf, self.out, self.st, self.writes = False, 0, "idle", []

    def inb(self, port):
        if port == ec_core.EC_CMD:
            return 1 if self.obf else 0
        self.obf = False
        return self.out

    def send_read_cmd(self):
        self.writes.append((0x66, 0x80)); self.st = "cmd"; return True

    def send_reg_index(self, reg):
        assert self.st == "cmd"
        self.writes.append((0x62, reg)); self.st = "idle"; self.out = self.regs[reg]; self.obf = True; return True


def nuc_like_scan():
    """按用户 NUC 实测的寄存器布局模拟：0x1B/0x1C、0x1E/0x1F 两路大端 RPM，0x0B CPU 温度，0x10 抖动的 8 位值。"""
    ec = FakeEC(); rd = ec_core.EcReader(ec, ec_core.NoMutex())
    rows, phases, rpm, temp = [], [], 2390, 58
    for key, label, secs in ec_core.PHASES:
        for _ in range(secs // 2):
            tgt = 3500 if key == "load" else 1050 if key == "cool" else 2390
            rpm = int(rpm + (tgt - rpm) * 0.2 + random.uniform(-20, 20))
            temp += ((97 if key == "load" else 58) - temp) * 0.3
            for reg, v in ((0x1B, rpm), (0x1E, rpm + 12)):
                ec.regs[reg], ec.regs[reg + 1] = v >> 8, v & 0xFF
            ec.regs[0x1A] = ec.regs[0x1D] = 1
            ec.regs[0x0B] = int(temp)
            ec.regs[0x10] = random.choice((0x22, 0x23))
            rows.append(rd.read_all()); phases.append(label)
    return ec, rows, phases


class EcCoreTests(unittest.TestCase):
    def test_read_only_protocol(self):
        ec, rows, _ = nuc_like_scan()
        self.assertTrue(all(w == (0x66, 0x80) or w[0] == 0x62 for w in ec.writes))   # 只发 0x80 读命令
        self.assertNotIn("0x81", (ROOT / "sensors" / "ec_core.py").read_text(encoding="utf-8").replace("没有写 EC（0x81）", ""))

    def test_busy_ec_gives_up(self):
        class Stuck(FakeEC):
            def inb(self, port): return 0x03
        st = Stuck(); rd = ec_core.EcReader(st, ec_core.NoMutex())
        self.assertIsNone(rd.read(5)); self.assertEqual(st.writes, [])           # EC 一直忙：不发任何命令

    def test_detect_nuc_fans(self):
        _, rows, phases = nuc_like_scan()
        fans, temps = ec_core.analyse_rows(rows, phases)
        self.assertEqual([(f["reg"], f["endian"]) for f in fans], [(0x1B, "big"), (0x1E, "big")])
        self.assertEqual(temps[0]["reg"], 0x0B)

    def test_profile_validate_and_match(self):
        prof = json.loads((ROOT / "ec_profiles" / "ec_profile_BELM13IBi516W.json").read_text(encoding="utf-8"))
        self.assertTrue(ec_core.valid_profile(prof))
        bad = dict(prof, fans=[dict(prof["fans"][0], reg=300)])
        self.assertFalse(ec_core.valid_profile(bad))
        self.assertFalse(ec_core.valid_profile(dict(prof, fans=[dict(prof["fans"][0], k=0)])))
        path, p = ec_core.find_profile([str(ROOT / "ec_profiles")], {"board_vendor": "Intel Corporation", "board": "belm13ibi516w "})
        self.assertIsNotNone(p)
        self.assertEqual(ec_core.find_profile([str(ROOT / "ec_profiles")], {"board": "Z790 AORUS"}), (None, None))
        self.assertEqual(ec_core.find_profile([str(ROOT / "ec_profiles")], {}), (None, None))

    def test_read_profile(self):
        ec = FakeEC(); ec.regs[0x1B], ec.regs[0x1C], ec.regs[0x0B] = 0x09, 0x56, 60
        prof = json.loads((ROOT / "ec_profiles" / "ec_profile_BELM13IBi516W.json").read_text(encoding="utf-8"))
        out = ec_core.read_profile(ec_core.EcReader(ec, ec_core.NoMutex()), prof)
        self.assertEqual(out["fans"][0], ("CPU 风扇 1", 2390))
        self.assertEqual(out["temps"][0][1], 60)


class Proc:
    def __init__(self): self.alive = True
    def poll(self): return None if self.alive else 0
    def wait(self, t=None): self.alive = False; return 0
    def terminate(self): self.alive = False


class BridgeTests(unittest.TestCase):
    def mk(self, launch_ok=True):
        d = tempfile.mkdtemp()
        launched = []

        def launcher():
            if not launch_ok:
                raise OSError("用户取消 UAC")
            p = Proc(); launched.append(p); return p
        b = EcBridge(launcher=launcher, dirs=[d], state_file=os.path.join(d, "ec_state.json"))
        b.machine, b.driver, b.ready, b.port = {"board_vendor": "Intel", "board": "BELM13IBi516W"}, "ok", True, 12345
        return b, d, launched

    def test_token(self):
        b, _, _ = self.mk()
        self.assertTrue(b.check_token(b.token)); self.assertFalse(b.check_token("x")); self.assertFalse(b.check_token(""))

    def test_probe_flow_saves_profile(self):
        b, d, launched = self.mk()
        st = b.start_probe()
        self.assertEqual(st["state"], "running"); self.assertEqual(len(launched), 1)
        self.assertEqual(b.on_push({"kind": "hello"}).get("cmd"), "probe")          # 指令只下发一次
        b.on_push({"kind": "probe", "state": "running", "id": "p1", "phase": "load", "pct": 57, "round": 43, "rounds": 75, "eta": 65})
        self.assertEqual(b.snapshot()[2]["pct"], 57)
        r = b.on_push({"kind": "probe", "state": "analysed", "id": "p1", "fans": [
            {"reg": 27, "endian": "big", "kind": "direct"}, {"reg": 30, "endian": "big", "kind": "direct"}], "temps": [{"reg": 11}]})
        self.assertTrue(ec_core.valid_profile(r["profile"]))
        self.assertEqual([f["name"] for f in r["profile"]["fans"]], ["CPU 风扇 1", "CPU 风扇 2"])
        self.assertEqual(b.probe["state"], "done")
        self.assertTrue(os.path.exists(os.path.join(d, "ec_profile_BELM13IBi516W.json")))
        b.on_push({"kind": "values", "fans": [["CPU 风扇 1", 2390], ["CPU 风扇 2", 2405]], "temps": []})
        vals, info, _ = b.snapshot()
        self.assertEqual(vals["fans"][1][1], 2405); self.assertEqual(info["profile"]["fans"], 2)

    def test_probe_nothing_found(self):
        b, _, _ = self.mk(); b.start_probe()
        b.on_push({"kind": "probe", "state": "analysed", "id": "p1", "fans": [], "temps": []})
        self.assertEqual(b.probe["state"], "failed"); self.assertIsNone(b.profile)

    def test_uac_declined(self):
        b, _, _ = self.mk(launch_ok=False)
        self.assertEqual(b.start_probe()["state"], "failed")
        self.assertIn("管理员授权", b.probe["msg"])

    def test_no_driver(self):
        b, _, launched = self.mk(); b.driver = "missing"
        self.assertEqual(b.start_probe()["state"], "failed"); self.assertEqual(launched, [])

    def test_cancel(self):
        b, _, _ = self.mk(); b.start_probe(); b.on_push({"kind": "hello"})
        b.cancel_probe()
        self.assertEqual(b.probe["state"], "idle"); self.assertEqual(b.on_push({"kind": "probe", "state": "running"}).get("cmd"), "cancel")

    def test_auto_start_once_when_lhm_has_no_fan(self):
        b, _, launched = self.mk()
        b.profile = {"format": ec_core.PROFILE_FORMAT, "fans": []}
        b.tick(True); self.assertEqual(launched, [])                                # LHM 能读到风扇：不启动
        b.tick(False); b.tick(False); self.assertEqual(len(launched), 1)           # 只自动启动一次

    def test_stale_values_dropped(self):
        b, _, _ = self.mk()
        b.on_push({"kind": "values", "fans": [["CPU 风扇", 2000]], "temps": []})
        b.values["t"] -= 10
        self.assertIsNone(b.snapshot()[0])


class FrontTests(unittest.TestCase):
    def test_hwinfo_removed(self):
        self.assertNotIn("HWiNFO", JS)
        self.assertFalse((ROOT / "sensors" / "hwinfo_sm.py").exists())
        self.assertNotIn("hwinfo", (ROOT / "collector.py").read_text(encoding="utf-8").lower())

    def test_probe_ui(self):
        for k in ('fetch("/api/fan_probe?act="', "fan-probe-btn", "fp-steps", "fp-bar", "function syncProbeSettings"):
            self.assertIn(k, JS)
        for k in ('data-k="fanprobe"', 'id="st-fp-go"', 'id="st-fp-run"', 'id="st-fp-pct"'):
            self.assertIn(k, HTML)
        self.assertIn(".fp-bar::before { left: 20%; } .fp-bar::after { left: 66.7%; }", CSS)
        self.assertTrue((ROOT / "web" / "icons" / "radar.svg").exists())

    def test_server_routes(self):
        src = (ROOT / "server.py").read_text(encoding="utf-8")
        self.assertIn('"/api/fan_probe"', src); self.assertIn("check_token", src)
        self.assertIn('"--ec-helper" in sys.argv', (ROOT / "main.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()


class MiniBarFixTests(unittest.TestCase):
    """6.8.0 修复：悬停拖动卡顿、按下把手突然收缩。"""
    def test_no_geo_while_moving(self):
        i = JS.index("function miniGeo(force)")
        self.assertIn("if (sbMove && sbMove.on) return;", JS[i:i + 600])

    def test_move_uses_latest_coords_one_request(self):
        self.assertIn("function miniMovePump(m)", JS)
        self.assertIn("m.nx = Math.round((e.screenX - m.sx) * dpr)", JS)
        self.assertIn(".finally(() => { m.busy = false;", JS)

    def test_grip_screen_coords_and_dead_zone(self):
        self.assertIn("const sbGripPos = (e, V) => (MINI ? (V ? e.screenY : e.screenX)", JS)
        self.assertIn("if (!z.on) { if (Math.abs(p - z.p0) < 4) return; sbSizeBegin(z, p); }", JS)
        self.assertIn("if (MINI) sbGrip.setPointerCapture(e.pointerId);", JS)
        i = JS.index('sbGrip.addEventListener("pointerdown"')
        self.assertNotIn("sb_fit", JS[i:JS.index("function sbSizeBegin", i)])            # 只按下不关闭“适配屏幕”
