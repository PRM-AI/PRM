# 6.9.5F 节日特别版：在任意系统上，用原版单文件 exe 生成节日特别版 exe（不需要 Windows，也不改动第三方运行库）。
#   1. 把 exe 前部的 PyInstaller 启动器换成带启动动画的启动器（launcher/prm_launcher.exe）；
#   2. 用本目录源码更新程序模块、web 文件夹和随包数据文件，没有变化的部分原样保留。
# 必须使用与原 exe 字节码一致的 Python（6.9.5 为 Python 3.15）。
# 用法：python3.15 tools/repack_festival.py --exe 原版.exe --app 源码目录 --launcher launcher/prm_launcher.exe --out 新.exe
import argparse, importlib.util, marshal, os, struct, zlib

MAGIC = b"MEI\x0c\x0b\x0a\x0b\x0e"
COOKIE = "!8sIIII64s"
CL = struct.calcsize(COOKIE)
DATA_FILES = ("LibreHardwareMonitor.zip", "CPU-Z.zip", "GPU-Z.exe", "MPL-2.0.txt", "THIRD-PARTY-NOTICES.txt",
              "app.ico", "LpcACPIEC.bin")


def read_archive(data):
    """返回 (启动器, 条目列表, Python 版本号, Python 库名)。"""
    pos = data.rfind(MAGIC)
    if pos < 0:
        raise SystemExit("这不是 PyInstaller 单文件 exe")
    _, pkglen, tocoff, toclen, pyver, pylib = struct.unpack(COOKIE, data[pos:pos + CL])
    start = pos + CL - pkglen
    toc = data[start + tocoff:start + tocoff + toclen]
    entries, i = [], 0
    while i < len(toc):
        elen, eoff, clen, ulen, cflag, typ = struct.unpack("!IIIIBc", toc[i:i + 18])
        name = toc[i + 18:i + elen].rstrip(b"\0").decode()
        entries.append([name, typ.decode(), cflag, ulen, data[start + eoff:start + eoff + clen]])
        i += elen
    return data[:start], entries, pyver, pylib


def write_archive(boot, entries, pyver, pylib):
    pkg, toc = bytearray(), bytearray()
    for name, typ, cflag, ulen, blob in entries:
        nb = name.encode()
        nl = len(nb) + 1
        nl += -(18 + nl) % 16
        toc += struct.pack(f"!IIIIBc{nl}s", 18 + nl, len(pkg), len(blob), ulen, cflag, typ.encode(), nb)
        pkg += blob
    tocoff = len(pkg)
    pkg += toc
    pkg += struct.pack(COOKIE, MAGIC, tocoff + len(toc) + CL, tocoff, len(toc), pyver, pylib)
    return boot + bytes(pkg)


def app_modules(app):
    mods = {}
    for rel in ("", "sensors", "process"):
        for fn in sorted(os.listdir(os.path.join(app, rel))):
            if fn.endswith(".py") and not (rel == "" and fn == "main.py"):
                stem = fn[:-3]
                name = rel if stem == "__init__" else (rel + "." if rel else "") + stem
                mods[name] = (os.path.join(app, rel, fn), stem == "__init__")
    return mods


def code(path, fname):
    with open(path, "rb") as f:
        return marshal.dumps(compile(f.read(), fname, "exec", dont_inherit=True, optimize=0))


def rebuild_pyz(blob, mods, log):
    if blob[4:8] != importlib.util.MAGIC_NUMBER:
        raise SystemExit("当前 Python 与原 exe 的字节码版本不一致，请换用同版本 Python")
    toc = marshal.loads(blob[struct.unpack("!i", blob[8:12])[0]:])
    out, new, old = bytearray(12), [], dict(toc)
    for name, (typ, off, ln) in toc:
        raw = blob[off:off + ln]
        if name in mods:
            raw = zlib.compress(code(mods[name][0], marshal.loads(zlib.decompress(raw)).co_filename), 9)
            log.append(name)
        new.append((name, (typ, len(out), len(raw))))
        out += raw
    for name, (path, pkg) in mods.items():
        # 只补充程序真正用到的新模块；根目录里的截图、校验脚本不打进 exe
        if name in old or not name.startswith(("process.", "sensors.")):
            continue
        raw = zlib.compress(code(path, name.replace(".", "\\") + ".py"), 9)
        new.append((name, (1 if pkg else 0, len(out), len(raw))))
        out += raw
        log.append(name + "（新增）")
    off = len(out)
    out += marshal.dumps(new)
    out[:12] = b"PYZ\0" + blob[4:8] + struct.pack("!i", off)
    return bytes(out)


def main():
    ap = argparse.ArgumentParser()
    for k in ("exe", "app", "launcher", "out"):
        ap.add_argument("--" + k, required=True)
    a = ap.parse_args()
    with open(a.exe, "rb") as f:
        _, entries, pyver, pylib = read_archive(f.read())
    with open(a.launcher, "rb") as f:
        boot = f.read()
    datas = {fn: os.path.join(a.app, fn) for fn in DATA_FILES}
    for top in ("web", "ec_profiles"):
        for base, _, files in os.walk(os.path.join(a.app, top)):
            for fn in files:
                full = os.path.join(base, fn)
                datas[os.path.relpath(full, a.app).replace("/", "\\")] = full
    mods, log, changed = app_modules(a.app), [], []
    for e in entries:
        name, typ, cflag, _, blob = e
        old = zlib.decompress(blob) if cflag else blob
        if typ == "s" and name == "main":
            raw = code(os.path.join(a.app, "main.py"), marshal.loads(old).co_filename)
        elif typ == "z":
            raw = rebuild_pyz(old, mods, log)
        elif name in datas:
            with open(datas.pop(name), "rb") as f:
                raw = f.read()
        else:
            continue
        if raw != old:
            changed.append(name)
            e[3], e[4] = len(raw), zlib.compress(raw, 9) if cflag else raw
    for name, path in sorted(datas.items()):
        with open(path, "rb") as f:
            raw = f.read()
        entries.append([name, "x", 1, len(raw), zlib.compress(raw, 9)])
        changed.append(name + "（新增）")
    out = write_archive(boot, entries, pyver, pylib)
    with open(a.out, "wb") as f:
        f.write(out)
    print("程序模块:", ", ".join(log))
    print("有变化的条目:", ", ".join(changed))
    print("完成", a.out, len(out) // 1024, "KB")


if __name__ == "__main__":
    main()
