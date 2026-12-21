"""Beta 6.8.3：在线升级（版本清单、下载校验、替换 exe、启动失败回滚、设置项、界面）。"""
import hashlib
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

import updater                                   # noqa: E402

EXE = b"MZ new version " * 1000
SHA = hashlib.sha256(EXE).hexdigest()


def manifest(ver="6.8.4", sha=SHA, url="https://example.com/new.exe", size=len(EXE)):
    return dict(version=ver, url=url, sha256=sha, size=size, date="2026-12-20", notes="## 更新\n- **修复** 一些问题")


class FakeSettings:
    def __init__(self, **kw):
        self.data = {"update_mode": "auto", "update_skip": None, **kw}

    def update(self, patch):
        self.data.update(patch)


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = {k: os.environ.get(k) for k in ("APPDATA", "LOCALAPPDATA", "PRM_UPDATE_URL")}
        os.environ["APPDATA"] = os.path.join(self.tmp, "roaming")
        os.environ["LOCALAPPDATA"] = os.path.join(self.tmp, "local")
        os.environ.pop("PRM_UPDATE_URL", None)

    def tearDown(self):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def getter(self, man, body=EXE, fail_manifest=False):
        calls = []

        def get(url, timeout=20, dest=None, progress=None, limit=0, stop=None):
            calls.append(url)
            if dest is None:
                if fail_manifest:
                    raise OSError("HTTP Error 404: Not Found")
                return json.dumps(man).encode()
            with open(dest, "wb") as f:
                f.write(body)
            if progress:
                progress(len(body), len(body))
            return len(body)
        get.calls = calls
        return get


class VersionTests(unittest.TestCase):
    def test_parse_and_compare(self):
        self.assertEqual(updater.parse_version("v6.8.3"), (6, 8, 3, 0))
        self.assertEqual(updater.parse_version("Beta 6.8.10"), (6, 8, 10, 0))
        self.assertTrue(updater.is_newer("6.8.10", "6.8.3"))
        self.assertTrue(updater.is_newer("6.9", "6.8.3"))
        self.assertFalse(updater.is_newer("6.8.3", "6.8.3"))
        self.assertFalse(updater.is_newer("6.8.2", "6.8.3"))

    def test_manifest_validation(self):
        self.assertEqual(updater._valid_manifest(manifest())["version"], "6.8.4")
        with self.assertRaises(ValueError):
            updater._valid_manifest(manifest(sha=""))                       # 没有 SHA256 不接受
        with self.assertRaises(ValueError):
            updater._valid_manifest(manifest(url="http://example.com/a.exe"))    # 必须 https
        with self.assertRaises(ValueError):
            updater._valid_manifest(manifest(ver="latest"))

    def test_github_release_fallback(self):
        rel = {"tag_name": "v6.8.4", "body": "说明", "published_at": "2026-12-20T01:00:00Z", "html_url": "https://github.com/PRM-AI/PRM/releases/tag/v6.8.4",
               "assets": [{"name": "latest.json"}, {"name": "PC_Resource_Monitor_Beta6.8.4.exe", "size": 10, "digest": "sha256:" + SHA,
                                                      "browser_download_url": "https://github.com/PRM-AI/PRM/releases/download/v6.8.4/x.exe"}]}
        m = updater.manifest_from_release(rel)
        self.assertEqual((m["version"], m["sha256"], m["date"]), ("6.8.4", SHA, "2026-12-20"))
        rel["assets"].insert(0, {"name": "other.exe"})
        self.assertEqual(updater.manifest_from_release(rel)["sha256"], SHA)
        rel["assets"][2].pop("digest")
        with self.assertRaises(ValueError):
            updater.manifest_from_release(rel)


