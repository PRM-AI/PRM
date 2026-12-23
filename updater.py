"""Beta 6.8.3：在线升级。

流程：
  1. 检查：后台请求版本清单 latest.json（GitHub Releases 最新版本的附件），读不到时改用 GitHub 接口。
     清单内容：version / url / sha256 / size / date / notes。
  2. 下载：新 exe 下载到 %LOCALAPPDATA%\\ResourceMonitor\\update，逐字节核对 SHA256 和大小，不符就删掉。
  3. 替换：Windows 不能覆盖正在运行的 exe，所以由下载好的新 exe 自己当升级程序：
       新exe --apply-update --target=<旧exe> --pid=<旧进程> --version=<新版本> --from=<旧版本>
     主程序随即退出；升级程序等它退出后，把旧 exe 改名为 <旧exe>.bak，把自己复制成旧 exe 的文件名
     （桌面快捷方式、任务栏固定、EC 计划任务都继续有效），再启动它。
  4. 确认：新版本的界面第一次取到数据时，在 update_pending.json 里写 state=ok。
     120 秒内没有写 ok、或新版本提前退出 → 结束新版本，把 .bak 换回来，重新启动旧版本，
     并写 update_result.json，旧版本（6.8.3 起）启动后提示“升级失败，已自动回滚”。
  5. 配置不丢：设置、背景、EC 配置都在 %APPDATA%\\ResourceMonitor，升级不碰这个文件夹。

设置项 update_mode：auto（自动检查并在后台下载，下载好后点一下重启升级）/ notify（只提醒）/ off（关闭）。
测试时可用环境变量 PRM_UPDATE_URL 指定版本清单地址。
"""
import hashlib, json, logging, os, re, shutil, subprocess, sys, tempfile, threading, time

try:
    from config import APP_LABEL, APP_VERSION, UPDATE_MANIFEST_URLS, UPDATE_API_URL, UPDATE_RELEASES_PAGE
except Exception:                                  # 测试或旧 config
    APP_LABEL = APP_VERSION = "0"
    UPDATE_MANIFEST_URLS = ["https://github.com/PRM-AI/PRM/releases/latest/download/latest.json"]
    UPDATE_API_URL = "https://api.github.com/repos/PRM-AI/PRM/releases/latest"
    UPDATE_RELEASES_PAGE = "https://github.com/PRM-AI/PRM/releases"

MODES = ("auto", "notify", "off")
CHECK_EVERY = 6 * 3600          # 自动检查间隔（秒）
FIRST_DELAY = 20                # 启动后多久第一次检查（秒），不和启动时的采集抢资源
CONFIRM_TIMEOUT = 120           # 新版本必须在多少秒内确认启动成功
MAX_EXE = 300 * 2**20
UA = "PRM-Updater/" + APP_VERSION


def appdata_dir():
    return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "ResourceMonitor")


def download_dir():
    return os.path.join(os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or os.path.expanduser("~"),
                        "ResourceMonitor", "update")


def pending_path():
    return os.path.join(appdata_dir(), "update_pending.json")


def result_path():
    return os.path.join(appdata_dir(), "update_result.json")


def started_path():
    """升级程序一运行就写这个文件：主程序看到它才退出（新 exe 被杀毒软件拦截、根本跑不起来时，主程序不退出）。"""
    return os.path.join(appdata_dir(), "update_started.json")


def parse_version(v):
    """'v6.8.3' / 'Beta 6.8.3' / '6.8.3.1' → (6, 8, 3, 0)。读不出数字时返回 (0,)。"""
    nums = [int(x) for x in re.findall(r"\d+", str(v or ""))[:4]]
    return tuple(nums + [0] * (4 - len(nums))) if nums else (0,)


