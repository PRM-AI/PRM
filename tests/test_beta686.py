"""Beta 6.8.6 UI integration and exploded hardware scene tests."""
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
APP=(ROOT/"web/app.js").read_text(encoding="utf-8")
HTML=(ROOT/"web/index.html").read_text(encoding="utf-8")
CSS=(ROOT/"web/style.css").read_text(encoding="utf-8")
class Beta686Tests(unittest.TestCase):
 # 6.8.8：拆解图换成实时 3D 场景（web/hw3d.bundle.js，离线打包）
 def test_reference_image_present(self): self.assertTrue((ROOT/"web/hw3d.bundle.js").is_file())
 def test_all_component_hotspots(self):
  SRC=(ROOT/"tools/hw3d/src/hw3d.js").read_text(encoding="utf-8")
  for k in ("board","cpu","gpu","memory","disk","cooling","fan","psu","case"): self.assertIn(f'addPart("{k}"',SRC); self.assertIn(f'"{k}"',APP[APP.index("const HW_ORDER"):])
  self.assertIn('data-hw="${k}"',APP)
 def test_live_sensor_binding_and_no_fake_values(self):
  self.assertIn('function hwData(key)',APP); self.assertIn('N/A（无独立传感器数据）',APP); self.assertIn('N/A（未发现可用遥测）',APP)
 def test_liquid_glass_renumbered_without_changing_internal_key(self):
  self.assertIn('value="liquid">01 · 液态玻璃（默认）',HTML); self.assertIn('ui_skin="liquid"', (ROOT/"server.py").read_text(encoding="utf-8"))
 def test_effects_are_local_and_reduced_motion_supported(self):
  self.assertIn('prefers-reduced-motion:reduce',CSS); self.assertIn('hs-card',CSS); self.assertNotIn('https://cdn.jsdelivr.net',HTML)
if __name__=="__main__": unittest.main()