class UpdaterTests(Env):
    def test_check_latest(self):
        u = updater.Updater(FakeSettings(), version="6.8.4", get=self.getter(manifest()), frozen=True)
        self.assertEqual(u.check()["state"], "latest")

    def test_auto_mode_downloads_and_verifies(self):
        u = updater.Updater(FakeSettings(), version="6.8.3", get=self.getter(manifest()), frozen=True)
        u.check(auto=True)
        for _ in range(50):
            if u.state == "ready":
                break
            time.sleep(0.05)
        self.assertEqual(u.state, "ready")
        self.assertTrue(os.path.isfile(u.file))
        self.assertTrue(u.file.startswith(updater.download_dir()))
        self.assertEqual(updater.sha256_file(u.file), SHA)
        self.assertEqual(u.status()["latest"], "6.8.4")

    def test_bad_hash_is_discarded(self):
        u = updater.Updater(FakeSettings(), version="6.8.3", get=self.getter(manifest(), body=b"tampered"), frozen=True)
        u.check()
        u.download(wait=True)
        self.assertEqual(u.state, "error")
        self.assertIn("大小不符", u.error)
        self.assertEqual([f for f in os.listdir(updater.download_dir()) if f.endswith((".exe", ".part"))], [])
        u2 = updater.Updater(FakeSettings(), version="6.8.3", get=self.getter(manifest(size=None), body=b"tampered"), frozen=True)
        u2.check(); u2.download(wait=True)
        self.assertIn("SHA256", u2.error)

    def test_notify_mode_does_not_download(self):
        get = self.getter(manifest())
        u = updater.Updater(FakeSettings(update_mode="notify"), version="6.8.3", get=get, frozen=True)
        self.assertEqual(u.check(auto=True)["state"], "available")
        time.sleep(0.1)
        self.assertEqual(len(get.calls), 1)                      # 只请求了版本清单

    def test_skip_and_failed_versions_are_not_auto_downloaded(self):
        get = self.getter(manifest())
        s = FakeSettings()
        u = updater.Updater(s, version="6.8.3", get=get, frozen=True)
        u.check(); u.skip()
        self.assertEqual(s.data["update_skip"], "6.8.4")
        u.state = "idle"
        st = u.check(auto=True)
        self.assertTrue(st["skipped"]); self.assertEqual(st["state"], "available")
        u2 = updater.Updater(FakeSettings(), version="6.8.3", get=get, frozen=True)
        u2.failed.add("6.8.4")
        self.assertEqual(u2.check(auto=True)["state"], "available")
        self.assertEqual(len(get.calls), 3)                      # 三次都只请求清单，没有下载

    def test_source_run_never_downloads_automatically(self):
        get = self.getter(manifest())
        u = updater.Updater(FakeSettings(), version="6.8.3", get=get, frozen=False)
        u.check(auto=True)
        self.assertEqual(u.state, "available")
        self.assertFalse(u.status()["frozen"])

    def test_manifest_error_message(self):
        u = updater.Updater(FakeSettings(), version="6.8.3", get=self.getter(None, fail_manifest=True), frozen=True)
        updater.UPDATE_API_URL, old = "", updater.UPDATE_API_URL
        try:
            st = u.check()
        finally:
            updater.UPDATE_API_URL = old
        self.assertEqual(st["state"], "error")
        self.assertIn("404", st["error"])

    def test_env_url_is_tried_first(self):
        os.environ["PRM_UPDATE_URL"] = "http://127.0.0.1:9/latest.json"
        get = self.getter(manifest())
        updater.fetch_manifest(get)
        self.assertEqual(get.calls[0], "http://127.0.0.1:9/latest.json")

    def test_apply_launches_new_exe_as_updater(self):
        launched = []

        def launcher(exe, args):
            launched.append((exe, args))
            updater._write_json(updater.started_path(), {"version": "6.8.4"})     # 升级程序已运行
        u = updater.Updater(FakeSettings(), version="6.8.3", get=self.getter(manifest()), frozen=True,
                            exe=os.path.join(self.tmp, "PC_Resource_Monitor_Beta6.8.3.exe"), launcher=launcher)
        self.assertFalse(u.apply()[0])                           # 还没下载
        u.check(); u.download(wait=True)
        ok, msg = u.apply(["--browser"])
        self.assertTrue(ok, msg)
        exe, args = launched[0]
        self.assertEqual(exe, u.file)
        self.assertIn("--apply-update", args)
        self.assertIn("--version=6.8.4", args)
        self.assertIn("--from=6.8.3", args)
        self.assertIn("--pid=%d" % os.getpid(), args)
        self.assertIn('--relaunch=["--browser"]', args)
        self.assertEqual(u.state, "applying")

    def test_apply_cancelled_when_new_exe_cannot_run(self):
        """新 exe 被拦截、跑不起来：不退出主程序，提示错误。"""
        u = updater.Updater(FakeSettings(), version="6.8.3", get=self.getter(manifest()), frozen=True,
                            exe=os.path.join(self.tmp, "a.exe"), launcher=lambda exe, args: FakeProc(exit_code=5))
        u.check(); u.download(wait=True)
        ok, msg = u.apply()
        self.assertFalse(ok)
        self.assertIn("没有运行起来", msg)
        self.assertEqual(u.state, "error")
        u.started_timeout = 0.3
        u.state = "ready"
        self.assertFalse(u.apply()[0])                        # 一直没有回应也会取消
        u.state = "error"
        self.assertEqual(u.check()["state"], "ready")         # 已下载的文件还在，再检查直接回到“可升级”

    def test_clean_env_drops_pyinstaller_vars(self):
        os.environ["_PYI_APPLICATION_HOME_DIR"] = "x"; os.environ["_MEIPASS2"] = "y"
        try:
            env = updater.clean_env()
        finally:
            os.environ.pop("_PYI_APPLICATION_HOME_DIR"); os.environ.pop("_MEIPASS2")
        self.assertNotIn("_PYI_APPLICATION_HOME_DIR", env)
        self.assertNotIn("_MEIPASS2", env)
        self.assertEqual(env["PYINSTALLER_RESET_ENVIRONMENT"], "1")


