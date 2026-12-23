"""PC Resource Monitor（电脑资源监视器）Beta 6.9.3 网页版

界面：web/ 下的 HTML/CSS/JS，用 pywebview 在 Windows 上通过 WebView2（Edge 内核）显示，
      背景图片 / 视频由显卡解码和合成。
后台：collector.py（沿用 5.75 的采集代码）+ server.py（本机 HTTP 接口）。

  网页版.exe              WebView2 窗口（默认）
  网页版.exe --browser    改用 Edge 应用窗口显示（WebView2 不可用时自动改用此方式）
"""
import json, logging, os, sys, threading, time

from process import splash               # 6.9.5F 节日特别版：向启动动画汇报加载进度

try:
    from config import APP_TITLE
except Exception:
    APP_TITLE = "PC Resource Monitor Beta 6.9.3"


def base_dir():
    return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


WEB_DIR = os.path.join(base_dir(), "web")


def _idle_ms():
    """距离最后一次鼠标 / 键盘操作的毫秒数（系统级）。"""
    import ctypes
    from ctypes import wintypes

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]
    li = LASTINPUTINFO(); li.cbSize = ctypes.sizeof(li)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
        return 0
    return (ctypes.windll.kernel32.GetTickCount() - li.dwTime) & 0xFFFFFFFF


def _input_watch(on_input, token=None, tokref=None, grace=1.2, move_px=12):
    """屏保期间检测：鼠标移动超过 move_px 像素，或任何按键 / 鼠标键按下 → on_input(token)。
    用 GetCursorPos / GetAsyncKeyState 全局检测，窗口没焦点也能退出。"""
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes
    u32 = ctypes.windll.user32

    def alive():
        return tokref is None or tokref.get("watch") == token

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    def run():
        time.sleep(grace)
        pt = wintypes.POINT()
        u32.GetCursorPos(ctypes.byref(pt))
        x0, y0 = pt.x, pt.y
        li = LASTINPUTINFO(); li.cbSize = ctypes.sizeof(li)
        u32.GetLastInputInfo(ctypes.byref(li))
        last = li.dwTime
        for vk in range(1, 255):                 # 清掉之前的按键记录
            u32.GetAsyncKeyState(vk)
        while alive():
            time.sleep(0.1)
            u32.GetLastInputInfo(ctypes.byref(li))
            if li.dwTime == last:                # 没有任何输入，不用逐个查按键
                continue
            last = li.dwTime
            if u32.GetCursorPos(ctypes.byref(pt)) and abs(pt.x - x0) + abs(pt.y - y0) > move_px:
                break
            if any(u32.GetAsyncKeyState(vk) & 0x8001 for vk in range(1, 255)):
                break
        if alive():
            on_input(token)
    threading.Thread(target=run, daemon=True, name="saver-input").start()


def _ui_call(window, fn, fallback=None, timeout=4.0):
    """在 WinForms 界面线程里执行 fn。
    窗口属性（如 TopMost）必须在界面线程里改：在后台线程直接改，会和界面线程互相等待，程序卡死“未响应”。"""
    try:
        from webview.platforms.winforms import BrowserView
        from System import Func, Type
    except ImportError:
        if fallback:
            fallback()
        return
    try:
        form = BrowserView.instances.get(window.uid)
        if form is None:
            return
        if not form.InvokeRequired:
            fn(); return
        # 6.7.5：BeginInvoke + 超时等待。界面线程忙时后台线程最多等 timeout 秒，不会互相死等
        ar = form.BeginInvoke(Func[Type](fn))
        if ar.AsyncWaitHandle.WaitOne(int(timeout * 1000)):
            form.EndInvoke(ar)
        else:
            logging.warning("界面线程 %.0f 秒内没有响应，跳过等待", timeout)
    except Exception:
        logging.exception("界面线程调用失败")