def is_newer(remote, local):
    return parse_version(remote) > parse_version(local)


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _write_json(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        return True
    except OSError:
        logging.exception("写入 %s 失败", path)
        return False


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def clean_env():
    """启动另一个 PyInstaller 单文件 exe 时，不能把本进程的解包目录变量传下去，否则子进程会用本进程的临时目录（本进程退出就被删掉）。"""
    env = {k: v for k, v in os.environ.items() if not (k.startswith("_PYI") or k.startswith("_MEIPASS"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


# ------------------------------------------------------------------ 网络
def http_get(url, timeout=20, dest=None, progress=None, limit=MAX_EXE, stop=None):
    """dest 为空时返回 bytes；否则写入 dest 并返回字节数。progress(done, total)。"""
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        total = int(r.headers.get("Content-Length") or 0)
        if total > limit:
            raise ValueError("文件过大")
        if dest is None:
            data = r.read(limit + 1)
            if len(data) > limit:
                raise ValueError("文件过大")
            return data
        done = 0
        with open(dest, "wb") as f:
            while True:
                if stop is not None and stop.is_set():
                    raise InterruptedError("已取消")
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if done > limit:
                    raise ValueError("文件过大")
                if progress:
                    progress(done, total)
        return done


def _valid_manifest(m):
    if not isinstance(m, dict):
        raise ValueError("版本清单格式不对")
    ver, url, sha = str(m.get("version") or "").strip(), str(m.get("url") or "").strip(), str(m.get("sha256") or "").strip().lower()
    if not re.fullmatch(r"\d+(\.\d+){1,3}", ver):
        raise ValueError("版本清单里的版本号不对：%r" % ver)
    if not (url.lower().startswith("https://") or re.match(r"http://(127\.0\.0\.1|localhost)[:/]", url)):     # 本机地址只用于测试
        raise ValueError("下载地址必须是 https")
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise ValueError("版本清单缺少 SHA256 校验值")
    size = m.get("size")
    size = int(size) if isinstance(size, (int, float)) and size > 0 else None
    notes = m.get("notes")
    if isinstance(notes, list):
        notes = "\n".join(str(x) for x in notes)
    return dict(version=ver, url=url, sha256=sha, size=size, date=str(m.get("date") or "")[:20],
                notes=str(notes or "")[:20000], page=str(m.get("page") or UPDATE_RELEASES_PAGE))


def manifest_from_release(rel):
    """GitHub 接口 /releases/latest 的返回 → 清单。只认带 sha256 摘要（digest）的 exe 附件。"""
    if not isinstance(rel, dict):
        raise ValueError("GitHub 接口返回格式不对")
    version = re.sub(r"^[^\d]*", "", str(rel.get("tag_name") or ""))
    assets = [a for a in rel.get("assets") or [] if isinstance(a, dict)]
    expected = ("PC_Resource_Monitor_Beta" + version + ".exe").lower()
    exe = next((a for a in assets if str(a.get("name", "")).lower() == expected), None)
    if exe is None:
        candidates = [a for a in assets if str(a.get("name", "")).lower().endswith(".exe")]
        if len(candidates) != 1:
            raise ValueError("最新版本缺少唯一的主程序 exe 附件")
        exe = candidates[0]
    dg = str(exe.get("digest") or "")
    return _valid_manifest(dict(version=re.sub(r"^[^\d]*", "", str(rel.get("tag_name") or "")), url=exe.get("browser_download_url"),
                                sha256=dg.split(":", 1)[1] if dg.startswith("sha256:") else "", size=exe.get("size"),
                                date=str(rel.get("published_at") or "")[:10], notes=rel.get("body") or "", page=rel.get("html_url")))


def fetch_manifest(get=http_get, urls=None):
    urls = list(urls) if urls is not None else ([os.environ["PRM_UPDATE_URL"]] if os.environ.get("PRM_UPDATE_URL") else []) + list(UPDATE_MANIFEST_URLS)
    errors = []
    for u in urls:
        try:
            return _valid_manifest(json.loads(get(u, timeout=15, limit=2 * 2**20).decode("utf-8-sig")))
        except Exception as exc:
            errors.append("%s：%s" % (u, exc))
    if not os.environ.get("PRM_UPDATE_URL") and UPDATE_API_URL:
        try:
            return manifest_from_release(json.loads(get(UPDATE_API_URL, timeout=15, limit=4 * 2**20).decode("utf-8")))
        except Exception as exc:
            errors.append("%s：%s" % (UPDATE_API_URL, exc))
    logging.warning("检查更新失败：%s", " | ".join(errors))
    raise RuntimeError(_friendly(errors[-1] if errors else "没有可用的更新地址"))


def _friendly(msg):
    m = str(msg)
    if "404" in m:
        return "服务器上还没有版本清单（404）"
    if any(k in m for k in ("timed out", "getaddrinfo", "WinError 10060", "WinError 10061", "Name or service", "URLError", "No route")):
        return "连不上更新服务器，请检查网络"
    if "CERTIFICATE" in m.upper() or "SSL" in m.upper():
        return "安全连接失败（证书或代理问题）"
    return m.split("：", 1)[-1][:160]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------------ 主程序里的更新器
class Updater:
    def __init__(self, settings, version=APP_VERSION, get=http_get, frozen=None, exe=None, launcher=None):
        self.settings = settings                       # 有 .data 和 .update(patch) 的对象
        self.version = version
        self.get = get
        self.frozen = getattr(sys, "frozen", False) if frozen is None else frozen
        self.exe = exe or sys.executable
        self.launcher = launcher or _spawn
        self.lock = threading.Lock()
        self.stop_evt = threading.Event()
        self.dl_stop = threading.Event()
        self.state, self.info, self.error, self.file = "idle", None, "", None
        self.done = self.total = 0
        self.last_check = None
        self.quit_cb = None                            # 升级程序启动后由主程序退出
        self.notice = None                             # {"kind": "updated" | "rollback", ...}
        self.failed = set()                            # 升级失败回滚过的版本：自动模式不再自动下载
        self.started_ok = False
        self.started_timeout = 40                      # 等升级程序运行起来（单文件 exe 要先解包，慢的电脑要十几秒）
        self._startup_records()

    # ---- 启动时：读上次升级的结果
    def _startup_records(self):
        p = _read_json(pending_path())
        if p and p.get("version") == self.version and p.get("state") == "pending":
            self.notice = dict(kind="updated", version=self.version, frm=p.get("from"), notes=p.get("notes") or "")
        r = _read_json(result_path())
        if r and r.get("ok") is False and r.get("version"):
            self.failed.add(r["version"])
            if r.get("from") == self.version:
                self.notice = dict(kind="rollback", version=r.get("version"), frm=self.version, msg=r.get("msg") or "")
        threading.Thread(target=self._clean_downloads, daemon=True, name="update-clean").start()

    def _clean_downloads(self):
        """删掉不比当前版本新的下载文件（升级程序刚退出时可能还占用着，下次启动再删）。"""
        time.sleep(30)
        try:
            for fn in os.listdir(download_dir()):
                m = re.search(r"(\d+(?:\.\d+){1,3})\.exe(\.part)?$", fn)
                if fn.endswith(".part") or not m or not is_newer(m.group(1), self.version):
                    _remove(os.path.join(download_dir(), fn))
        except OSError:
            pass

    def mode(self):
        m = self.settings.data.get("update_mode")
        return m if m in MODES else "auto"

    def mark_ok(self):
        """新版本界面第一次取到数据：告诉升级程序启动成功。"""
        if self.started_ok:
            return
        self.started_ok = True
        p = _read_json(pending_path())
        if p and p.get("version") == self.version and p.get("state") == "pending":
            p.update(state="ok", ok_at=time.time())
            _write_json(pending_path(), p)
            logging.info("升级到 %s 成功（从 %s）", self.version, p.get("from"))

    def ack(self):
        if self.notice and self.notice.get("kind") == "rollback":
            _remove(result_path())
        self.notice = None

    # ---- 状态（随 /api/data 每秒发给网页）
    def status(self):
        i = self.info or {}
        return dict(state=self.state, mode=self.mode(), current=self.version,
                    label=APP_LABEL if self.version == APP_VERSION else self.version, latest=i.get("version"), date=i.get("date"),
                    notes=i.get("notes") if self.state in ("available", "downloading", "ready", "applying") else None,
                    page=i.get("page") or UPDATE_RELEASES_PAGE, size=i.get("size") or self.total or None,
                    done=self.done, total=self.total, error=self.error, last_check=self.last_check,
                    skipped=bool(i.get("version")) and self.settings.data.get("update_skip") == i.get("version"),
                    failed=i.get("version") in self.failed, frozen=bool(self.frozen), notice=self.notice)

    # ---- 后台定时检查
    def start(self, delay=FIRST_DELAY):
        def loop():
            if self.stop_evt.wait(delay):
                return
            while not self.stop_evt.is_set():
                if self.mode() != "off" and self.state not in ("downloading", "ready", "applying"):
                    self.check(auto=True)
                self.stop_evt.wait(CHECK_EVERY)
        threading.Thread(target=loop, daemon=True, name="update-check").start()

    def stop(self):
        self.stop_evt.set(); self.dl_stop.set()

    def check(self, auto=False):
        with self.lock:
            if self.state in ("checking", "downloading", "applying"):
                return self.status()
            self.state, self.error = "checking", ""
        try:
            info = fetch_manifest(self.get)
        except Exception as exc:
            with self.lock:
                self.state, self.error = "error", str(exc)
                self.last_check = time.time()
            return self.status()
        with self.lock:
            self.last_check = time.time()
            if not is_newer(info["version"], self.version):
                self.state, self.info = "latest", info
                return self.status()
            if self.file and self.info and self.info.get("version") == info["version"] and os.path.isfile(self.file):
                self.state = "ready"
                return self.status()
            self.info, self.state = info, "available"
        logging.info("发现新版本 %s（当前 %s）", info["version"], self.version)
        skipped = self.settings.data.get("update_skip") == info["version"]
        if auto and self.mode() == "auto" and self.frozen and not skipped and info["version"] not in self.failed:
            self.download()
        return self.status()

    def skip(self):
        if self.info:
            self.settings.update({"update_skip": self.info["version"]})
        return self.status()

    def cancel(self):
        self.dl_stop.set()
        return self.status()

    def download(self, wait=False):
        with self.lock:
            if self.state not in ("available", "error") or not self.info or not is_newer(self.info["version"], self.version):
                return self.status()
            self.state, self.error, self.done, self.total = "downloading", "", 0, self.info.get("size") or 0
            self.dl_stop.clear()
        t = threading.Thread(target=self._download, args=(dict(self.info),), daemon=True, name="update-download")
        t.start()
        if wait:
            t.join()
        return self.status()

    def _download(self, info):
        d = download_dir()
        final = os.path.join(d, "PC_Resource_Monitor_Beta%s.exe" % info["version"])
        part = final + ".part"
        try:
            os.makedirs(d, exist_ok=True)
            if os.path.isfile(final) and sha256_file(final) == info["sha256"]:      # 以前下载过、校验通过
                ok = True
            else:
                def prog(done, total):
                    self.done, self.total = done, total or self.total
                self.get(info["url"], timeout=30, dest=part, progress=prog, stop=self.dl_stop)
                size = os.path.getsize(part)
                if info.get("size") and size != info["size"]:
                    raise ValueError("文件大小不符（%d / %d 字节），已丢弃" % (size, info["size"]))
                if sha256_file(part) != info["sha256"]:
                    raise ValueError("SHA256 校验不通过，文件可能损坏或被篡改，已丢弃")
                os.replace(part, final)
                ok = True
            if ok:
                with self.lock:
                    self.file, self.state = final, "ready"
                    self.done = self.total = os.path.getsize(final)
                logging.info("新版本 %s 已下载并校验：%s", info["version"], final)
        except Exception as exc:
            _remove(part)
            logging.warning("下载新版本失败：%s", exc)
            with self.lock:
                self.state = "available" if isinstance(exc, InterruptedError) else "error"
                self.error = "" if isinstance(exc, InterruptedError) else _friendly(exc)

    def apply(self, relaunch_args=None):
        """启动升级程序（下载好的新 exe），由调用方随后退出主程序。返回 (ok, 消息)。"""
        with self.lock:
            if self.state != "ready" or not self.file or not os.path.isfile(self.file):
                return False, "新版本还没有下载完成"
            if not self.frozen:
                return False, "源码运行时不能自动替换，请到 Releases 页面下载"
            info = dict(self.info)
            self.state = "applying"
        try:
            if sha256_file(self.file) != info["sha256"]:
                raise ValueError("文件校验失败，请重新下载")
            args = ["--apply-update", "--target=" + os.path.abspath(self.exe), "--pid=%d" % os.getpid(),
                    "--version=" + info["version"], "--from=" + self.version,
                    "--relaunch=" + json.dumps(list(relaunch_args or []), ensure_ascii=False)]
            _write_json(os.path.join(download_dir(), "notes_%s.txt.json" % info["version"]), {"notes": info.get("notes") or ""})
            _remove(started_path())
            proc = self.launcher(self.file, args)
            logging.info("已启动升级程序 %s %s", self.file, args)
            if not self._wait_started(proc, info["version"]):
                try:
                    if proc is not None and proc.poll() is None:
                        proc.kill()
                except Exception:
                    pass
                raise RuntimeError("新版本程序没有运行起来（可能被杀毒软件拦截），已取消升级，当前版本继续运行")
        except Exception as exc:
            logging.exception("启动升级程序失败")
            with self.lock:
                self.state, self.error = "error", str(exc) if isinstance(exc, RuntimeError) else "启动升级程序失败：%s" % exc
            return False, self.error
        return True, "正在升级到 %s，程序将自动重启" % info["version"]

    def _wait_started(self, proc, version):
        end = time.monotonic() + self.started_timeout
        while time.monotonic() < end:
            s = _read_json(started_path())
            if s and s.get("version") == version:
                return True
            if proc is not None and proc.poll() is not None and proc.returncode != 0:
                return False
            time.sleep(0.2)
        return False


def _spawn(exe, args, cwd=None):
    flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0          # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    return subprocess.Popen([exe] + list(args), cwd=cwd or os.path.dirname(exe), env=clean_env(), close_fds=True, creationflags=flags)


# ------------------------------------------------------------------ 升级程序（新 exe 带 --apply-update 运行）
def _arg(argv, name, default=None):
    for a in argv:
        if a.startswith("--" + name + "="):
            return a.split("=", 1)[1]
    return default


def wait_pid(pid, timeout):
    """等进程退出。返回 True = 已退出。"""
    if not pid:
        return True
    if os.name != "nt":
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                os.kill(pid, 0)
            except OSError:
                return True
            time.sleep(0.2)
        return False
    import ctypes
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x00100000, False, int(pid))                  # SYNCHRONIZE
    if not h:
        return True
    try:
        return k32.WaitForSingleObject(h, int(timeout * 1000)) == 0
    finally:
        k32.CloseHandle(h)


def _retry(fn, tries=20, delay=0.5):
    for i in range(tries):
        try:
            return fn()
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(delay)


def can_write_dir(d):
    try:
        fd, p = tempfile.mkstemp(prefix=".prm_w_", dir=d)
        os.close(fd); os.remove(p)
        return True
    except OSError:
        return False


def replace_exe(target, new_exe):
    """旧 exe 改名为 .bak（正在运行的 exe 也允许改名），新 exe 复制成旧文件名。失败时还原并抛出异常。返回 .bak 路径。"""
    bak = target + ".bak"
    if os.path.exists(bak):
        try:
            _retry(lambda: os.remove(bak), tries=6)
        except OSError:
            bak = "%s.%d.bak" % (target, int(time.time()))
    tmp = target + ".new"
    shutil.copyfile(new_exe, tmp)                                       # 先复制到同目录，后面两步都只是改名
    try:
        if os.path.exists(target):
            _retry(lambda: os.replace(target, bak))
        try:
            _retry(lambda: os.replace(tmp, target))
        except Exception:
            if os.path.exists(bak):
                os.replace(bak, target)
            raise
    finally:
        _remove(tmp)
    return bak


def rollback_exe(target, bak):
    if not bak or not os.path.exists(bak):
        return False
    def swap():
        if os.path.exists(target):
            os.remove(target)
        os.replace(bak, target)
    _retry(swap, tries=30)
    return True


def _kill_path(path, keep_pid=None):
    """结束从 path 运行的进程（新版本启动失败时）。"""
    try:
        import psutil
    except ImportError:
        return
    want = os.path.normcase(os.path.abspath(path))
    for p in psutil.process_iter(["pid", "exe"]):
        try:
            if p.info["pid"] != keep_pid and p.info["exe"] and os.path.normcase(p.info["exe"]) == want:
                p.kill()
        except Exception:
            pass


def _elevate(exe, args):
    import ctypes
    params = subprocess.list2cmdline(list(args))
    return ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, os.path.dirname(exe), 1) > 32


def apply_main(argv, spawn=None, confirm_timeout=CONFIRM_TIMEOUT, elevate=None, kill=None):
    """升级程序入口。返回进程退出码。"""
    spawn = spawn or _spawn
    elevate = elevate or _elevate
    kill = kill or _kill_path
    target = _arg(argv, "target")
    version, frm = _arg(argv, "version", "?"), _arg(argv, "from", "?")
    try:
        relaunch = json.loads(_arg(argv, "relaunch", "[]") or "[]")
        relaunch = [str(x) for x in relaunch] if isinstance(relaunch, list) else []
    except ValueError:
        relaunch = []
    pid = int(_arg(argv, "pid", "0") or 0)
    me = sys.executable
    _write_json(started_path(), dict(version=version, pid=os.getpid(), t=time.time()))      # 告诉主程序：升级程序已运行，可以退出
    logging.info("升级程序启动：%s → %s，目标 %s", frm, version, target)
    if not target or os.path.normcase(os.path.abspath(target)) == os.path.normcase(os.path.abspath(me)):
        logging.error("升级参数不对")
        return 2

    def fail(msg, restart_old=True):
        logging.error("升级失败：%s", msg)
        _write_json(result_path(), dict(ok=False, version=version, **{"from": frm}, msg=msg, t=time.time()))
        _remove(pending_path())
        if restart_old and os.path.isfile(target):
            try:
                spawn(target, relaunch)
            except Exception:
                logging.exception("重新启动旧版本失败")
        return 1

    if not wait_pid(pid, 30):
        logging.warning("旧版本 30 秒内没有退出，继续替换（正在运行的 exe 也可以改名）")
    d = os.path.dirname(os.path.abspath(target))
    if not can_write_dir(d):
        if "--elevated" in argv:
            return fail("没有写入权限：%s" % d)
        logging.info("程序所在文件夹需要管理员权限，请求授权")
        try:
            if elevate(me, [a for a in argv[1:] if not a.startswith("--pid=")] + ["--elevated"]):
                return 0
        except Exception:
            logging.exception("请求管理员授权失败")
        return fail("程序放在需要管理员权限的文件夹，授权被取消：%s" % d)
    try:
        bak = replace_exe(target, me)
    except Exception as exc:
        return fail("替换程序文件失败：%s" % exc)
    notes = (_read_json(os.path.join(download_dir(), "notes_%s.txt.json" % version)) or {}).get("notes", "")
    _write_json(pending_path(), dict(state="pending", version=version, **{"from": frm}, target=target, bak=bak, notes=notes[:20000], t=time.time()))
    try:
        proc = spawn(target, relaunch)
    except Exception as exc:
        proc = None
        logging.error("启动新版本失败：%s", exc)
    end = time.monotonic() + confirm_timeout
    ok, why = False, "新版本没有启动"
    while proc is not None and time.monotonic() < end:
        p = _read_json(pending_path())
        if p and p.get("state") == "ok":
            ok = True
            break
        if proc.poll() is not None:
            why = "新版本启动后退出了（退出码 %s）" % proc.returncode
            break
        time.sleep(0.5)
    else:
        if proc is not None:
            why = "新版本 %d 秒内没有完成启动" % confirm_timeout
    if ok:
        _write_json(result_path(), dict(ok=True, version=version, **{"from": frm}, t=time.time()))
        return 0
    try:
        if proc is not None and proc.poll() is None:
            proc.kill()
        kill(target)
        time.sleep(0.5)
        rollback_exe(target, bak)
    except Exception as exc:
        logging.exception("回滚失败")
        why += "；回滚失败：%s（旧版本在 %s）" % (exc, bak)
    return fail(why)
