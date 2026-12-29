"""Top-center auto-hiding Dynamic Island with 2-line segmented captions. Never inject into target apps."""

import ctypes, math, re, runpy, time
from pathlib import Path
from ctypes import wintypes as wt
from PySide6.QtCore import (
    Qt,
    QTimer,
    QRect,
    QRectF,
    QPoint,
    QPointF,
    QAbstractNativeEventFilter,
)
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPen,
    QFont,
    QFontMetrics,
    QPainterPath,
    QLinearGradient,
    QCursor,
)
from PySide6.QtWidgets import QWidget, QApplication, QMenu

_spring_api = runpy.run_path(str(Path(__file__).resolve().parent / "spring.py"))
Spring = _spring_api["Spring"]
DRIVER = _spring_api["DRIVER"]
native_interval_ms = _spring_api["native_interval_ms"]

u = ctypes.windll.user32
k = ctypes.windll.kernel32
k.OpenProcess.restype = wt.HANDLE
k.QueryFullProcessImageNameW.argtypes = [
    wt.HANDLE,
    wt.DWORD,
    wt.LPWSTR,
    ctypes.POINTER(wt.DWORD),
]
k.CloseHandle.argtypes = [wt.HANDLE]
u.GetForegroundWindow.restype = wt.HWND

MENU_STYLE = """
QMenu{
    background:transparent;
    border:0px;
    padding:12px 6px;
    font:14px "Microsoft YaHei UI";
}
QMenu::item{
    padding:7px 36px 7px 40px;
    margin:1px 6px;
    min-width:154px;
    color:transparent;
    background:transparent;
}
QMenu::separator{
    height:1px;
    margin:5px 10px;
    background:transparent;
}
"""


