"""后台采集（Beta 6.7.9 网页版）。

逻辑全部沿用 Beta5.75（app.py 中的 refresh / _cpu_data / _core_data / _gpu_data / 磁盘扫描 / 硬盘温度合并 /
LHM、CPU-Z、GPU-Z 启停），只是去掉了 Tk 绘图，把结果整理成 JSON 交给网页界面。
"""
import logging, os, platform, re, threading, time
from collections import Counter
from datetime import datetime

import psutil

from config import UNKNOWN, DISK_EVERY, MAX_ERRORS, APP_VERSION
from hardware import get_hardware_info, get_cpu_model, get_disk_temperatures
from sensors.pdh_sensor import PdhReader
from sensors.lhm_sensor import LhmHttpReader
from process.ec_bridge import EcBridge
from sensors.disk_temp_merge import merge_disk_temps, same_disk
from process.lhm_manager import start_bundled_lhm, stop_bundled_lhm
from process.tool_manager import start_tool, stop_tool
from process.worker_pool import BackgroundWorkerPool
from rust_core_bridge import RustCoreBridge


def _loose_key(name):
    words = re.findall(r"[0-9a-z]+", str(name or "").lower())
    return "".join(w for w in words if w not in ("ssd", "hdd", "nvme", "ata", "scsi", "disk", "device"))


