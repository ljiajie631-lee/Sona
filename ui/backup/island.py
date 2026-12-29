"""Top-center auto-hiding Dynamic Island with 2-line segmented captions. Never inject into target apps."""

import ctypes, math, re, time
from ctypes import wintypes as wt
from PySide6.QtCore import (
    Qt,
    QTimer,
    QRect,
    QRectF,
    QPropertyAnimation,
    QEasingCurve,
    QPoint,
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
    background:#0d1b34;
    color:#f7f1e6;
    border:1px solid rgba(244,217,166,0.24);
    border-radius:12px;
    padding:6px;
    font:13px "Microsoft YaHei UI";
}
QMenu::item{
    padding:7px 20px 7px 14px;
    border-radius:8px;
}
QMenu::item:selected{
    background:rgba(232,202,139,0.20);
    color:#fffaf0;
}
QMenu::item:disabled{
    color:#6d7b92;
}
QMenu::separator{
    height:1px;
    background:rgba(255,255,255,0.08);
    margin:5px 8px;
}
"""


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
        self.factor = 1.0
        self.shown = False
        self.menu_open = False
        self.force_show = False
        self._leave_at = 0.0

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
        self.anim = QPropertyAnimation(self, b"geometry")
        self.anim.setDuration(250)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.finished.connect(self._on_anim_done)
        self.last = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.sync)
        self.timer.start(40 if not button else 160)
        self.sync()

    def _on_anim_done(self):
        if not self.button and not self.shown and not self.force_show:
            self.hide()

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
        self.factor = d.zoom.value() / 100.0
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

        if self.force_show or expanded or not should_hide_idle:
            want_shown = True
        elif hover_now:
            want_shown = True
        elif self.shown and self._leave_at and (now - self._leave_at) < 0.36:
            want_shown = True
        else:
            want_shown = False

        base_w, base_h = self._compute_size(expanded)
        w, h = round(base_w * self.factor), round(base_h * self.factor)
        x = cx - w // 2
        target_y = geo.top() if want_shown else (geo.top() - h - 2)
        to = QRect(x, target_y, w, h)

        was_shown = self.shown
        self.shown = want_shown

        if want_shown and not self.isVisible():
            self.setGeometry(QRect(x, geo.top() - h, w, h))
            self.show()

        if self.last != to:
            self.anim.stop()
            if self.isVisible() and self.last is not None:
                self.anim.setDuration(240 if want_shown else 210)
                self.anim.setEasingCurve(
                    QEasingCurve.OutCubic if want_shown else QEasingCurve.InCubic
                )
                self.anim.setStartValue(self.geometry())
                self.anim.setEndValue(to)
                self.anim.start()
            else:
                self.setGeometry(to)
                if not want_shown and not self.force_show:
                    self.hide()
            self.last = to
        elif not want_shown and not self.force_show and self.isVisible() and self.anim.state() == QPropertyAnimation.Stopped:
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

    def mouseReleaseEvent(self, e):
        if not self.drag:
            return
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
            m = QMenu()
            m.setStyleSheet(MENU_STYLE)
            m.addAction("打开控制台", self.desk.expand)
            m.addAction("服务与灵动岛大小", self.desk.switch)
            service = m.addMenu("执行服务 · " + self.desk.service.currentText())
            service.setStyleSheet(MENU_STYLE)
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
        p.setRenderHint(QPainter.Antialiasing)
        f = self.factor
        p.scale(f, f)
        w, h = round(self.width() / f), round(self.height() / f)
        cy = h // 2

        # Moonlit midnight navy & champagne gold palette (见字如愈 inspired)
        bg_top = QColor("#10203b" if self.hover else "#0b172e")
        bg_bot = QColor("#0a1529" if self.hover else "#081224")
        bg_top.setAlpha(244)
        bg_bot.setAlpha(246)
        gold = QColor("#e8ca8b")
        gold_soft = QColor("#f4d9a6")
        mist = QColor("#7da8d6")
        ivory = QColor("#fffaf0")
        muted = QColor("#aeb8cb")
        crimson = QColor("#ff968c")

        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0.0, bg_top)
        grad.setColorAt(1.0, bg_bot)

        border_col = QColor(244, 217, 166, 95 if self.hover else 58)

        if self.button:
            p.setPen(QPen(border_col, 1.0))
            p.setBrush(grad)
            p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), cy, cy)
        else:
            path = QPainterPath()
            r = min(22, max(16, h // 2))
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
            p.setPen(QPen(border_col, 1.1))
            p.setBrush(grad)
            p.drawPath(path)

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
            p.setBrush(QColor(58, 34, 43, 235) if d.mic else QColor(24, 42, 72, 235))
            p.drawEllipse(QPoint(x, y), 16, 16)
            ring_col = QColor(255, 150, 140, 120) if d.mic else QColor(232, 202, 139, 110)
            p.setPen(QPen(ring_col, 1.0))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPoint(x, y), 16, 16)
            p.setPen(QPen(crimson if d.mic else gold, 1.8))
            if d.mic:
                p.drawRoundedRect(x - 5, y - 5, 10, 10, 2, 2)
            else:
                p.drawRoundedRect(x - 3, y - 9, 6, 11, 3, 3)
                p.drawArc(x - 6, y - 6, 12, 12, 180 * 16, 180 * 16)
                p.drawLine(x, y + 6, x, y + 9)

        if self.button:
            p.setPen(Qt.NoPen)
            p.setBrush(crimson if d.mic else gold)
            if d.mic:
                p.drawRoundedRect(11, 8, 9, 9, 2, 2)
            else:
                p.drawRoundedRect(14, 5, 5, 10, 2.5, 2.5)
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(gold, 1.3))
                p.drawArc(11, 6, 11, 11, 180 * 16, 180 * 16)
                p.drawLine(16, 17, 16, 20)
            txt(29, cy, 42, "挂断" if d.mic else "接听", 12, ivory)
            p.end()
            return

        # Left animated moonlit gold sound bars
        bar_cy = 23 if h >= 64 else cy
        p.setPen(Qt.NoPen)
        for i, a in enumerate((6, 12, 18, 10, 15, 7)):
            z = (
                int(a * (1 + 0.52 * math.sin(time.monotonic() * 10 + i * 0.9)))
                if active or d.busy
                else a
            )
            p.setBrush(gold if i < 4 else mist)
            p.drawRoundedRect(24 + i * 5, bar_cy - z // 2, 3, z, 1.5, 1.5)

        if h < 56:
            # Compact hover bar
            txt(60, cy, 46, "Sona", 14, ivory)
            svc = {"dsh": "DeepSeek", "agy": "AGY", "codex": "Codex"}.get(
                d.service.currentData(), "Codex"
            )
            txt(102, cy, 88, "·  " + svc, 12, gold_soft, QFont.Normal)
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
                        gold,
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
                # Subtle gold reading progress bar at bottom
                if self._page_hold > 0:
                    elapsed = max(0.0, time.monotonic() - self._page_started - 0.24)
                    prog = max(0.0, min(1.0, elapsed / self._page_hold))
                    bar_w = w - 64
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(255, 255, 255, 22))
                    p.drawRoundedRect(32, h - 5, bar_w, 2, 1, 1)
                    p.setBrush(QColor(232, 202, 139, 195))
                    p.drawRoundedRect(32, h - 5, max(4, int(bar_w * prog)), 2, 1, 1)
            else:
                mode_name = d.mode.currentText()
                state = (
                    ("在听 · 处理中" if active else "处理中…")
                    if d.busy
                    else (f"在听 · {mode_name}" if active else "启动麦克风…" if d.mic else "Sona")
                )
                txt(content_x, 20, content_w, state, 12, gold if (active or d.busy) else ivory)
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