class SonaMenu(QMenu):
    """Windows 11 style dark smoked-glass context menu with skevy/wobble spring physics."""

    def __init__(self, title="", parent=None):
        super().__init__(title, parent)
        self.setWindowFlags(
            self.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setStyleSheet(MENU_STYLE)
        self._open_spring = Spring(
            1.0,
            stiffness=480.0,
            damping=34.0,
            mass=0.88,
            rest_displacement=0.001,
            rest_velocity=0.001,
        )
        self._hl_y = Spring(
            0.0, stiffness=540.0, damping=38.0, mass=0.88, rest_displacement=0.15, rest_velocity=0.005
        )
        self._hl_h = Spring(
            32.0, stiffness=540.0, damping=38.0, mass=0.88, rest_displacement=0.15, rest_velocity=0.005
        )
        self._hl_alpha = Spring(
            0.0, stiffness=500.0, damping=38.0, mass=0.85, overshoot_clamping=True
        )
        self._last_active = None
        self.hovered.connect(self._on_action_hovered)

    def addMenu(self, *args):
        if len(args) == 1 and isinstance(args[0], str):
            sub = SonaMenu(args[0], self)
            super().addMenu(sub)
            return sub
        return super().addMenu(*args)

    def _step_springs(self, now_ms):
        a1 = self._open_spring.advance(now_ms)
        a2 = self._hl_y.advance(now_ms)
        a3 = self._hl_h.advance(now_ms)
        a4 = self._hl_alpha.advance(now_ms)
        self.update()
        return a1 or a2 or a3 or a4

    def _wake_springs(self):
        DRIVER.register(self, self._step_springs)

    def _sync_highlight_target(self, act, instant=False):
        if act is not None and not act.isSeparator() and act.isEnabled():
            r = self.actionGeometry(act)
            if not r.isNull():
                ty = float(r.top() + 1.0)
                th = float(r.height() - 2.0)
                if instant or self._hl_alpha.value < 0.08:
                    self._hl_y.snap(ty)
                    self._hl_h.snap(th)
                else:
                    self._hl_y.retarget(ty)
                    self._hl_h.retarget(th)
                if instant:
                    self._hl_alpha.snap(1.0)
                else:
                    self._hl_alpha.retarget(1.0)
                    self._wake_springs()
                return
        if instant:
            self._hl_alpha.snap(0.0)
        else:
            if self._hl_alpha.retarget(0.0):
                self._wake_springs()

    def _on_action_hovered(self, act):
        self._last_active = act
        self._sync_highlight_target(act, instant=self.testAttribute(Qt.WA_DontShowOnScreen))

    def showEvent(self, e):
        super().showEvent(e)
        offscreen = self.testAttribute(Qt.WA_DontShowOnScreen)
        act = self.activeAction()
        self._last_active = act
        if offscreen:
            self._open_spring.snap(1.0)
            self._sync_highlight_target(act, instant=True)
        else:
            self._open_spring.snap(0.0)
            self._open_spring.retarget(1.0)
            self._sync_highlight_target(act, instant=True)
            self._wake_springs()

    def hideEvent(self, e):
        super().hideEvent(e)
        DRIVER.unregister(self)
        self._open_spring.snap(1.0)
        self._hl_alpha.snap(0.0)

    def leaveEvent(self, e):
        super().leaveEvent(e)
        if self.activeAction() is None:
            self._last_active = None
            self._sync_highlight_target(None)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        w, h = self.width(), self.height()

        active = self.activeAction()
        if active is not self._last_active:
            self._last_active = active
            self._sync_highlight_target(
                active, instant=self.testAttribute(Qt.WA_DontShowOnScreen)
            )

        # Refined pop-in transform (subtle scale + gentle rise; never clipped thanks to 6px pad)
        pad = 6.0
        ot = self._open_spring.value
        if abs(ot - 1.0) > 0.001:
            p.setOpacity(max(0.0, min(1.0, ot * 1.25)))
            scale = 0.97 + 0.03 * ot
            p.translate(w * 0.5, h * 0.5 + (1.0 - ot) * 3.0)
            p.scale(scale, scale)
            p.translate(-w * 0.5, -h * 0.5)

        # Smoked-glass rounded panel matching SonaDesk's dark slate palette
        panel = QRectF(pad, pad, w - 2.0 * pad, h - 2.0 * pad)
        bg = QLinearGradient(0, panel.top(), 0, panel.bottom())
        bg.setColorAt(0.0, QColor(39, 49, 62, 246))
        bg.setColorAt(0.5, QColor(33, 41, 52, 248))
        bg.setColorAt(1.0, QColor(27, 34, 44, 250))
        p.setPen(QPen(QColor(255, 255, 255, 44), 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(panel, 10.0, 10.0)

        # Subtle cool top highlight inside the rounded border
        p.setPen(QPen(QColor(216, 235, 255, 22), 1.0))
        p.drawLine(QPointF(panel.left() + 10.0, panel.top() + 1.1), QPointF(panel.right() - 10.0, panel.top() + 1.1))

        # Elastic gliding hover highlight pill behind items
        hl_a = max(0.0, min(1.0, self._hl_alpha.value))
        if hl_a > 0.01:
            hl = QRectF(panel.left() + 6.0, self._hl_y.value, panel.width() - 12.0, max(1.0, self._hl_h.value))
            p.setPen(QPen(QColor(216, 235, 255, int(28 * hl_a)), 1.0))
            p.setBrush(QColor(196, 220, 248, int(44 * hl_a)))
            p.drawRoundedRect(hl, 6.0, 6.0)

        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(14)
        font.setStyleStrategy(QFont.PreferAntialias | QFont.NoSubpixelAntialias)
        p.setFont(font)

        for act in self.actions():
            if not act.isVisible():
                continue
            r = self.actionGeometry(act)
            if r.isNull():
                continue
            if act.isSeparator():
                y = r.top() + r.height() / 2.0
                p.setPen(QPen(QColor(255, 255, 255, 24), 1.0))
                p.drawLine(QPointF(panel.left() + 10.0, y), QPointF(panel.right() - 10.0, y))
                continue

            enabled = act.isEnabled()
            hovered = act is active and enabled

            cy = r.top() + r.height() / 2.0

            # Left gutter: sleek floating checkmark (no box) aligned for all rows
            if act.isCheckable() and act.isChecked():
                chk_col = QColor("#d8ebff") if enabled else QColor("#7e8a9a")
                pen = QPen(chk_col, 1.65, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                cx = panel.left() + 21.0
                p.drawPolyline(
                    [
                        QPointF(cx - 4.4, cy + 0.3),
                        QPointF(cx - 1.1, cy + 3.6),
                        QPointF(cx + 4.8, cy - 3.3),
                    ]
                )

            # Label column: consistently left-aligned across every item
            txt_col = (
                QColor("#f8faff")
                if hovered
                else (QColor("#f1f4f9") if enabled else QColor("#7e8a9a"))
            )
            p.setPen(txt_col)
            text_rect = QRectF(panel.left() + 40.0, r.top(), max(1.0, panel.width() - 70.0), r.height())
            label_text = act.text().replace("&&", "\x00").replace("&", "").replace("\x00", "&")
            p.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft, label_text)

            # Right gutter: crisp thin Win11 chevron for submenus
            if act.menu() is not None:
                arr_col = (
                    QColor("#f8faff")
                    if hovered
                    else (QColor("#b8c4d4") if enabled else QColor("#6e7989"))
                )
                pen = QPen(arr_col, 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                ax = panel.right() - 20.0
                p.drawPolyline(
                    [
                        QPointF(ax - 2.3, cy - 4.3),
                        QPointF(ax + 2.2, cy),
                        QPointF(ax - 2.3, cy + 4.3),
                    ]
                )

        p.end()


def _char_units(ch):
    return 1.0 if ord(ch) > 127 else 0.56


def split_caption_pages(text, max_units=36.0):
    """Split a reply into concise 2-line chunks for teleprompter-style display."""
    cleaned = re.sub(r"\s+", " ", str(text or "").replace("\r", "\n")).strip()
    if not cleaned:
        return []
    raw_parts = [
        p.strip()
        for p in re.split(r"(?<=[。！？；!?])\s*|\n+", cleaned)
        if p and p.strip()
    ]
    pages = []
    buf = ""
    buf_u = 0.0

    def flush():
        nonlocal buf, buf_u
        if buf.strip():
            pages.append(buf.strip())
        buf = ""
        buf_u = 0.0

    def push_piece(piece):
        nonlocal buf, buf_u
        pu = sum(_char_units(c) for c in piece)
        if pu <= max_units:
            if buf and buf_u + pu + 0.5 > max_units:
                flush()
            buf = (buf + " " + piece).strip() if buf and piece[0].isascii() and buf[-1].isascii() else (buf + piece)
            buf_u = sum(_char_units(c) for c in buf)
            return
        sub_parts = [s.strip() for s in re.split(r"(?<=[，、,;:])\s*", piece) if s.strip()]
        if len(sub_parts) > 1:
            for sp in sub_parts:
                push_piece(sp)
            return
        flush()
        cur = ""
        cu = 0.0
        for ch in piece:
            u_ch = _char_units(ch)
            if cur and cu + u_ch > max_units:
                pages.append(cur.strip())
                cur = ch
                cu = u_ch
            else:
                cur += ch
                cu += u_ch
        if cur.strip():
            buf = cur.strip()
            buf_u = sum(_char_units(c) for c in buf)

    for part in raw_parts:
        push_piece(part)
    flush()
    return pages


def foreground():
    hwnd = u.GetForegroundWindow()
    if not hwnd or u.IsIconic(hwnd):
        return
    pid = wt.DWORD()
    u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value == __import__("os").getpid():
        return
    h = k.OpenProcess(0x1000, False, pid.value)
    if not h:
        return
    try:
        buf = ctypes.create_unicode_buffer(2048)
        n = wt.DWORD(2048)
        if not k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return
        name = buf.value.split("\\")[-1].removesuffix(".exe")
        if name.lower() in (
            "shellexperiencehost",
            "startmenuexperiencehost",
            "lockapp",
            "credentialuibroker",
            "searchhost",
            "logonui",
            "consent",
            "textinputhost",
            "taskmgr",
        ):
            return
        rect = wt.RECT()
        if (
            not u.GetWindowRect(hwnd, ctypes.byref(rect))
            or rect.right - rect.left < 360
            or rect.bottom - rect.top < 240
        ):
            return
        title = ctypes.create_unicode_buffer(256)
        u.GetWindowTextW(hwnd, title, 256)
        if not title.value:
            return
        return hwnd, name, rect, title.value
    finally:
        k.CloseHandle(h)


def insert(target, text):
    """No clipboard or Enter. Abort if the foreground window changed."""
    if not target or u.GetForegroundWindow() != target[0]:
        return False
    if any(u.GetAsyncKeyState(v) & 0x8000 for v in (16, 17, 18, 91, 92)):
        return False

    class Key(ctypes.Structure):
        _fields_ = [
            ("vk", wt.WORD),
            ("scan", wt.WORD),
            ("flags", wt.DWORD),
            ("time", wt.DWORD),
            ("extra", ctypes.c_size_t),
        ]

    class Payload(ctypes.Union):
        _fields_ = [("keyboard", Key), ("padding", ctypes.c_byte * 32)]

    class Input(ctypes.Structure):
        _fields_ = [("type", wt.DWORD), ("payload", Payload)]

    data = "".join(c if c.isprintable() else " " for c in text)[:1200].encode(
        "utf-16le"
    )
    if not data or len(text) > 1200:
        return False
    events = (Input * len(data))()
    for i in range(0, len(data), 2):
        for j in (0, 1):
            events[i + j].type = 1
            events[i + j].payload.keyboard = Key(
                0, int.from_bytes(data[i : i + 2], "little"), 4 + 2 * j, 0, 0
            )
    return u.GetForegroundWindow() == target[0] and u.SendInput(
        len(events), events, ctypes.sizeof(Input)
    ) == len(events)


def matches(d, win):
    if not win:
        return False
    names = {
        "codex",
        "chatgpt",
        "antigravity",
        "antigravity ide",
        "workbuddy",
        "deepseek",
        "harness",
        "cursor",
        "claude",
        "trae",
        "windsurf",
        "code",
        "chatbox",
        "cherry studio",
        "doubao",
        "豆包",
        "kimi",
        "qoder",
        "windsurf - insiders",
        "gemini",
    }
    names.update(
        i.strip().lower().removesuffix(".exe")
        for i in d.custom.text().replace("，", ",").split(",")
        if i.strip()
    )
    if d.every.isChecked() or win[1].lower() in names:
        return True
    if win[1].lower() in (
        "chrome",
        "msedge",
        "firefox",
        "browser",
        "brave",
        "arc",
        "vivaldi",
    ):
        return any(
            i in win[3].lower()
            for i in (
                "deepseek",
                "chatgpt",
                "codex",
                "workbuddy",
                "harness",
                "claude",
                "gemini",
                "豆包",
                "kimi",
                "千问",
                "通义",
                "antigravity",
            )
        )
    return False


class Hotkey(QAbstractNativeEventFilter):
    def __init__(self, desk):
        super().__init__()
        self.desk = desk
        self.ident = 0x51A0
        self.ok = bool(u.RegisterHotKey(None, self.ident, 0x4003, 0x20))
        self.status = (
            "全局接听 / 挂断    Ctrl + Alt + Space"
            if self.ok
            else "Ctrl + Alt + Space 已被占用，请使用顶部灵动岛"
        )
        if self.ok:
            QApplication.instance().installNativeEventFilter(self)

    def nativeEventFilter(self, kind, addr):
        if bytes(kind) in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            m = wt.MSG.from_address(int(addr))
            if m.message == 0x312 and m.wParam == self.ident:
                win = foreground()
                QTimer.singleShot(0, lambda: self.desk.voice(win))
                return True, 0
        return False, 0

    def close(self):
        if self.ok:
            u.UnregisterHotKey(None, self.ident)
            QApplication.instance().removeNativeEventFilter(self)
            self.ok = False


class Pill(QWidget):
    def __init__(self, desk, button=False):
        super().__init__(
            None,
            Qt.Tool
            | Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.desk = desk
        self.button = button
        self.hover = False
        self.drag = None
        self.factor = max(0.6, desk.zoom.value() / 100.0) if hasattr(desk, "zoom") else 1.0
        self.shown = False
        self.menu_open = False
        self.force_show = False
        self._leave_at = 0.0
        self._preview_until = 0.0
        self._zooming = False
        self._draw_base = (252.0, 44.0)

        # Segmented 2-line caption pager state
        self._pages = []
        self._page_idx = 0
        self._page_query = ""
        self._page_started = 0.0
        self._page_hold = 3.2
        self._page_phase = "idle"  # idle | in | hold | out
        self._page_alpha = 1.0
        self._paused_at = 0.0

        self.setCursor(Qt.PointingHandCursor)
        if button:
            self.setFixedSize(74, 26)
        if self.isWindow():
            hwnd = int(self.winId())
            u.SetWindowLongW(hwnd, -20, u.GetWindowLongW(hwnd, -20) | 0x08000000)
        self.setWindowTitle("Sona · 接听" if button else "Sona · 灵动岛")
        self.setToolTip(
            "点击开始或停止接听 · 右键菜单"
            if button
            else "悬停顶边唤出 · 点击麦克风接听 · 点击文字打开控制台 · 右键切换服务"
        )
        # Refined Dynamic Island coupled spring oscillators (skevy/wobble MIT)
        # _sw / _sh track unscaled base size; _sf tracks elastic zoom scale independently (zero Win32 resize stutter!)
        self._sx = Spring(0.0, stiffness=360.0, damping=30.0, mass=1.0, rest_displacement=0.25, rest_velocity=0.01)
        self._sy = Spring(0.0, stiffness=380.0, damping=32.0, mass=1.0, overshoot_clamping=True, rest_displacement=0.25, rest_velocity=0.01)
        self._sw = Spring(252.0, stiffness=360.0, damping=30.0, mass=1.0, rest_displacement=0.25, rest_velocity=0.01)
        self._sh = Spring(44.0, stiffness=360.0, damping=29.0, mass=1.0, rest_displacement=0.25, rest_velocity=0.01)
        self._sf = Spring(self.factor, stiffness=250.0, damping=21.5, mass=1.0, rest_displacement=0.0006, rest_velocity=0.0003)
        self._press_s = Spring(1.0, stiffness=500.0, damping=32.0, mass=0.88, rest_displacement=0.0005, rest_velocity=0.0005)
        self._geo_top = 0
        self.last = None
        self._target_factor = self.factor
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.sync)
        self.timer.start(40 if not button else 160)
        self.sync()

    def _step_island_springs(self, now_ms):
        a1 = self._sx.advance(now_ms)
        a2 = self._sy.advance(now_ms)
        a3 = self._sw.advance(now_ms)
        a4 = self._sh.advance(now_ms)
        a5 = self._press_s.advance(now_ms)
        a6 = self._sf.advance(now_ms)
        self.factor = max(0.5, self._sf.value)
        self._draw_base = (max(80.0, self._sw.value), max(24.0, self._sh.value))
        if not self.button and (a1 or a2 or a3 or a4 or a6 or self.isVisible()):
            if self._zooming:
                # Sub-pixel elastic scaling inside fixed translucent canvas: ZERO Win32 resize stutter!
                y = round(self._sy.value)
                if self.shown:
                    y = min(self._geo_top, y)
                if self.y() != y:
                    self.move(self.x(), y)
            else:
                w = max(80, round(self._draw_base[0] * self.factor))
                h = max(24, round(self._draw_base[1] * self.factor))
                x = round(self._sx.value - w / 2.0)
                y = round(self._sy.value)
                if self.shown:
                    y = min(self._geo_top, y)
                if self.geometry() != QRect(x, y, w, h):
                    self.setGeometry(QRect(x, y, w, h))
        if self.isVisible():
            self.update()
        moving = a1 or a2 or a3 or a4 or a5 or a6
        if not moving and not self.button and not self.shown and not self.force_show:
            self.hide()
        return moving

    def peek(self, duration=1.5):
        """Pop out the Dynamic Island temporarily (e.g., while resizing via slider)."""
        self._preview_until = max(self._preview_until, time.monotonic() + float(duration))
        self.sync()

    def _wake_island_springs(self):
        DRIVER.register(self, self._step_island_springs)

    def show_reply(self, answer, query=""):
        """Queue an AI reply for 2-line segmented display on the Dynamic Island."""
        pages = split_caption_pages(answer, max_units=36.0)
        if not pages:
            return
        self._pages = pages
        self._page_idx = 0
        self._page_query = re.sub(r"\s+", " ", str(query or "")).strip()
        self._start_page()

    def clear_reply(self):
        self._pages = []
        self._page_idx = 0
        self._page_query = ""
        self._page_phase = "idle"
        self._page_alpha = 1.0

    def _start_page(self):
        if self._page_idx >= len(self._pages):
            self.clear_reply()
            return
        chunk = self._pages[self._page_idx]
        units = sum(_char_units(c) for c in chunk)
        self._page_hold = max(2.5, min(5.2, 1.35 + units * 0.095))
        self._page_started = time.monotonic()
        self._page_phase = "in"
        self._page_alpha = 0.0

    def caption_active(self):
        return bool(self._pages) and self._page_phase != "idle"

    def _tick_caption(self):
        if not self.caption_active():
            return
        now = time.monotonic()
        if self.hover or self.menu_open:
            if not self._paused_at:
                self._paused_at = now
            if self._page_phase == "in":
                self._page_alpha = 1.0
                self._page_phase = "hold"
            return
        if self._paused_at:
            self._page_started += now - self._paused_at
            self._paused_at = 0.0
        elapsed = now - self._page_started
        fade_in = 0.24
        fade_out = 0.22
        if elapsed < fade_in:
            self._page_phase = "in"
            self._page_alpha = max(0.0, min(1.0, elapsed / fade_in))
        elif elapsed < fade_in + self._page_hold:
            self._page_phase = "hold"
            self._page_alpha = 1.0
        elif elapsed < fade_in + self._page_hold + fade_out:
            self._page_phase = "out"
            t = (elapsed - fade_in - self._page_hold) / fade_out
            self._page_alpha = max(0.0, min(1.0, 1.0 - t))
        else:
            self._page_idx += 1
            self._start_page()

    def _active_body_text(self):
        d = self.desk
        if self.caption_active():
            return self._pages[self._page_idx]
        live = getattr(d, "live_text", "")
        if d.mic and live:
            return live
        if d.notice:
            return d.notice
        if d.busy:
            return getattr(d, "last_query", "") or d.tip.text()
        if d.mic:
            return d.tip.text()
        return ""

    def _compute_size(self, expanded):
        if not expanded:
            return 252, 44
        body = self._active_body_text()
        units = sum(_char_units(c) for c in body)
        if self.caption_active():
            w = 388 if units <= 18 else 432
            h = 74 if units <= 16 else 92
            return w, h
        if units > 17:
            return 424, 86
        return 372, 68

    def sync(self):
        d = self.desk
        if self.button:
            if not d.follow.isChecked():
                self.hide()
                self.last = None
                return
            win = foreground()
            rect = win[2] if matches(d, win) else None
            if not rect:
                self.hide()
                self.last = None
                return
            self.resize(74, 26)
            scale = (u.GetDpiForWindow(win[0]) or 96) / 96.0
            inset = round((8 if u.IsZoomed(win[0]) else 0) * scale)
            x = round(rect.left + 190 * scale) + inset
            y = max(rect.top + inset + round(5 * scale), rect.top)
            if not self.isVisible():
                self.show()
            if self.last != (x, y, scale):
                u.SetWindowPos(wt.HWND(int(self.winId())), None, x, y, 0, 0, 0x15)
                self.last = (x, y, scale)
            self.update()
            return

        self._tick_caption()
        target_factor = d.zoom.value() / 100.0
        geo = QApplication.primaryScreen().geometry()
        cx = geo.left() + geo.width() // 2
        pos = QCursor.pos()

        hot_half = round(185 * self.factor)
        in_top_edge = (
            abs(pos.x() - cx) <= hot_half
            and geo.top() <= pos.y() <= geo.top() + 8
        )
        in_self = self.isVisible() and self.geometry().adjusted(-18, -8, 18, 18).contains(pos)
        hover_now = in_top_edge or in_self or self.menu_open

        now = time.monotonic()
        if hover_now:
            self._leave_at = 0.0
        elif self.shown and not self._leave_at:
            self._leave_at = now

        expanded = bool(d.mic or d.busy or d.notice or self.caption_active())
        auto_hide = getattr(d, "autohide", None)
        should_hide_idle = True if auto_hide is None else auto_hide.isChecked()
        zoom_slider = getattr(d, "zoom", None)
        peeking = (now < self._preview_until) or (
            zoom_slider is not None and zoom_slider.isSliderDown()
        )
        zooming_now = peeking or self._sf.animating

        if abs(target_factor - self._target_factor) > 0.0005:
            self._target_factor = target_factor
            if self.isVisible():
                self._sf.retarget(target_factor, stiffness=250.0, damping=21.5)
                self._wake_island_springs()
            else:
                self._sf.snap(target_factor)
                self.factor = target_factor

        if self.force_show or peeking or expanded or not should_hide_idle:
            want_shown = True
        elif hover_now:
            want_shown = True
        elif self.shown and self._leave_at and (now - self._leave_at) < 0.36:
            want_shown = True
        else:
            want_shown = False

        self._geo_top = geo.top()
        base_w, base_h = self._compute_size(expanded)
        self._zooming = zooming_now and want_shown

        if self._zooming:
            # Fixed generous transparent canvas during slider resize -> 120 FPS sub-pixel elastic zoom!
            canvas_w = round(base_w * 1.42)
            canvas_h = round(base_h * 1.42)
            canvas_x = cx - canvas_w // 2
            target_y = geo.top()
            to = (cx, target_y, base_w, base_h, True)
            if not self.isVisible():
                self._sx.snap(float(cx))
                self._sy.snap(float(geo.top() - round(base_h * self.factor)))
                self._sw.snap(float(base_w))
                self._sh.snap(float(base_h))
                self._draw_base = (float(base_w), float(base_h))
                self.setGeometry(QRect(canvas_x, geo.top() - round(base_h * self.factor), canvas_w, canvas_h))
                self.show()
            elif self.width() != canvas_w or self.height() != canvas_h or self.x() != canvas_x:
                self.setGeometry(QRect(canvas_x, round(self._sy.value), canvas_w, canvas_h))
        else:
            w, h = round(base_w * self.factor), round(base_h * self.factor)
            x = cx - w // 2
            target_y = geo.top() if want_shown else (geo.top() - h - 2)
            to = (cx, target_y, base_w, base_h, False)
            if want_shown and not self.isVisible():
                start_h = max(24.0, base_h * 0.92)
                self._sx.snap(float(cx))
                self._sy.snap(float(geo.top() - round(start_h * self.factor)))
                self._sw.snap(float(base_w * 0.96))
                self._sh.snap(float(start_h))
                self._draw_base = (base_w * 0.96, start_h)
                sw_px = round(base_w * 0.96 * self.factor)
                sh_px = round(start_h * self.factor)
                self.setGeometry(QRect(cx - sw_px // 2, geo.top() - sh_px, sw_px, sh_px))
                self.show()

        self.shown = want_shown

        if self.last != to:
            if self.isVisible() and self.last is not None:
                if want_shown:
                    self._sx.retarget(float(cx), stiffness=360.0, damping=30.0, overshoot_clamping=False)
                    self._sy.retarget(float(target_y), stiffness=380.0, damping=32.0, overshoot_clamping=True)
                    self._sw.retarget(float(base_w), stiffness=360.0, damping=30.0, overshoot_clamping=False)
                    self._sh.retarget(float(base_h), stiffness=360.0, damping=29.0, overshoot_clamping=False)
                    if not self._zooming:
                        w = max(80, round(self._draw_base[0] * self.factor))
                        h = max(24, round(self._draw_base[1] * self.factor))
                        self.setGeometry(QRect(round(self._sx.value - w / 2.0), round(self._sy.value), w, h))
                else:
                    self._sx.retarget(float(cx), stiffness=380.0, damping=34.0, overshoot_clamping=True)
                    self._sy.retarget(float(target_y), stiffness=420.0, damping=34.0, overshoot_clamping=True)
                    self._sw.retarget(float(base_w), stiffness=380.0, damping=34.0, overshoot_clamping=True)
                    self._sh.retarget(float(base_h), stiffness=380.0, damping=34.0, overshoot_clamping=True)
                self._wake_island_springs()
            else:
                self._sx.snap(float(cx))
                self._sy.snap(float(target_y))
                self._sw.snap(float(base_w))
                self._sh.snap(float(base_h))
                self._draw_base = (float(base_w), float(base_h))
                w, h = round(base_w * self.factor), round(base_h * self.factor)
                self.setGeometry(QRect(cx - w // 2, target_y, w, h))
                if not want_shown and not self.force_show:
                    self.hide()
            self.last = to
        elif (
            not want_shown
            and not self.force_show
            and self.isVisible()
            and not (self._sy.animating or self._sw.animating or self._sh.animating or self._sf.animating)
        ):
            self.hide()

        if self.isVisible():
            self.update()

    def enterEvent(self, e):
        self.hover = True
        self._leave_at = 0.0
        self.update()

    def leaveEvent(self, e):
        self.hover = False
        self._leave_at = time.monotonic()
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.drag = (e.globalPosition().toPoint(), self.pos())
            self._press_s.retarget(0.982)
            self._wake_island_springs()

    def mouseReleaseEvent(self, e):
        if not self.drag:
            return
        self._press_s.retarget(1.0, add_velocity=0.0004)
        self._wake_island_springs()
        delta = e.globalPosition().toPoint() - self.drag[0]
        self.drag = None
        if delta.manhattanLength() > 5:
            return
        if self.button or e.position().x() > self.width() - 52 * self.factor:
            self.desk.receive(foreground())
        else:
            self.desk.expand()

    def contextMenuEvent(self, e):
        self.menu_open = True
        try:
            m = SonaMenu()
            m.addAction("打开控制台", self.desk.expand)
            m.addAction("服务与灵动岛大小", self.desk.switch)
            service = m.addMenu("操控服务 (" + self.desk.service.currentText() + ")")
            for i in range(self.desk.service.count()):
                a = service.addAction(self.desk.service.itemText(i))
                a.setCheckable(True)
                a.setChecked(self.desk.service.currentIndex() == i)
                a.setEnabled(not self.desk.busy and not self.desk.mic)
                a.triggered.connect(
                    lambda checked=False, i=i: self.desk.service.setCurrentIndex(i)
                )
            m.addSeparator()
            for i in range(self.desk.mode.count()):
                a = m.addAction(self.desk.mode.itemText(i))
                a.setCheckable(True)
                a.setChecked(i == self.desk.mode.currentIndex())
                a.setEnabled(not self.desk.busy and not self.desk.mic)
                a.triggered.connect(
                    lambda checked=False, i=i: self.desk.mode.setCurrentIndex(i)
                )
            m.addSeparator()
            if hasattr(self.desk, "autohide"):
                ah = m.addAction("空闲自动隐藏灵动岛")
                ah.setCheckable(True)
                ah.setChecked(self.desk.autohide.isChecked())
                ah.triggered.connect(self.desk.autohide.setChecked)
            m.addAction("停止任务与监听", self.desk.stop_all)
            m.addSeparator()
            m.addAction("退出 Sona", self.desk.shutdown)
            m.exec(e.globalPos())
        finally:
            self.menu_open = False
            self._leave_at = time.monotonic()

    def paintEvent(self, e):
        d = self.desk
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        if self.button:
            f = 1.0
            w, h = self.width(), self.height()
        else:
            f = self.factor
            bw, bh = self._draw_base
            draw_w = bw * f
            ox = (self.width() - draw_w) * 0.5
            if abs(ox) > 0.1:
                p.translate(ox, 0.0)
            p.scale(f, f)
            w, h = round(bw), round(bh)
        cy = h // 2
        ps = self._press_s.value
        if abs(ps - 1.0) > 0.0005:
            ay = h * 0.5 if self.button else 0.0
            p.translate(w * 0.5, ay)
            p.scale(ps, ps)
            p.translate(-w * 0.5, -ay)

        # Smoked glass with smooth consistent top edge (no inverted white flash on mouse leave)
        bg_top = QColor("#2b3646" if self.hover else "#252e3a")
        bg_bot = QColor("#1d2532" if self.hover else "#181e28")
        bg_top.setAlpha(236 if self.hover else 232)
        bg_bot.setAlpha(244 if self.hover else 242)
        accent = QColor("#badbff")
        secondary = QColor("#d8ebff")
        ivory = QColor("#f8faff")
        muted = QColor("#b3bdca")
        crimson = QColor("#ff968c")

        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0.0, bg_top)
        grad.setColorAt(0.50, QColor(33, 41, 52, 238))
        grad.setColorAt(1.0, bg_bot)

        border_col = QColor(255, 255, 255, 86 if self.hover else 52)

        if self.button:
            p.setPen(QPen(border_col, 1.0))
            p.setBrush(grad)
            p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), cy, cy)
        else:
            r = min(22, max(16, h // 2))
            path = QPainterPath()
            path.moveTo(0, 0)
            path.lineTo(w, 0)
            path.cubicTo(w - 9, 0, w - 10, 4, w - 10, 12)
            path.lineTo(w - 10, h - r)
            path.quadTo(w - 10, h, w - 10 - r, h)
            path.lineTo(10 + r, h)
            path.quadTo(10, h, 10, h - r)
            path.lineTo(10, 12)
            path.cubicTo(10, 4, 9, 0, 0, 0)
            path.closeSubpath()
            p.setPen(Qt.NoPen)
            p.setBrush(grad)
            p.drawPath(path)

            # Stroke only the visible side/bottom notch silhouette (no bright line along top bezel y=0)
            edge = QPainterPath()
            edge.moveTo(0, 0.5)
            edge.cubicTo(9, 0.5, 10, 4.5, 10, 12)
            edge.lineTo(10, h - r)
            edge.quadTo(10, h - 0.5, 10 + r, h - 0.5)
            edge.lineTo(w - 10 - r, h - 0.5)
            edge.quadTo(w - 10, h - 0.5, w - 10, h - r)
            edge.lineTo(w - 10, 12)
            edge.cubicTo(w - 10, 4.5, w - 9, 0.5, w, 0.5)
            p.setPen(QPen(border_col, 1.0))
            p.setBrush(Qt.NoBrush)
            p.drawPath(edge)

        active = d.hearing

        def txt(x, y, width, t, size, color, weight=QFont.DemiBold, align=Qt.AlignVCenter):
            font = QFont("Microsoft YaHei UI")
            font.setPixelSize(size)
            font.setWeight(weight)
            p.setFont(font)
            p.setPen(color)
            elided = QFontMetrics(font).elidedText(t, Qt.ElideRight, max(1, width))
            p.drawText(x, y - 12, max(1, width), 24, align, elided)

        def mic(x, y):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(58, 34, 43, 235) if d.mic else QColor(255, 255, 255, 22))
            p.drawEllipse(QPoint(x, y), 16, 16)
            ring_col = QColor(255, 150, 140, 120) if d.mic else QColor(186, 219, 255, 110)
            p.setPen(QPen(ring_col, 1.0))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPoint(x, y), 16, 16)
            p.setPen(QPen(crimson if d.mic else accent, 1.8))
            if d.mic:
                p.drawRoundedRect(x - 5, y - 5, 10, 10, 2, 2)
            else:
                p.drawRoundedRect(x - 3, y - 9, 6, 11, 3, 3)
                p.drawArc(x - 6, y - 6, 12, 12, 180 * 16, 180 * 16)
                p.drawLine(x, y + 6, x, y + 9)

        if self.button:
            p.setPen(Qt.NoPen)
            p.setBrush(crimson if d.mic else accent)
            if d.mic:
                p.drawRoundedRect(11, 8, 9, 9, 2, 2)
            else:
                p.drawRoundedRect(14, 5, 5, 10, 2.5, 2.5)
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(accent, 1.3))
                p.drawArc(11, 6, 11, 11, 180 * 16, 180 * 16)
                p.drawLine(16, 17, 16, 20)
            txt(29, cy, 42, "挂断" if d.mic else "接听", 12, ivory)
            p.end()
            return

        # Left animated  sound bars
        bar_cy = 23 if h >= 64 else cy
        p.setPen(Qt.NoPen)
        for i, a in enumerate((7, 14, 21, 11, 16, 7)):
            z = (
                int(a * (1 + 0.52 * math.sin(time.monotonic() * 10 + i * 0.9)))
                if active or d.busy
                else a
            )
            p.setBrush(accent)
            p.drawRoundedRect(24 + i * 5, bar_cy - z // 2, 3, z, 1.5, 1.5)

        if h < 56:
            # Compact hover bar
            txt(60, cy, 46, "Sona", 14, ivory)
            svc = {"dsh": "DeepSeek", "agy": "AGY", "codex": "Codex"}.get(
                d.service.currentData(), "Codex"
            )
            txt(102, cy, 88, "·  " + svc, 12, secondary, QFont.Normal)
            mic(w - 32, cy)
        else:
            # Expanded dictation / reply teleprompter view
            content_x = 60
            content_w = max(80, w - 114)
            mic(w - 32, 26)

            if self.caption_active():
                total = len(self._pages)
                idx = self._page_idx + 1
                header_left = (
                    ("我：" + self._page_query)
                    if self._page_query
                    else ("Sona · " + self.desk.service.currentText())
                )
                txt(content_x, 19, content_w - 42, header_left, 11, muted, QFont.Normal)
                if total > 1:
                    txt(
                        content_x + content_w - 40,
                        19,
                        40,
                        f"{idx}/{total}",
                        11,
                        accent,
                        QFont.DemiBold,
                        Qt.AlignVCenter | Qt.AlignRight,
                    )
                body = self._pages[self._page_idx]
                body_col = QColor(ivory)
                body_col.setAlphaF(max(0.0, min(1.0, self._page_alpha)))
                font = QFont("Microsoft YaHei UI")
                font.setPixelSize(13)
                font.setWeight(QFont.Medium)
                p.setFont(font)
                p.setPen(body_col)
                p.drawText(
                    QRect(content_x, 31, content_w, h - 40),
                    Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap,
                    body,
                )
                # Subtle accent reading progress bar at bottom
                if self._page_hold > 0:
                    elapsed = max(0.0, time.monotonic() - self._page_started - 0.24)
                    prog = max(0.0, min(1.0, elapsed / self._page_hold))
                    bar_w = w - 64
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(255, 255, 255, 22))
                    p.drawRoundedRect(32, h - 5, bar_w, 2, 1, 1)
                    p.setBrush(QColor(186, 219, 255, 195))
                    p.drawRoundedRect(32, h - 5, max(4, int(bar_w * prog)), 2, 1, 1)
            else:
                mode_name = d.mode.currentText()
                state = (
                    ("在听 · 处理中" if active else "处理中…")
                    if d.busy
                    else (f"在听 · {mode_name}" if active else "启动麦克风…" if d.mic else "Sona")
                )
                txt(content_x, 20, content_w, state, 12, accent if (active or d.busy) else ivory)
                body = self._active_body_text()
                font = QFont("Microsoft YaHei UI")
                font.setPixelSize(13)
                font.setWeight(QFont.Medium)
                p.setFont(font)
                p.setPen(ivory if (d.mic and getattr(d, "live_text", "")) else muted)
                p.drawText(
                    QRect(content_x, 32, content_w, h - 38),
                    Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap,
                    body,
                )
        p.end()
