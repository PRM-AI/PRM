import os
class ElevatedProcess:
    """ShellExecuteEx 启动的提权子进程句柄，提供 Popen 所需的最小接口。"""
    def __init__(self, handle):
        self.handle = handle
        self.pid = self._kernel32().GetProcessId(handle)
        self._exit_code = None

    @staticmethod
    def _kernel32():
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetProcessId.argtypes = [wintypes.HANDLE]
        kernel32.GetProcessId.restype = wintypes.DWORD
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE,
                                                 ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel32.TerminateProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        return kernel32

    def poll(self):
        import ctypes
        kernel32 = self._kernel32()
        result = kernel32.WaitForSingleObject(self.handle, 0)
        if result == 0x102:  # WAIT_TIMEOUT
            return None
        code = ctypes.c_uint32()
        if kernel32.GetExitCodeProcess(self.handle, ctypes.byref(code)):
            self._exit_code = code.value
        return self._exit_code

    def wait(self, timeout=None):
        import ctypes
        import subprocess
        ms = 0xFFFFFFFF if timeout is None else max(0, int(timeout * 1000))
        kernel32 = self._kernel32()
        if kernel32.WaitForSingleObject(self.handle, ms) == 0x102:
            raise subprocess.TimeoutExpired("LibreHardwareMonitor.exe", timeout)
        return self.poll()

    def terminate(self):
        self._kernel32().TerminateProcess(self.handle, 1)

    kill = terminate

    def close(self):
        if self.handle:
            self._kernel32().CloseHandle(self.handle)
            self.handle = None
def _launch_lhm_elevated(lhm_exe):
    """LHM 的清单要求管理员权限；使用系统 UAC runas 并保留进程句柄。"""
    import ctypes
    from ctypes import wintypes

    class ShellExecuteInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG),
            ("hwnd", wintypes.HWND), ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        ]

    info = ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
    info.lpVerb = "runas"
    info.lpFile = lhm_exe
    info.lpDirectory = os.path.dirname(lhm_exe)
    info.nShow = 1
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(ShellExecuteInfo)]
    shell32.ShellExecuteExW.restype = wintypes.BOOL
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    return ElevatedProcess(info.hProcess)


def launch_elevated(file, params="", cwd=None, show=0):
    """6.8.0：以管理员身份启动任意程序（UAC runas），返回可 poll / terminate 的进程句柄。
    已经是管理员时系统不会再弹出 UAC 确认。"""
    import ctypes
    from ctypes import wintypes

    class ShellExecuteInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG),
            ("hwnd", wintypes.HWND), ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        ]

    info = ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
    info.lpVerb = "runas"
    info.lpFile = file
    info.lpParameters = params
    info.lpDirectory = cwd or os.path.dirname(file)
    info.nShow = show
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(ShellExecuteInfo)]
    shell32.ShellExecuteExW.restype = wintypes.BOOL
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    return ElevatedProcess(info.hProcess)
