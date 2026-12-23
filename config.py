"""PC Resource Monitor 全局常量与路径（Beta 6.9.5F）。"""
import os
import sys

# ---- 版本
APP_VERSION = "6.9.5.1"          # 在线升级按数字比较，必须是纯数字且大于上一版
APP_LABEL = "6.9.5F"              # 界面上显示的版本名
APP_TITLE = f"PC Resource Monitor Beta {APP_LABEL}"
APP_TITLE_CN = f"电脑资源监视器 Beta{APP_LABEL}"

# ---- 经典配色（少量原生控件 / 回退仍可能用到）
BG = "#0b0919"
CARD = "#141028"
BORDER = "#3a3260"
SASH = "#0b0919"
TRACK = "#2a2448"
TEXT = "#f3f0ff"
MUTED = "#b3abd0"
ACCENTS = ["#a98bff", "#b39ddb", "#66d9a5", "#ffbf69", "#f27e7e"]
TOOLTIP_BG = "#1b1636"
TOOLTIP_BORDER = "#7c5cf0"
GREEN, YELLOW, RED = "#4cd28a", "#ffd166", "#ff5d6c"
FREQ_COLOR = "#4dd0e1"
FREQ_MIN, FREQ_MAX = 800, 6000
UNKNOWN = "无法读取型号"
FAST_MS = 1000
DISK_EVERY = 5  # 磁盘分区扫描间隔（秒，可见时）

# 银河版布局比例（参照设计图 1280×720）
DEFAULT_SPLIT_V = 0.672   # 上排（CPU/GPU/内存）占内容区高度
DEFAULT_SPLIT_H1 = 0.40   # CPU 列右边界
DEFAULT_SPLIT_H2 = 0.785  # GPU 列右边界
DEFAULT_SPLIT_C = 0.575   # CPU 列中：CPU 窗格占比（下方为核心详情）
DEFAULT_SIZE = (1280, 740)
LAYOUT_VERSION = "galaxy-ui-1"
DEFAULT_TRANSPARENCY = 44  # 窗格透明度默认值（0 不透明 ~ 100 完全透明）

BASE = os.environ.get("APPDATA") or os.path.expanduser("~")
CONFIG_PATH = os.path.join(BASE, "ResourceMonitor", "layout.json")
LHM_PORT = 8085
LHM_URL = f"http://127.0.0.1:{LHM_PORT}/data.json"

# ---- 在线升级（6.8.3）：版本清单 latest.json 放在 GitHub Releases 最新版本的附件里；读不到时改用 GitHub 接口
UPDATE_REPO = "PRM-AI/PRM"
UPDATE_MANIFEST_URLS = [f"https://github.com/{UPDATE_REPO}/releases/latest/download/latest.json"]
UPDATE_API_URL = f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest"
UPDATE_RELEASES_PAGE = f"https://github.com/{UPDATE_REPO}/releases"

# 错误列表上限，避免长时间运行缓慢膨胀
MAX_ERRORS = 20


def bundle_path(name):
    return os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), name)
