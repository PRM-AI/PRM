"""Beta 6.8.5: new skin registration and hardware scene safety checks."""
import re, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
APP=(ROOT/"web/app.js").read_text(encoding="utf-8")
HTML=(ROOT/"web/index.html").read_text(encoding="utf-8")
CSS=(ROOT/"web/style.css").read_text(encoding="utf-8")
class Beta685Tests(unittest.TestCase):
 def test_new_skins_registered(self):
  self.assertIn('jelly:', APP); self.assertIn('hardware3d:', APP)
  self.assertIn('value="jelly"', HTML); self.assertIn('value="hardware3d"', HTML)
 def test_hardware_parts_and_live_data(self):
  # 6.8.8：硬件改为实时 3D 场景，部件清单在 app.js 的 HW_ORDER 与 hw3d 源码里
  for k in ("board","cpu","gpu","memory","disk","fan"): self.assertIn(f'"{k}"', APP[APP.index("const HW_ORDER"):])
  self.assertIn('function hwData(key)', APP); self.assertIn('N/A', APP)
 def test_liquid_skin_rules_not_rewritten(self):
  self.assertIn('body[data-ui-skin="liquid"] .pane', CSS)
  self.assertIn('body[data-ui-skin="jelly"] .pane', CSS)
 def test_scene_hidden_by_default(self):
  self.assertIn('id="hardware-scene"', HTML); self.assertIn('hidden', HTML[HTML.index('id="hardware-scene"')-30:HTML.index('id="hardware-scene"')+100])
if __name__=="__main__": unittest.main()
