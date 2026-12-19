"""Beta 6.9.2：硬件交互 3D 引擎改用 WebGPU（自动回退 WebGL2）、帧率跟随显示器 + 上限选项 + 自适应分辨率；“柔和”换成黄昏城市工作台布景。"""
import re, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
HTML = (WEB / "index.html").read_text(encoding="utf-8")
APP = (WEB / "app.js").read_text(encoding="utf-8")
CSS = (WEB / "style.css").read_text(encoding="utf-8")
SRC = (ROOT / "tools/hw3d/src/hw3d.js").read_text(encoding="utf-8")
BUNDLE = (WEB / "hw3d.bundle.js").read_text(encoding="utf-8")


class Beta692Tests(unittest.TestCase):
    def test_version(self):
        self.assertIn('APP_VERSION = "6.9.2"', (ROOT / "config.py").read_text(encoding="utf-8"))
        self.assertIn("Beta6.9.2", HTML)
        self.assertIn("PC Resource Monitor Beta 6.9.2", (ROOT / "main.py").read_text(encoding="utf-8"))

    def test_webgpu_renderer_with_webgl2_fallback(self):
        self.assertIn('from "three/webgpu"', SRC)
        self.assertIn("new THREE.WebGPURenderer(", SRC)
        self.assertIn("forceWebGL", SRC)
        self.assertIn("renderer.init()", SRC)
        self.assertIn("onDeviceLost", SRC)
        self.assertIn("isWebGPUBackend", SRC)
        self.assertNotIn("WebGLRenderer(", SRC)
        self.assertIn("WebGPURenderer", BUNDLE)
        self.assertIn("hs.glFallback = true", APP)                # WebGPU 失败 / 设备丢失时自动换 WebGL2
        self.assertIn('id="hs-gl"', HTML)
        self.assertTrue((ROOT / "tools/hw3d/build.mjs").is_file())

    def test_frame_rate_follows_display_with_caps(self):
        opts = re.findall(r'<option value="(\d+)">', HTML[HTML.index('id="hs-fps"'):HTML.index("</select>", HTML.index('id="hs-fps"'))])
        self.assertEqual(opts, ["0", "240", "165", "144", "120", "60"])
        self.assertIn("跟随显示器", HTML)
        self.assertIn("setMaxFps", SRC)
        self.assertIn("function adapt(gap)", SRC)                 # 自适应分辨率
        self.assertIn("st.hz", SRC)
        self.assertIn("now - st.lastInput > 60000", SRC)          # 60 秒无操作停止渲染仍保留
        self.assertIn('id="hs-h-gfx"', HTML)

    def test_settings_persist(self):
        srv = (ROOT / "server.py").read_text(encoding="utf-8")
        self.assertIn('hw_fps=0', srv)
        self.assertIn('hw_backend="auto"', srv)

    def test_rouhe_is_city_studio_scene(self):
        m = SRC[SRC.index("  rouhe: {"):SRC.index("  tongyong: {")]
        for k in ("office: true", 'start: "asm"', "caseEdge", "gpuColor", "asmView"):
            self.assertIn(k, m)
        for fn in ("function makeOffice()", "function skyTex()", "function woodTex()", "function holoTex(kind)", "function makeTubes(T)"):
            self.assertIn(fn, SRC)
        office = SRC[SRC.index("function makeOffice()"):SRC.index("// ------------------------------------------------------------------ 主场景")]
        for item in ("书架", "台灯", "书本", "螺丝刀", "钳子", "全息", "木桌"):
            self.assertIn(item, office)
        self.assertIn('addPart("tubes"', SRC)


if __name__ == "__main__":
    unittest.main()
