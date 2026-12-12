"""Beta 6.7.4 起：最小化到小状态栏时，隐藏 / 恢复 LHM、CPU-Z、GPU-Z 在任务栏上的图标。

用 Shell 的 ITaskbarList::DeleteTab / AddTab 只去掉任务栏按钮，不改动这些程序的窗口本身，
因此对以管理员身份运行的 LHM / CPU-Z / GPU-Z 也有效，恢复时也不会打乱它们的窗口状态。"""
import ctypes
import logging
import os
import threading

TOOL_EXES = {"librehardwaremonitor.exe", "cpuz_x64.exe", "cpuz_x32.exe", "gpu-z.exe"}

_CLSID_TaskbarList = "{56FDF344-FD6D-11d0-958A-006097C9A090}"
_IID_ITaskbarList = "{56FDF342-FD6D-11d0-958A-006097C9A090}"


class _GUID(ctypes.Structure):
    _fields_ = [("d1", ctypes.c_ulong), ("d2", ctypes.c_ushort), ("d3", ctypes.c_ushort), ("d4", ctypes.c_ubyte * 8)]


def _guid(text):
    g = _GUID()
    ctypes.oledll.ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g))
    return g


def _taskbar_call(hwnds, method_index):
    """在独立的 STA 线程里调用 ITaskbarList 的方法（4 = AddTab，5 = DeleteTab）。"""
    def run():
        ole32 = ctypes.oledll.ole32
        ole32.CoInitializeEx(None, 2)                       # COINIT_APARTMENTTHREADED
        try:
            ptr = ctypes.c_void_p()
            ole32.CoCreateInstance(ctypes.byref(_guid(_CLSID_TaskbarList)), None, 1,   # CLSCTX_INPROC_SERVER
                                   ctypes.byref(_guid(_IID_ITaskbarList)), ctypes.byref(ptr))
            vtbl = ctypes.cast(ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
            proto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)
            proto_h = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p)
            proto(vtbl[3])(ptr)                              # HrInit
            fn = proto_h(vtbl[method_index])
            for h in hwnds:
                fn(ptr, ctypes.c_void_p(h))
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])(ptr)   # Release
        except OSError:
            logging.exception("任务栏图标操作失败")
        finally:
            ole32.CoUninitialize()
    t = threading.Thread(target=run, daemon=True, name="taskbar")
    t.start(); t.join(2)                                   # Explorer 无响应时最多等 2 秒，不拖住调用方


def tool_windows():
    """LHM / CPU-Z / GPU-Z 的可见顶层窗口（在任务栏上有按钮的那些）。"""
    if os.name != "nt":
        return []
    import psutil
    from ctypes import wintypes
    pids = set()
    for p in psutil.process_iter(["name"]):
        try:
            if (p.info.get("name") or "").lower() in TOOL_EXES:
                pids.add(p.pid)
        except (psutil.Error, OSError):
            pass
    if not pids:
        return []
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetWindowLongW.restype = ctypes.c_long
    found = []

    def cb(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and user32.IsWindowVisible(hwnd):
            ex = user32.GetWindowLongW(hwnd, -20)            # GWL_EXSTYLE
            owner = user32.GetWindow(hwnd, 4)                # GW_OWNER
            if not (ex & 0x80) and (ex & 0x40000 or not owner):   # 非 WS_EX_TOOLWINDOW，且是 APPWINDOW 或无所有者
                found.append(int(hwnd))
        return True
    user32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(cb), 0)
    return found


def _user32():
    from ctypes import wintypes
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
    u.IsWindowVisible.argtypes = [wintypes.HWND]
    return u


def hide_tool_icons():
    """隐藏 LHM / CPU-Z / GPU-Z 的窗口（隐藏的窗口不会出现在任务栏上），再用 DeleteTab 兜底去掉任务栏按钮。
    返回处理过的窗口句柄，恢复时用。工具继续在后台运行，读数不受影响。"""
    hwnds = tool_windows()
    if not hwnds:
        return []
    u = _user32()
    for h in hwnds:
        try:
            u.ShowWindowAsync(h, 0)                           # SW_HIDE；异步：对方程序卡住也不会拖住本程序
        except OSError:
            pass
    import time
    time.sleep(0.3)
    still = [h for h in hwnds if u.IsWindowVisible(h)]       # 权限不够隐藏不了的，至少去掉任务栏按钮
    if still:
        _taskbar_call(still, 5)
    logging.info("最小化到小状态栏：隐藏工具窗口 %d 个（其中 %d 个只去掉任务栏按钮）", len(hwnds), len(still))
    return hwnds


def restore_tool_icons(hwnds):
    if not hwnds or os.name != "nt":
        return
    u = _user32()
    for h in hwnds:
        try:
            if not u.IsWindowVisible(h):
                u.ShowWindowAsync(h, 8)                       # SW_SHOWNA：按原状态显示，不抢焦点
        except OSError:
            pass
    _taskbar_call(hwnds, 4)


def set_toolwindow(hwnd, on):
    """给本程序自己的窗口加 / 去 WS_EX_TOOLWINDOW：工具窗口样式不在任务栏上显示按钮。
    6.7.5：不再先隐藏再显示窗口（会让 WebView2 停止绘制、界面卡住），改为 SWP_FRAMECHANGED 刷新样式，
    任务栏按钮由调用方配合 DeleteTab / AddTab 去掉或加回。"""
    if os.name != "nt" or not hwnd:
        return
    from ctypes import wintypes
    u = _user32()
    u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    u.GetWindowLongW.restype = ctypes.c_long
    u.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    ex = u.GetWindowLongW(hwnd, -20)
    ex = (ex | 0x80) & ~0x40000 if on else (ex & ~0x80) | 0x40000   # WS_EX_TOOLWINDOW / WS_EX_APPWINDOW
    u.SetWindowLongW(hwnd, -20, ex)
    u.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020)   # NOSIZE|NOMOVE|NOZORDER|NOACTIVATE|FRAMECHANGED