class FakeProc:
    def __init__(self, on_start=None, exit_code=None):
        self.returncode = exit_code
        if on_start:
            on_start()

    def poll(self):
        return self.returncode

    def kill(self):
        self.returncode = -9


class ApplyTests(Env):
    def setup_files(self):
        d = os.path.join(self.tmp, "app")
        os.makedirs(d)
        target = os.path.join(d, "PC_Resource_Monitor_Beta6.8.3.exe")
        with open(target, "wb") as f:
            f.write(b"OLD")
        new = os.path.join(self.tmp, "new.exe")
        with open(new, "wb") as f:
            f.write(b"NEW")
        updater.sys.executable, self._exe = new, updater.sys.executable
        self.addCleanup(lambda: setattr(updater.sys, "executable", self._exe))
        return target

    def argv(self, target):
        return ["x", "--apply-update", "--target=" + target, "--pid=0", "--version=6.8.4", "--from=6.8.3", '--relaunch=["--browser"]']

    def test_success_replaces_and_keeps_backup(self):
        target = self.setup_files()
        spawned = []

        def spawn(exe, args):
            spawned.append((exe, args))
            p = updater._read_json(updater.pending_path())
            self.assertEqual(p["state"], "pending")
            p["state"] = "ok"                                   # 新版本界面已加载（mark_ok）
            updater._write_json(updater.pending_path(), p)
            return FakeProc()
        code = updater.apply_main(self.argv(target), spawn=spawn, confirm_timeout=5, kill=lambda p: None)
        self.assertEqual(code, 0)
        self.assertEqual(open(target, "rb").read(), b"NEW")
        self.assertEqual(open(target + ".bak", "rb").read(), b"OLD")
        self.assertEqual(spawned, [(target, ["--browser"])])
        self.assertTrue(updater._read_json(updater.result_path())["ok"])

    def test_crash_rolls_back_and_restarts_old(self):
        target = self.setup_files()
        spawned = []

        def spawn(exe, args):
            spawned.append(open(exe, "rb").read())
            return FakeProc(exit_code=1 if len(spawned) == 1 else None)
        code = updater.apply_main(self.argv(target), spawn=spawn, confirm_timeout=5, kill=lambda p: None)
        self.assertEqual(code, 1)
        self.assertEqual(open(target, "rb").read(), b"OLD")     # 换回旧版本
        self.assertFalse(os.path.exists(target + ".bak"))
        self.assertEqual(spawned, [b"NEW", b"OLD"])              # 新版本启动失败后重新启动旧版本
        r = updater._read_json(updater.result_path())
        self.assertFalse(r["ok"]); self.assertEqual(r["version"], "6.8.4"); self.assertIn("退出", r["msg"])
        self.assertFalse(os.path.exists(updater.pending_path()))

    def test_timeout_rolls_back(self):
        target = self.setup_files()
        code = updater.apply_main(self.argv(target), spawn=lambda exe, args: FakeProc(), confirm_timeout=1, kill=lambda p: None)
        self.assertEqual(code, 1)
        self.assertEqual(open(target, "rb").read(), b"OLD")
        self.assertIn("没有完成启动", updater._read_json(updater.result_path())["msg"])

    def test_unwritable_folder_requests_elevation(self):
        target = self.setup_files()
        asked = []
        updater.can_write_dir, old = (lambda d: False), updater.can_write_dir
        try:
            code = updater.apply_main(self.argv(target), spawn=lambda e, a: FakeProc(), elevate=lambda exe, args: asked.append(args) or True)
        finally:
            updater.can_write_dir = old
        self.assertEqual(code, 0)
        self.assertIn("--elevated", asked[0])
        self.assertEqual(open(target, "rb").read(), b"OLD")      # 交给提权后的升级程序，这里不动文件

    def test_new_version_marks_ok_and_shows_notice(self):
        updater._write_json(updater.pending_path(), {"state": "pending", "version": "6.8.4", "from": "6.8.3", "notes": "新功能"})
        u = updater.Updater(FakeSettings(), version="6.8.4", frozen=True)
        self.assertEqual(u.status()["notice"]["kind"], "updated")
        u.mark_ok()
        self.assertEqual(updater._read_json(updater.pending_path())["state"], "ok")
        u.ack()
        self.assertIsNone(u.status()["notice"])

    def test_old_version_shows_rollback_notice_once(self):
        updater._write_json(updater.result_path(), {"ok": False, "version": "6.8.4", "from": "6.8.3", "msg": "新版本启动后退出了"})
        u = updater.Updater(FakeSettings(), version="6.8.3", frozen=True)
        self.assertEqual(u.status()["notice"]["kind"], "rollback")
        self.assertIn("6.8.4", u.failed)
        u.ack()
        self.assertFalse(os.path.exists(updater.result_path()))


