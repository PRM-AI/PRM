"""Beta 6.9.1：版本号一致、Rust Core 源码可编译性静态检查、构建脚本。"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


class VersionConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.ver = re.search(r'APP_VERSION = "([\d.]+)"', read("config.py")).group(1)

    def test_version_is_691_or_later(self):
        self.assertRegex(self.ver, r"^6\.9\.[1-9]\d*$|^[7-9]\.")

    def test_all_places_use_same_version(self):
        self.assertIn('version = "%s"' % self.ver, read("rust_core", "Cargo.toml"))
        html = read("web", "index.html")
        self.assertIn('<span class="ver">Beta%s</span>' % self.ver, html)
        self.assertIn("<title>PC Resource Monitor Beta %s</title>" % self.ver, html)
        self.assertIn("<b>Beta %s</b>" % self.ver, html)
        bat = read("build_windows.bat")
        self.assertIn("--name PC_Resource_Monitor_Beta%s" % self.ver, bat)
        self.assertNotIn("6.8.5", read("main.py").split("def base_dir")[0])

    def test_changelog_has_section(self):
        self.assertRegex(read("更新记录.md"), r"(?m)^## Beta %s\b" % re.escape(self.ver))


class RustCoreSourceTests(unittest.TestCase):
    def test_no_removed_sysinfo_traits(self):
        # sysinfo 0.30 起没有 CpuExt / SystemExt，6.9.0 因 import 它们而无法编译
        code = "\n".join(l for l in read("rust_core", "src", "main.rs").splitlines()
                         if not l.lstrip().startswith("//"))
        self.assertNotRegex(code, r"\b(CpuExt|SystemExt)\b")
        self.assertRegex(read("rust_core", "Cargo.toml"), r'sysinfo = \{ version = "=0\.30\.')

    def test_lockfile_and_protocol(self):
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "rust_core", "Cargo.lock")))
        src = read("rust_core", "src", "main.rs")
        self.assertIn("const PROTOCOL: u32 = 1;", src)
        self.assertIn("PROTOCOL = 1", read("rust_core_bridge.py"))

    def test_parent_watch(self):
        self.assertIn("fn watch_parent", read("rust_core", "src", "main.rs"))
        self.assertIn("stdin=subprocess.PIPE", read("rust_core_bridge.py"))


class BuildScriptTests(unittest.TestCase):
    def test_build_bat_uses_locked_cargo_and_bundles_sidecar(self):
        bat = read("build_windows.bat")
        self.assertIn("cargo build --locked --release", bat)
        self.assertIn('--add-binary "rust_core\\prm-rust-core.exe;rust_core"', bat)

    def test_bat_files_use_crlf(self):
        for name in ("build_windows.bat", "运行测试.bat", "运行源码.bat", "浏览器模式运行.bat"):
            with open(os.path.join(ROOT, name), "rb") as f:
                data = f.read()
            self.assertEqual(data.count(b"\n"), data.count(b"\r\n"), name)

    def test_repack_tool_bundles_sidecar(self):
        self.assertIn("rust_core\\\\prm-rust-core.exe", read("tools", "repack_exe.py"))

    def test_collector_reports_engine(self):
        src = read("collector.py")
        self.assertIn("core_engine=dict(", src)
        self.assertIn("!= self.logical", src)
        self.assertIn('id="ab-engine"', read("web", "index.html"))



try:
    import psutil  # noqa: F401
    import collector as _collector
except Exception:          # 没装 psutil 的环境跳过
    _collector = None


@unittest.skipIf(_collector is None, "需要 psutil")
class RustZeroGuardTests(unittest.TestCase):
    def make(self):
        from unittest import mock
        c = _collector.Collector.__new__(_collector.Collector)
        c._rust_disabled = False
        c._rust_zero_streak = 0
        c.rust_core = mock.Mock(state="运行中")
        return c

    def test_all_zero_with_real_load_disables_rust(self):
        from unittest import mock
        c = self.make()
        zero = {"cpu_per_core": [0.0, 0.0]}
        with mock.patch.object(_collector.psutil, "cpu_percent", return_value=25.0):
            results = [c._rust_cpu_suspect(zero) for _ in range(8)]
        self.assertEqual(results, [False] * 7 + [True])
        self.assertTrue(c._rust_disabled)
        c.rust_core.stop.assert_called_once()
        self.assertIn("psutil", c.rust_core.state)
        self.assertTrue(c._rust_cpu_suspect({"cpu_per_core": [9.0]}))   # 本次运行不再使用

    def test_idle_machine_keeps_rust(self):
        from unittest import mock
        c = self.make()
        zero = {"cpu_per_core": [0.0, 0.0]}
        with mock.patch.object(_collector.psutil, "cpu_percent", return_value=0.5):
            self.assertFalse(any(c._rust_cpu_suspect(zero) for _ in range(20)))
        self.assertFalse(c._rust_disabled)

    def test_nonzero_resets_streak(self):
        c = self.make()
        for _ in range(4):
            c._rust_cpu_suspect({"cpu_per_core": [0.0]})
        c._rust_cpu_suspect({"cpu_per_core": [0.1]})
        self.assertEqual(c._rust_zero_streak, 0)


if __name__ == "__main__":
    unittest.main()
