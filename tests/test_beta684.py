"""Beta 6.8.4：设置页 7 个分组的顺序和 4 字名称。"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
HTML = (ROOT / "web" / "index.html").read_text(encoding="utf-8")


class SettingsOrderTests(unittest.TestCase):
    def folds(self):
        return re.findall(r'<details class="st-fold"[^>]*data-k="(\w+)"[^>]*>\s*<summary><b>([^<]+)</b>', HTML)

    def test_order_and_names(self):
        self.assertEqual(self.folds(), [("skin", "界面风格"), ("tr", "窗格透明"), ("custom", "个性设置"), ("sbar", "小状态栏"),
                                        ("fanprobe", "风扇探测"), ("saver", "屏保模式"), ("update", "在线升级")])

    def test_names_are_four_chars(self):
        for _, name in self.folds():
            self.assertEqual(len(name), 4, name)

    def test_ids_unchanged(self):
        # 只调整顺序和名称：各分组里的控件、折叠记忆用的 data-k 都不变
        for k in ('id="st-skin"', 'id="st-tr"', 'id="st-fold"', 'id="st-sbmin"', 'id="st-fp-go"', 'id="st-sv"', 'id="st-upd-go"',
                  'id="st-skin-v"', 'id="st-tr-v"', 'id="st-fold-v"', 'id="st-sb-v"', 'id="st-fp-v"', 'id="st-sv-v"', 'id="st-upd-v"'):
            self.assertEqual(HTML.count(k), 1, k)


if __name__ == "__main__":
    unittest.main()
