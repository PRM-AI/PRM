"""PRM Rust Core sidecar 桥接（6.9.0 引入，6.9.1 修正）。sidecar 不可用时调用方回退 psutil。

6.9.1 修正：
- 按协议号（protocol）校验数据，不再要求 sidecar 版本号必须等于 "6.9.0"，改版本号不会让数据全部被丢弃。
- stdin 改为管道：主程序退出 / 崩溃时 sidecar 读到 EOF 自动退出，不残留进程、不占住 PyInstaller 临时目录。
- sidecar 意外退出后自动重启（间隔递增，最多 MAX_RESTARTS 次），之后一直用 psutil。
- 逐项检查数值字段，坏数据（非数字、NaN、负数）整条丢弃。
- 记录引擎状态（engine_state），随 /api/data 下发，在 关于 页显示当前数据引擎。
"""
import json
import logging
import math
import os
import subprocess
import sys
import threading
import time

ENGINE_NAME = "PRM Rust Core"
PROTOCOL = 1
MAX_RESTARTS = 3
RESTART_DELAYS = (2.0, 10.0, 30.0)


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0


def valid_snapshot(data):
    """校验 sidecar 输出的一条快照；返回 True 表示可以使用。"""
    if not isinstance(data, dict):
        return False
    if data.get("engine") != ENGINE_NAME or data.get("protocol") != PROTOCOL:
        return False
    cores = data.get("cpu_per_core")
    if not isinstance(cores, list) or not cores or not all(_num(c) for c in cores):
        return False
    for k in ("timestamp_ms", "cpu_load", "mem_total", "mem_used", "mem_available", "mem_percent"):
        if not _num(data.get(k)):
            return False
    return data["mem_total"] > 0


class RustCoreBridge:
    def __init__(self, path=None):
        self._path = path
        self._proc = None
        self._lock = threading.Lock()
        self._latest = None
        self._reader = None
        self._stopping = False
        self._restarts = 0
        self._next_restart = 0.0
        self.available = False
        self.state = "未启动"

    @staticmethod
    def _binary_path():
        base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        name = "prm-rust-core.exe" if os.name == "nt" else "prm-rust-core"
        return os.path.join(base, "rust_core", name)

    def path(self):
        return self._path or self._binary_path()

    def start(self):
        path = self.path()
        if not os.path.isfile(path):
            logging.info("Rust Core 不存在（%s），使用 psutil", path)
            self.state = "未内置，使用 psutil"
            return False
        try:
            proc = subprocess.Popen(
                [path], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                bufsize=1, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, ValueError):
            logging.exception("Rust Core 启动失败，使用 psutil")
            self.state = "启动失败，使用 psutil"
            return False
        with self._lock:
            self._proc = proc
            self._latest = None
        self._reader = threading.Thread(target=self._read_loop, args=(proc,), daemon=True,
                                        name="rust-core-reader")
        self._reader.start()
        self.available = True
        self.state = "运行中"
        return True

    def _read_loop(self, proc):
        try:
            for line in proc.stdout:
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if not valid_snapshot(data):
                    continue
                with self._lock:
                    if self._proc is proc:
                        self._latest = data
        except (OSError, ValueError, AttributeError):
            if not self._stopping:
                logging.exception("Rust Core 输出读取失败")
        finally:
            with self._lock:
                current = self._proc is proc
                if current:
                    self._latest = None
            if current and not self._stopping:
                self.available = False
                self._schedule_restart()

    def _schedule_restart(self):
        if self._restarts >= MAX_RESTARTS:
            self.state = "多次异常退出，已改用 psutil"
            logging.warning("Rust Core 已异常退出 %d 次，不再重启，改用 psutil", self._restarts + 1)
            return
        delay = RESTART_DELAYS[min(self._restarts, len(RESTART_DELAYS) - 1)]
        self._next_restart = time.monotonic() + delay
        self.state = "异常退出，%d 秒后重启（暂用 psutil）" % int(delay)
        logging.warning("Rust Core 意外退出，%.0f 秒后重启", delay)

    def maybe_restart(self):
        """由采集线程每秒调用：到时间就重启意外退出的 sidecar（不在读线程里重启，避免竞态）。"""
        if self._stopping or self.available or not self._next_restart:
            return
        if time.monotonic() < self._next_restart:
            return
        self._next_restart = 0.0
        self._restarts += 1
        old = self._proc
        if old is not None:
            try:
                old.wait(timeout=0.5)
            except Exception:
                pass
            _close_pipes(old)
        self.start()

    def snapshot(self, max_age=3.0):
        self.maybe_restart()
        with self._lock:
            data = dict(self._latest) if self._latest else None
        if not data:
            return None
        age = time.time() * 1000 - data.get("timestamp_ms", 0)
        return data if -1000 <= age <= max_age * 1000 else None

    def stop(self):
        self._stopping = True
        with self._lock:
            p, self._proc = self._proc, None
            self._latest = None
        if p is not None:
            try:
                if p.stdin:
                    p.stdin.close()          # sidecar 读到 EOF 会自己退出
                p.wait(timeout=1.5)
            except Exception:
                try:
                    p.terminate()
                    p.wait(timeout=2)
                except Exception:
                    try:
                        p.kill()
                    except Exception:
                        pass
            _close_pipes(p)
        self.available = False
        self.state = "已停止"


def _close_pipes(proc):
    for f in (proc.stdin, proc.stdout):
        try:
            if f:
                f.close()
        except Exception:
            pass
