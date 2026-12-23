"""启动动画的程序端（6.9.5F 节日特别版）。

动画由 exe 启动器（launcher/prm_splash.c）在解压之前就开始播放，窗口句柄通过环境变量
PRM_SPLASH_HWND 传给主程序。这里只负责向它汇报加载阶段，以及在界面就绪后让它收尾。
不是从节日版 exe 启动（运行源码、非 Windows）时所有函数都什么也不做。
"""
import logging
import os
import threading

WM_APP = 0x8000
WM_STAGE, WM_READY, WM_CLOSE = WM_APP + 1, WM_APP + 2, WM_APP + 3
# 阶段编号与启动器里的文字一一对应：3 启动采集服务  4 创建界面窗口  5 加载界面
STAGES = {"service": (3, 0.56), "window": (4, 0.68), "page": (5, 0.84)}

_lock = threading.Lock()
_state = {"hwnd": None, "done": False}


def _hwnd():
    if _state["hwnd"] is None:
        try:
            _state["hwnd"] = int(os.environ.pop("PRM_SPLASH_HWND", "0") or 0)   # 取出后删掉，不传给 LHM 等子进程
        except ValueError:
            _state["hwnd"] = 0
    return _state["hwnd"]


def _post(msg, w=0, l=0):
    hwnd = _hwnd()
    if not hwnd or os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        fn = ctypes.WinDLL("user32").PostMessageW
        fn.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        return bool(fn(hwnd, msg, w, l))
    except Exception:
        logging.exception("通知启动动画失败")
        return False


def stage(name):
    if not _state["done"]:
        n, v = STAGES[name]
        _post(WM_STAGE, n, int(v * 1000))


def _finish(msg):
    with _lock:
        if _state["done"]:
            return False
        _state["done"] = True
    _post(msg)
    return True


def ready():
    """界面已经显示出数据：动画走到 100% 后淡出。重复调用无效。"""
    return _finish(WM_READY)


def close():
    """马上收起动画（要弹出提示框、启动出错时），避免置顶的动画挡住提示。"""
    return _finish(WM_CLOSE)


def ready_after(seconds):
    """兜底：网页没有发来就绪通知时，最多再等 seconds 秒就收起动画。"""
    if _state["done"] or not _hwnd():
        return
    t = threading.Timer(seconds, ready)
    t.daemon = True
    t.start()
