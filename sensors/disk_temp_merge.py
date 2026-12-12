"""硬盘温度：合并 LHM 与 Windows 存储计数器两个来源（Beta 5.69）。

规则（按物理硬盘逐块判断）：
1. 某块硬盘有可用的 LHM Composite Temperature → 用 LHM（实时）。
2. LHM 未连接 / 数据被占用 / 这块硬盘的 LHM 读数无效（0℃、超范围、名称为空）
   → 改用 Windows 存储计数器的温度。
3. 两个来源都没有 → 不显示这块硬盘（全部没有时界面显示“无数据”）。
名称优先用 Windows 的 FriendlyName（与“硬盘型号”一致、更完整），按名称模糊匹配两个来源。
"""
import re

SRC_LHM = "LHM Composite Temperature"
SRC_WIN = "Windows 存储计数器"
T_MIN, T_MAX = 1.0, 125.0


def valid_temp(t):
    return isinstance(t, (int, float)) and T_MIN <= float(t) <= T_MAX


def clean_name(name):
    return re.sub(r"\s+", " ", str(name or "").replace("\x00", " ")).strip()


def _key(name):
    k = re.sub(r"[^0-9a-z]", "", clean_name(name).lower())
    for prefix in ("nvme", "ata", "scsi"):
        if k.startswith(prefix) and len(k) > len(prefix) + 3:
            k = k[len(prefix):]
    return k


def _same_disk(a, b):
    ka, kb = _key(a), _key(b)
    if not ka or not kb:
        return False
    return ka == kb or (min(len(ka), len(kb)) >= 6 and (ka in kb or kb in ka))


def merge_disk_temps(lhm, win):
    """lhm / win: [(名称, 温度), ...] 或 None（来源不可用）。
    返回 [(显示名称, 温度, 来源), ...]，以及 LHM 是否有无效读数（需要 Windows 兜底）。"""
    lhm_ok = []
    lhm_bad = 0
    for name, t in lhm or []:
        name = clean_name(name)
        if name and valid_temp(t):
            lhm_ok.append((name, float(t)))
        else:
            lhm_bad += 1
    win_ok = [(clean_name(n), float(t)) for n, t in (win or []) if clean_name(n) and valid_temp(t)]

    result, used = [], set()
    for wname, wt in win_ok:            # 以 Windows 物理硬盘顺序为准
        match = next((i for i, (lname, _) in enumerate(lhm_ok)
                      if i not in used and _same_disk(lname, wname)), None)
        if match is not None:
            used.add(match)
            result.append((wname, lhm_ok[match][1], SRC_LHM))
        else:
            result.append((wname, wt, SRC_WIN))
    for i, (lname, lt) in enumerate(lhm_ok):   # LHM 有、Windows 没有的硬盘
        if i not in used:
            result.append((lname, lt, SRC_LHM))
    need_fallback = (not lhm_ok) or lhm_bad > 0
    return result, need_fallback


def same_disk(a, b):
    """两个硬盘名称是否指同一块硬盘（界面按分区匹配温度时使用）。"""
    return _same_disk(a, b)
