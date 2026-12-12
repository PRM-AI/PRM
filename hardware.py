import json, logging, platform, subprocess
from config import UNKNOWN
def get_hardware_info():
    """调用 PowerShell 读取内存条型号/数量/插槽、硬盘型号（较慢，放在后台线程执行）。"""
    info = {"memory_model": UNKNOWN, "disk_model": UNKNOWN,
            "computer_model": UNKNOWN, "module_sizes": [], "slots": None,
            "drives": {}, "subtitle": ""}
    if platform.system() != "Windows":
        return info
    import subprocess  # 只在需要时导入

    command = r"""
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
$memory = @(Get-CimInstance Win32_PhysicalMemory -ErrorAction Stop | ForEach-Object {
    $parts = @($_.Manufacturer, $_.PartNumber) | Where-Object { $_ -and $_.Trim() }
    ($parts -join ' ').Trim()
} | Where-Object { $_ } | Sort-Object -Unique)
$disks = @(Get-CimInstance Win32_DiskDrive -ErrorAction Stop | ForEach-Object {
    if ($_.Model) { $_.Model.Trim() }
} | Where-Object { $_ } | Sort-Object -Unique)
$sizes = @(Get-CimInstance Win32_PhysicalMemory -ErrorAction SilentlyContinue | ForEach-Object {
    [math]::Round($_.Capacity / 1GB)
})
$slots = (Get-CimInstance Win32_PhysicalMemoryArray -ErrorAction SilentlyContinue |
    Measure-Object -Property MemoryDevices -Sum).Sum
$system = Get-CimInstance Win32_ComputerSystem -ErrorAction SilentlyContinue | Select-Object -First 1
$computerModel = @($system.Manufacturer, $system.Model) | Where-Object { $_ -and $_.Trim() }
$computerModel = ($computerModel -join ' ').Trim()
# Beta5.70 银河版：盘符 -> 物理硬盘型号；机箱类型与主板（标题下方显示“台式机 · 微星 B550M ...”）
$pdisks = @{}
Get-PhysicalDisk -ErrorAction SilentlyContinue | ForEach-Object { $pdisks[[string]$_.DeviceId] = $_.FriendlyName }
$drives = @(Get-Partition -ErrorAction SilentlyContinue | Where-Object { $_.DriveLetter } | ForEach-Object {
    $num = [string]$_.DiskNumber
    $name = $pdisks[$num]
    if (-not $name) { $name = (Get-Disk -Number $_.DiskNumber -ErrorAction SilentlyContinue).FriendlyName }
    [pscustomobject]@{ L = [string]$_.DriveLetter; N = $name }
})
$enc = Get-CimInstance Win32_SystemEnclosure -ErrorAction SilentlyContinue | Select-Object -First 1
$board = Get-CimInstance Win32_BaseBoard -ErrorAction SilentlyContinue | Select-Object -First 1
[pscustomobject]@{ Memory = $memory; Disks = $disks; Sizes = $sizes; Slots = $slots;
                   ComputerModel = $computerModel; Drives = $drives;
                   Chassis = @($enc.ChassisTypes); BoardMaker = $board.Manufacturer;
                   BoardProduct = $board.Product } | ConvertTo-Json -Compress -Depth 4
"""
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=25,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True,
        )
        data = json.loads(result.stdout.strip())
    except (OSError, subprocess.SubprocessError, ValueError):
        return info

    def format_models(value):
        items = [value] if isinstance(value, str) else (value or [])
        cleaned = dict.fromkeys(i.strip() for i in items if isinstance(i, str) and i.strip())
        return "; ".join(cleaned) or UNKNOWN

    if not isinstance(data, dict):
        return info
    info["memory_model"] = format_models(data.get("Memory"))
    info["disk_model"] = format_models(data.get("Disks"))
    info["computer_model"] = format_models(data.get("ComputerModel"))
    sizes = data.get("Sizes")
    sizes = [sizes] if isinstance(sizes, (int, float)) else (sizes or [])
    info["module_sizes"] = [int(x) for x in sizes if isinstance(x, (int, float))]
    slots = data.get("Slots")
    info["slots"] = int(slots) if isinstance(slots, (int, float)) and slots > 0 else None
    drives = data.get("Drives")
    drives = [drives] if isinstance(drives, dict) else (drives or [])
    for item in drives:
        if isinstance(item, dict) and item.get("L") and item.get("N"):
            info["drives"][str(item["L"]).strip().upper()[:1]] = str(item["N"]).strip()
    info["subtitle"] = make_subtitle(data.get("Chassis"), data.get("BoardMaker"),
                                     data.get("BoardProduct"), info["computer_model"])
    return info


