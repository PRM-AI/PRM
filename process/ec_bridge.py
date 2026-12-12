"""6.8.0：主程序这一侧的 EC 风扇读取管理（不需要管理员权限）。

* 启动时读注册表得到机型，在配置目录里找匹配的“机型配置文件”（ec_profile_*.json）；
* LHM 读不到风扇、且有配置时，用 UAC 启动 EC 辅助进程（process/ec_helper.py）读取；
* 用户点“风扇探测”时启动辅助进程做探测，探测结果在这里生成配置文件并保存；
* 辅助进程通过 /api/ec_push 推送数据，这里在回应里下发配置和指令。
"""
import hmac
import logging
import os
import secrets
import subprocess
import sys
import threading
import time

from sensors import ec_core
from process import ec_task

STALE = 6          # 辅助进程超过 6 秒没推送数据，视为已退出


def profile_dirs():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    user = os.path.join(base, "ResourceMonitor", "ec_profiles")
    bundled = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "ec_profiles")
    return [user, bundled]


class EcBridge:
    def __init__(self, launcher=None, dirs=None, task_runner=None, state_file=None):
        self.lock = threading.Lock()
        self.dirs = dirs or profile_dirs()
        self.machine = {}
        self.driver = ""
        self.profile = self.profile_path = None
        self.token = secrets.token_hex(16)
        self.port = None
        self.proc = None
        self.launcher = launcher or self._launch
        self.auto_tried = False
        self.last_push = 0.0
        self.values = None
        self.cmd = None
        self.probe = {"state": "idle"}
        self.ready = False
        # 6.8.2：启动时自动读取 / 免授权（计划任务）/ 上次读数
        self.auto = True                 # 设置“启动时自动读取”
        self.auth = ""                   # "" / pending / ok / declined / off
        self.task_ok = False             # 计划任务已注册且指向当前 exe
        self.task_exe = None
        self.task_runner = task_runner or ec_task.run
        self.task_started = 0.0
        self.uac_tried = False
        self.last = None                 # {"fans": [RPM…], "at": "12-11 10:42"}
        self.last_saved = 0.0
        self.state_file = state_file or ec_task.state_path()

    # ---------------------------------------------------------- 初始化（工作线程里调用，读注册表 / 文件）
    def load(self):
        try:
            self.machine = ec_core.machine_info()
            self.driver = ec_core.driver_state()
            self.profile_path, self.profile = ec_core.find_profile(self.dirs, self.machine)
            if self.profile:
                logging.info("EC 机型配置：%s", self.profile_path)
                # 6.8.2：内置配置也自动保存一份到用户配置目录，以后启动直接从这里读取（也方便查看 / 备份）
                if os.path.dirname(os.path.abspath(self.profile_path)) != os.path.abspath(self.dirs[0]):
                    try:
                        self.profile_path = ec_core.save_profile(self.dirs[0], self.profile)
                    except OSError as e:
                        logging.info("保存 EC 配置副本失败：%s", e)
            st = ec_task.read_json(self.state_file)
            last = st.get("last")
            if isinstance(last, dict) and isinstance(last.get("fans"), list):
                self.last = {"fans": [int(v) for v in last["fans"] if isinstance(v, (int, float))][:4], "at": str(last.get("at", ""))[:20]}
            self.task_exe = st.get("task_exe")
            if self.profile and self.task_exe and self.task_exe == ec_task.helper_command()[0]:
                self.task_ok = os.name != "nt" or ec_task.exists()
        except Exception:
            logging.exception("读取 EC 机型配置失败")
        self.ready = True

    def _save_state(self):
        try:
            ec_task.write_json(self.state_file, {"task_exe": self.task_exe, "last": self.last})
            self.last_saved = time.time()
        except OSError as e:
            logging.info("保存 EC 状态失败：%s", e)

    def set_auto(self, on):
        """设置“启动时自动读取”。关闭后启动时不再自动启动辅助进程（也就不会弹 UAC）。"""
        with self.lock:
            self.auto = bool(on)
            if self.auto and self.auth == "off":
                self.auth = ""
                self.auto_tried = False

    def authorize(self):
        """用户点“授权读取”：用 UAC 启动辅助进程（同时注册免授权计划任务）。"""
        self.auth = ""
        self.uac_tried = True
        return self._ensure(uac=True)

    def set_port(self, port):
        self.port = port

    # ---------------------------------------------------------- 辅助进程
    def _launch(self):
        args = f"--ec-helper --port={self.port} --token={self.token}" + (" --register" if self.auto else "")
        if getattr(sys, "frozen", False):
            exe, params, cwd = sys.executable, args, os.path.dirname(sys.executable)
        else:
            main = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py")
            exe, params, cwd = sys.executable, f'"{main}" {args}', os.path.dirname(main)
        from process.elevated import launch_elevated
        return launch_elevated(exe, params, cwd, show=0)

    def running(self):
        p = self.proc
        if p is None:                    # 计划任务启动的辅助进程不是子进程：按最近是否推送判断
            return bool(self.task_started) and time.time() - self.last_push < STALE
        try:
            if p.poll() is not None:
                self.proc = None
                return False
        except Exception:
            return False
        return True

    def _ensure(self, uac=False):
        """启动辅助进程：已注册计划任务时直接启动（不弹 UAC），否则 / uac=True 时用 UAC 启动。"""
        if self.running():
            return True
        if not self.port:
            return False
        if self.task_ok and not uac and self.task_runner(self.port, self.token):
            self.task_started = self.last_push = time.time()
            if self.auth != "ok":
                self.auth = "pending"
            return True
        try:
            self.proc = self.launcher()
            self.last_push = time.time()
            self.uac_tried = True
            if self.auth != "ok":
                self.auth = "pending"
            return True
        except OSError as e:
            logging.info("EC 辅助进程未启动：%s", e)
            self.auth = "declined"
            return False

    def tick(self, lhm_has_cpu_fan):
        """采集线程每秒调用：有配置、LHM 读不到风扇时自动启动一次辅助进程。
        6.8.2：已注册计划任务时免授权启动；任务 10 秒内没连上就退回 UAC 启动一次（顺带更新任务）；
        用户拒绝 UAC 后不再自动弹，卡片上显示“授权读取”。"""
        if not self.ready or self.driver != "ok" or not self.profile or lhm_has_cpu_fan or self.running():
            return
        if not self.auto:
            if self.auth in ("", "pending"):
                self.auth = "off"
            return
        now = time.time()
        if not self.auto_tried:
            self.auto_tried = True
            self._ensure()
        elif self.task_started and not self.uac_tried and now - self.task_started > 10 and now - self.last_push > 10:
            logging.info("EC 计划任务没有连上，改用 UAC 启动")
            self.task_started = 0.0
            self.task_ok = False
            self._ensure(uac=True)

    # ---------------------------------------------------------- 风扇探测
    def start_probe(self):
        with self.lock:
            if self.probe.get("state") == "running":
                return self.probe
            if self.driver != "ok":
                self.probe = {"state": "failed", "id": f"f{int(time.time())}",
                              "msg": "没有安装 PawnIO 驱动，无法读取 EC。"}
                return self.probe
            self.cmd = "probe"
            self.probe = {"state": "running", "id": f"s{int(time.time())}", "phase": "idle", "pct": 0,
                          "round": 0, "rounds": 75, "eta": 150, "starting": True}
        if not self._ensure():
            with self.lock:
                self.cmd = None
                self.probe = {"state": "failed", "id": f"f{int(time.time())}",
                              "msg": "需要管理员授权才能读取 EC（UAC 提示被取消或启动失败）。"}
        return self.probe

    def cancel_probe(self):
        with self.lock:
            if self.probe.get("state") == "running":
                self.cmd = "cancel"
            self.probe = {"state": "idle"}
        return self.probe

    # ---------------------------------------------------------- 辅助进程推送
    def check_token(self, token):
        return bool(token) and hmac.compare_digest(str(token), self.token)

    def on_push(self, data):
        kind = data.get("kind")
        resp = {}
        with self.lock:
            self.last_push = time.time()
            if kind in ("hello", "values", "idle", "task", "probe"):
                self.auth = "ok"
            if kind == "task":           # 6.8.2：辅助进程注册了免授权计划任务
                self.task_exe = data.get("exe") or None
                self.task_ok = bool(self.task_exe)
                self._save_state()
            if kind == "values":
                self.values = {"t": time.time(), "fans": data.get("fans") or [], "temps": data.get("temps") or []}
                rpms = [v for _, v in (self.values["fans"] or []) if isinstance(v, (int, float))]
                if rpms:                 # 6.8.2：保存上次读数（每分钟最多写一次文件）
                    self.last = {"fans": [int(v) for v in rpms[:4]], "at": time.strftime("%m-%d %H:%M")}
                    if time.time() - self.last_saved > 60:
                        self._save_state()
            elif kind == "error":
                self.probe = {"state": "failed", "id": f"e{int(time.time())}", "msg": "EC 读取失败：" + str(data.get("msg", ""))[:200]}
            elif kind == "probe":
                st = data.get("state")
                if st == "running" and self.probe.get("state") == "running":
                    self.probe = {k: data.get(k) for k in ("state", "id", "phase", "pct", "round", "rounds", "eta")}
                elif st == "failed":
                    self.probe = {"state": "failed", "id": data.get("id"), "msg": str(data.get("msg", ""))[:300]}
                elif st == "analysed":
                    self._finish(data)
            if self.cmd:
                resp["cmd"], self.cmd = self.cmd, None
            resp["profile"] = self.profile
        return resp

    def _finish(self, data):
        fans = [f for f in data.get("fans") or [] if isinstance(f.get("reg"), int)]
        temps = [t for t in data.get("temps") or [] if isinstance(t.get("reg"), int)]
        pid = data.get("id")
        if not fans:
            self.probe = {"state": "failed", "id": pid,
                          "msg": "测试中没有发现随负载变化的转速数据。可能这台机器的风扇数据不在 ACPI EC 里，或风扇在测试中没有变速。插上电源后可以重试。"}
            return
        prof = ec_core.build_profile(self.machine, fans, temps)
        if len(prof["fans"]) == 1:
            prof["fans"][0]["name"] = "CPU 风扇"
        else:
            for i, f in enumerate(prof["fans"], 1):
                f["name"] = f"CPU 风扇 {i}" if i <= 2 else f"风扇 {i}"
        try:
            self.profile_path = ec_core.save_profile(self.dirs[0], prof)
        except OSError as e:
            logging.warning("保存 EC 配置失败：%s", e)
        self.profile = prof
        self.values = None
        board = (self.machine.get("board") or self.machine.get("product") or "本机")
        names = "、".join(f["name"] for f in prof["fans"])
        self.probe = {"state": "done", "id": pid,
                      "msg": f"找到 {len(prof['fans'])} 个风扇（{names}），已保存为本机配置（{board}），以后启动直接读取。"}

    # ---------------------------------------------------------- 给采集线程的快照
    def snapshot(self):
        with self.lock:
            vals = self.values if self.values and time.time() - self.values["t"] < STALE else None
            prof = self.profile
            info = {"driver": self.driver,
                    "profile": ({"board": (prof.get("machine") or {}).get("board") or (prof.get("machine") or {}).get("product") or "",
                                 "fans": len(prof.get("fans", [])), "created": prof.get("created", ""),
                                 "path": self.profile_path or ""} if prof else None),
                    "running": self.running(),
                    "auth": self.auth, "autorun": bool(self.task_ok), "auto": self.auto, "last": self.last,
                    "machine": {"board": self.machine.get("board", ""), "product": self.machine.get("product", ""),
                                "vendor": self.machine.get("board_vendor") or self.machine.get("manufacturer", "")}}
            probe = dict(self.probe)
            if probe.get("state") == "running" and time.time() - self.last_push > 20 and not self.running():
                probe = self.probe = {"state": "failed", "id": probe.get("id"), "msg": "EC 辅助进程意外退出，请重试。"}
        return vals, info, probe

    def stop(self):
        with self.lock:
            self.cmd = "stop"
            if self.last:
                self._save_state()
        p = self.proc
        if p is not None:
            try:
                p.wait(2)
            except Exception:
                try:
                    p.terminate()
                except Exception:
                    pass
