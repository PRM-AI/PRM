"""6.8.0：EC（嵌入式控制器）只读访问 + 风扇 / 温度寄存器自动识别 + 机型配置文件。

笔记本 / 迷你主机的风扇由 EC 控制，LHM 读不到。这里通过 PawnIO 驱动加载官方签名的 LpcACPIEC 模块
（与附带的 LHM 内置的是同一个文件），按 ACPI 标准端口 0x62/0x66 发 0x80“读寄存器”命令读取 EC。
读取方式参考 ECReader / LibreHardwareMonitor，代码由本项目自行编写。

安全：只发 0x80 读命令，没有写 EC（0x81）的代码路径；每读一个寄存器都先获取 Global\\Access_EC 互斥量
（LHM、HWiNFO 等工具共用）；EC 忙时让出，不抢别人的数据。

打开 \\\\.\\PawnIO 需要管理员权限，所以实际读取放在提权的辅助进程里（process/ec_helper.py），
主程序只做配置文件匹配、驱动检测和数据合并。
"""
import ctypes
import json
import math
import os
import statistics
import struct
import sys
import threading
import time
import hashlib

EC_DATA = 0x62
EC_CMD = 0x66
EC_READ_CMD = 0x80          # ACPI “RD_EC” 命令；本程序只会发这一个命令
ST_OBF = 0x01
ST_IBF = 0x02
WAIT_MS = 20
RETRIES = 3
MIN_ROUND = 2.0

PAWNIO_TYPE = 41394
FN_LEN = 32


def ctl_code(dev, fn, method=0, access=0):
    return (dev << 16) | (access << 14) | (fn << 2) | method


IOCTL_LOAD = ctl_code(PAWNIO_TYPE, 0x821)
IOCTL_EXEC = ctl_code(PAWNIO_TYPE, 0x841)


class ProbeError(Exception):
    pass


# ---------------------------------------------------------------- PawnIO（Windows）
class PawnIOPorts:
    """通过 PawnIO 的 LpcACPIEC 模块做端口读写。对外只提供：读端口、发送读寄存器请求。"""

    def __init__(self, module_bytes):
        from ctypes import wintypes
        self.k32 = k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.restype = wintypes.HANDLE
        k32.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                    wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
        k32.DeviceIoControl.restype = wintypes.BOOL
        k32.DeviceIoControl.argtypes = (wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p)
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        self._dw = wintypes.DWORD
        h = k32.CreateFileW("\\\\.\\PawnIO", 0xC0000000, 0x3, None, 3, 0x80, None)
        if h in (None, 0, ctypes.c_void_p(-1).value):
            err = ctypes.get_last_error()
            hint = {2: "PawnIO 驱动没有安装（见报告末尾的安装方法）",
                    5: "权限不足，请用管理员身份运行"}.get(err, "驱动服务可能没有启动：在管理员命令行运行 sc query pawnio 查看")
            raise ProbeError(f"打不开 PawnIO 驱动（错误 {err}）：{hint}")
        self.h = h
        buf = ctypes.create_string_buffer(module_bytes, len(module_bytes))
        n = wintypes.DWORD(0)
        if not k32.DeviceIoControl(h, IOCTL_LOAD, buf, len(module_bytes), None, 0, ctypes.byref(n), None):
            err = ctypes.get_last_error()
            self.close()
            raise ProbeError(f"PawnIO 加载 LpcACPIEC 模块失败（错误 {err}）。PawnIO 版本太旧时请升级（见报告末尾）")

    def _exec(self, fn, args, nout):
        inp = fn.encode().ljust(FN_LEN, b"\0") + struct.pack(f"<{len(args)}q", *args)
        ib = ctypes.create_string_buffer(inp, len(inp))
        ob = ctypes.create_string_buffer(max(8 * nout, 8))
        n = self._dw(0)
        ok = self.k32.DeviceIoControl(self.h, IOCTL_EXEC, ib, len(inp), ob if nout else None,
                                      8 * nout, ctypes.byref(n), None)
        if not ok:
            return None
        return struct.unpack_from("<q", ob.raw, 0)[0] if nout else 0

    def inb(self, port):
        if port not in (EC_DATA, EC_CMD):
            raise ValueError("只允许读 EC 端口")
        v = self._exec("ioctl_pio_read", (port,), 1)
        return None if v is None else v & 0xFF

    def send_read_cmd(self):
        return self._exec("ioctl_pio_write", (EC_CMD, EC_READ_CMD), 0) is not None

    def send_reg_index(self, reg):
        return self._exec("ioctl_pio_write", (EC_DATA, reg & 0xFF), 0) is not None

    def close(self):
        if getattr(self, "h", None):
            self.k32.CloseHandle(self.h)
            self.h = None