_CHASSIS = {3: "台式机", 4: "台式机", 5: "台式机", 6: "台式机", 7: "台式机", 15: "台式机", 16: "台式机",
            24: "台式机", 35: "迷你主机", 36: "迷你主机", 13: "一体机", 8: "笔记本", 9: "笔记本",
            10: "笔记本", 14: "笔记本", 31: "笔记本", 32: "二合一", 30: "平板"}
_MAKERS = (("micro-star", "微星"), ("msi", "微星"), ("asustek", "华硕"), ("asus", "华硕"),
           ("gigabyte", "技嘉"), ("asrock", "华擎"), ("biostar", "映泰"), ("colorful", "七彩虹"),
           ("maxsun", "铭瑄"), ("lenovo", "联想"), ("dell", "戴尔"), ("hewlett", "惠普"), ("hp", "惠普"),
           ("huawei", "华为"), ("xiaomi", "小米"), ("acer", "宏碁"), ("intel", "Intel"))


def make_subtitle(chassis, board_maker, board_product, computer_model):
    """标题下方副标题：机箱类型 · 主板（台式机）或整机型号（笔记本等）。"""
    kinds = chassis if isinstance(chassis, list) else [chassis]
    kind = next((_CHASSIS[k] for k in kinds if isinstance(k, int) and k in _CHASSIS), "电脑")
    maker = str(board_maker or "").strip()
    short = next((cn for key, cn in _MAKERS if maker.lower().startswith(key)), maker.split(" ")[0] if maker else "")
    product = str(board_product or "").strip()
    if kind in ("台式机", "迷你主机") and product:
        return f"{kind} · {short} {product}".strip()
    model = computer_model if computer_model and computer_model != UNKNOWN else product
    return f"{kind} · {model}" if model else kind
def get_cpu_model():
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    except (ImportError, OSError):
        return platform.processor().strip() or "无法读取处理器型号"


def get_disk_temperatures():
    """不依赖 LHM 的备用来源：Windows 存储可靠性计数器（Get-StorageReliabilityCounter）。
    返回 [(硬盘名, 温度℃), ...]；读不到（常见原因：没有以管理员身份运行）返回 []。
    调用 PowerShell 较慢，只在后台线程中低频调用。"""
    if platform.system() != "Windows":
        return []
    command = r"""
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
$out = @(Get-PhysicalDisk -ErrorAction SilentlyContinue | Sort-Object DeviceId | ForEach-Object {
  $r = $_ | Get-StorageReliabilityCounter -ErrorAction SilentlyContinue
  if ($r -and $r.Temperature) {
    [pscustomobject]@{ Name = $_.FriendlyName; T = $r.Temperature }
  }
})
ConvertTo-Json -InputObject $out -Compress
"""
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        data = json.loads(result.stdout.strip() or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    if isinstance(data, dict):
        data = [data]
    temps = []
    for i, item in enumerate(data if isinstance(data, list) else []):
        if not isinstance(item, dict):
            continue
        t = item.get("T")
        if isinstance(t, (int, float)) and 0 < t < 150:
            temps.append((str(item.get("Name") or f"硬盘 {i}").strip(), float(t)))
    return temps
