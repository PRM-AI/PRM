import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]

class Beta695MotionTests(unittest.TestCase):
    def test_version_is_695(self):
        self.assertIn('APP_VERSION = "6.9.5.1"', (ROOT / "config.py").read_text(encoding="utf-8"))

    def test_magic_motion_excludes_liquid_skin(self):
        css = (ROOT / "web/style.css").read_text(encoding="utf-8")
        tail = css[css.rfind("Beta 6.9.5 · Magic-Animator"):]
        self.assertIn('body:not([data-ui-skin="liquid"]) #hardware-scene', tail)
        self.assertIn("@media (prefers-reduced-motion: reduce)", tail)
        self.assertNotIn('body[data-ui-skin="liquid"] #hardware-scene', tail)

    def test_hardware_part_uses_damped_spring(self):
        src = (ROOT / "tools/hw3d/src/hw3d.js").read_text(encoding="utf-8")
        bundle = (ROOT / "web/hw3d.bundle.js").read_text(encoding="utf-8")
        self.assertIn("liftV", src)
        self.assertIn("Math.exp(-omega * elapsed)", src)
        self.assertIn("liftV", bundle)
        self.assertIn("syncLiftTargets", src)

    def test_sensor_collection_not_rewired(self):
        src = (ROOT / "tools/hw3d/src/hw3d.js").read_text(encoding="utf-8")
        self.assertIn("function applyData()", src)
        self.assertIn("function kick()", src)
        self.assertIn("requestAnimationFrame(loop)", src)

    def test_update_notes_document_limits(self):
        notes = (ROOT / "更新记录.md").read_text(encoding="utf-8")
        self.assertIn("Beta 6.9.5", notes)
        self.assertIn("不阻塞 Python 传感器采集线程", notes)
        self.assertIn("WebView2", notes)

if __name__ == "__main__":
    unittest.main()