class EcMutex:
    """Global\\Access_EC：LHM、HWiNFO 等工具访问 EC 时共用的互斥量。"""

    def __init__(self):
        from ctypes import wintypes
        self.k32 = k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
        k32.OpenMutexW.restype = wintypes.HANDLE
        k32.OpenMutexW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
        k32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        k32.ReleaseMutex.argtypes = (wintypes.HANDLE,)
        self.h = k32.OpenMutexW(0x00100001, False, "Global\\Access_EC") or \
            k32.CreateMutexW(None, False, "Global\\Access_EC")
        self.shared = bool(self.h)

    def acquire(self, ms=1000):
        if not self.h:
            return True
        return self.k32.WaitForSingleObject(self.h, ms) in (0, 0x80)

    def release(self):
        if self.h:
            self.k32.ReleaseMutex(self.h)


class NoMutex:
    shared = False

    def acquire(self, ms=1000):
        return True

    def release(self):
        pass


# ---------------------------------------------------------------- EC 读协议（与平台无关，可用模拟端口测试）
class EcReader:
    def __init__(self, ports, mutex, clock=time.perf_counter, yield_=lambda: time.sleep(0)):
        self.p, self.m, self.clock, self.yield_ = ports, mutex, clock, yield_
        self.ok = self.fail = self.retry = self.busy = 0

    def _wait(self, mask, want_set):
        end = self.clock() + WAIT_MS / 1000
        spins = 0
        while True:
            st = self.p.inb(EC_CMD)
            if st is None:
                return False
            if bool(st & mask) == want_set:
                return True
            if self.clock() > end:
                return False
            spins += 1
            if spins > 100:
                self.yield_()

    def _once(self, reg):
        # 开始前 EC 必须空闲：IBF=0（能收命令）且 OBF=0（没有别人没取走的数据），否则让出，不抢别人的事务
        if not self._wait(ST_IBF | ST_OBF, False):
            self.busy += 1
            return None
        if not self.p.send_read_cmd():
            return None
        if not self._wait(ST_IBF, False):
            return None
        if not self.p.send_reg_index(reg):
            return None
        if not self._wait(ST_OBF, True):
            return None
        return self.p.inb(EC_DATA)

    def read(self, reg):
        for attempt in range(RETRIES):
            if not self.m.acquire(1000):
                self.retry += 1
                continue
            try:
                v = self._once(reg)
            finally:
                self.m.release()
            if v is not None:
                self.ok += 1
                return v
            self.retry += 1
            time.sleep(0.002 * (attempt + 1))
        self.fail += 1
        return None

    def read_all(self):
        return [self.read(r) for r in range(256)]


# ---------------------------------------------------------------- CPU 负载（多线程 SHA-256，哈希运算会释放 GIL，能占满所有核心）
class Burner:
    def __init__(self):
        self.stop = threading.Event()
        self.threads = []

    def start(self, n=None):
        n = n or os.cpu_count() or 4
        data = os.urandom(4 * 2**20)

        def work():
            while not self.stop.is_set():
                hashlib.sha256(data).digest()
        self.stop.clear()
        self.threads = [threading.Thread(target=work, daemon=True) for _ in range(n)]
        for t in self.threads:
            t.start()

    def end(self):
        self.stop.set()
        for t in self.threads:
            t.join(2)
        self.threads = []


# ---------------------------------------------------------------- 分析（探测用）
def pearson(a, b):
    n = len(a)
    if n < 4:
        return 0.0
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va <= 0 or vb <= 0:
        return 0.0
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)


def filled(rows, max_missing=0.2):
    """个别寄存器偶尔读失败（None）：用前后值补齐；失败超过 20% 的寄存器整列作废（None）。"""
    n = len(rows)
    cols = []
    for i in range(256):
        col = [r[i] for r in rows]
        miss = sum(v is None for v in col)
        if n == 0 or miss > max_missing * n:
            cols.append(None)
            continue
        first = next(v for v in col if v is not None)
        out, last = [], first
        for v in col:
            last = v if v is not None else last
            out.append(last)
        cols.append(out)
    return cols


def load_level(phases):
    """负载指示：空闲 0，满载逐步升到 1，冷却逐步回落（模拟风扇的滞后）。"""
    lv, x = [], 0.0
    for p in phases:
        x += ((1.0 if p == "满载" else 0.0) - x) * 0.15
        lv.append(x)
    return lv