def _ui_post(window, fn):
    """6.8.1：把 fn 投递到界面线程执行，不等待结果（拖动、调整长度时每帧调用，不能让 HTTP 线程排队等界面线程）。"""
    try:
        from webview.platforms.winforms import BrowserView
        from System import Func, Type
        form = BrowserView.instances.get(window.uid)
        if form is None:
            return False

        def safe():
            try:
                fn()
            except Exception:
                logging.exception("界面线程任务失败")
        if not form.InvokeRequired:
            safe()
        else:
            form.BeginInvoke(Func[Type](safe))
        return True
    except Exception:
        logging.exception("投递界面线程任务失败")
        return False


def _set_topmost(window, on):
    def fn():
        from webview.platforms.winforms import BrowserView
        BrowserView.instances[window.uid].TopMost = on
    _ui_call(window, fn, fallback=lambda: setattr(window, "on_top", on))   # 非 Windows（测试用）


def _work_area(hwnd=None):
    """窗口所在显示器的工作区（不含任务栏），物理像素 (left, top, right, bottom)。"""
    import ctypes
    from ctypes import wintypes

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
    u32 = ctypes.windll.user32
    mon = u32.MonitorFromWindow(wintypes.HWND(hwnd or 0), 2)      # MONITOR_DEFAULTTONEAREST
    mi = MONITORINFO(); mi.cbSize = ctypes.sizeof(mi)
    if mon and u32.GetMonitorInfoW(mon, ctypes.byref(mi)):
        r = mi.rcWork
        return r.left, r.top, r.right, r.bottom
    return 0, 0, u32.GetSystemMetrics(0), u32.GetSystemMetrics(1)


def _form_hwnd(window, box):
    """取 pywebview 窗口的 Win32 句柄（在界面线程里读，结果放进 box）。"""
    def fn():
        from webview.platforms.winforms import BrowserView
        box["hwnd"] = int(BrowserView.instances[window.uid].Handle.ToInt64())
    _ui_call(window, fn)
    return box.get("hwnd")


SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_ASYNC = 0x1, 0x2, 0x4, 0x10, 0x4000


def _move_only(hwnd, x, y):
    """6.8.1：只移动位置。不改尺寸（避免 WebView2 每次都重新排版）、不改层级、不激活；
    SWP_ASYNCWINDOWPOS：投递给窗口所在线程执行，调用方不等待。"""
    import ctypes
    from ctypes import wintypes
    u32 = ctypes.windll.user32
    u32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    u32.SetWindowPos(hwnd, None, int(x), int(y), 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNC)


def _window_rect(hwnd):
    import ctypes
    from ctypes import wintypes
    r = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def _cursor_pos():
    import ctypes
    from ctypes import wintypes
    pt = wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def _place(hwnd, x, y, w, h):
    import ctypes
    from ctypes import wintypes
    u32 = ctypes.windll.user32
    u32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    # HWND_TOPMOST，SWP_NOACTIVATE：保持在最上层，但不抢走当前程序的焦点
    u32.SetWindowPos(hwnd, wintypes.HWND(-1), int(x), int(y), int(w), int(h), 0x0010)


def _form_region(hwnd, rects):
    """6.7.6 修订：用 WinForms 的 Form.Region 设置裁剪区域（WinForms 自己维护，不会被窗口样式变化重置）。
    rects=[(x, y, w, h, r), ...]；空列表取消裁剪。必须在界面线程里调用；成功返回 True。"""
    try:
        from System import IntPtr
        from System.Windows.Forms import Control
        from System.Drawing import Region, RectangleF
        from System.Drawing.Drawing2D import GraphicsPath, FillMode
    except Exception:
        return False
    form = Control.FromHandle(IntPtr(int(hwnd)))
    if form is None:
        return False
    if not rects:
        form.Region = None
        return True
    path = GraphicsPath(FillMode.Winding)               # Winding：多块区域重叠时取并集
    for x, y, w, h, r in rects:
        x, y, w, h = float(x), float(y), float(w), float(h)
        d = float(min(2 * r, w, h))
        if d <= 1:
            path.AddRectangle(RectangleF(x, y, w, h))
            continue
        path.StartFigure()
        path.AddArc(x, y, d, d, 180.0, 90.0)
        path.AddArc(x + w - d, y, d, d, 270.0, 90.0)
        path.AddArc(x + w - d, y + h - d, d, d, 0.0, 90.0)
        path.AddArc(x, y + h - d, d, d, 90.0, 90.0)
        path.CloseFigure()
    form.Region = Region(path)
    return True


