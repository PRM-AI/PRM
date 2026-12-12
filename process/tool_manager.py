"""Prepare, launch, and gracefully stop the bundled CPU-Z and GPU-Z tools."""
import os
import shutil
import subprocess
import zipfile

from config import bundle_path
from process.elevated import _launch_lhm_elevated


def _runtime_dir(tool):
    base = (os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
            or os.path.expanduser("~"))
    path = os.path.join(base, "ResourceMonitor", "Tools", tool)
    os.makedirs(path, exist_ok=True)
    return path


def _prepare_cpuz():
    target = _runtime_dir("CPU-Z")
    exe_name = "cpuz_x64.exe" if __import__("struct").calcsize("P") == 8 else "cpuz_x32.exe"
    archive = bundle_path("CPU-Z.zip")
    required = (exe_name, "cpuz.ini", "rog_cpuz_eula.txt", "rog_cpuz_readme.txt")
    with zipfile.ZipFile(archive) as zf:
        names = set(zf.namelist())
        for name in required:
            if name not in names:
                raise FileNotFoundError("CPU-Z package is missing " + name)
            destination = os.path.realpath(os.path.join(target, name))
            if os.path.commonpath((os.path.realpath(target), destination)) != os.path.realpath(target):
                raise ValueError("Invalid CPU-Z package path")
            with zf.open(name) as source, open(destination, "wb") as output:
                shutil.copyfileobj(source, output)
    return os.path.join(target, exe_name), target


def _prepare_gpuz():
    target = _runtime_dir("GPU-Z")
    exe = os.path.join(target, "GPU-Z.exe")
    source = bundle_path("GPU-Z.exe")
    if not os.path.isfile(exe) or os.path.getsize(exe) != os.path.getsize(source):
        shutil.copy2(source, exe)
    return exe, target


def start_tool(name):
    if name == "CPU-Z":
        exe, cwd = _prepare_cpuz()
    elif name == "GPU-Z":
        exe, cwd = _prepare_gpuz()
    else:
        raise ValueError("Unknown tool: " + name)
    # Both supplied executables carry requireAdministrator manifests. Popen
    # fails with WinError 740; use the same UAC/process-handle path as LHM.
    return _launch_lhm_elevated(exe)


def stop_tool(process):
    """Ask this process's window to close, then escalate with bounded waits."""
    if process is None:
        return
    if process.poll() is not None:
        close = getattr(process, "close", None)
        if close:
            close()
        return
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
        user32.EnumWindows.restype = wintypes.BOOL
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND,
                                                     ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT,
                                        wintypes.WPARAM, wintypes.LPARAM]
        user32.PostMessageW.restype = wintypes.BOOL
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def close_window(hwnd, _):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == process.pid:
                user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
                return False
            return True

        callback = callback_type(close_window)
        user32.EnumWindows(callback, 0)
    except (AttributeError, OSError):
        pass
    try:
        process.wait(timeout=4)
    except subprocess.TimeoutExpired:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=1)
    finally:
        close = getattr(process, "close", None)
        if close:
            close()
