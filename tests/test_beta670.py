import unittest
from pathlib import Path
from process.worker_pool import BackgroundWorkerPool

ROOT = Path(__file__).resolve().parents[1]

class WorkerPoolTests(unittest.TestCase):
    def test_submit_returns_false_after_shutdown(self):
        pool = BackgroundWorkerPool(workers=1, queue_size=1)
        pool.shutdown()
        self.assertFalse(pool.submit(lambda: None))

    def test_queue_capacity_is_bounded(self):
        pool = BackgroundWorkerPool(workers=1, queue_size=1)
        # Occupy the worker so the single queue slot can be deterministically filled.
        import threading
        started, release = threading.Event(), threading.Event()
        def blocker():
            started.set(); release.wait(2)
        self.assertTrue(pool.submit(blocker))
        self.assertTrue(started.wait(1))
        self.assertTrue(pool.submit(lambda: None))
        self.assertFalse(pool.submit(lambda: None))
        release.set(); pool.shutdown()

class FrontendSkinTests(unittest.TestCase):
    def test_skin_selector_and_css_exist(self):
        html = (ROOT / "web/index.html").read_text(encoding="utf-8")
        js = (ROOT / "web/app.js").read_text(encoding="utf-8")
        css = (ROOT / "web/style.css").read_text(encoding="utf-8")
        self.assertIn('id="st-skin"', html)
        self.assertIn('ui_skin', js)
        self.assertNotIn('（原 6.6.0）', html)          # 6.7.2：选项名不再带版本号后缀
        self.assertIn('未来世界', html)
        self.assertIn('动感红黑', html)
        for skin in ["cyberpunk", "liquid", "future", "tactical", "blackgold", "aerospace", "holographic", "workstation", "galaxy", "minimal", "esports"]:
            self.assertIn(f'value="{skin}"', html)
            self.assertIn(f'data-ui-skin="{skin}"', css)
            self.assertRegex(js, rf'\b{skin}\s*:\s*\{{ layout:')

    def test_settings_persist_skin_and_free_layout(self):
        src = (ROOT / "server.py").read_text(encoding="utf-8")
        for key in ("ui_skin", "free_layout", "free_z"):
            self.assertIn(key + "=", src)
