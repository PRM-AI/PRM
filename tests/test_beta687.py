"""Beta 6.8.7：皮肤下拉框编号连续、不重复，并与显示顺序一致。"""
import re, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "web/index.html").read_text(encoding="utf-8")


def skin_options():
    sel = re.search(r'<select id="st-skin"[^>]*>(.*?)</select>', HTML, re.S).group(1)
    return re.findall(r'<option value="([^"]+)">(\d+) · ([^<]+)</option>', sel)


class Beta687SkinNumberTests(unittest.TestCase):
    def test_numbers_are_sequential_and_unique(self):
        nums = [int(n) for _, n, _ in skin_options()]
        self.assertEqual(nums, list(range(1, len(nums) + 1)))

    def test_thirteen_skins_with_unique_keys(self):
        keys = [k for k, _, _ in skin_options()]
        self.assertEqual(len(keys), 13)
        self.assertEqual(len(set(keys)), 13)

    def test_default_liquid_first_and_cyberpunk_second(self):
        opts = skin_options()
        self.assertEqual(opts[0][:2], ("liquid", "01"))
        self.assertIn("默认", opts[0][2])
        self.assertEqual(opts[1], ("cyberpunk", "02", "赛博朋克"))

    def test_version(self):
        # 6.8.8 起版本号检查移到 test_beta688.py
        self.assertRegex((ROOT / "config.py").read_text(encoding="utf-8"), r'APP_VERSION = "6\.(8|9)\.\d+"')


if __name__ == "__main__":
    unittest.main()
