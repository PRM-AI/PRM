"""本机 HTTP 服务：网页界面文件 + 数据接口 + 用户背景文件。只监听 127.0.0.1。

接口：
  GET  /api/data                 最近一次采集结果（每秒更新）
  GET  /api/settings             设置 + 已导入的自定义背景列表
  POST /api/settings             保存设置（JSON，局部合并）
  POST /api/toggle?name=LHM      启停 LHM / CPU-Z / GPU-Z
  POST /api/upload?name=xx.mp4   导入自定义背景（请求体为文件内容）
  POST /api/delete_bg?file=xx    删除自定义背景
  POST /api/upload_logo?name=x   设置状态栏徽章的自定义图标（图片或 GIF，请求体为文件内容）
  POST /api/reset_logo           状态栏徽章恢复默认图标
  POST /api/window?act=reset     重置窗口大小（重置布局）
  POST /api/fan_probe?act=start  风扇探测：开始 / act=cancel 取消（6.8.0）；act=auth 授权读取、auto_on / auto_off（6.8.2）
  POST /api/ec_push?token=x      EC 辅助进程推送风扇数据 / 探测进度（6.8.0，口令校验）
  GET  /api/update               在线升级状态（6.8.3，同时随 /api/data 每秒下发）
  POST /api/update?act=check     检查更新；act=download / cancel / skip / ack / apply（启动升级程序并退出）
  POST /api/open_url?url=x       用默认浏览器打开本项目的 Releases 页面
  GET  /media/<文件>             自定义背景文件（支持 Range，视频可流畅循环）
"""
import json, logging, mimetypes, os, re, shutil, sys, threading, time, uuid
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote

BASE = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "ResourceMonitor")
SETTINGS_PATH = os.path.join(BASE, "web_settings.json")
MEDIA_DIR = os.path.join(BASE, "backgrounds")
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
VIDEO_EXT = {".mp4", ".webm", ".m4v", ".mov"}
MAX_UPLOAD = 1024 * 2**20
MAX_LOGO = 20 * 2**20

for ext, typ in ((".mp4", "video/mp4"), (".m4v", "video/mp4"), (".webm", "video/webm"), (".mov", "video/quicktime"),
                 (".webp", "image/webp"), (".js", "text/javascript"), (".css", "text/css"), (".svg", "image/svg+xml")):
    mimetypes.add_type(typ, ext)

DEFAULT_SETTINGS = dict(ec_auto=True, theme="galaxy", gauge_color=None, panel_transparency=44, anim=False,
                        split=None, disk_cols=None, custom_bg=None, bg_fit="cover", bg_dim=0, bg_speed=1.0, geometry=None,
                        saver_on=False, saver_min=10, st_fold_open=False,
                        ui_skin="liquid", free_layout=None, free_z=None, sb_order=None, sb_pin=False,
                        sb_min=True, sb_taskbar=True, sb_edge="top", sb_t=0.5, sb_scale=1.0, sb_fit=False,
                        sb_fx=0.3, sb_fy=0.2, sb_logo=None, st_folds=None, sb_len=None, fan_hint_shown=False,
                        update_mode="auto", update_skip=None, hw_tpl="huanlan", hw_quality="balance", hw_fps=0, hw_backend="auto")