def _set_region(hwnd, w, h, radius, ox=0, oy=0, extra=None):
    """把窗口裁成圆角矩形（w=0 时取消裁剪）。ox/oy：状态栏在窗口里的偏移；
    extra=(x, y, w, h, r)：再并上一块圆角矩形。优先用 WinForms Region，失败时退回 Win32 SetWindowRgn。"""
    try:
        rects = ([(ox, oy, w, h, radius)] + ([tuple(extra)] if extra else [])) if w else []
        if _form_region(hwnd, rects):
            return
    except Exception:
        logging.exception("WinForms 裁剪区域设置失败，改用 Win32")
    import ctypes
    from ctypes import wintypes
    u32, gdi = ctypes.windll.user32, ctypes.windll.gdi32
    u32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HANDLE, wintypes.BOOL]
    gdi.CreateRoundRectRgn.restype = wintypes.HANDLE
    gdi.CombineRgn.argtypes = [wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE, ctypes.c_int]
    gdi.DeleteObject.argtypes = [wintypes.HANDLE]
    rr = lambda x, y, w_, h_, r: gdi.CreateRoundRectRgn(int(x), int(y), int(x + w_) + 1, int(y + h_) + 1, int(r) * 2, int(r) * 2)
    rgn = rr(ox, oy, w, h, radius) if w else None
    if rgn and extra:
        m = rr(*extra)
        gdi.CombineRgn(rgn, rgn, m, 2)                      # RGN_OR
        gdi.DeleteObject(m)
    u32.SetWindowRgn(hwnd, rgn, True)                     # 区域交给系统管理，不再删除


