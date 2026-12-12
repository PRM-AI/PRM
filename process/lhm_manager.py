import os, platform, shutil, zipfile, xml.etree.ElementTree as ET
from config import bundle_path
from process.elevated import _launch_lhm_elevated
def _prepare_lhm_runtime():
    """将内嵌的 LHM 运行文件解压到持久目录并启用本机 HTTP 服务。"""
    import shutil
    import xml.etree.ElementTree as ET
    import zipfile
    base = (os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or
            os.path.expanduser("~"))
    target_dir = os.path.join(base, "ResourceMonitor", "LHM")
    lhm_exe = os.path.join(target_dir, "LibreHardwareMonitor.exe")
    required = (lhm_exe, os.path.join(target_dir, "LibreHardwareMonitorLib.dll"),
                os.path.join(target_dir, "Aga.Controls.dll"))
    if not all(os.path.isfile(path) for path in required):
        archive = bundle_path("LibreHardwareMonitor.zip")
        if not os.path.isfile(archive):
            raise FileNotFoundError("内嵌的 LibreHardwareMonitor.zip 不存在")
        os.makedirs(target_dir, exist_ok=True)
        root = os.path.realpath(target_dir)
        with zipfile.ZipFile(archive) as zf:
            for entry in zf.infolist():
                destination = os.path.realpath(os.path.join(target_dir, entry.filename))
                if os.path.commonpath((root, destination)) != root:
                    raise ValueError("LHM 压缩包包含无效路径")
                if entry.is_dir():
                    os.makedirs(destination, exist_ok=True)
                else:
                    os.makedirs(os.path.dirname(destination), exist_ok=True)
                    with zf.open(entry) as source, open(destination, "wb") as output:
                        shutil.copyfileobj(source, output)

    config_path = os.path.join(target_dir, "LibreHardwareMonitor.config")
    try:
        config = ET.parse(config_path).getroot()
        if config.tag != "configuration":
            raise ValueError("invalid LHM config root")
    except (OSError, ET.ParseError, ValueError):
        config = ET.Element("configuration")
    app_settings = config.find("appSettings")
    if app_settings is None:
        app_settings = ET.SubElement(config, "appSettings")
    settings = {
        "runWebServerMenuItem": "true",
        "listenerIp": "127.0.0.1",
        "listenerPort": "8085",
        "authenticationEnabled": "false",
        "startMinMenuItem": "true",
        "minTrayMenuItem": "false",
    }
    for key, value in settings.items():
        node = next((n for n in app_settings.findall("add") if n.get("key") == key), None)
        if node is None:
            node = ET.SubElement(app_settings, "add")
            node.set("key", key)
        node.set("value", value)
    ET.ElementTree(config).write(config_path, encoding="utf-8", xml_declaration=True)

    for resource, filename in (("MPL-2.0.txt", "MPL-2.0.txt"),
                               ("THIRD-PARTY-NOTICES.txt", "THIRD-PARTY-NOTICES.txt")):
        source = bundle_path(resource)
        if os.path.isfile(source):
            shutil.copyfile(source, os.path.join(target_dir, filename))
    return lhm_exe
def start_bundled_lhm():
    """有可用 LHM 服务时复用，否则通过 UAC 启动内嵌的 LHM。"""
    import zipfile
    try:
        lhm_exe = _prepare_lhm_runtime()
        if os.name == "nt":
            return _launch_lhm_elevated(lhm_exe)
        import subprocess
        return subprocess.Popen([lhm_exe], cwd=os.path.dirname(lhm_exe))
    except (OSError, ValueError, zipfile.BadZipFile):
        return None
def stop_bundled_lhm(process):
    import subprocess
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
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def close_process_window(hwnd, _):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == process.pid:
                user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
                return False
            return True

        user32.EnumWindows(callback_type(close_process_window), 0)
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
    finally:
        close = getattr(process, "close", None)
        if close:
            close()