def word(cols, i, big):
    a, b = cols[i], cols[i + 1]
    if a is None or b is None:
        return None
    return [(x << 8 | y) if big else (y << 8 | x) for x, y in zip(a, b)]


def fan_candidates(cols):
    """所有可能是 16 位转速 / 周期的寄存器对（大端、小端）。
    过滤掉“只有高字节在变”的组合（那其实是一个 8 位数值被误拼成 16 位）。"""
    out = []
    for i in range(255):
        for big in (True, False):
            s = word(cols, i, big)
            if s is None:
                continue
            lo = cols[i + 1] if big else cols[i]
            hi = cols[i] if big else cols[i + 1]
            if len(set(lo)) < 4 or len(set(lo)) <= len(set(hi)):
                continue
            if max(s) - min(s) < 200:
                continue
            out.append({"reg": i, "endian": "big" if big else "little", "s": s})
    return out


def _smooth(s):
    rng = max(s) - min(s)
    if rng <= 0:
        return 0.0
    d = sorted(abs(b - a) for a, b in zip(s, s[1:]))
    return 1.0 - min(1.0, d[len(d) // 2] / rng * 4)


def detect_fans(cols, phases):
    """不靠参照：按“数值像转速 + 平滑 + 跟负载同步变化”打分，重叠的寄存器只保留得分最高的。"""
    lv = load_level(phases)
    res = []
    for c in fan_candidates(cols):
        s = c["s"]
        r = pearson(s, lv)
        hi, lo = max(s), min(s)
        if 300 <= hi <= 12000 and r > 0:
            kind, plaus = "direct", 1.0
        elif hi >= 200 and lo > 0 and r < 0:
            kind, plaus = "period", 0.6          # 周期值：转速越快数值越小，需要参照才能定系数
        else:
            continue
        hi_byte = cols[c["reg"]] if c["endian"] == "big" else cols[c["reg"] + 1]
        carry = 1.0 if len(set(hi_byte)) > 1 else 0.8      # 高字节也在变（有进位）才像真正的 16 位数
        score = abs(r) * plaus * carry * (0.5 + 0.5 * _smooth(s))
        if score < 0.45:
            continue
        res.append(dict(c, kind=kind, score=score, corr=r, lo=lo, hi=hi))
    res.sort(key=lambda x: -x["score"])
    picked = []
    for c in res:
        if all(abs(c["reg"] - p["reg"]) > 1 for p in picked):
            picked.append(c)
    return picked[:6]


def detect_temps(cols, phases, used):
    """8 位温度：数值 15~115 ℃、满载时升高 5 ℃ 以上、变化平滑。"""
    lv = load_level(phases)
    idle = [i for i, p in enumerate(phases) if p == "空闲"]
    load = [i for i, p in enumerate(phases) if p == "满载"]
    res = []
    if len(idle) < 3 or len(load) < 3:
        return res
    for i in range(256):
        s = cols[i]
        if s is None or i in used or not (15 <= min(s) and max(s) <= 115):
            continue
        rise = max(s[j] for j in load) - statistics.mean(s[j] for j in idle)
        if rise < 5:
            continue
        r = pearson(s, lv)
        if r < 0.4:
            continue
        res.append({"reg": i, "score": r, "idle": statistics.mean(s[j] for j in idle),
                    "peak": max(s[j] for j in load)})
    res.sort(key=lambda x: -x["score"])
    return res[:4]


def rpm_of(fan, raw):
    if fan["kind"] == "period":
        return fan["k"] / raw if raw else 0.0
    return raw * fan.get("k", 1.0)




# ---------------------------------------------------------------- 机型配置文件
PROFILE_FORMAT = "pc-resource-monitor-ec-profile"
PHASES = (("idle", "空闲", 30), ("load", "满载", 70), ("cool", "冷却", 50))


def machine_info():
    """读注册表里的机型 / 主板型号（不需要管理员权限）。"""
    if sys.platform != "win32":
        return {}
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\BIOS")
    except OSError:
        return {}
    out = {}
    for key, name in (("manufacturer", "SystemManufacturer"), ("product", "SystemProductName"),
                      ("board_vendor", "BaseBoardManufacturer"), ("board", "BaseBoardProduct"),
                      ("bios", "BIOSVersion")):
        try:
            out[key] = str(winreg.QueryValueEx(k, name)[0]).strip()
        except OSError:
            out[key] = ""
    return out


def driver_state():
    """PawnIO 驱动是否已安装（查服务注册表，不需要管理员权限）："ok" / "missing" / ""（非 Windows）。"""
    if sys.platform != "win32":
        return ""
    try:
        import winreg
        winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Services\PawnIO").Close()
        return "ok"
    except OSError:
        return "missing"


def same_machine(a, b):
    """主板型号一致即视为同一机型（主板型号为空时比较机型名）。"""
    norm = lambda x: " ".join(str(x or "").split()).lower()
    if norm(a.get("board")) and norm(b.get("board")):
        return norm(a.get("board")) == norm(b.get("board"))
    return bool(norm(a.get("product"))) and norm(a.get("product")) == norm(b.get("product"))


def valid_profile(p):
    """只接受格式正确、寄存器在 0~255 范围内的配置（防止损坏的文件让程序读到奇怪的位置）。"""
    if not isinstance(p, dict) or p.get("format") != PROFILE_FORMAT or not isinstance(p.get("fans"), list):
        return False
    for f in p["fans"]:
        if not isinstance(f, dict) or not isinstance(f.get("reg"), int) or not 0 <= f["reg"] <= 254:
            return False
        if f.get("endian") not in ("big", "little") or f.get("kind") not in ("direct", "period"):
            return False
        if not isinstance(f.get("k"), (int, float)) or f["k"] <= 0:
            return False
    for t in p.get("temps", []) or []:
        if not isinstance(t, dict) or not isinstance(t.get("reg"), int) or not 0 <= t["reg"] <= 255:
            return False
    return bool(p["fans"])


def find_profile(dirs, machine):
    """在配置目录里找和本机主板 / 机型一致的配置；没有机型信息时不匹配。"""
    if not machine or not (machine.get("board") or machine.get("product")):
        return None, None
    for d in dirs:
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            if not n.lower().endswith(".json"):
                continue
            path = os.path.join(d, n)
            try:
                with open(path, encoding="utf-8") as f:
                    p = json.load(f)
            except (OSError, ValueError):
                continue
            if valid_profile(p) and same_machine(p.get("machine") or {}, machine):
                return path, p
    return None, None


def save_profile(d, profile):
    os.makedirs(d, exist_ok=True)
    m = profile.get("machine") or {}
    tag = "_".join((m.get("board") or m.get("product") or "unknown").split())
    tag = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in tag)[:60] or "unknown"
    path = os.path.join(d, f"ec_profile_{tag}.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(profile, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return path


def build_profile(machine, fans, temps):
    return {
        "format": PROFILE_FORMAT, "version": 1, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "machine": machine, "interface": "acpi-ec-62-66", "verified": False,
        "fans": [{"name": f"风扇 {i}", "reg": f["reg"], "size": 2, "endian": f["endian"], "kind": "direct", "k": 1.0}
                 for i, f in enumerate([f for f in fans if f["kind"] == "direct"], 1)],
        "temps": [{"name": "CPU 温度（疑似）" if i == 0 else f"温度 {i + 1}（疑似）", "reg": t["reg"], "size": 1}
                  for i, t in enumerate(temps[:2])],
    }


def analyse_rows(rows, phases):
    """探测结果 -> (风扇列表, 温度列表)。没有参照时，周期值无法定系数，只采用“原值就是 RPM”的风扇。"""
    cols = filled(rows)
    fans = [f for f in detect_fans(cols, phases) if f["kind"] == "direct"]
    fans.sort(key=lambda f: f["reg"])
    used = set()
    for f in fans:
        used |= {f["reg"], f["reg"] + 1}
    return fans, detect_temps(cols, phases, used)


def read_profile(ec, prof):
    """按配置读一次：{"fans": [(名称, RPM 或 None)], "temps": [(名称, ℃ 或 None)]}。"""
    fans = []
    for f in prof.get("fans", []):
        a, b = ec.read(f["reg"]), ec.read(f["reg"] + 1)
        if a is None or b is None:
            fans.append((f["name"], None))
            continue
        raw = (a << 8 | b) if f["endian"] == "big" else (b << 8 | a)
        rpm = rpm_of(f, raw)
        fans.append((f["name"], round(rpm) if 0 <= rpm <= 30000 else None))
    temps = []
    for t in prof.get("temps", []) or []:
        v = ec.read(t["reg"])
        temps.append((t["name"], v if v is not None and v <= 125 else None))
    return {"fans": fans, "temps": temps}


def module_bytes():
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    p = os.path.join(base, "LpcACPIEC.bin")
    with open(p, "rb") as f:
        data = f.read()
    if not 0 < len(data) < 2**20:
        raise ProbeError("LpcACPIEC.bin 文件异常")
    return data


def open_ec():
    ports = PawnIOPorts(module_bytes())
    return ports, EcReader(ports, EcMutex())