class Settings:
    def __init__(self):
        self._lock = threading.Lock()
        self.data = dict(DEFAULT_SETTINGS)
        try:
            with open(SETTINGS_PATH, encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                self.data.update({k: v for k, v in saved.items() if k in DEFAULT_SETTINGS or k == "backgrounds"})
        except (OSError, ValueError):
            self._import_575()
        self.data.setdefault("backgrounds", [])
        self.data["backgrounds"] = [b for b in self.data["backgrounds"]
                                    if isinstance(b, dict) and os.path.isfile(os.path.join(MEDIA_DIR, b.get("file", "")))]

    def _import_575(self):
        """第一次运行：沿用 5.75 的主题、透明度、仪表颜色、动画开关。"""
        try:
            with open(os.path.join(BASE, "layout.json"), encoding="utf-8") as f:
                old = json.load(f)
        except (OSError, ValueError):
            return
        if not isinstance(old, dict):
            return
        if old.get("theme") in ("galaxy", "deepblue", "aurora", "classic"):
            self.data["theme"] = old["theme"]
        elif isinstance(old.get("theme"), str) and "red" in old["theme"]:
            self.data["theme"] = "esports"
        tr = old.get("panel_transparency")
        if isinstance(tr, (int, float)) and 0 <= tr <= 100:
            self.data["panel_transparency"] = int(tr)
        gc = old.get("gauge_color")
        if isinstance(gc, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", gc):
            self.data["gauge_color"] = gc.lower()
        self.data["anim"] = old.get("galaxy_anim") is True

    def update(self, patch):
        with self._lock:
            for k, v in patch.items():
                if k in DEFAULT_SETTINGS:
                    self.data[k] = v
            self.save()

    def save(self):
        try:
            os.makedirs(BASE, exist_ok=True)
            tmp = SETTINGS_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, SETTINGS_PATH)
        except OSError:
            logging.exception("保存设置失败")

    def add_background(self, name, data_file):
        ext = os.path.splitext(name)[1].lower()
        kind = "video" if ext in VIDEO_EXT else "image"
        fn = uuid.uuid4().hex[:12] + ext
        os.makedirs(MEDIA_DIR, exist_ok=True)
        shutil.move(data_file, os.path.join(MEDIA_DIR, fn))
        item = dict(file=fn, name=os.path.splitext(os.path.basename(name))[0][:40], type=kind)
        with self._lock:
            self.data["backgrounds"].append(item)
            self.save()
        return item

    def set_logo(self, name, data_file):
        """状态栏徽章的自定义图标：存进 backgrounds 文件夹（不进背景列表），替换掉上一张。"""
        ext = os.path.splitext(name)[1].lower()
        fn = "logo_" + uuid.uuid4().hex[:12] + ext
        os.makedirs(MEDIA_DIR, exist_ok=True)
        shutil.move(data_file, os.path.join(MEDIA_DIR, fn))
        with self._lock:
            old = self.data.get("sb_logo")
            self.data["sb_logo"] = fn
            self.save()
        self._remove_logo(old)
        return {"file": fn}

    def reset_logo(self):
        with self._lock:
            old = self.data.get("sb_logo")
            self.data["sb_logo"] = None
            self.save()
        self._remove_logo(old)

    @staticmethod
    def _remove_logo(fn):
        if fn and os.path.basename(fn).startswith("logo_"):
            try:
                os.remove(os.path.join(MEDIA_DIR, os.path.basename(fn)))
            except OSError:
                pass

    def delete_background(self, fn):
        with self._lock:
            self.data["backgrounds"] = [b for b in self.data["backgrounds"] if b["file"] != fn]
            if self.data.get("custom_bg") == fn:
                self.data["custom_bg"] = None
            self.save()
        try:
            os.remove(os.path.join(MEDIA_DIR, os.path.basename(fn)))
        except OSError:
            pass


class App:
    """把采集泵、设置和窗口控制交给 HTTP 处理器使用。"""

    def __init__(self, collector, web_dir):
        self.collector = collector
        self.web_dir = web_dir
        self.settings = Settings()
        self.latest = None
        # /api/data 直接发送采集泵预序列化的快照，避免每个 HTTP 请求重复 json.dumps。
        self.latest_json = b"{}"
        self.last_hit = time.monotonic()
        self.window_ctl = None          # pywebview 模式下由 main.py 设置：callable(act)
        self.stop_evt = threading.Event()
        self._paused = False
        self.request_quit = None        # 6.8.3：升级程序启动后退出主程序（main.py 设置）
        from updater import Updater
        self.updater = Updater(self.settings)
        self._first_hit = False
        threading.Thread(target=self._pump, daemon=True, name="pump").start()

    def on_data_hit(self):
        """网页取数据。第一次取到 = 界面已正常启动（升级后告诉升级程序新版本可用）。"""
        self.last_hit = time.monotonic()
        if not self._first_hit:
            self._first_hit = True
            try:
                self.updater.mark_ok()
            except Exception:
                logging.exception("确认升级结果失败")

    def update_action(self, act):
        u = self.updater
        if act == "check":
            threading.Thread(target=u.check, daemon=True, name="update-check-now").start()
        elif act == "download":
            u.download()
        elif act == "cancel":
            u.cancel()
        elif act == "skip":
            u.skip()
        elif act == "ack":
            u.ack()
        elif act == "apply":
            ok, msg = u.apply([a for a in sys.argv[1:] if a.startswith("--") and not a.startswith("--updated")])
            if ok:
                def quit_later():
                    time.sleep(0.8)
                    try:
                        if self.request_quit:
                            self.request_quit()
                    finally:
                        time.sleep(10)
                        os._exit(0)             # 窗口没能正常关闭时兜底退出，升级程序在等本进程退出
                threading.Thread(target=quit_later, daemon=True, name="update-quit").start()
            return dict(ok=ok, msg=msg, update=u.status())
        return dict(ok=True, update=u.status())

    def _pump(self):
        """每秒采集一次；前端超过 IDLE_SEC 未请求则暂停重型采集与 LHM 轮询。"""
        IDLE_SEC = 5.0
        nxt = time.monotonic()
        while not self.stop_evt.is_set():
            # 网页隐藏 / 最小化后前端停止轮询 → last_hit 过期 → 进入暂停
            idle = time.monotonic() - self.last_hit > IDLE_SEC
            if idle != self._paused:
                self._paused = idle
                try:
                    self.collector.set_paused(idle)
                except Exception:
                    logging.exception("设置采集暂停状态失败")
                logging.info("采集泵 %s", "暂停（无前端请求）" if idle else "恢复")
            if not idle or self.latest is None:
                try:
                    snapshot = self.collector.sample()
                    try:
                        snapshot["update"] = self.updater.status()      # 6.8.3：在线升级状态随数据每秒发给网页
                    except Exception:
                        logging.exception("读取升级状态失败")
                    payload = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    self.latest = snapshot
                    self.latest_json = payload
                except Exception:
                    logging.exception("采集失败")
            nxt += 1.0
            self.stop_evt.wait(max(0.05, nxt - time.monotonic()))
            if nxt < time.monotonic() - 2:
                nxt = time.monotonic()


def make_server(app, port=0):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        # ---------------- 工具
        def _send(self, code, body=b"", ctype="application/json; charset=utf-8", extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _is_local_origin(self):
            origin = (self.headers.get("Origin") or "").strip().lower()
            if not origin or origin == "null":
                return True
            u = urlparse(origin)
            return u.hostname in ("127.0.0.1", "localhost", "::1")

        def _safe_int(self, val, default=0):
            try:
                return int(val or default)
            except (TypeError, ValueError):
                return default

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

        def _file(self, path):
            try:
                size = os.path.getsize(path)
            except OSError:
                return self._send(404, b"not found", "text/plain")
            ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
            start, end = 0, size - 1
            rng = self.headers.get("Range")
            m = re.match(r"bytes=(\d*)-(\d*)", rng or "")
            code = 200
            if m and size:
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:
                    start = max(0, size - int(m.group(2) or 0))
                end = min(end, size - 1)
                if start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                code = 206
            length = end - start + 1
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-cache" if path.endswith((".html", ".js", ".css")) else "max-age=86400")
            if code == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if self.command == "HEAD":
                return
            try:
                with open(path, "rb") as f:
                    f.seek(start)
                    left = length
                    while left > 0:
                        chunk = f.read(min(256 * 1024, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
            except (ConnectionError, OSError):
                pass

        def _body(self, limit=4 * 2**20):
            n = self._safe_int(self.headers.get("Content-Length"), 0)
            if n > limit:
                raise ValueError("请求过大")
            return self.rfile.read(n) if n else b""

        # ---------------- 路由
        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            u = urlparse(self.path)
            p = unquote(u.path)
            if p == "/api/data":
                app.on_data_hit()
                # latest_json 是不可变 bytes；赋值为原子引用替换，读端无需持锁。
                return self._send(200, app.latest_json, extra={"X-Content-Type-Options": "nosniff"})
            if p == "/api/settings":
                return self._json(app.settings.data)
            if p == "/api/update":
                return self._json(app.updater.status())
            if p.startswith("/media/"):
                return self._file(os.path.join(MEDIA_DIR, os.path.basename(p)))
            if p in ("/", ""):
                p = "/index.html"
            if p == "/index.html":
                from process import splash
                splash.stage("page")
                splash.ready_after(12)             # 网页脚本异常时的兜底
            full = os.path.realpath(os.path.join(app.web_dir, p.lstrip("/")))
            if os.path.commonpath((os.path.realpath(app.web_dir), full)) != os.path.realpath(app.web_dir):
                return self._send(403, b"forbidden", "text/plain")
            return self._file(full)

        def do_POST(self):
            if not self._is_local_origin():
                return self._json({"error": "forbidden origin"}, 403)
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                if u.path == "/api/settings":
                    patch = json.loads(self._body() or b"{}")
                    if isinstance(patch, dict):
                        app.settings.update(patch)
                    return self._json({"ok": True})
                if u.path == "/api/toggle":
                    app.collector.toggle(q.get("name", ""))
                    return self._json({"ok": True})
                if u.path == "/api/upload":
                    name = os.path.basename(q.get("name", "background"))
                    ext = os.path.splitext(name)[1].lower()
                    if ext not in IMAGE_EXT | VIDEO_EXT:
                        return self._json({"error": "不支持的文件类型：" + ext}, 400)
                    n = self._safe_int(self.headers.get("Content-Length"), 0)
                    if n <= 0 or n > MAX_UPLOAD:
                        return self._json({"error": "文件为空或超过 1 GB"}, 400)
                    os.makedirs(MEDIA_DIR, exist_ok=True)
                    tmp = os.path.join(MEDIA_DIR, ".upload_" + uuid.uuid4().hex)
                    with open(tmp, "wb") as f:
                        left = n
                        while left > 0:
                            chunk = self.rfile.read(min(1024 * 1024, left))
                            if not chunk:
                                break
                            f.write(chunk)
                            left -= len(chunk)
                    if left:
                        try:
                            os.remove(tmp)
                        except OSError:
                            pass
                        return self._json({"error": "上传中断"}, 400)
                    return self._json(app.settings.add_background(name, tmp))
                if u.path == "/api/upload_logo":
                    name = os.path.basename(q.get("name", "logo.png"))
                    ext = os.path.splitext(name)[1].lower()
                    if ext not in IMAGE_EXT:
                        return self._json({"error": "徽章图标只支持图片或 GIF：" + ext}, 400)
                    n = self._safe_int(self.headers.get("Content-Length"), 0)
                    if n <= 0 or n > MAX_LOGO:
                        return self._json({"error": "文件为空或超过 20 MB"}, 400)
                    os.makedirs(MEDIA_DIR, exist_ok=True)
                    tmp = os.path.join(MEDIA_DIR, ".upload_" + uuid.uuid4().hex)
                    data = self.rfile.read(n)
                    if len(data) != n:
                        return self._json({"error": "上传中断"}, 400)
                    with open(tmp, "wb") as f:
                        f.write(data)
                    return self._json(app.settings.set_logo(name, tmp))
                if u.path == "/api/reset_logo":
                    app.settings.reset_logo()
                    return self._json({"ok": True})
                if u.path == "/api/delete_bg":
                    app.settings.delete_background(q.get("file", ""))
                    return self._json({"ok": True})
                if u.path == "/api/fan_probe":          # 6.8.0：风扇探测 开始 / 取消
                    ec = app.collector.ec
                    act = q.get("act")
                    if act in ("auto_on", "auto_off"):          # 6.8.2：启动时自动读取 开 / 关
                        ec.set_auto(act == "auto_on")
                        return self._json({"ok": True})
                    if act == "auth":                           # 6.8.2：授权读取（UAC，同时注册免授权计划任务）
                        return self._json({"ok": bool(ec.authorize())})
                    probe = ec.start_probe() if act == "start" else ec.cancel_probe()
                    return self._json({"ok": True, "probe": probe})
                if u.path == "/api/ec_push":            # 6.8.0：EC 辅助进程推送数据（带随机口令）
                    ec = app.collector.ec
                    if not ec.check_token(q.get("token", "")):
                        return self._json({"error": "forbidden"}, 403)
                    n = self._safe_int(self.headers.get("Content-Length"), 0)
                    if n <= 0 or n > 1024 * 1024:
                        return self._json({"error": "bad size"}, 400)
                    data = json.loads(self.rfile.read(n) or b"{}")
                    return self._json(ec.on_push(data if isinstance(data, dict) else {}))
                if u.path == "/api/update":             # 6.8.3：在线升级 check / download / cancel / skip / ack / apply
                    return self._json(app.update_action(q.get("act", "")))
                if u.path == "/api/open_url":           # 6.8.3：用默认浏览器打开 Releases 页面（只允许本项目的 GitHub 地址）
                    from updater import UPDATE_RELEASES_PAGE
                    url = q.get("url", "")
                    if not url.startswith(UPDATE_RELEASES_PAGE):
                        return self._json({"error": "forbidden"}, 403)
                    import webbrowser
                    webbrowser.open(url)
                    return self._json({"ok": True})
                if u.path == "/api/splash_ready":       # 6.9.5F 节日特别版：网页已显示出数据，启动动画可以收尾
                    from process import splash
                    return self._json({"ok": splash.ready()})
                if u.path == "/api/window":
                    res = app.window_ctl(q.get("act", ""), q) if app.window_ctl else None
                    return self._json(dict(ok=True, **(res or {})))
            except Exception as exc:
                logging.exception("接口出错 %s", u.path)
                return self._json({"error": str(exc)}, 500)
            self._send(404, b"not found", "text/plain")

    class LocalThreadingHTTPServer(ThreadingHTTPServer):
        # 本地单窗口服务：线程随请求结束，不因关闭时等待空闲 keep-alive 线程。
        daemon_threads = True
        block_on_close = False
        request_queue_size = 16

    srv = LocalThreadingHTTPServer(("127.0.0.1", port), H)
    srv.daemon_threads = True
    return srv