def run_webview(app, url):
    import webview
    geo = app.settings.data.get("geometry") or {}
    kw = dict(width=1280, height=740)
    try:
        if geo.get("w") and geo.get("h"):
            kw.update(width=max(900, int(geo["w"])), height=max(560, int(geo["h"])))
        if geo.get("x") is not None and geo.get("y") is not None and -50 < int(geo["x"]) < 6000 and -50 < int(geo["y"]) < 4000:
            kw.update(x=int(geo["x"]), y=int(geo["y"]))
    except (TypeError, ValueError):
        pass
    splash.stage("window")
    window = webview.create_window(APP_TITLE + " 节日特别版", url=url, min_size=(900, 560), background_color="#05040a",
                                   maximized=bool(geo.get("max")), **kw)
    state = {"max": bool(geo.get("max")), "full": False}
    # 6.7.5：最小化时把主窗口自己切换成小状态栏（无边框、置顶、圆角裁剪、只有状态栏大小），还原时恢复原样。
    # 6.7.4 另开第二个透明 WebView2 窗口的做法在部分电脑上只显示灰白空窗口，已改掉；也省掉一个浏览器进程。
    ms = {"on": False, "tabs": [], "hwnd": None, "geo": None, "saved": None}

    def main_hwnd():
        if not ms["hwnd"]:
            ms["hwnd"] = _form_hwnd(window, {})
        return ms["hwnd"]

    def _compact(on):
        """在界面线程里切换主窗口外观：on=True 变成无边框置顶的小窗口，False 恢复原来的边框、大小和位置。"""
        def fn():
            from webview.platforms.winforms import BrowserView
            from System.Windows.Forms import FormBorderStyle, FormWindowState
            from System.Drawing import Size
            form = BrowserView.instances[window.uid]
            if on:
                ms["saved"] = dict(bounds=form.RestoreBounds if form.WindowState != FormWindowState.Normal else form.Bounds,
                                   state=form.WindowState, border=form.FormBorderStyle, minsize=form.MinimumSize)
                form.WindowState = FormWindowState.Normal
                form.MinimumSize = Size(40, 30)
                form.FormBorderStyle = getattr(FormBorderStyle, "None")
                form.TopMost = True
                if app.settings.data.get("sb_taskbar") is not False:
                    from process.taskbar import set_toolwindow
                    set_toolwindow(int(form.Handle.ToInt64()), True)     # 改完边框再改：WinForms 改边框时会重写扩展样式
            else:
                sv_ = ms["saved"] or {}
                _set_region(int(form.Handle.ToInt64()), 0, 0, 0)
                from process.taskbar import set_toolwindow
                set_toolwindow(int(form.Handle.ToInt64()), False)
                form.TopMost = False
                form.FormBorderStyle = sv_.get("border", FormBorderStyle.Sizable)
                form.MinimumSize = sv_.get("minsize", Size(900, 560))
                if sv_.get("bounds") is not None:
                    form.Bounds = sv_["bounds"]
                form.WindowState = sv_.get("state", FormWindowState.Normal)
                form.Activate()
        _ui_call(window, fn)

    ms_lock = threading.Lock()

    def _hide_icons_async(hwnd):
        """任务栏图标的处理放到独立线程：Explorer 或工具程序无响应时，不影响状态栏弹出和主程序。"""
        def run():
            try:
                from process.taskbar import hide_tool_icons, _taskbar_call
                if hwnd:
                    _taskbar_call([hwnd], 5)
                tabs = hide_tool_icons()
                if ms["on"]:
                    ms["tabs"] = tabs
                else:                                   # 已经还原了，马上把工具窗口放回来
                    from process.taskbar import restore_tool_icons
                    restore_tool_icons(tabs)
            except Exception:
                logging.exception("隐藏任务栏图标失败")
        threading.Thread(target=run, daemon=True, name="taskbar-hide").start()

    def mini_enter():
        """最小化 → 主窗口变成小状态栏；按设置隐藏主程序和 LHM / CPU-Z / GPU-Z 的任务栏图标。"""
        d = app.settings.data
        if sv["on"] or state["full"] or d.get("sb_min") is False:
            return
        if not ms_lock.acquire(blocking=False):          # 正在切换中，忽略重复的最小化事件
            return
        try:
            if ms["on"]:
                return
            ms["on"] = True
            state["fs_until"] = time.monotonic() + 2
            hwnd = main_hwnd()
            _compact(True)
            window.evaluate_js("window.rm && void rm.enterMini()")
            if d.get("sb_taskbar") is not False:
                _hide_icons_async(hwnd)
        except Exception:
            logging.exception("切换到小状态栏失败")
        finally:
            ms_lock.release()

    def mini_exit(open_settings=False, maximize=False):
        with ms_lock:
            if not ms["on"]:
                return
            ms["on"] = False
            state["fs_until"] = time.monotonic() + 2
            try:
                window.evaluate_js("window.rm && void rm.exitMini()" + ("; rm.openSettings()" if open_settings else ""))
                _compact(False)
                if maximize:
                    _maximize()
                tabs, ms["tabs"] = ms["tabs"], []
                hwnd = main_hwnd()

                def run():
                    from process.taskbar import restore_tool_icons, _taskbar_call
                    if hwnd:
                        _taskbar_call([hwnd], 4)
                    restore_tool_icons(tabs)
                threading.Thread(target=run, daemon=True, name="taskbar-restore").start()
            except Exception:
                logging.exception("还原主窗口失败")

    def _maximize():
        def fn():
            from webview.platforms.winforms import BrowserView
            from System.Windows.Forms import FormWindowState
            form = BrowserView.instances[window.uid]
            form.WindowState = FormWindowState.Maximized
            form.Activate()
        state["fs_until"] = time.monotonic() + 1
        _ui_call(window, fn, fallback=lambda: window.maximize())
        state["max"] = True

    def mini_geo(q):
        """按网页给出的状态栏尺寸和停靠边摆放窗口；hide=1 时把窗口推到屏幕外，只露出 3 像素。"""
        if not ms["on"]:
            return
        try:
            dpr = min(4.0, max(0.5, float(q.get("dpr") or 1)))
            w, h = int(round(float(q.get("w")) * dpr)), int(round(float(q.get("h")) * dpr))
            t = min(1.0, max(0.0, float(q.get("t") or 0.5)))
            rad = int(float(q.get("r") or 0) * dpr)
        except (TypeError, ValueError):
            return
        edge, hide = q.get("edge") or "top", q.get("hide") == "1"
        try:                                     # 6.7.6：右键菜单打开时窗口朝屏幕内侧加大 ex，并把菜单区域并进裁剪区域
            ex = int(round(float(q.get("ex") or 0) * dpr))
            menu = tuple(float(q.get(k)) * dpr for k in ("mx", "my", "mw", "mh", "mr")) if ex else None
        except (TypeError, ValueError):
            ex, menu = 0, None
        hwnd = main_hwnd()
        if not hwnd:
            return
        l, tp, r, b = _work_area(hwnd)
        W, H, peek = r - l, b - tp, 3
        if edge == "float":                       # 6.7.6：悬停在任意位置（fx / fy：左上角占工作区宽高的比例），不收起
            try:
                fx, fy = (min(1.0, max(0.0, float(q.get(k) or 0))) for k in ("fx", "fy"))
            except (TypeError, ValueError):
                fx, fy = 0.3, 0.2
            hide = False
            x = min(max(l, l + fx * W), r - w)
            y = min(max(tp, tp + fy * H), b - h)
        elif edge in ("left", "right"):
            y = min(max(tp, tp + t * H - h / 2), b - h)
            x = (l - w + peek if hide else l) if edge == "left" else (r - peek if hide else r - w)
        else:
            x = min(max(l, l + t * W - w / 2), r - w)
            y = (tp - h + peek if hide else tp) if edge == "top" else (b - peek if hide else b - h)
        ms["geo"] = (x, y, w, h)
        ox = oy = 0
        wx, wy, ww, wh = x, y, w, h
        grow = (q.get("mdir") if q.get("mdir") in ("top", "bottom") else "top") if edge == "float" else edge
        if ex and not hide:
            if grow == "top":
                wh = h + ex
            elif grow == "bottom":
                wy, wh, oy = y - ex, h + ex, ex
            elif grow == "left":
                ww = w + ex
            else:
                wx, ww, ox = x - ex, w + ex, ex

        def fn():
            _place(hwnd, wx, wy, ww, wh)
            # 裁成状态栏的圆角形状，四角透出桌面；菜单打开时并上菜单区域
            _set_region(hwnd, w, h, rad, ox, oy, menu if ex and not hide else None)
        _ui_call(window, fn)

    def mini_move(q):
        """网页驱动的拖动（原生拖动不可用时的退回方式）：只移动位置，异步执行，不等界面线程。"""
        hwnd = main_hwnd()
        if not ms["on"] or not hwnd or not ms["geo"]:
            return
        try:
            x, y = int(q.get("x")), int(q.get("y"))
        except (TypeError, ValueError):
            return
        _, _, w, h = ms["geo"]
        ms["geo"] = (x, y, w, h)
        _move_only(hwnd, x, y)

    def mini_drag(q):
        """6.8.1：Windows 原生拖动。鼠标已按下并移动后由网页请求；界面线程里释放网页的鼠标捕获，
        发 WM_NCLBUTTONDOWN + HTCAPTION，交给系统的窗口移动循环（和拖窗口标题栏一样，完全跟手），
        松开鼠标后循环返回，把窗口位置、鼠标位置、工作区交给网页判断吸附到边缘还是悬停。"""
        hwnd = main_hwnd()
        if not ms["on"] or not hwnd or ms.get("dragging"):
            return False
        ms["dragging"] = True

        def done():
            try:
                wx, wy, wr, wb = _window_rect(hwnd)
                cx, cy = _cursor_pos()
                l, tp, r, b = _work_area(hwnd)
                if ms["geo"]:
                    _, _, w, h = ms["geo"]
                    ms["geo"] = (wx, wy, w, h)
                info = dict(wx=wx, wy=wy, ww=wr - wx, wh=wb - wy, cx=cx, cy=cy, l=l, t=tp, r=r, b=b)
                window.evaluate_js("window.rm && void rm.miniDragEnd(%s)" % json.dumps(info))
            except Exception:
                logging.exception("原生拖动收尾失败")

        def fn():
            import ctypes
            from ctypes import wintypes
            u32 = ctypes.windll.user32
            try:
                u32.ReleaseCapture()
                u32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
                u32.SendMessageW(hwnd, 0x00A1, 2, 0)          # WM_NCLBUTTONDOWN, HTCAPTION：进入系统拖动循环，松开鼠标才返回
            finally:
                ms["dragging"] = False
                threading.Thread(target=done, daemon=True, name="mini-drag-done").start()
        if not _ui_post(window, fn):
            ms["dragging"] = False
            return False
        return True

    def mini_span(q):
        """6.8.1：开始调整长度时把窗口一次性放大到最长（左上角不动），之后拖动中只改裁剪区域，不再反复改窗口尺寸。"""
        hwnd = main_hwnd()
        if not ms["on"] or not hwnd or not ms["geo"]:
            return
        try:
            w, h, cw, ch = (int(float(q.get(k))) for k in ("w", "h", "cw", "ch"))
            rad = int(float(q.get("r") or 0))
        except (TypeError, ValueError):
            return
        x, y, _, _ = ms["geo"]
        ms["geo"] = (x, y, w, h)

        def fn():
            import ctypes
            from ctypes import wintypes
            u32 = ctypes.windll.user32
            u32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
            u32.SetWindowPos(hwnd, None, 0, 0, w, h, SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE)
            _set_region(hwnd, cw, ch, rad)
        _ui_post(window, fn)

    clip = {"want": None, "posted": False}

    def mini_clip(q):
        """6.8.1：调整长度时只更新裁剪区域（圆角矩形）。界面线程忙时合并：只执行最新的一次。"""
        hwnd = main_hwnd()
        if not ms["on"] or not hwnd:
            return
        try:
            clip["want"] = (int(float(q.get("w"))), int(float(q.get("h"))), int(float(q.get("r") or 0)))
        except (TypeError, ValueError):
            return
        if clip["posted"]:
            return
        clip["posted"] = True

        def fn():
            clip["posted"] = False
            w, h, r = clip["want"]
            _set_region(hwnd, w, h, r)
        if not _ui_post(window, fn):
            clip["posted"] = False

    window.events.minimized += lambda: threading.Thread(target=mini_enter, daemon=True).start()

    def ctl(act):
        if act in ("fullscreen", "exit_fullscreen"):
            # 无边框全屏：pywebview 按窗口所在屏幕的分辨率铺满，网页按新尺寸自动排版
            want = act == "fullscreen"
            if want != state["full"]:
                state["fs_until"] = time.monotonic() + 1.5; window.toggle_fullscreen()
                state["full"] = want
            return {"native": True, "full": state["full"]}
        if act == "reset":
            if state["full"]:
                state["fs_until"] = time.monotonic() + 1.5; window.toggle_fullscreen()
                state["full"] = False
            try:
                if state["max"]:
                    window.restore()
                window.resize(1280, 740)
            except Exception:
                logging.exception("重置窗口失败")

    # ---------------- 屏保模式 ----------------
    sv = {"on": False, "was_full": False, "was_max": False, "watch": 0}

    def saver_enter():
        if sv["on"]:
            return
        sv.update(on=True, was_full=state["full"], was_max=state["max"])
        sv["watch"] += 1
        try:
            window.restore() if not state["max"] else None
            window.show()
            if not state["full"]:
                state["fs_until"] = time.monotonic() + 1.5; window.toggle_fullscreen()
                state["full"] = True
            _set_topmost(window, True)
            window.evaluate_js("window.rm && rm.saver(true)")
        except Exception:
            logging.exception("进入屏保模式失败")
        _input_watch(saver_exit, token=sv["watch"], tokref=sv)

    def saver_exit(token=None):
        if not sv["on"] or (token is not None and token != sv["watch"]):
            return
        sv["on"] = False
        sv["watch"] += 1
        try:
            _set_topmost(window, False)
            if state["full"] and not sv["was_full"]:
                state["fs_until"] = time.monotonic() + 1.5; window.toggle_fullscreen()
                state["full"] = False
            window.evaluate_js("window.rm && rm.saver(false)")
        except Exception:
            logging.exception("退出屏保模式失败")

    def idle_loop():
        while True:
            time.sleep(2)
            try:
                d = app.settings.data
                if sv["on"] or ms["on"] or not d.get("saver_on"):
                    continue
                mins = min(120, max(5, int(d.get("saver_min") or 10)))
                if _idle_ms() >= mins * 60000:
                    saver_enter()
            except Exception:
                logging.exception("屏保计时出错")
    if os.name == "nt":
        threading.Thread(target=idle_loop, daemon=True, name="saver-idle").start()

    def ctl2(act, q=None):
        q = q or {}
        if act == "mini_restore":
            threading.Thread(target=mini_exit, args=(q.get("settings") == "1", q.get("max") == "1"), daemon=True).start()
            return {"native": True}
        if act == "maximize":
            threading.Thread(target=_maximize, daemon=True).start()
            return {"native": True}
        if act == "quit":                         # 右键菜单“退出程序”：和点窗口关闭按钮一样走 on_closing 收尾
            threading.Thread(target=window.destroy, daemon=True).start()
            return {"native": True}
        if act == "mini_geo":
            mini_geo(q); return {"native": True}
        if act == "mini_move":
            mini_move(q); return {"native": True}
        if act == "mini_drag":
            return {"native": True, "drag": bool(mini_drag(q))}
        if act == "mini_span":
            mini_span(q); return {"native": True}
        if act == "mini_clip":
            mini_clip(q); return {"native": True}
        if act == "saver_on":
            threading.Thread(target=saver_enter, daemon=True).start()
            return {"native": True}
        if act == "saver_off":
            threading.Thread(target=saver_exit, daemon=True).start()
            return {"native": True}
        return ctl(act)

    app.window_ctl = ctl2
    app.request_quit = lambda: window.destroy()       # 6.8.3：升级时和点关闭按钮一样收尾（保存窗口位置等）
    # 全屏切换时 pywebview 会把窗口设为“最大化”再恢复，这期间的事件不算用户最大化
    window.events.maximized += lambda: (time.monotonic() > state.get("fs_until", 0)) and state.update(max=True)
    window.events.restored += lambda: (time.monotonic() > state.get("fs_until", 0)) and state.update(max=False)

    def on_closing():
        try:
            if ms["on"]:
                from process.taskbar import restore_tool_icons
                restore_tool_icons(ms["tabs"])
        except Exception:
            pass
        try:
            g = dict(max=state["max"])
            if not state["max"] and not state["full"] and not ms["on"]:
                g.update(w=window.width, h=window.height, x=window.x, y=window.y)
            else:
                g.update({k: (app.settings.data.get("geometry") or {}).get(k) for k in ("w", "h", "x", "y")})
            app.settings.update({"geometry": g})
        except Exception:
            logging.exception("保存窗口位置失败")
    window.events.closing += on_closing
    storage = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "ResourceMonitor", "WebView2")
    webview.start(private_mode=False, storage_path=storage)


