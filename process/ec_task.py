"""6.8.2：EC 辅助进程“免授权自动读取”。

读 EC 需要管理员权限。第一次通过 UAC 启动辅助进程时，辅助进程（已是管理员）注册一个计划任务：
  任务名 ResourceMonitor\\EC Helper，以当前用户身份、最高权限运行 “主程序.exe --ec-helper --task”，
  只能手动触发（没有触发器，不会开机自启），不限运行时长，用电池时也运行。
以后主程序启动时把本地端口和随机口令写进 %APPDATA%\\ResourceMonitor\\ec_conn.json，再 schtasks /Run 启动它，
不再弹出 UAC。exe 位置变化（例如换了新版本）时退回 UAC 启动一次，辅助进程顺带把任务更新到新 exe。
"""
import json
import logging
import os
import subprocess
import sys
import time

TASK_NAME = "ResourceMonitor\\EC Helper"
NO_WINDOW = 0x08000000


def escape(t):
    """XML 转义（不依赖 xml 包，打包版里不一定带）。"""
    return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def base_dir():
    return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "ResourceMonitor")


def conn_path():
    return os.path.join(base_dir(), "ec_conn.json")


def state_path():
    return os.path.join(base_dir(), "ec_state.json")


def helper_command():
    """辅助进程的启动命令：打包版是 exe 本身；源码运行时是 python main.py。返回 (程序, 参数前缀, 工作目录)。"""
    if getattr(sys, "frozen", False):
        return sys.executable, "", os.path.dirname(sys.executable)
    main = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py")
    return sys.executable, f'"{main}" ', os.path.dirname(main)


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def task_xml(command, args, cwd, user):
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>电脑资源监视器：只读取 EC 风扇转速（由主程序按需启动，免 UAC 授权）</Description></RegistrationInfo>
  <Principals><Principal id="Author"><UserId>{escape(user)}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>HighestAvailable</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <AllowHardTerminate>true</AllowHardTerminate>
    <Enabled>true</Enabled>
    <Hidden>true</Hidden>
  </Settings>
  <Actions Context="Author"><Exec><Command>{escape(command)}</Command><Arguments>{escape(args)}</Arguments><WorkingDirectory>{escape(cwd)}</WorkingDirectory></Exec></Actions>
</Task>
"""


def _schtasks(*args, timeout=15):
    return subprocess.run(["schtasks", *args], capture_output=True, timeout=timeout, creationflags=NO_WINDOW if os.name == "nt" else 0)


def register():
    """在辅助进程里（管理员）调用：注册 / 更新计划任务。返回注册的 exe 路径，失败返回 None。"""
    command, prefix, cwd = helper_command()
    user = (os.environ.get("USERDOMAIN", "") + "\\" + os.environ.get("USERNAME", "")).lstrip("\\")
    if not user:
        return None
    path = os.path.join(base_dir(), "ec_task_%d.xml" % os.getpid())
    try:
        os.makedirs(base_dir(), exist_ok=True)
        with open(path, "w", encoding="utf-16") as f:
            f.write(task_xml(command, prefix + "--ec-helper --task", cwd, user))
        r = _schtasks("/Create", "/TN", TASK_NAME, "/XML", path, "/F")
        if r.returncode != 0:
            logging.warning("注册 EC 计划任务失败：%s", (r.stderr or r.stdout or b"").decode("mbcs" if os.name == "nt" else "utf-8", "replace").strip())
            return None
        return command
    except (OSError, subprocess.SubprocessError) as e:
        logging.warning("注册 EC 计划任务失败：%s", e)
        return None
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def exists():
    try:
        return _schtasks("/Query", "/TN", TASK_NAME, timeout=8).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def run(port, token):
    """主程序调用：写入连接信息，启动计划任务（不弹 UAC）。成功返回 True。"""
    try:
        write_json(conn_path(), {"port": port, "token": token, "t": time.time()})
        return _schtasks("/Run", "/TN", TASK_NAME, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError) as e:
        logging.info("启动 EC 计划任务失败：%s", e)
        return False
