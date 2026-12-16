"""Rust Core 桥接测试（6.9.0 引入，6.9.1 扩充）。"""
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

import rust_core_bridge
from rust_core_bridge import RustCoreBridge, valid_snapshot

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def good(**kw):
    d = {
        "engine": "PRM Rust Core", "protocol": 1, "version": "6.9.1",
        "timestamp_ms": int(time.time() * 1000),
        "cpu_per_core": [1.0, 3.0], "cpu_load": 2.0,
        "mem_total": 100, "mem_used": 50,
        "mem_available": 50, "mem_percent": 50.0,
    }
    d.update(kw)
    return d


class RustCoreBridgeTests(unittest.TestCase):
    def test_missing_binary_is_safe_fallback(self):
        bridge = RustCoreBridge(path=os.path.join(tempfile.gettempdir(), "no-such-prm-rust-core"))
        self.assertFalse(bridge.start())
        self.assertIsNone(bridge.snapshot())
        self.assertIn("psutil", bridge.state)

    def test_snapshot_requires_fresh_data(self):
        bridge = RustCoreBridge()
        bridge._latest = good()
        self.assertIsNotNone(bridge.snapshot())
        bridge._latest["timestamp_ms"] -= 10000
        self.assertIsNone(bridge.snapshot())

    def test_version_number_is_not_a_hard_requirement(self):
        # 6.9.0 要求 version == "6.9.0"，改版本号后数据全被丢弃；6.9.1 按协议号校验
        self.assertTrue(valid_snapshot(good(version="7.0.0")))
        self.assertFalse(valid_snapshot(good(protocol=2)))
        self.assertFalse(valid_snapshot(good(engine="other")))

    def test_rejects_bad_numbers(self):
        for bad in (dict(cpu_per_core=[]), dict(cpu_per_core=["x"]), dict(cpu_load=float("nan")),
                    dict(mem_total=0), dict(mem_used=-1), dict(cpu_load=True), dict(timestamp_ms=None)):
            self.assertFalse(valid_snapshot(good(**bad)), bad)


def _fake_sidecar(tmp, body):
    """写一个假的 sidecar（Python 脚本 + sh 包装），用于测试读取 / 重启 / 退出逻辑。"""
    script = os.path.join(tmp, "fake.py")
    with open(script, "w", encoding="utf-8") as f:
        f.write(body)
    launcher = os.path.join(tmp, "fake.sh")
    with open(launcher, "w") as f:
        f.write('#!/bin/sh\nexec "%s" -I "%s"\n' % (sys.executable, script))
    os.chmod(launcher, 0o755)
    return launcher


@unittest.skipIf(os.name == "nt", "假 sidecar 用 sh 包装，仅在类 Unix 上运行")
class RustCoreProcessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_reads_lines_and_stops(self):
        path = _fake_sidecar(self.tmp, (
            "import json,sys,time\n"
            "while True:\n"
            "    d={'engine':'PRM Rust Core','protocol':1,'version':'x','timestamp_ms':int(time.time()*1000),"
            "'cpu_per_core':[5.0],'cpu_load':5.0,'mem_total':10,'mem_used':5,'mem_available':5,'mem_percent':50.0}\n"
            "    print(json.dumps(d),flush=True); time.sleep(0.1)\n"))
        b = RustCoreBridge(path=path)
        self.assertTrue(b.start())
        deadline = time.time() + 5
        snap = None
        while time.time() < deadline and not snap:
            snap = b.snapshot(); time.sleep(0.05)
        self.assertIsNotNone(snap)
        self.assertEqual(snap["cpu_per_core"], [5.0])
        proc = b._proc
        b.stop()
        self.assertIsNotNone(proc.poll())
        self.assertIsNone(b.snapshot())

    def test_crash_schedules_restart_then_gives_up(self):
        path = _fake_sidecar(self.tmp, "import sys; sys.exit(3)\n")
        with mock.patch.object(rust_core_bridge, "RESTART_DELAYS", (0.0,)):
            b = RustCoreBridge(path=path)
            self.assertTrue(b.start())
            deadline = time.time() + 10
            while time.time() < deadline and "已改用" not in b.state:
                b.snapshot()
                time.sleep(0.05)
            self.assertIn("已改用 psutil", b.state)
            self.assertEqual(b._restarts, rust_core_bridge.MAX_RESTARTS)
            self.assertIsNone(b.snapshot())
            b.stop()


def _cargo_binary():
    name = "prm-rust-core.exe" if os.name == "nt" else "prm-rust-core"
    p = os.path.join(ROOT, "rust_core", "target", "release", name)
    return p if os.path.isfile(p) else None


@unittest.skipUnless(_cargo_binary(), "未编译 Rust Core（cargo build --release）")
class RealRustCoreTests(unittest.TestCase):
    def test_real_sidecar_outputs_valid_snapshot_and_exits_with_parent(self):
        b = RustCoreBridge(path=_cargo_binary())
        self.assertTrue(b.start())
        deadline = time.time() + 6
        snap = None
        while time.time() < deadline and not snap:
            snap = b.snapshot(); time.sleep(0.1)
        self.assertIsNotNone(snap)
        self.assertTrue(valid_snapshot(snap))
        self.assertEqual(len(snap["cpu_per_core"]), os.cpu_count())
        proc = b._proc
        proc.stdin.close()                      # 模拟主程序退出：stdin 关闭
        proc.wait(timeout=3)
        self.assertIsNotNone(proc.poll())
        b.stop()


if __name__ == "__main__":
    unittest.main()
