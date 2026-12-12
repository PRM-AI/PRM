"""Beta 6.8.2：EC 配置自动保存 / 启动自动读取（免授权计划任务）、最小图标的提示与快捷操作、标题栏状态条不再闪。"""
import json
import os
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
from process import ec_task                  # noqa: E402
from process.ec_bridge import EcBridge       # noqa: E402

PROF = {"format": ec_core.PROFILE_FORMAT, "machine": {"board": "BELM13IBi516W"}, "created": "2026-12-10 12:05",
        "fans": [{"name": "CPU 风扇 1", "reg": 27, "endian": "big", "kind": "direct", "k": 1.0}, {"name": "CPU 风扇 2", "reg": 30, "endian": "big", "kind": "direct", "k": 1.0}]}


import contextlib


@contextlib.contextmanager
def patched():
    """固定机型信息和驱动状态（Linux 上没有注册表）。"""
    a, b = ec_core.machine_info, ec_core.driver_state
    ec_core.machine_info, ec_core.driver_state = (lambda: {"board": "BELM13IBi516W"}), (lambda: "ok")
    try:
        yield
    finally:
        ec_core.machine_info, ec_core.driver_state = a, b


class Proc:
    def __init__(self): self.alive = True
    def poll(self): return None if self.alive else 0
    def wait(self, t=None): self.alive = False; return 0
    def terminate(self): self.alive = False


class AutoReadTests(unittest.TestCase):
    def mk(self, uac_ok=True, task_ok=True, registered=False):
        d = tempfile.mkdtemp()
        self.uac, self.tasks = [], []

        def launcher():
            if not uac_ok:
                raise OSError("用户取消 UAC")
            p = Proc(); self.uac.append(p); return p

        def runner(port, token):
            self.tasks.append((port, token)); return task_ok
        b = EcBridge(launcher=launcher, dirs=[d], task_runner=runner, state_file=os.path.join(d, "ec_state.json"))
        b.machine, b.driver, b.ready, b.port, b.profile = {"board": "BELM13IBi516W"}, "ok", True, 12345, dict(PROF)
        b.task_ok = registered
        return b, d

    def test_first_start_uses_uac_and_registers(self):
        b, d = self.mk()
        b.tick(False)
        self.assertEqual(len(self.uac), 1); self.assertEqual(self.tasks, [])
        self.assertEqual(b.snapshot()[1]["auth"], "pending")
        b.on_push({"kind": "hello"})
        b.on_push({"kind": "task", "exe": "C:\\PRM\\PRM.exe"})
        info = b.snapshot()[1]
        self.assertEqual(info["auth"], "ok"); self.assertTrue(info["autorun"])
        st = json.load(open(os.path.join(d, "ec_state.json"), encoding="utf-8"))
        self.assertEqual(st["task_exe"], "C:\\PRM\\PRM.exe")

    def test_registered_task_starts_without_uac(self):
        b, _ = self.mk(registered=True)
        b.tick(False)
        self.assertEqual(self.uac, []); self.assertEqual(self.tasks, [(12345, b.token)])
        self.assertTrue(b.running())                       # 刚启动，等待推送

    def test_task_not_connecting_falls_back_to_uac_once(self):
        b, _ = self.mk(registered=True)
        b.tick(False)
        b.task_started -= 11; b.last_push -= 11
        b.tick(False); b.tick(False)
        self.assertEqual(len(self.uac), 1)
        self.assertFalse(b.task_ok)

    def test_uac_declined_shows_auth_and_no_retry(self):
        b, _ = self.mk(uac_ok=False)
        b.tick(False); b.tick(False)
        self.assertEqual(b.snapshot()[1]["auth"], "declined")
        b2_launch = len(self.uac)
        self.assertEqual(b2_launch, 0)

    def test_authorize_button(self):
        b, _ = self.mk(uac_ok=True)
        b.auth = "declined"
        self.assertTrue(b.authorize()); self.assertEqual(len(self.uac), 1)

    def test_auto_off(self):
        b, _ = self.mk(registered=True)
        b.set_auto(False); b.tick(False)
        self.assertEqual(self.tasks, []); self.assertEqual(self.uac, [])
        self.assertEqual(b.snapshot()[1]["auth"], "off")
        b.set_auto(True); b.tick(False)
        self.assertEqual(len(self.tasks), 1)

    def test_last_values_saved_and_loaded(self):
        b, d = self.mk()
        b.on_push({"kind": "values", "fans": [["CPU 风扇 1", 2390], ["CPU 风扇 2", 2405]], "temps": []})
        self.assertEqual(b.snapshot()[1]["last"]["fans"], [2390, 2405])
        b.stop()
        prof_dir = os.path.join(d, "profiles"); ec_core.save_profile(prof_dir, PROF)
        b2 = EcBridge(dirs=[prof_dir], state_file=os.path.join(d, "ec_state.json"))
        b2.load = b2.load                   # 用真实 load 读取状态（机型信息改为固定值）
        with patched():
            b2.load()
        self.assertEqual(b2.last["fans"], [2390, 2405])
        self.assertIsNotNone(b2.profile)

    def test_bundled_profile_copied_to_user_dir(self):
        d = tempfile.mkdtemp(); user, bundled = os.path.join(d, "user"), os.path.join(d, "bundled")
        ec_core.save_profile(bundled, PROF)
        b = EcBridge(dirs=[user, bundled], state_file=os.path.join(d, "s.json"))
        with patched():
            b.load()
        self.assertTrue(b.profile_path.startswith(user))
        self.assertTrue(os.path.exists(os.path.join(user, "ec_profile_BELM13IBi516W.json")))