def _core_groups(logical, physical):
    """同 5.75：每个逻辑处理器一个小仪表，返回 [(逻辑处理器编号, 物理核心编号 1 起)]。"""
    per = logical // physical if physical and logical % physical == 0 else 1
    per = per if per in (1, 2, 4) else 1
    return [(i, i // per + 1) for i in range(logical)]


class Collector:
    TOOLS = ("LHM", "CPU-Z", "GPU-Z")

    def __init__(self):
        self.cpu_model = get_cpu_model()
        self.physical = psutil.cpu_count(logical=False) or 1
        self.logical = psutil.cpu_count(logical=True) or 1
        self.core_groups = _core_groups(self.logical, self.physical)
        self._workers = BackgroundWorkerPool(workers=3, queue_size=24)
        self._lock = threading.Lock()
        self._closing = False
        self._tick = 0
        # 硬件静态信息（后台 PowerShell 读取）
        self._hw_loaded = False
        self._mem_model = "读取中…"
        self._mem_modules = "内存条：读取中…"
        self._computer_model = "读取中…"
        self._subtitle = "正在读取电脑型号…"
        self._drive_models = {}
        # 磁盘
        self._disks = {}
        self._disk_scan_lock = threading.Lock()
        self._disk_temps_fallback = None
        self._disk_temp_fallback_busy = False
        self._disk_temps = []
        self._gpu_freq_hi = 4000
        # 外部模块：LHM / CPU-Z / GPU-Z
        self._procs = {k: None for k in self.TOOLS}
        self._busy = {k: False for k in self.TOOLS}
        self._errors = []
        self._paused = False
        self._last_snapshot = None
        # 资源占用自测（仅在可见且需要时扫描 UI 子进程）
        self._proc = psutil.Process(os.getpid())
        self._proc.cpu_percent(None)
        # 6.9.0：Rust Core sidecar 可选；不存在 / 启动失败 / 退出 / 数据过期时回退 psutil（6.9.1 增加自动重启）
        self.rust_core = RustCoreBridge()
        self.rust_core.start()
        self._core_engine = "psutil"
        self._rust_mismatch_logged = False
        self._rust_zero_streak = 0
        self._rust_disabled = False
        self._ui_procs = {}
        self._ui_scan_tick = -99
        # 6.7.9：进程占用前 10（每 2 秒扫描一次，按进程名合并）
        self._top_cache = {}          # pid -> psutil.Process（保留对象，cpu_percent 才能算出两次之间的占用）
        self._top_last = dict(cpu=[], mem=[])

        psutil.cpu_percent(interval=None, percpu=True)   # 预热
        self.pdh = PdhReader()
        self.lhm = LhmHttpReader()
        self.ec = EcBridge()                # 6.8.0：EC 风扇（笔记本 / 迷你主机，按机型配置文件读取）
        self._workers.submit(self.ec.load)
        self._workers.submit(self._load_models)

    # ------------------------------------------------------------ 静态硬件信息
    def _load_models(self):
        try:
            info = get_hardware_info()
        except Exception:
            logging.exception("读取硬件型号失败")
            info = {"memory_model": UNKNOWN, "module_sizes": [], "slots": None, "subtitle": "",
                    "computer_model": UNKNOWN, "drives": {}}
        self._mem_model = info.get("memory_model") or UNKNOWN
        sizes = info.get("module_sizes") or []
        if sizes:
            summary = " + ".join(f"{s}GB*{c}" for s, c in Counter(sizes).items())
            text = f"内存条：{len(sizes)} 条（{summary}）"
            if info.get("slots"):
                text += f" · 主板插槽 {info['slots']} 个"
        else:
            text = "内存条：无法读取"
        self._mem_modules = text
        self._computer_model = info.get("computer_model") or UNKNOWN
        self._subtitle = info.get("subtitle") or self._computer_model
        self._drive_models = info.get("drives") or {}
        self._hw_loaded = True

    # ------------------------------------------------------------ LHM / CPU-Z / GPU-Z 启停（同 5.75）
    def tool_state(self, name):
        if self._busy[name]:
            return "busy"
        p = self._procs[name]
        return "on" if p is not None and p.poll() is None else "off"

    def toggle(self, name):
        if name not in self.TOOLS:
            return
        with self._lock:
            if self._busy[name] or self._closing:
                return
            self._busy[name] = True
            proc, self._procs[name] = self._procs[name], None

        def work():
            try:
                if proc is not None and proc.poll() is None:
                    (stop_bundled_lhm if name == "LHM" else stop_tool)(proc)
                else:
                    new = start_bundled_lhm() if name == "LHM" else start_tool(name)
                    if new is None and name == "LHM":
                        raise RuntimeError("LHM 未能启动（可能取消了管理员授权）")
                    with self._lock:
                        if self._closing:
                            (stop_bundled_lhm if name == "LHM" else stop_tool)(new)
                        else:
                            self._procs[name] = new
            except Exception as exc:
                logging.exception("切换 %s 失败", name)
                self._errors.append(f"{name} 启动失败：{exc}")
                if len(self._errors) > MAX_ERRORS:
                    self._errors = self._errors[-MAX_ERRORS:]
            finally:
                self._busy[name] = False
        if not self._workers.submit(work):
            # 队列已满/线程池已关闭：恢复状态，避免按钮永久显示“处理中”。
            with self._lock:
                if proc is not None and proc.poll() is None and not self._closing:
                    self._procs[name] = proc
                self._busy[name] = False
            self._errors.append(f"{name} 任务未能提交：后台任务队列已满或正在关闭")
            if len(self._errors) > MAX_ERRORS:
                self._errors = self._errors[-MAX_ERRORS:]

    # ------------------------------------------------------------ 磁盘（每 DISK_EVERY 秒后台扫描）
    def _request_disk_scan(self):
        if not self._disk_scan_lock.acquire(blocking=False):
            return
        if not self._workers.submit(self._disk_scan_worker):
            self._disk_scan_lock.release()

    def _disk_scan_worker(self):
        try:
            current = {}
            for part in psutil.disk_partitions(all=False):
                if "cdrom" in part.opts or not part.fstype:
                    continue
                try:
                    current[part.mountpoint] = psutil.disk_usage(part.mountpoint)
                except OSError:
                    continue
            self._disks = current
        finally:
            self._disk_scan_lock.release()

    def _refresh_disk_temps(self, snap):
        lhm = list(snap.get("disk_temps") or []) if snap else None
        temps, need_fallback = merge_disk_temps(lhm or None, self._disk_temps_fallback)
        if ((self._tick == 1 or (need_fallback and self._tick % 10 == 0))
                and not self._disk_temp_fallback_busy):
            self._disk_temp_fallback_busy = True
            if not self._workers.submit(self._disk_temp_fallback_worker):
                self._disk_temp_fallback_busy = False
        self._disk_temps = temps

    def _disk_temp_fallback_worker(self):
        try:
            temps = get_disk_temperatures()
        except Exception:
            logging.exception("读取硬盘温度失败")
            temps = []
        self._disk_temps_fallback = temps
        self._disk_temp_fallback_busy = False

    def _disk_for_mount(self, mount):
        letter = mount.rstrip("\\/").rstrip(":")[-1:].upper() if mount else ""
        model = self._drive_models.get(letter, "")
        temps = self._disk_temps or []
        match = None
        if model:
            match = next((x for x in temps if same_disk(x[0], model)), None)
            if match is None:
                loose = _loose_key(model)
                match = next((x for x in temps if loose and _loose_key(x[0]) == loose), None)
        elif len(temps) == 1 and len(set(self._drive_models.values()) or {1}) <= 1:
            match = temps[0]
            model = temps[0][0]
        if match is None:
            return model, None, ""
        return model or match[0], match[1], match[2]

    def _disk_data(self):
        out = []
        for mount in sorted(self._disks):
            u = self._disks[mount]
            model, temp, src = self._disk_for_mount(mount)
            letter = mount.rstrip("\\/")
            out.append(dict(mount=mount, title=f"磁盘 ({letter or mount})",
                            model=model or ("读取中…" if not self._hw_loaded else "未识别硬盘型号"),
                            temp=None if temp is None else round(temp), temp_src=src,
                            percent=round(u.percent, 1), used=u.used, free=u.free, total=u.total))
        return out

    # ------------------------------------------------------------ 资源占用自测
    def _usage(self):
        # 暂停时不扫描子进程，降低空闲开销
        if not self._paused and self._tick - self._ui_scan_tick >= 5:
            self._ui_scan_tick = self._tick
            try:
                kids = self._proc.children(recursive=True)
            except psutil.Error:
                kids = []
            for k in kids:
                if k.pid not in self._ui_procs:
                    try:
                        if "webview" in k.name().lower() or "edge" in k.name().lower():
                            k.cpu_percent(None)
                            self._ui_procs[k.pid] = k
                    except psutil.Error:
                        pass
        cpu = mem = 0.0
        for pid, p in list(self._ui_procs.items()):
            try:
                cpu += p.cpu_percent(None)
                mem += p.memory_info().rss
            except psutil.Error:
                self._ui_procs.pop(pid, None)
        n = self.logical
        try:
            own_cpu = self._proc.cpu_percent(None) / n
            own_mem = self._proc.memory_info().rss
        except psutil.Error:
            own_cpu, own_mem = 0.0, 0
        return dict(py_cpu=round(own_cpu, 1), py_mem=round(own_mem / 2**20),
                    ui_cpu=round(cpu / n, 1), ui_mem=round(mem / 2**20), ui_procs=len(self._ui_procs))

    # ------------------------------------------------------------ 6.7.9：进程占用前 10
    def _top_procs(self):
        if self._tick % 2 and self._top_last["cpu"]:
            return self._top_last
        seen, groups = set(), {}
        total = psutil.virtual_memory().total or 1
        for p in psutil.process_iter(["name"]):
            pid = p.pid
            if pid == 0:                         # System Idle Process 不算
                continue
            seen.add(pid)
            proc = self._top_cache.get(pid)
            if proc is None:
                self._top_cache[pid] = proc = p
                try:
                    proc.cpu_percent(None)       # 第一次调用只是建立基准
                except psutil.Error:
                    pass
                cpu = 0.0
            else:
                try:
                    cpu = proc.cpu_percent(None) / self.logical
                except psutil.Error:
                    continue
            try:
                rss = proc.memory_info().rss
            except psutil.Error:
                rss = 0
            name = (p.info.get("name") or f"PID {pid}")
            g = groups.setdefault(name.lower(), [name, 0.0, 0, 0])
            g[1] += cpu; g[2] += rss; g[3] += 1
        for pid in list(self._top_cache):
            if pid not in seen:
                self._top_cache.pop(pid, None)
        items = list(groups.values())
        cpu = sorted(items, key=lambda g: g[1], reverse=True)[:10]
        mem = sorted(items, key=lambda g: g[2], reverse=True)[:10]
        self._top_last = dict(
            cpu=[[n, round(c, 1), cnt] for n, c, _, cnt in cpu],
            mem=[[n, r, round(r * 100.0 / total, 1), cnt] for n, _, r, cnt in mem])
        return self._top_last

    def _rust_cpu_suspect(self, rust_snap):
        """6.9.1：Windows 性能计数器损坏 / 被禁用时 sysinfo 的 CPU 读数一直是 0。
        Rust 连续 5 秒所有核心都是 0 时用 psutil 复核 3 秒：psutil 明显有负载就停用 Rust（本次运行改用 psutil）。"""
        if self._rust_disabled:
            return True
        if any(c > 0 for c in rust_snap.get("cpu_per_core") or []):
            self._rust_zero_streak = 0
            return False
        self._rust_zero_streak += 1
        if self._rust_zero_streak == 5:
            psutil.cpu_percent(interval=None)          # 复核起点
        elif self._rust_zero_streak == 8:
            check = psutil.cpu_percent(interval=None)
            if check >= 3.0:
                self._rust_disabled = True
                try:
                    self.rust_core.stop()
                except Exception:
                    logging.exception("停止 Rust Core 失败")
                self.rust_core.state = "CPU 读数异常（一直为 0），已改用 psutil"
                logging.warning("Rust Core CPU 读数一直为 0，而 psutil 为 %.1f%%，改用 psutil", check)
                psutil.cpu_percent(interval=None, percpu=True)
                return True
            self._rust_zero_streak = 0
        return False

    def _safe_top(self):
        try:
            return self._top_procs()
        except Exception as exc:          # 进程扫描失败不影响其他数据
            self._errors.append(f"进程列表读取失败：{exc}")
            return self._top_last

    # ------------------------------------------------------------ 每秒一次
    def sample(self):
        self._tick += 1
        # 暂停时返回上一帧快照（附带暂停标记），避免重型 PDH / 磁盘 / 子进程扫描
        if self._paused and self._last_snapshot is not None:
            snap = dict(self._last_snapshot)
            snap["paused"] = True
            snap["t"] = time.time()
            return snap

        rust_snap = self.rust_core.snapshot()
        # 6.9.1：核心数和 psutil 统计的逻辑处理器数不一致时（如超过 64 线程的处理器组）不用 Rust 数据，
        # 否则核心详情会错位或缺数据
        if rust_snap and len(rust_snap.get("cpu_per_core") or []) != self.logical:
            if not self._rust_mismatch_logged:
                logging.warning("Rust Core 核心数 %d 与系统逻辑处理器数 %s 不一致，改用 psutil",
                                len(rust_snap.get("cpu_per_core") or []), self.logical)
                self._rust_mismatch_logged = True
            rust_snap = None
        if rust_snap and self._rust_cpu_suspect(rust_snap):
            rust_snap = None
        if rust_snap:
            per_core = rust_snap.get("cpu_per_core") or []
            load = float(rust_snap.get("cpu_load", 0.0))
            self._core_engine = "Rust Core"
        else:
            self._core_engine = "psutil"
            per_core = psutil.cpu_percent(interval=None, percpu=True)
            load = sum(per_core) / len(per_core) if per_core else 0.0
        snap = self.lhm.get_snapshot() if self.lhm else None
        connected = bool(snap and snap.get("connected"))

        # ---- CPU（同 5.75 _cpu_data）
        self.pdh.collect()
        mhz, f_src = self.pdh.frequency_mhz(), "Windows 性能计数器（实时）"
        if mhz is None:
            try:
                f = psutil.cpu_freq()
                mhz, f_src = (f.current, "psutil（基准值）") if f and f.current else (None, "")
            except (OSError, RuntimeError, NotImplementedError, AttributeError):
                mhz, f_src = None, ""
        temp = snap.get("temp") if snap else None
        temp_src = "LHM 传感器" if temp is not None else ""
        if temp is None:
            temp = self.pdh.temperature()
            temp_src = "ACPI 温度区" if temp is not None else ""
        mv = snap.get("mv") if snap else None
        if mv is not None:
            mv_status = "LHM " + (snap.get("voltage_source") or "CPU Core")
        elif not self._hw_loaded:
            mv_status = "读取中…"
        elif connected:
            mv_status = "LHM 未提供 CPU Core/VID"
        else:
            mv_status = "LHM HTTP 未连接（点击“启用LHM”）"
        power = snap.get("cpu_power") if snap else None
        if power is not None:
            power_src = "LHM CPU Package"
        elif connected:
            power_src = "LHM 未提供 CPU 封装功耗"
        else:
            power_src = "LHM HTTP 未连接（点击“启用LHM”）"
        core_temps = (snap.get("cpu_core_temps") or {}) if snap else {}
        cores = []
        for i, phys in self.core_groups:
            t = core_temps.get(phys)
            cores.append([round(per_core[i] if i < len(per_core) else 0.0, 1),
                          None if t is None else round(t), phys])

        # ---- GPU（同 5.75 _gpu_data）
        gpu = dict(connected=connected)
        if connected:
            gmhz = snap.get("gpu_mhz")
            if gmhz is not None and gmhz > 0:
                need = int(gmhz * 1.2)
                if need > self._gpu_freq_hi:
                    self._gpu_freq_hi = min(8000, max(4000, need))
            gpu.update(name=snap.get("gpu_name") or "", load=snap.get("gpu_load"), vram=snap.get("gpu_vram_pct"),
                       frequency=gmhz, temperature=snap.get("gpu_temp"), voltage=snap.get("gpu_mv"),
                       freq_hi=self._gpu_freq_hi)

        # ---- 风扇 / 水泵（6.7.9，LHM 的 Fan 传感器）
        fans = dict(connected=connected)
        if connected:
            fans.update(cpu=snap.get("fan_cpu"), cpu_name=snap.get("fan_cpu_name") or "",
                        cpu_guess=bool(snap.get("fan_cpu_guess")),
                        pump=snap.get("fan_pump"), pump_name=snap.get("fan_pump_name") or "",
                        gpu=snap.get("fan_gpu"), gpu_n=snap.get("fan_gpu_n") or 0)
            for k in ("cpu", "pump", "gpu"):
                if fans[k] is not None:
                    fans[k] = round(fans[k])
        # 6.8.0：LHM 没给出的 CPU 风扇，用 EC（机型配置文件）补上
        src = {k: "LHM" for k in ("cpu", "pump", "gpu") if fans.get(k) is not None}
        try:
            self.ec.tick(fans.get("cpu") is not None)
            ec_vals, ec_info, probe = self.ec.snapshot()
        except Exception:
            logging.exception("EC 风扇读取出错")
            ec_vals, ec_info, probe = None, {}, {"state": "idle"}
        if ec_vals and fans.get("cpu") is None:
            got = [(n, v) for n, v in ec_vals["fans"] if v is not None]
            if got:
                fans["connected"] = True
                fans["cpu_name"], fans["cpu"] = got[0]
                fans["cpu_guess"] = False
                src["cpu"] = "EC"
                if len(got) > 1:
                    fans["cpu2_name"], fans["cpu2"] = got[1]
                    src["cpu2"] = "EC"
        fans["src"] = src
        fans["ec"] = ec_info
        fans["probe"] = probe
        gpu["fan"] = fans.get("gpu")

        # ---- 磁盘
        self._refresh_disk_temps(snap)
        if self._tick == 1 or self._tick % DISK_EVERY == 0:
            self._request_disk_scan()

        if rust_snap:
            mem = type("RustMemorySnapshot", (), {
                "percent": rust_snap.get("mem_percent", 0.0),
                "used": rust_snap.get("mem_used", 0),
                "available": rust_snap.get("mem_available", 0),
                "total": rust_snap.get("mem_total", 0),
            })()
        else:
            mem = psutil.virtual_memory()
        errors, self._errors = self._errors[:MAX_ERRORS], []
        result = dict(
            t=time.time(),
            paused=False,
            version=APP_VERSION,
            core_engine=dict(active=self._core_engine, state=self.rust_core.state),   # 6.9.1：当前 CPU/内存数据来源
            subtitle=self._subtitle, computer_model=self._computer_model,
            os=f"{platform.system()} {platform.release()} ({platform.version()})",
            updated=(f"CPU/GPU/内存每秒刷新 · 硬盘每 {DISK_EVERY} 秒刷新 · 最近更新 "
                     + datetime.now().strftime("%H:%M:%S")),
            tools={k: self.tool_state(k) for k in self.TOOLS}, lhm_connected=connected, errors=errors,
            cpu=dict(model=self.cpu_model, load=round(load, 1), temp=None if temp is None else round(temp),
                     temp_src=temp_src or "无法读取", mhz=None if mhz is None else round(mhz), f_src=f_src or "无法读取",
                     volt=None if mv is None else round(mv / 1000, 3), mv_status=mv_status,
                     power=None if power is None else round(power, 1), power_src=power_src,
                     physical=self.physical, logical=self.logical, cores=cores),
            gpu=gpu,
            mem=dict(percent=round(mem.percent, 1), used=mem.used, available=mem.available,
                     total=mem.total, modules=self._mem_modules, model=self._mem_model),
            fans=fans,
            procs=self._safe_top(),
            disks=self._disk_data(),
            perf=self._usage(),
        )
        self._last_snapshot = result
        return result

    def set_paused(self, paused):
        """窗口隐藏 / 无前端请求时由采集泵调用：暂停 LHM 轮询并跳过重型任务。"""
        paused = bool(paused)
        self._paused = paused
        try:
            self.lhm.set_paused(paused)
        except Exception:
            pass

    def close(self):
        """统一关闭路径：停 worker → 停 LHM 读线程 → 关 PDH → 结束外部工具。"""
        with self._lock:
            self._closing = True
            procs = dict(self._procs)
            self._procs = {k: None for k in self.TOOLS}
        for step, label in (
            (self._workers.shutdown, "worker pool"),
            (self.rust_core.stop, "Rust Core"),
            (lambda: self.lhm.stop(timeout=3.5), "LHM reader"),
            (self.pdh.close, "PDH"),
            (self.ec.stop, "EC helper"),
        ):
            try:
                step()
            except Exception:
                logging.exception("关闭时清理失败：%s", label)
        for name, p in procs.items():
            if p is None:
                continue
            try:
                (stop_bundled_lhm if name == "LHM" else stop_tool)(p)
            except Exception:
                logging.exception("关闭 %s 失败", name)