def run_browser(app, url, srv, watchdog=True):
    import shutil, subprocess, webbrowser
    opened = False
    if os.name == "nt":
        for cand in (r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
                     r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"):
            exe = os.path.expandvars(cand)
            if os.path.isfile(exe):
                subprocess.Popen([exe, "--app=" + url, "--window-size=1280,740"])
                opened = True
                break
    if not opened:
        exe = shutil.which("msedge") or shutil.which("google-chrome") or shutil.which("chromium")
        if exe:
            subprocess.Popen([exe, "--app=" + url, "--window-size=1280,740"])
        else:
            webbrowser.open(url)
    # 浏览器窗口关掉后（20 秒没有请求）自动退出
    while watchdog:
        time.sleep(3)
        if time.monotonic() - app.last_hit > 20:
            break
    if not watchdog:
        threading.Event().wait()


def _notice(text):
    splash.close()                         # 启动动画是置顶窗口，先收起再弹提示
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, APP_TITLE, 0x40)
        except Exception:
            pass


def main():
    try:
        from logging_setup import setup_logging
        setup_logging()
    except Exception:
        pass
    if "--ec-helper" in sys.argv:          # 6.8.0：以管理员身份运行的 EC 辅助进程（只读 EC，不显示窗口）
        from process.ec_helper import main as ec_helper_main
        sys.exit(ec_helper_main(sys.argv))
    if "--apply-update" in sys.argv:       # 6.8.3：下载好的新版本 exe 充当升级程序：替换旧 exe、启动、失败回滚
        from updater import apply_main
        sys.exit(apply_main(sys.argv))
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    splash.stage("service")
    splash.ready_after(40)                  # 兜底：无论如何 40 秒后收起动画
    from collector import Collector
    from server import App, make_server
    port = 0
    for a in sys.argv:
        if a.startswith("--port="):
            port = int(a.split("=", 1)[1])
    collector = Collector()
    app = App(collector, WEB_DIR)
    srv = make_server(app, port)
    threading.Thread(target=srv.serve_forever, daemon=True, name="http").start()
    collector.ec.set_port(srv.server_address[1])
    collector.ec.set_auto(app.settings.data.get("ec_auto", True) is not False)      # 6.8.2：启动时自动读取 EC
    url = "http://127.0.0.1:%d/index.html" % srv.server_address[1]
    logging.info("界面地址 %s", url)

    def hard_quit():                       # 浏览器 / 只起服务模式：没有窗口可关，直接收尾退出
        app.stop_evt.set()
        try:
            collector.close()
        finally:
            os._exit(0)
    app.request_quit = hard_quit
    app.updater.start()                    # 6.8.3：启动 20 秒后检查更新，之后每 6 小时一次（设置里可关闭）
    try:
        if "--serve" in sys.argv:          # 只起服务（测试用）
            print(url, flush=True)
            threading.Event().wait()
        elif "--browser" in sys.argv:
            run_browser(app, url, srv)
        else:
            try:
                run_webview(app, url)
            except Exception as exc:
                logging.exception("WebView2 窗口启动失败，改用 Edge 应用窗口")
                _notice("WebView2 窗口启动失败，改用 Edge 应用窗口显示。\n\n%s" % exc)
                run_browser(app, url, srv)
    finally:
        app.stop_evt.set()
        try:
            srv.shutdown()
        except Exception:
            pass
        collector.close()


if __name__ == "__main__":
    try:
        main()
    finally:
        splash.close()                     # 启动中途出错时别让动画留在屏幕上；正常退出时动画早已结束