class IntegrationTests(unittest.TestCase):
    def test_settings_defaults(self):
        import server
        self.assertEqual(server.DEFAULT_SETTINGS["update_mode"], "auto")
        self.assertIn("update_skip", server.DEFAULT_SETTINGS)

    def test_version_strings(self):
        import config
        self.assertGreaterEqual(updater.parse_version(config.APP_VERSION), (6, 8, 3, 0))
        self.assertIn("Beta " + config.APP_VERSION, HTML)
        self.assertIn("releases/latest/download/latest.json", config.UPDATE_MANIFEST_URLS[0])

    def test_main_entry_and_api(self):
        main = (ROOT / "main.py").read_text(encoding="utf-8")
        srv = (ROOT / "server.py").read_text(encoding="utf-8")
        self.assertIn("--apply-update", main)
        self.assertIn("app.updater.start()", main)
        self.assertIn('"/api/update"', srv)
        self.assertIn("mark_ok", srv)

    def test_frontend(self):
        for k in ('id="b-upd"', 'id="st-upd-mode"', 'data-v="auto"', 'data-v="notify"', 'data-v="off"', 'id="st-upd-go"', 'id="st-upd-notes"'):
            self.assertIn(k, HTML)
        for k in ("function syncUpd", "syncUpd(d.update)", '"/api/update?act="', "重启并升级", "updAct(\"ack\")"):
            self.assertIn(k, JS)
        self.assertIn(".upd-dot", CSS)

    def test_manifest_tool(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import make_manifest
        n = make_manifest.notes_for("6.8.3")
        self.assertIn("在线升级", n)
        self.assertNotIn("## Beta 6.8.2", n)


if __name__ == "__main__":
    unittest.main()
