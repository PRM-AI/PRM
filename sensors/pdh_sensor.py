import platform
class PdhReader:
    """通过 Windows 性能计数器（PDH）读取 CPU 实时频率和 ACPI 温度区温度。
    不需要管理员权限，每秒一次查询，开销很小。
    - 频率：与任务管理器相同的算法 = 基准频率 × "% Processor Performance" / 100
    - 温度：主板 ACPI 提供的温度区温度，多数电脑接近 CPU 温度，个别电脑固定不变"""

    THERMAL = r"\Thermal Zone Information(*)\Temperature"
    PERF = r"\Processor Information(_Total)\% Processor Performance"
    BASE = r"\Processor Information(_Total)\Processor Frequency"
    FMT_DOUBLE = 0x200
    MORE_DATA = 0x800007D2

    def __init__(self):
        self.ok = False
        self._closed = False
        self._query = None
        self._counters = {}
        if platform.system() != "Windows":
            return
        try:
            import ctypes
            from ctypes import wintypes

            class FmtValue(ctypes.Structure):
                _fields_ = [("CStatus", wintypes.DWORD), ("doubleValue", ctypes.c_double)]

            class Item(ctypes.Structure):
                _fields_ = [("szName", ctypes.c_wchar_p), ("FmtValue", FmtValue)]

            self._ct, self._FmtValue, self._Item = ctypes, FmtValue, Item
            pdh = self._pdh = ctypes.WinDLL("pdh")
            for fn in ("PdhOpenQueryW", "PdhAddEnglishCounterW", "PdhCollectQueryData",
                       "PdhGetFormattedCounterArrayW", "PdhGetFormattedCounterValue",
                       "PdhCloseQuery"):
                getattr(pdh, fn).restype = ctypes.c_uint32
            self._query = ctypes.c_void_p()
            if pdh.PdhOpenQueryW(None, None, ctypes.byref(self._query)):
                return
            for key, path in (("thermal", self.THERMAL), ("perf", self.PERF),
                              ("base", self.BASE)):
                handle = ctypes.c_void_p()
                if not pdh.PdhAddEnglishCounterW(self._query, path, None,
                                                 ctypes.byref(handle)):
                    self._counters[key] = handle
            self.ok = bool(self._counters)
            if self.ok:
                pdh.PdhCollectQueryData(self._query)
        except (OSError, AttributeError, ImportError):
            self.ok = False

    def collect(self):
        """每次刷新调用一次，之后再读各项数值。"""
        if self.ok:
            try:
                self._pdh.PdhCollectQueryData(self._query)
            except OSError:
                pass

    def _value(self, key):
        handle = self._counters.get(key)
        if handle is None:
            return None
        ct = self._ct
        val = self._FmtValue()
        try:
            if self._pdh.PdhGetFormattedCounterValue(handle, self.FMT_DOUBLE, None,
                                                     ct.byref(val)):
                return None
        except OSError:
            return None
        return val.doubleValue if val.CStatus in (0, 1) else None

    def temperature(self):
        """摄氏度（多个温度区取最高值），读不到返回 None。"""
        handle = self._counters.get("thermal")
        if handle is None:
            return None
        ct, pdh = self._ct, self._pdh
        try:
            size, count = ct.c_uint32(0), ct.c_uint32(0)
            r = pdh.PdhGetFormattedCounterArrayW(handle, self.FMT_DOUBLE, ct.byref(size),
                                                 ct.byref(count), None)
            if r != self.MORE_DATA or not size.value:
                return None
            buf = (ct.c_byte * size.value)()
            if pdh.PdhGetFormattedCounterArrayW(handle, self.FMT_DOUBLE, ct.byref(size),
                                                ct.byref(count), buf):
                return None
            items = ct.cast(buf, ct.POINTER(self._Item))
            temps = [items[i].FmtValue.doubleValue - 273.15 for i in range(count.value)
                     if items[i].FmtValue.CStatus in (0, 1)
                     and 200 < items[i].FmtValue.doubleValue < 420]
            return max(temps) if temps else None
        except (OSError, ValueError):
            return None

    def frequency_mhz(self):
        """当前实际频率（MHz），读不到返回 None。"""
        base, perf = self._value("base"), self._value("perf")
        if base and perf and base > 0 and perf > 0:
            return base * perf / 100.0
        return None

    def close(self):
        """释放 PDH 查询句柄；可重复调用。"""
        if self._closed:
            return
        self._closed = True
        query = getattr(self, "_query", None)
        pdh = getattr(self, "_pdh", None)
        self._counters.clear()
        self.ok = False
        if query and pdh is not None:
            try:
                pdh.PdhCloseQuery(query)
            except (OSError, AttributeError):
                pass
        self._query = None