class TaskTests(unittest.TestCase):
    def test_xml(self):
        x = ec_task.task_xml("C:\\A & B\\PRM.exe", "--ec-helper --task", "C:\\A & B", "PC\\me")
        self.assertIn("<RunLevel>HighestAvailable</RunLevel>", x)
        self.assertIn("<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>", x)
        self.assertIn("<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>", x)
        self.assertIn("C:\\A &amp; B\\PRM.exe", x)
        self.assertNotIn("<Triggers>", x)                 # 没有触发器：不会开机自启，只由主程序按需启动

    def test_helper_reads_conn_file(self):
        from process import ec_helper
        d = tempfile.mkdtemp(); old = os.environ.get("APPDATA")
        os.environ["APPDATA"] = d
        try:
            seen = {}
            orig = ec_helper.Helper
            class H(orig):
                def __init__(self, port, token): seen["pt"] = (port, token)
                def run(self, register=False): return 0
            ec_helper.Helper = H
            self.assertEqual(ec_helper.main(["x", "--ec-helper", "--task"]), 1)       # 没有连接文件
            ec_task.write_json(ec_task.conn_path(), {"port": 4567, "token": "abc"})
            self.assertEqual(ec_helper.main(["x", "--ec-helper", "--task"]), 0)
            self.assertEqual(seen["pt"], (4567, "abc"))
        finally:
            ec_helper.Helper = orig
            if old is None: os.environ.pop("APPDATA", None)
            else: os.environ["APPDATA"] = old


class FrontTests(unittest.TestCase):
    def test_fan_card_views(self):
        self.assertIn('view = ec.auth === "declined" || ec.auth === "off" ? "ecauth" : "ecwait";', JS)
        self.assertIn('if (au) au.onclick = () => probeAct("auth");', JS)
        self.assertIn("上次读数", JS)
        self.assertIn('id="st-fp-auto"', HTML); self.assertIn('id="st-fp-path"', HTML)
        import server
        self.assertTrue(server.DEFAULT_SETTINGS["ec_auto"])

    def test_logo_only_quick(self):
        self.assertIn("function sbQuickShow(kind)", JS)
        self.assertIn('const k = n === 1 ? "tip" : "act"', JS)
        self.assertIn('if (q === "all") { save({ sb_len: null });', JS)
        self.assertIn("...(sbQuick && sbQuick.isConnected ? [sbQuick] : [])", JS)
        self.assertIn(".sb-quick[data-k=\"tip\"]", CSS)
        self.assertTrue((ROOT / "web" / "icons" / "expand.svg").exists())

    def test_uac_launch_registers(self):
        src = (ROOT / "process" / "ec_bridge.py").read_text(encoding="utf-8")
        self.assertIn("(\" --register\" if self.auto else \"\")", src)

    def test_fn_hover_delay(self):
        self.assertIn("fnHover = setTimeout(() => btns.classList.add(\"fn-open\"), 280)", JS)


if __name__ == "__main__":
    unittest.main()
