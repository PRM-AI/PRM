"""6.8.0：EC 辅助进程（以管理员身份运行，只读 EC）。

打开 PawnIO 驱动需要管理员权限，主程序本身不提权，所以由主程序用 UAC 启动本进程：
  主程序.exe --ec-helper --port=<主程序本地端口> --token=<随机口令>
本进程每秒按机型配置读一次风扇 / 温度，或执行“风扇探测”，结果 POST 到主程序的 /api/ec_push；
主程序在回应里下发配置和指令（probe / cancel / stop）。主程序退出（连续推送失败）后本进程自动结束。
"""
import json
import logging
import os
import sys
import time
import urllib.request

from sensors import ec_core

PUSH_FAIL_EXIT = 5


class Helper:
    def __init__(self, port, token):
        self.url = f"http://127.0.0.1:{port}/api/ec_push?token={token}"
        self.profile = None
        self.fails = 0
        self.ec = self.ports = None

    def push(self, data):
        req = urllib.request.Request(self.url, data=json.dumps(data).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=3) as r:
                resp = json.loads(r.read() or b"{}")
            self.fails = 0
        except Exception:
            self.fails += 1
            return {}
        if "profile" in resp:
            p = resp["profile"]
            self.profile = p if ec_core.valid_profile(p) else None
        return resp

    def alive(self):
        return self.fails < PUSH_FAIL_EXIT

    def probe(self):
        """风扇探测：空闲 30 秒 → 满载 70 秒 → 冷却 50 秒，每 2 秒全表扫描一次。"""
        total = sum(p[2] for p in ec_core.PHASES)
        rounds_est = int(total / ec_core.MIN_ROUND)
        rows, phases = [], []
        burner = ec_core.Burner()
        t0 = time.time()
        pid = f"p{int(t0)}"
        try:
            for key, label, secs in ec_core.PHASES:
                if key == "load":
                    burner.start()
                elif key == "cool":
                    burner.end()
                end = time.time() + secs
                while time.time() < end:
                    t1 = time.time()
                    row = self.ec.read_all()
                    if not rows and sum(v is None for v in row) > 128:
                        raise ec_core.ProbeError("EC 没有响应：这台机器的 EC 可能不在 ACPI 标准端口 0x62/0x66")
                    rows.append(row)
                    phases.append(label)
                    el = time.time() - t0
                    resp = self.push({"kind": "probe", "state": "running", "id": pid, "phase": key,
                                      "pct": min(99.0, el / total * 100), "round": len(rows), "rounds": rounds_est,
                                      "eta": max(0.0, total - el)})
                    if resp.get("cmd") in ("cancel", "stop") or not self.alive():
                        burner.end()
                        self.push({"kind": "probe", "state": "cancelled", "id": pid})
                        return resp.get("cmd") != "stop" and self.alive()
                    time.sleep(max(0.0, ec_core.MIN_ROUND - (time.time() - t1)))
        except ec_core.ProbeError as e:
            burner.end()
            self.push({"kind": "probe", "state": "failed", "id": pid, "msg": str(e)})
            return True
        finally:
            burner.end()
        fans, temps = ec_core.analyse_rows(rows, phases)
        self.push({"kind": "probe", "state": "analysed", "id": pid, "rows": len(rows),
                   "fails": self.ec.fail, "fans": [{"reg": f["reg"], "endian": f["endian"], "kind": f["kind"],
                                                    "lo": f["lo"], "hi": f["hi"], "score": round(f["score"], 3)} for f in fans],
                   "temps": [{"reg": t["reg"], "idle": round(t["idle"]), "peak": t["peak"]} for t in temps]})
        return True

    def run(self, register=False):
        resp = self.push({"kind": "hello", "pid": os.getpid()})
        if register:          # 6.8.2：经 UAC 启动时顺带注册 / 更新“免授权自动读取”的计划任务
            from process import ec_task
            resp = self.push({"kind": "task", "exe": ec_task.register()}) or resp
        try:
            self.ports, self.ec = ec_core.open_ec()
        except (ec_core.ProbeError, OSError) as e:
            self.push({"kind": "error", "msg": str(e)})
            return 2
        try:
            while self.alive():
                cmd = resp.get("cmd")
                if cmd == "stop":
                    break
                if cmd == "probe":
                    if not self.probe():
                        break
                    resp = self.push({"kind": "idle"})
                    continue
                t1 = time.time()
                if self.profile:
                    resp = self.push(dict(kind="values", **ec_core.read_profile(self.ec, self.profile)))
                else:
                    resp = self.push({"kind": "idle"})
                time.sleep(max(0.2, 1.0 - (time.time() - t1)))
        finally:
            if self.ports:
                self.ports.close()
        return 0


def main(argv):
    port = token = None
    for a in argv:
        if a.startswith("--port="):
            port = int(a.split("=", 1)[1])
        elif a.startswith("--token="):
            token = a.split("=", 1)[1]
    if "--task" in argv:      # 6.8.2：由计划任务启动，端口和口令从主程序写的连接文件读取
        from process import ec_task
        c = ec_task.read_json(ec_task.conn_path())
        try:
            port, token = int(c.get("port")), str(c.get("token") or "")
        except (TypeError, ValueError):
            return 1
    if not port or not token:
        return 1
    logging.info("EC 辅助进程启动（端口 %s）", port)
    try:
        return Helper(port, token).run(register="--register" in argv)
    except Exception:
        logging.exception("EC 辅助进程出错")
        return 3
