import json, math, re, threading, time
from config import LHM_URL

# 各核心温度传感器名称，如 "CPU Core #1"、"Core #3"（不含 "Distance to TjMax"）
_CORE_TEMP_RE = re.compile(r"core #(\d+)")


class LhmHttpReader:
    """从 LibreHardwareMonitor 的本机 HTTP JSON 接口读取 CPU / GPU 传感器。

    优化点：
    1. 首次成功解析后缓存感兴趣传感器的 Children 索引路径，后续轮询
       直接按路径取值，避免每秒完整字符串匹配与全树搜索。
    2. 所有对外可见状态通过 _snapshot 字典在锁保护下发布，主线程
       用 get_snapshot() 拿到一致副本，不再直接读可变属性。
    """

    URL = LHM_URL

    def __init__(self):
        self._stop = threading.Event()
        self._paused = threading.Event()
        self._lock = threading.Lock()
        # 对外只通过 snapshot 读取
        self._snapshot = self._empty_snapshot()
        # 路径缓存：key -> list[int]（从根到目标节点的 Children 索引序列）
        self._paths = {}
        self._path_meta = {}
        self._paths_valid = False
        self._last_discovery = 0.0
        self._initial_discovery_done = False
        self._startup_rescans_remaining = 0
        self._discovery_interval = 60.0
        self._last_success = 0.0
        self._failure_count = 0
        self._thread = threading.Thread(target=self._poll, daemon=True, name="LHM-poll")
        self._thread.start()

    @staticmethod
    def _empty_snapshot():
        return {
            "connected": False,
            "temp": None,
            "mv": None,
            "voltage_source": "",
            "gpu_name": "",
            "gpu_mhz": None,
            "gpu_load": None,
            "gpu_vram_pct": None,
            "gpu_temp": None,
            "gpu_mv": None,
            "disk_temp": None,
            "disk_temp_name": "",
            "disk_temps": [],
            "cpu_power": None,
            "cpu_core_temps": {},
            **LhmHttpReader._empty_fans(),
        }

    @staticmethod
    def _empty_fans():
        # 6.7.9：风扇 / 水泵转速（RPM）。*_name 是 LHM 里的传感器名称，便于核对是哪一路风扇
        return {"fan_cpu": None, "fan_cpu_name": "", "fan_cpu_guess": False,
                "fan_pump": None, "fan_pump_name": "",
                "fan_gpu": None, "fan_gpu_n": 0}

    @staticmethod
    def _classify_fans(fans):
        """fans: [(路径, 名称, 是否显卡, 转速)] -> {缓存键: 路径}。
        显卡风扇全部保留（取最高转速显示）；主板风扇按名称找 CPU 风扇和水泵：
        名称含 pump / aio 的是水泵，含 cpu 的是 CPU 风扇；主板没给出名称（只有 Fan #1、Fan #2 …）时，
        用第一路有转速的风扇当 CPU 风扇（主板 CPU_FAN 接口通常是第一路），并标记为推测。"""
        keys, gi = {}, 0
        board = []
        for path, name, gpu, rpm in fans:
            if gpu:
                keys[f"fan_gpu_{gi}"] = path; gi += 1
            else:
                board.append((path, (name or "").lower(), rpm))
        for path, low, _ in board:
            if "fan_pump" not in keys and any(x in low for x in ("pump", "aio")):
                keys["fan_pump"] = path
        for path, low, _ in board:
            if "fan_cpu" not in keys and "cpu" in low and "pump" not in low:
                keys["fan_cpu"] = path
        if "fan_cpu" not in keys:
            for path, low, rpm in board:
                if path != keys.get("fan_pump") and rpm and rpm > 0:
                    keys["fan_cpu_guess"] = path
                    break
        return keys

    def _read_fans(self, tree):
        out = self._empty_fans()
        gpu = []
        for key, path in self._paths.items():
            if not key.startswith("fan_"):
                continue
            node = self._follow_path(tree, path)
            if node is None:
                continue
            val = self._number(node.get("RawValue", node.get("Value")))
            if val is None:
                continue
            name = node.get("Text", "") or ""
            if key.startswith("fan_gpu_"):
                gpu.append(val)
            elif key == "fan_pump":
                out["fan_pump"], out["fan_pump_name"] = val, name
            elif key in ("fan_cpu", "fan_cpu_guess"):
                out["fan_cpu"], out["fan_cpu_name"] = val, name
                out["fan_cpu_guess"] = key == "fan_cpu_guess"
        if gpu:
            out["fan_gpu"], out["fan_gpu_n"] = max(gpu), len(gpu)
        return out

    def get_snapshot(self):
        """主线程安全读取：返回当前完整状态的浅拷贝。"""
        with self._lock:
            return self._snapshot.copy()

    # 兼容旧代码的属性访问（仍建议改用 get_snapshot）
    @property
    def connected(self):
        return self.get_snapshot()["connected"]

    @property
    def temp(self):
        return self.get_snapshot()["temp"]

    @property
    def mv(self):
        return self.get_snapshot()["mv"]

    @property
    def voltage_source(self):
        return self.get_snapshot()["voltage_source"]

    @property
    def gpu_name(self):
        return self.get_snapshot()["gpu_name"]

    @property
    def gpu_mhz(self):
        return self.get_snapshot()["gpu_mhz"]

    @property
    def gpu_load(self):
        return self.get_snapshot()["gpu_load"]

    @property
    def gpu_vram_pct(self):
        return self.get_snapshot()["gpu_vram_pct"]

    @property
    def gpu_temp(self):
        return self.get_snapshot()["gpu_temp"]

    @property
    def gpu_mv(self):
        return self.get_snapshot()["gpu_mv"]

    @staticmethod
    def _number(value):
        try:
            if isinstance(value, str):
                match = re.match(
                    r"\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)", value
                )
                if not match:
                    return None
                value = match.group(1)
            number = float(value)
            return number if math.isfinite(number) else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _memory_mb(node, number_fn):
        value = str(node.get("Value", "")).lower()
        shown = number_fn(value)
        raw = shown if shown is not None else number_fn(node.get("RawValue"))
        if raw is None:
            return None
        if "gb" in value:
            return raw * 1024
        if "kb" in value:
            return raw / 1024
        if "byte" in value or value.strip().endswith(" b"):
            return raw / (1024 * 1024)
        return raw  # LHM GPU memory SmallData values are reported in MB.

    def _follow_path(self, tree, path):
        """按索引路径走到节点；任一环节失败返回 None。"""
        node = tree
        for idx in path:
            children = node.get("Children") if isinstance(node, dict) else None
            if not children or idx >= len(children):
                return None
            node = children[idx]
        return node if isinstance(node, dict) else None

    def _try_read_by_paths(self, tree):
        """用缓存路径快速取值。任一关键路径失效则返回 None，触发重新发现。"""
        if not self._paths_valid or not self._paths:
            return None

        # 只要有任意已缓存路径走不通，就认为结构变了
        for key, path in self._paths.items():
            node = self._follow_path(tree, path)
            if node is None:
                return None
            # 索引路径仍存在并不代表它仍指向同一个传感器；核对节点身份，
            # 避免 LHM 重排 Children 后静默读取到其他项目的数据。
            expected = self._path_meta.get(key)
            if expected is not None and self._node_identity(node) != expected:
                return None

        def node_and_val(key):
            path = self._paths.get(key)
            if path is None:
                return None, None
            node = self._follow_path(tree, path)
            if node is None:
                return None, None
            return node, self._number(node.get("RawValue", node.get("Value")))

        result = {
            "temp": None,
            "mv": None,
            "voltage_source": "",
            "gpu_name": "",
            "gpu_mhz": None,
            "gpu_load": None,
            "gpu_vram_pct": None,
            "gpu_temp": None,
            "gpu_mv": None,
            "disk_temp": None,
            "disk_temp_name": "",
            "disk_temps": [],
            "cpu_power": None,
            "cpu_core_temps": {},
        }

        # Beta5.70 银河版：CPU 封装功耗与各核心温度
        _, power_val = node_and_val("cpu_power")
        if power_val is not None:
            result["cpu_power"] = power_val
        for key, path in self._paths.items():
            if key.startswith("cpu_core_temp_"):
                node = self._follow_path(tree, path)
                value = self._number(node.get("RawValue", node.get("Value"))) if node else None
                if value is not None:
                    result["cpu_core_temps"][int(key.rsplit("_", 1)[1])] = value

        # CPU 温度：优先 package/tctl/tdie，否则取 best
        _, pref_val = node_and_val("cpu_temp_preferred")
        _, best_val = node_and_val("cpu_temp_best")
        if pref_val is not None:
            result["temp"] = pref_val
        elif best_val is not None:
            result["temp"] = best_val

        _, volt_val = node_and_val("cpu_voltage")
        if volt_val is not None:
            result["mv"] = volt_val * 1000
            result["voltage_source"] = "CPU Core"

        name_path = self._paths.get("gpu_name")
        if name_path is not None:
            name_node = self._follow_path(tree, name_path)
            if name_node is not None:
                result["gpu_name"] = name_node.get("Text", "") or ""

        _, clock_val = node_and_val("gpu_clock")
        if clock_val is not None:
            result["gpu_mhz"] = clock_val

        _, load_val = node_and_val("gpu_load")
        if load_val is not None:
            result["gpu_load"] = max(0.0, min(100.0, load_val))

        mem_load_node, mem_load_val = node_and_val("gpu_memory_load")
        mem_used_node, _ = node_and_val("gpu_memory_used")
        mem_total_node, _ = node_and_val("gpu_memory_total")
        if mem_load_val is not None:
            result["gpu_vram_pct"] = max(0.0, min(100.0, mem_load_val))
        elif mem_used_node is not None and mem_total_node is not None:
            used_mb = self._memory_mb(mem_used_node, self._number)
            total_mb = self._memory_mb(mem_total_node, self._number)
            if used_mb is not None and total_mb:
                result["gpu_vram_pct"] = max(
                    0.0, min(100.0, used_mb * 100.0 / total_mb)
                )

        _, gtemp_val = node_and_val("gpu_temp")
        if gtemp_val is not None:
            result["gpu_temp"] = gtemp_val

        _, gvolt_val = node_and_val("gpu_voltage")
        if gvolt_val is not None:
            result["gpu_mv"] = gvolt_val * 1000

        disk_temps = []
        for key, path in self._paths.items():
            if not key.startswith("disk_temp_"):
                continue
            node = self._follow_path(tree, path)
            if node is None:
                continue
            value = self._number(node.get("RawValue", node.get("Value")))
            if value is not None:
                disk_temps.append((value, key.split("_", 3)[3]))
        if disk_temps:
            result["disk_temp"], result["disk_temp_name"] = max(disk_temps, key=lambda x: x[0])
        result["disk_temps"] = self._group_disk_temps(disk_temps)
        result.update(self._read_fans(tree))

        return result

    @staticmethod
    def _group_disk_temps(disk_temps):
        """[(温度, 硬盘名), ...] -> [(硬盘名, 该硬盘最高温度), ...]，按首次出现顺序。
        发现阶段已只保留 Composite Temperature；同名硬盘仍有多个值时取最高值。"""
        grouped = {}
        for value, name in disk_temps:
            if name not in grouped or value > grouped[name]:
                grouped[name] = value
        return list(grouped.items())

    @staticmethod
    def _node_identity(node):
        return (node.get("Type"), node.get("Text"), node.get("HardwareId"))

    def _discover(self, tree):
        """全树遍历，同时收集数值与带身份校验的路径缓存。"""
        best_temp = None
        preferred_temp = None
        best_voltage = None
        gpu_name = ""
        gpu_clock = None
        gpu_load = None
        gpu_memory_load = None
        gpu_memory_used = None
        gpu_memory_total = None
        gpu_temperature = None
        gpu_voltage = None
        disk_temps = []
        cpu_power = None
        path_cpu_power = None
        core_temps = {}        # 核心编号(1 起) -> (值, 路径)
        fans = []              # 6.7.9：[(路径, 名称, 是否显卡, 转速)]

        path_best_temp = None
        path_preferred_temp = None
        path_voltage = None
        path_gpu_name = None
        path_gpu_clock = None
        path_gpu_load = None
        path_gpu_memory_load = None
        path_gpu_memory_used = None
        path_gpu_memory_total = None
        path_gpu_temp = None
        path_gpu_voltage = None
        path_disk_temps = []

        def visit(node, path, cpu_context=False, gpu_context=False, disk_context=False,
                  disk_hw=""):
            nonlocal best_temp, preferred_temp, best_voltage
            nonlocal gpu_name, gpu_clock, gpu_load, gpu_memory_load
            nonlocal gpu_memory_used, gpu_memory_total
            nonlocal gpu_temperature, gpu_voltage, disk_temps, path_disk_temps
            nonlocal path_best_temp, path_preferred_temp, path_voltage
            nonlocal path_gpu_name, path_gpu_clock, path_gpu_load
            nonlocal path_gpu_memory_load, path_gpu_memory_used, path_gpu_memory_total
            nonlocal path_gpu_temp, path_gpu_voltage
            nonlocal cpu_power, path_cpu_power

            if not isinstance(node, dict):
                return
            name = node.get("Text", "")
            hardware_id = node.get("HardwareId", "")
            name_lower = name.lower() if isinstance(name, str) else ""
            id_lower = hardware_id.lower() if isinstance(hardware_id, str) else ""
            gpu_here = gpu_context or "/gpu-" in id_lower or id_lower.startswith("gpu-")
            if gpu_here and not gpu_name and name:
                gpu_name = name
                path_gpu_name = tuple(path)
            cpu_here = cpu_context or (
                not gpu_here
                and any(x in name_lower or x in id_lower for x in ("cpu", "intel", "amd"))
            )
            disk_here = disk_context or (
                not gpu_here and not cpu_here and any(
                    x in name_lower or x in id_lower
                    for x in ("hdd", "ssd", "nvme", "storage", "disk", "s.m.a.r.t", "sata", "ata", "scsi", "raid", "drive", "harddisk")
                )
            )
            kind = node.get("Type")
            # 第一次判定为硬盘的节点就是硬盘硬件节点，记下它的名称（如 "Samsung SSD 980"）
            if disk_here and not disk_context and name:
                disk_hw = name
            if kind == "Fan":
                fans.append((tuple(path), name, gpu_here, self._number(node.get("RawValue", node.get("Value")))))
            if kind == "Power" and cpu_here and not gpu_here and "package" in name_lower:
                raw_p = self._number(node.get("RawValue", node.get("Value")))
                if raw_p is not None and cpu_power is None:
                    cpu_power = raw_p
                    path_cpu_power = tuple(path)
            if kind == "Temperature" and cpu_here and not gpu_here:
                m = _CORE_TEMP_RE.search(name_lower)
                if m and "distance" not in name_lower and "tjmax" not in name_lower:
                    raw_c = self._number(node.get("RawValue", node.get("Value")))
                    idx = int(m.group(1))
                    if raw_c is not None and idx not in core_temps:
                        core_temps[idx] = (raw_c, tuple(path))
            if kind == "Temperature" and cpu_here:
                raw = self._number(node.get("RawValue", node.get("Value")))
                if raw is not None:
                    if best_temp is None or raw > best_temp:
                        best_temp = raw
                        path_best_temp = tuple(path)
                    if preferred_temp is None and any(
                        x in name_lower for x in ("package", "tctl", "tdie")
                    ):
                        preferred_temp = raw
                        path_preferred_temp = tuple(path)
            elif (
                kind == "Voltage"
                and cpu_here
                and name_lower.strip() == "cpu core"
            ):
                raw = self._number(node.get("RawValue", node.get("Value")))
                if raw is not None and best_voltage is None:
                    best_voltage = raw
                    path_voltage = tuple(path)
            if disk_here and kind == "Temperature":
                raw_disk = self._number(node.get("RawValue", node.get("Value")))
                if raw_disk is not None:
                    disk_name = disk_hw or name or "硬盘温度"
                    composite = "composite" in name_lower
                    disk_temps.append((raw_disk, disk_name, composite))
                    path_disk_temps.append((tuple(path), disk_name, composite))
            if gpu_here:
                raw = self._number(node.get("RawValue", node.get("Value")))
                sensor_name = name_lower.strip()
                if kind == "Temperature" and raw is not None:
                    if gpu_temperature is None or raw > gpu_temperature:
                        gpu_temperature = raw
                        path_gpu_temp = tuple(path)
                elif kind == "Voltage" and raw is not None and (
                    "core" in sensor_name or "gpu" in sensor_name
                ):
                    if gpu_voltage is None or raw > gpu_voltage:
                        gpu_voltage = raw
                        path_gpu_voltage = tuple(path)
                if kind == "Clock" and raw is not None and any(
                    key in sensor_name
                    for key in ("gpu core", "core clock", "gpu clock")
                ):
                    if gpu_clock is None or raw > gpu_clock:
                        gpu_clock = raw
                        path_gpu_clock = tuple(path)
                elif kind == "Load" and raw is not None:
                    if any(
                        key in sensor_name
                        for key in ("gpu core", "gpu usage", "gpu load", "d3d 3d")
                    ):
                        if gpu_load is None or raw > gpu_load:
                            gpu_load = raw
                            path_gpu_load = tuple(path)
                    elif "memory" in sensor_name and "controller" not in sensor_name:
                        if gpu_memory_load is None or raw > gpu_memory_load:
                            gpu_memory_load = raw
                            path_gpu_memory_load = tuple(path)
                if "memory" in sensor_name and raw is not None:
                    if "total" in sensor_name:
                        gpu_memory_total = self._memory_mb(node, self._number)
                        path_gpu_memory_total = tuple(path)
                    elif "used" in sensor_name or "dedicated" in sensor_name:
                        gpu_memory_used = self._memory_mb(node, self._number)
                        path_gpu_memory_used = tuple(path)
            children = node.get("Children") or ()
            for i, child in enumerate(children):
                visit(child, path + (i,), cpu_here, gpu_here, disk_here, disk_hw)

        visit(tree, ())

        # 硬盘温度只用 LHM 的 Composite Temperature（NVMe 综合温度）；
        # 某块硬盘没有 Composite 传感器（如 SATA 硬盘只有 Temperature）时才用它的其他温度传感器。
        has_composite = {n for _, n, c in disk_temps if c}
        disk_temps = [(v, n) for v, n, c in disk_temps if c or n not in has_composite]
        path_disk_temps = [(p, n) for p, n, c in path_disk_temps if c or n not in has_composite]

        paths = {}
        if path_preferred_temp is not None:
            paths["cpu_temp_preferred"] = path_preferred_temp
        if path_best_temp is not None:
            paths["cpu_temp_best"] = path_best_temp
        if path_voltage is not None:
            paths["cpu_voltage"] = path_voltage
        if path_gpu_name is not None:
            paths["gpu_name"] = path_gpu_name
        if path_gpu_clock is not None:
            paths["gpu_clock"] = path_gpu_clock
        if path_gpu_load is not None:
            paths["gpu_load"] = path_gpu_load
        if path_gpu_memory_load is not None:
            paths["gpu_memory_load"] = path_gpu_memory_load
        if path_gpu_memory_used is not None:
            paths["gpu_memory_used"] = path_gpu_memory_used
        if path_gpu_memory_total is not None:
            paths["gpu_memory_total"] = path_gpu_memory_total
        if path_gpu_temp is not None:
            paths["gpu_temp"] = path_gpu_temp
        if path_gpu_voltage is not None:
            paths["gpu_voltage"] = path_gpu_voltage
        if path_cpu_power is not None:
            paths["cpu_power"] = path_cpu_power
        for idx, (_, cpath) in core_temps.items():
            paths[f"cpu_core_temp_{idx}"] = cpath
        for i, (path, disk_name) in enumerate(path_disk_temps):
            paths[f"disk_temp_{i}_{disk_name}"] = path

        paths.update(self._classify_fans(fans))

        self._paths = paths
        self._path_meta = {}
        for key, path in paths.items():
            node = self._follow_path(tree, path)
            if node is not None:
                self._path_meta[key] = self._node_identity(node)
        self._paths_valid = bool(paths)
        self._last_discovery = time.monotonic()

        result = {
            "temp": preferred_temp if preferred_temp is not None else best_temp,
            "mv": best_voltage * 1000 if best_voltage is not None else None,
            "voltage_source": "CPU Core" if best_voltage is not None else "",
            "gpu_name": gpu_name,
            "gpu_mhz": gpu_clock,
            "gpu_load": max(0.0, min(100.0, gpu_load)) if gpu_load is not None else None,
            "gpu_vram_pct": None,
            "gpu_temp": gpu_temperature,
            "gpu_mv": gpu_voltage * 1000 if gpu_voltage is not None else None,
            "disk_temp": max(disk_temps, key=lambda x: x[0])[0] if disk_temps else None,
            "disk_temp_name": max(disk_temps, key=lambda x: x[0])[1] if disk_temps else "",
            "disk_temps": self._group_disk_temps(disk_temps),
            "cpu_power": cpu_power,
            "cpu_core_temps": {i: v for i, (v, _) in core_temps.items()},
        }
        result.update(self._read_fans(tree))
        if gpu_memory_load is not None:
            result["gpu_vram_pct"] = max(0.0, min(100.0, gpu_memory_load))
        elif gpu_memory_used is not None and gpu_memory_total:
            result["gpu_vram_pct"] = max(
                0.0, min(100.0, gpu_memory_used * 100.0 / gpu_memory_total)
            )
        return result

    def _publish(self, connected, data):
        snap = self._empty_snapshot()
        snap["connected"] = connected
        if data:
            snap.update(data)
        with self._lock:
            self._snapshot = snap

    def _invalidate_cache(self):
        self._paths_valid = False
        self._paths = {}
        self._path_meta = {}

    def _poll(self):
        from urllib.request import Request, urlopen

        interval = 1.0
        max_payload = 16 * 1024 * 1024
        while not self._stop.is_set():
            if self._paused.is_set():
                self._stop.wait(1.5)
                continue
            try:
                request = Request(self.URL, headers={"Accept": "application/json"})
                with urlopen(request, timeout=2.5) as response:
                    payload = response.read(max_payload + 1)
                if len(payload) > max_payload:
                    raise ValueError("LHM JSON payload exceeds 16 MiB")
                tree = json.loads(payload)
                if not isinstance(tree, dict):
                    raise ValueError("LHM JSON root is not an object")

                # 首次连接后快速完整重扫描 3 次，让启动稍晚出现的 GPU
                # 传感器及时进入缓存；之后每 60 秒完整发现一次。
                force_discovery = (not self._paths_valid or
                                   time.monotonic() - self._last_discovery >=
                                   self._discovery_interval)
                data = None if force_discovery else self._try_read_by_paths(tree)
                if data is None:
                    data = self._discover(tree)
                    if not self._initial_discovery_done:
                        # 首次发现本身不计入“重扫描”；后续 3 次各间隔 1 秒。
                        self._initial_discovery_done = True
                        self._startup_rescans_remaining = 3
                        self._discovery_interval = 1.0
                    elif self._startup_rescans_remaining > 0:
                        self._startup_rescans_remaining -= 1
                        if self._startup_rescans_remaining == 0:
                            self._discovery_interval = 60.0
                self._publish(True, data)
                self._last_success = time.monotonic()
                self._failure_count = 0
                interval = 1.0
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                self._failure_count += 1
                if self._failure_count >= 2:
                    self._invalidate_cache()
                self._publish(False, None)
                # 连接失败时退避，降低 LHM 未启动时的空转和日志/网络开销。
                interval = min(15.0, 1.0 + self._failure_count * 0.75)
            except Exception:
                # 防止第三方 JSON 结构的意外变化终止采样线程。
                self._failure_count += 1
                self._invalidate_cache()
                self._publish(False, None)
                interval = min(15.0, 1.0 + self._failure_count * 0.75)
            self._stop.wait(interval)

    def set_paused(self, paused):
        if paused:
            self._paused.set()
        else:
            self._paused.clear()

    def stop(self, timeout=3.5):
        """请求退出并等待采样线程结束，避免关闭后遗留后台线程。"""
        self._stop.set()
        thread = self._thread
        if thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=max(0.0, timeout))
        return not thread.is_alive()
