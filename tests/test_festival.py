import os
import pathlib
import threading
import unittest
import urllib.request
from unittest import mock

from process import splash

ROOT = pathlib.Path(__file__).resolve().parents[1]


def read(*p):
    return ROOT.joinpath(*p).read_text(encoding="utf-8")


class SplashModuleTests(unittest.TestCase):
    def setUp(self):
        splash._state.update(hwnd=None, done=False)
        self.addCleanup(splash._state.update, hwnd=None, done=False)

    def test_without_launcher_everything_is_a_no_op(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PRM_SPLASH_HWND", None)
            splash.stage("service")
            splash.ready_after(0.01)
            self.assertFalse(splash._hwnd())

    def test_handle_is_taken_out_of_environment(self):
        with mock.patch.dict(os.environ, {"PRM_SPLASH_HWND": "1234"}):
            self.assertEqual(splash._hwnd(), 1234)
            self.assertNotIn("PRM_SPLASH_HWND", os.environ)

    def test_bad_handle_is_ignored(self):
        with mock.patch.dict(os.environ, {"PRM_SPLASH_HWND": "abc"}):
            self.assertEqual(splash._hwnd(), 0)

    def test_finishes_only_once_and_stops_reporting(self):
        with mock.patch.object(splash, "_post") as post:
            splash.stage("window")
            self.assertTrue(splash.ready())
            self.assertFalse(splash.ready())
            self.assertFalse(splash.close())
            splash.stage("page")
        self.assertEqual([c.args for c in post.call_args_list],
                         [(splash.WM_STAGE, 4, 680), (splash.WM_READY,)])

    def test_fallback_timer_closes_the_splash(self):
        done = threading.Event()
        splash._state["hwnd"] = 1
        with mock.patch.object(splash, "_post", side_effect=lambda *a: done.set()):
            splash.ready_after(0.02)
            self.assertTrue(done.wait(2))
        self.assertTrue(splash._state["done"])


class ServerRouteTests(unittest.TestCase):
    def test_page_and_ready_route(self):
        from server import App, make_server
        splash._state.update(hwnd=None, done=False)
        self.addCleanup(splash._state.update, hwnd=None, done=False)
        app = mock.MagicMock(spec=App)
        app.web_dir = str(ROOT / "web")
        srv = make_server(app, 0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        with mock.patch.object(splash, "_post") as post:
            urllib.request.urlopen(base + "/index.html", timeout=5).read()
            req = urllib.request.Request(base + "/api/splash_ready", data=b"", method="POST")
            urllib.request.urlopen(req, timeout=5).read()
        self.assertEqual([c.args[0] for c in post.call_args_list], [splash.WM_STAGE, splash.WM_READY])


class UpdateVersionTests(unittest.TestCase):
    def test_older_clients_accept_the_new_version(self):
        import config
        import updater
        m = updater._valid_manifest(dict(version=config.APP_VERSION, url="https://example.invalid/a.exe", sha256="0" * 64))
        self.assertTrue(updater.is_newer(m["version"], "6.9.5"))
        self.assertTrue(updater.is_newer("6.9.6", m["version"]))

    def test_status_shows_the_label(self):
        import config
        import updater
        st = updater.Updater(mock.MagicMock(data={})).status()
        self.assertEqual((st["current"], st["label"]), (config.APP_VERSION, config.APP_LABEL))


class SourceContractTests(unittest.TestCase):
    def test_message_numbers_match_launcher(self):
        c = read("launcher", "prm_splash.c") + read("launcher", "prm_splash.h")
        for name, n in (("STAGE", 1), ("READY", 2), ("CLOSE", 3)):
            self.assertRegex(c, rf"WM_PRM_{name}\s*(=\s*)?\(?WM_APP\s*\+\s*{n}")

    def test_background_modes_skip_the_splash(self):
        c = read("launcher", "prm_splash.c")
        for arg in ("--ec-helper", "--apply-update", "--serve", "--multiprocessing"):
            self.assertIn(f'L"{arg}"', c)

    def test_page_reports_ready_after_first_update(self):
        js = read("web", "app.js")
        self.assertIn("window.rm.update(d); splashReady(d);", js)
        self.assertIn('fetch("/api/splash_ready", { method: "POST" })', js)

    def test_launcher_is_a_64bit_gui_program(self):
        b = (ROOT / "launcher" / "prm_launcher.exe").read_bytes()
        pe = int.from_bytes(b[60:64], "little")
        self.assertEqual(b[pe:pe + 4], b"PE\0\0")
        self.assertEqual(int.from_bytes(b[pe + 4:pe + 6], "little"), 0x8664)
        self.assertEqual(int.from_bytes(b[pe + 24 + 68:pe + 24 + 70], "little"), 2)


if __name__ == "__main__":
    unittest.main()
