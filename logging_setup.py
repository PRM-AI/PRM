import logging
import os
from logging.handlers import RotatingFileHandler


def setup_logging():
    """使用小型滚动日志，避免长期运行时日志文件无限增长。"""
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    path = os.path.join(base, "ResourceMonitor", "app.log")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        handler = RotatingFileHandler(
            path, maxBytes=1024 * 1024, backupCount=2, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(threadName)s %(message)s"
        ))
        root = logging.getLogger()
        root.setLevel(logging.INFO)
        if not any(isinstance(h, RotatingFileHandler) for h in root.handlers):
            root.addHandler(handler)
    except OSError:
        # 日志目录不可写时仍允许监控程序启动。
        logging.basicConfig(level=logging.WARNING)
