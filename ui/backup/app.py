"""SonaDesk for Windows. The engine is isolated from Qt's GUI thread."""

import sys, os, queue, threading, subprocess as sp, time, socket, secrets, runpy, math, json, re, ctypes
from pathlib import Path

D = Path(__file__).resolve().parent
os.chdir(D)
from PySide6.QtCore import Qt, QTimer, QPointF, QSize, QTime
from PySide6.QtGui import (
    QPainter,
    QColor,
    QPen,
    QPainterPath,
    QLinearGradient,
    QRadialGradient,
    QFont,
    QIcon,
    QPixmap,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import *

voice_api = runpy.run_path(str(D / "voice.py"))
listen = voice_api["listen"]
warmup = voice_api["warmup"]
island_api = runpy.run_path(str(D / "island.py"))
Pill = island_api["Pill"]
routes = runpy.run_path(str(D / "routes.py"))
GOLD = "#e8ca8b"
MINT = GOLD


class Wave(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(120)
        self.active = False
        self.phase = 0
        self.tick = QTimer(self)
        self.tick.timeout.connect(self.step)

    def step(self):
        self.phase += 0.09
        self.update()

    def animate(self, on):
        self.active = on
        if on:
            self.tick.start(48)
        else:
            self.tick.stop()
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        g = QRadialGradient(w * 0.50, h * 0.50, w * 0.46)
        g.setColorAt(0, QColor(232, 202, 139, 36))
        g.setColorAt(0.55, QColor(62, 108, 168, 22))
        g.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(self.rect(), g)
        for j in range(40):
            t = j / 39
            line = QPainterPath()
            for i in range(181):
                x = i / 180
                u = x * 2 - 1
                env = math.sin(math.pi * x) ** 2
                a = math.sin(10 * u + 2.85 * t + self.phase) * (
                    0.6 + 0.35 * math.cos(6 * u - 4 * t)
                )
                b = 0.32 * math.sin(17 * u - 3.7 * t - self.phase * 0.73)
                y = h * (0.5 + env * (a + b) * (0.36 if self.active else 0.30))
                (line.moveTo if not i else line.lineTo)(x * w, y)
            grad = QLinearGradient(0, 0, w, 0)
            for x, col in [
                (0, "#0e1d38"),
                (0.24, "#5d88bd"),
                (0.50, "#e8ca8b"),
                (0.76, "#c9b38c"),
                (1, "#0e1d38"),
            ]:
                c = QColor(col)
                c.setAlpha(64 + int(68 * abs(2 * t - 1)))
                grad.setColorAt(x, c)
            p.setPen(QPen(grad, 1))
            p.drawPath(line)
        p.end()


def symbol(code, color="#b7c3cb"):
    pix = QPixmap(48, 48)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setPen(QColor(color))
    p.setFont(QFont("Segoe Fluent Icons", 24))
    p.drawText(pix.rect(), Qt.AlignCenter, chr(code))
    p.end()
    return QIcon(pix)


def label(text, style=""):
    l = QLabel(text)
    l.setTextFormat(Qt.PlainText)
    l.setStyleSheet(style)
    l.setWordWrap(True)
    return l


def btn(text, func, icon=None, name=""):
    b = QPushButton(text)
    b.setObjectName(name)
    b.clicked.connect(lambda: func())
    if icon:
        b.setIcon(symbol(icon, "#10203b" if name == "go" else "#d5deec"))
        b.setIconSize(QSize(19, 19))
    b.setCursor(Qt.PointingHandCursor)
    return b


def layout(w=None, h=False, pad=0, spacing=10):
    a = (QHBoxLayout if h else QVBoxLayout)(w)
    a.setContentsMargins(*([pad] * 4 if type(pad) == int else pad))
    a.setSpacing(spacing)
    return a


def box(a, *items):
    for i in items:
        if type(i) == int:
            a.addStretch(i)
        elif isinstance(i, QLayout):
            a.addLayout(i)
        else:
            a.addWidget(i)
    return a


def row(*items):
    return box(layout(h=True), *items)


muted = "color:#aeb8cb;font-size:13px"
title = "color:#fffaf0;font-size:24px;font-weight:600"


class Engine:
    def __init__(self, post, provider):
        self.provider = provider
        self.post = post
        self.client = self.brain = None
        self.closed = False
        self.cancel = threading.Event()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = str(s.getsockname()[1])
        self.url = "ws://127.0.0.1:" + self.port + "/v1/session"
        self.env = dict(
            os.environ,
            FREEFALL_OWNER_TOKEN=secrets.token_hex(32),
            FREEFALL_OWNER_BRAIN=self.url,
        )

    def spawn(self, args):
        return sp.Popen(
            args,
            cwd=D,
            env=self.env,
            stdin=sp.DEVNULL,
            stdout=sp.PIPE,
            stderr=sp.STDOUT,
            encoding="utf-8",
            errors="replace",
            creationflags=sp.CREATE_NO_WINDOW,
        )

    def boot(self):
        try:
            self.brain = self.spawn(
                [
                    D / "brain/python/python.exe",
                    "-I",
                    "-B",
                    "-u",
                    *(
                        [D / "bridge.py"]
                        if self.provider == "codex"
                        else [D / "planner.py", self.provider]
                    ),
                    "--port",
                    self.port,
                ]
            )
            if self.closed:
                return self.close()
            for raw in self.brain.stdout:
                line = raw.strip()
                if "brain listening on " + self.url in line:
                    self.post("ready", self.provider)
                if line.startswith("PLAN:"):
                    self.post("plan", line[5:].strip())
                if "Model call failed" in line:
                    self.post(
                        "error", "模型请求失败，请检查所选服务的登录、网络或额度。"
                    )
        finally:
            if not self.closed:
                self.post("dead", "服务未就绪，请检查所选客户端是否已安装并登录。")

    def request(self, app, text, act):
        try:
            args = [
                D / "bin/freefall-windows.exe",
                "--brain",
                self.url,
                "--private",
                app,
                "--mode",
                "background" if act else "dry-run",
                "--seconds",
                "120",
                "--yes",
                "--text",
                text,
            ]
            if self.closed or self.cancel.is_set():
                return
            self.client = c = self.spawn(args)
            if self.closed or self.cancel.is_set():
                self.stop()
            try:
                result = c.communicate(timeout=140)[0]
            except sp.TimeoutExpired:
                self.stop()
                self.post("error", "任务超时，已中止")
                return
            if self.cancel.is_set():
                self.post("error", "已停止任务")
            elif "Windows considered" in result:
                self.post("error", "找不到目标窗口。请取消最小化并重新选择应用。")
            elif (
                c.returncode
                or "brain verified:" not in result
                or "ok=true" not in result
                or "ok=false" in result
            ):
                self.post(
                    "error",
                    next(
                        (
                            s[:190]
                            for s in result.splitlines()
                            if "error:" in s or "ok=false" in s
                        ),
                        "未确认执行结果，请检查应用。",
                    ),
                )
        except Exception as exc:
            self.post("error", str(exc))
        finally:
            self.post("finish", "")

    def stop(self):
        self.cancel.set()
        if self.client and self.client.poll() is None:
            self.client.terminate()

    def close(self):
        self.closed = True
        self.stop()
        if self.brain and self.brain.poll() is None:
            self.brain.terminate()


def apps():
    from ctypes import wintypes as wt

    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    k.OpenProcess.restype = wt.HANDLE
    k.QueryFullProcessImageNameW.argtypes = [
        wt.HANDLE,
        wt.DWORD,
        wt.LPWSTR,
        ctypes.POINTER(wt.DWORD),
    ]
    k.CloseHandle.argtypes = [wt.HANDLE]
    names = set()

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def enum(hwnd, _):
        if (
            u.IsWindowVisible(hwnd)
            and not u.IsIconic(hwnd)
            and u.GetWindowTextLengthW(hwnd)
        ):
            pid = wt.DWORD()
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            h = k.OpenProcess(0x1000, False, pid.value)
            if h:
                buf = ctypes.create_unicode_buffer(2048)
                n = wt.DWORD(2048)
                if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                    app = Path(buf.value).stem
                    if app.lower() not in (
                        "pythonw",
                        "shellexperiencehost",
                        "applicationframehost",
                        "textinputhost",
                        "systemsettingsbroker",
                        "searchhost",
                        "startmenuexperiencehost",
                        "lockapp",
                    ):
                        names.add(app)
                k.CloseHandle(h)
        return True

    u.EnumWindows(enum, 0)
    return sorted(names, key=str.lower)


class Desk(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Sona")
        self.resize(1030, 715)
        self.setMinimumSize(890, 650)
        self.hearing = False
        self.notice = ""
        self.live_text = ""
        self.last_query = ""
        self.granted = False
        self.quitting = False
        self.q = queue.Queue()
        self.mic = None
        self.busy = self.ready = False
        self.history = []
        self.current = None
        outer = layout(self, True, 0, 0)
        side = QFrame()
        side.setObjectName("side")
        side.setFixedWidth(203)
        nav = layout(side, pad=(16, 23, 16, 20), spacing=7)
        logo = QLabel()
        logo.setPixmap(QIcon("sona.ico").pixmap(38, 38))
        box(
            nav,
            row(
                logo,
                label("Sona", "font-size:21px;font-weight:bold"),
                label("SonaDesk", muted),
                1,
            ),
        )
        nav.addSpacing(36)
        self.tabs = []
        self.pages = QStackedWidget()
        for j, (name, code) in enumerate(
            [
                ("控制台", 0xE80F),
                ("会话记录", 0xE81C),
                ("设置与帮助", 0xE713),
                ("服务与灵动岛", 0xE8AB),
            ]
        ):
            b = btn(name, lambda j=j: self.page(j), code, "nav")
            b.setCheckable(True)
            nav.addWidget(b)
            self.tabs.append(b)
        self.service = QComboBox()
        for name, id in [
            ("Codex", "codex"),
            ("Antigravity", "agy"),
            ("DeepSeek Harness", "dsh"),
        ]:
            self.service.addItem(name, id)
        self.service.setToolTip("更换负责规划电脑操作的账号，不会自动重放任务")
        self.connection = label("正在连接…", muted)
        box(
            nav,
            1,
            btn("收起到灵动岛", self.compact, 0xE8A7, "nav"),
            label("  ─────────────", "color:#1f3152"),
            label("   操控服务", muted),
            self.service,
            self.connection,
        )
        box(outer, side, self.pages)
        page = QWidget()
        self.pages.addWidget(page)
        a = layout(page, pad=(34, 24, 34, 24), spacing=13)
        self.follow = QCheckBox("在 AI 应用标题栏显示跟随接听按钮（默认关闭）")
        self.follow.setChecked(False)
        self.every = QCheckBox("扩展跟随按钮到其他前台应用")
        self.every.setChecked(False)
        self.custom = QLineEdit()
        self.custom.setPlaceholderText("添加进程名，多个用逗号分隔，如 notepad, wps")
        self.bound = None
        self.lang = QComboBox()
        for text, key in [
            ("中英流式 · X-ASR", "X-ASR"),
            ("多语自动 · Whisper", "auto"),
            ("English", "en"),
            ("普通话", "zh"),
            ("日本語", "ja"),
            ("한국어", "ko"),
            ("Français", "fr"),
            ("Deutsch", "de"),
            ("Español", "es"),
            ("Português", "pt"),
            ("Русский", "ru"),
            ("Italiano", "it"),
            ("العربية", "ar"),
            ("हिन्दी", "hi"),
            ("轻量中文 · Vosk", "Vosk"),
        ]:
            self.lang.addItem(text, key)
        self.mode = QComboBox()
        self.mode.addItems(["只读分析", "电脑操控", "语音输入"])
        self.mode.setFixedWidth(128)
        self.target = QComboBox()
        self.target.setMinimumWidth(172)
        self.refresh()
        self.refreshBtn = btn("", self.refresh, 0xE72C)
        self.refreshBtn.setToolTip("刷新可见应用")
        box(a, row(self.target, self.refreshBtn, 1, self.lang, self.mode))
        self.head = label("今天，想让我做什么？", "font-size:28px;font-weight:600")
        self.head.setAlignment(Qt.AlignCenter)
        self.tip = label("点击接听后直接说话，或在下方输入任务", muted)
        self.tip.setAlignment(Qt.AlignCenter)
        self.wave = Wave()
        a.addWidget(self.wave, 3)
        box(a, self.head, self.tip)
        a.addSpacing(4)
        area = QFrame()
        area.setObjectName("composer")
        v = layout(area, pad=(14, 12, 14, 13), spacing=6)
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("描述任务，例如「帮我总结当前窗口的内容」")
        self.input.setFixedHeight(70)
        self.mbutton = btn("开启语音", self.voice, 0xE720)
        self.send = btn("发送任务", self.submit, 0xE724, "go")
        self.stop = btn("停止", self.stop_all, 0xE71A)
        box(
            v,
            self.input,
            row(self.mbutton, 1, label("Ctrl + Enter", muted), self.stop, self.send),
        )
        box(a, area)
        self.reply = label("尚无任务。窗口内容只会在你发出任务后共享。", muted)
        self.reply.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.reply.setMaximumHeight(64)
        box(
            a,
            row(
                label("最近回复", "font-weight:600"),
                1,
                btn("查看记录", lambda: self.page(1), 0xE72A, "link"),
            ),
            self.reply,
        )
        a.addSpacing(5)
        p = QWidget()
        self.pages.addWidget(p)
        v = layout(p, pad=30, spacing=18)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setObjectName("log")
        box(
            v,
            row(label("会话记录", title), 1, btn("清空", self.clear, 0xE74D)),
            label("只保留本次运行的任务和回复，关闭应用后清空。", muted),
            self.log,
        )
        p = QWidget()
        self.pages.addWidget(p)
        v = layout(p, pad=32, spacing=15)
        self.hotlabel = label("", muted)
        self.info = label("正在检查服务…", muted)
        box(
            v,
            label("设置与帮助", title),
            label("操控服务   ·   左下角选择账号来源"),
            self.info,
            btn("重新连接当前服务", self.connect, 0xE72C),
            label("本地语音   ·   X-ASR / Whisper / Vosk"),
            label(
                "点击接听后直接说话。X-ASR 支持中英流式识别，Whisper 在停顿时识别多语。输入模式先点好输入框，接听后转写一句，不按回车。说“停止监听”或“Stop listening”关闭。",
                muted,
            ),
            row(self.follow, self.every),
            self.custom,
            label("窗口共享与控制"),
            label(
                "操控与分析会向所选服务提供目标应用的窗口信息。请先关闭敏感内容，保持目标可见。只读模式用于提问。电脑操控会执行点击和输入，请自行核对结果。",
                muted,
            ),
            self.hotlabel,
            label(
                "Ctrl + Enter  发送任务       Ctrl + M  悬浮条       连按两次 Esc  中止操作",
                muted,
            ),
            1,
            label("SonaDesk  0.2.0   /   Windows x64   ·   Freefall 0.3.0", muted),
        )
        self.routes_page()
        from PySide6.QtCore import QSettings

        self.prefs = QSettings("SonaDesk", "Voice")
        self.service.setCurrentIndex(
            max(0, self.service.findData(self.prefs.value("provider", "codex")))
        )
        self.zoom.setValue(int(self.prefs.value("islandSize", 92)))
        self.zoom.valueChanged.connect(lambda v: self.prefs.setValue("islandSize", v))
        self.autohide.setChecked(self.prefs.value("autoHideIsland", True, type=bool))
        self.autohide.toggled.connect(
            lambda v: self.prefs.setValue("autoHideIsland", v)
        )
        self.hotkey = island_api["Hotkey"](self)
        self.hotlabel.setText(self.hotkey.status)
        self.service.currentIndexChanged.connect(self.change_service)
        self.island = Pill(self)
        self.dock = Pill(self, True)
        if not self.autohide.isChecked():
            self.island.show()
        self.tray = QSystemTrayIcon(QIcon("sona.ico"), self)
        menu = QMenu(self)
        menu.addAction("打开 Sona", self.expand)
        menu.addAction("接听 / 停止", self.voice)
        menu.addAction("退出", self.shutdown)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: self.expand() if reason == QSystemTrayIcon.Trigger else None
        )
        self.tray.show()
        from PySide6.QtCore import QSettings

        prefs = QSettings("SonaDesk", "Voice")
        for toggle, key in [(self.follow, "followButton"), (self.every, "other")]:
            toggle.setChecked(prefs.value(key, toggle.isChecked(), type=bool))
            toggle.toggled.connect(lambda value, key=key: prefs.setValue(key, value))
        self.custom.setText(prefs.value("extra", ""))
        self.custom.textChanged.connect(lambda value: prefs.setValue("extra", value))
        self.lang.setCurrentIndex(
            max(0, self.lang.findData(prefs.value("lang", "X-ASR")))
        )
        self.lang.currentIndexChanged.connect(
            lambda _: (
                prefs.setValue("lang", self.lang.currentData()),
                threading.Thread(
                    target=warmup, args=(self.lang.currentData(),), daemon=True
                ).start(),
            )
        )
        self.page(0)
        self.connect()
        threading.Thread(
            target=warmup, args=(self.lang.currentData(),), daemon=True
        ).start()
        self.t = QTimer(self)
        self.t.timeout.connect(self.poll)
        self.t.start(35)
        for key, cb in [("Ctrl+Return", self.submit), ("Ctrl+M", self.compact)]:
            keyobj = QShortcut(QKeySequence(key), self)
            keyobj.activated.connect(cb)

    def routes_page(self):
        p = QWidget()
        self.pages.addWidget(p)
        v = layout(p, pad=28, spacing=11)
        self.text = QPlainTextEdit()
        self.text.setObjectName("draft")
        self.text.setFixedHeight(80)
        self.text.setPlaceholderText("本地文字问答，不调用电脑操控账号")
        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setRange(60, 130)
        self.zoomline = label("92%")
        self.zoom.valueChanged.connect(lambda v: self.zoomline.setText(str(v) + "%"))
        self.autohide = QCheckBox("空闲自动隐藏（鼠标滑至屏幕顶边中央平滑唤出）")
        self.autohide.setChecked(True)
        self.profiles = []
        options = row()
        for idx in range(self.service.count()):
            name = self.service.itemText(idx)
            button = btn(name, lambda idx=idx: self.service.setCurrentIndex(idx))
            button.setCheckable(True)
            self.profiles.append(button)
            options.addWidget(button)
        self.localmodels = QComboBox()
        self.localmodels.setMinimumWidth(215)
        self.localout = QPlainTextEdit()
        self.localout.setReadOnly(True)
        self.localout.setObjectName("log")
        self.localout.setPlaceholderText("本机模型的回复会出现在这里")
        self.localid = 0
        box(
            v,
            label("电脑操控服务", title),
            options,
            label(
                "切换后，下一条任务使用所选客户端自己的登录和额度。已执行步骤不会重放。",
                muted,
            ),
            label(
                "Codex 支持画面分析。Antigravity 和 DeepSeek Harness 读取窗口控件，可输入文字、按按钮，不支持纯图像定位。",
                muted,
            ),
            label("顶部灵动岛"),
            row(label("小"), self.zoom, label("大"), self.zoomline),
            self.autohide,
            label(
                "默认隐藏于主屏顶边；鼠标滑至顶边中央或开始听写/收到回复时自动滑下，长回复自动双行分段轮播。",
                muted,
            ),
            label("本机 Ollama   ·   文字问答"),
            self.text,
            row(
                self.localmodels,
                btn("刷新模型", self.scanmodels),
                btn("本地运行", self.localrun),
            ),
            self.localout,
        )
        self.scanmodels()

    def switch(self):
        self.page(3)
        self.expand()

    def receive(self, window):
        self.voice(window)

    def change_service(self, *_):
        if self.busy:
            return
        self.off()
        self.prefs.setValue("provider", self.service.currentData())
        self.connect()
        self.say("切换至 " + self.service.currentText())

    def scanmodels(self):
        def fetch():
            try:
                items = routes["models"]()
            except Exception:
                items = []
            self.q.put((self, "models", items))

        threading.Thread(target=fetch, daemon=True).start()

    def localrun(self):
        if self.localmodels.currentIndex() < 0 or not self.text.toPlainText().strip():
            self.localout.setPlainText(
                "请先填写任务并启动 Ollama，刷新后选择本地模型。"
            )
            return
        self.off()
        self.localid += 1
        gid = self.localid
        model = self.localmodels.currentText()
        text = self.text.toPlainText()
        self.localout.setPlainText("正在等待 " + model + " …")

        def ask():
            try:
                result = routes["ask"](model, text)
            except Exception as e:
                result = "未收到本机回复：" + str(e)
            self.q.put((self, "local", (gid, result)))

        threading.Thread(target=ask, daemon=True).start()

    def page(self, i):
        self.pages.setCurrentIndex(i)
        for j, b in enumerate(self.tabs):
            b.setChecked(j == i)

    def refresh(self):
        name = self.target.currentText()
        self.target.clear()
        self.target.addItem("请选择应用")
        self.target.addItems(apps())
        if name:
            self.target.setCurrentText(name)

    def clear(self):
        self.previous = ""
        self.text.clear()
        self.localout.clear()
        self.log.clear()
        self.reply.setText("已清空会话记录。")

    def compact(self):
        self.hide()
        if not self.autohide.isChecked():
            self.island.show()

    def expand(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def say(self, t):
        self.notice = t
        QTimer.singleShot(6800, lambda: self.forget(t))

    def forget(self, t):
        if self.notice == t:
            self.notice = ""

    def connect(self):
        if self.busy:
            return
        self.off()
        if hasattr(self, "engine"):
            self.engine.close()
        self.ready = False
        self.connection.setText("   正在连接…")
        self.info.setText("正在启动 " + self.service.currentText())
        self.engine = e = Engine(
            lambda k, v: self.q.put((e, k, v)), self.service.currentData()
        )
        threading.Thread(target=e.boot, daemon=True).start()

    def off(self):
        if self.mic:
            self.mic.set()
        self.mic = None
        self.hearing = False
        self.granted = False
        self.live_text = ""
        self.notice = ""

    def stop_all(self):
        self.off()
        self.engine.stop()

    def voice(self, window=None):
        if self.mic:
            return self.off()
        if self.busy:
            return self.say("请等待当前任务结束")
        self.notice = ""
        self.live_text = ""
        self.island.clear_reply()
        self.granted = False
        self.bound = window
        if window:
            name = window[1]
            if self.target.findText(name) < 0:
                self.target.addItem(name)
            self.target.setCurrentText(name)
        self.mic = h = threading.Event()
        self.tip.setText("正在启动本地语音识别…")
        self.island.sync()
        threading.Thread(
            target=listen,
            args=(lambda k, v: self.q.put((h, k, v)), h, None, self.lang.currentData()),
            daemon=True,
        ).start()

    def allowed(self, voice=False):
        if not self.ready or self.busy:
            return False
        if self.target.currentIndex() < 1:
            self.tip.setText("请先从上方选择目标应用")
            return False
        app = self.target.currentText()
        t = (
            "接听期间，识别到的每句话都会作为任务发送，直到停止监听。"
            if voice
            else "本次任务将交给所选服务。"
        )
        return (
            QMessageBox.question(
                self,
                "确认共享",
                t
                + "\n执行服务："
                + self.service.currentText()
                + "\n应用 "
                + app
                + " 的多个窗口可能被共享。\n权限："
                + self.mode.currentText(),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        )

    def submit(self):
        if self.mic:
            return
        if self.mode.currentIndex() == 2:
            return self.say("先点目标输入框，再点悬浮接听按钮")
        text = self.input.toPlainText().strip()
        if text and self.allowed():
            self.request(text)

    def request(self, text):
        if self.busy or not self.ready:
            return
        self.previous = text
        self.last_query = text
        self.island.clear_reply()
        self.log.appendPlainText("执行服务 · " + self.service.currentText())
        self.busy = True
        self.engine.cancel.clear()
        self.answer = ""
        app = self.target.currentText()
        self.log.appendPlainText(
            "\n"
            + QTime.currentTime().toString("HH:mm:ss")
            + "   "
            + app
            + "   ·   "
            + self.mode.currentText()
            + "\n"
            + text
        )
        self.head.setText("正在处理任务")
        self.tip.setText(text[:48])
        self.reply.setText("正在等待 " + self.service.currentText() + " 回复…")
        threading.Thread(
            target=self.engine.request,
            args=(app, text, self.mode.currentIndex() == 1),
            daemon=True,
        ).start()

    def poll(self):
        while not self.q.empty():
            src, k, v = self.q.get()
            if src is self:
                if k == "models":
                    self.localmodels.clear()
                    self.localmodels.addItems(v)
                    self.localmodels.setPlaceholderText("未找到 Ollama 模型")
                elif k == "local" and v[0] == self.localid:
                    self.localout.setPlainText(v[1])
                    self.island.show_reply(v[1], self.text.toPlainText().strip())
                continue
            if src is not self.engine and src is not self.mic:
                continue
            if k == "ready":
                self.ready = True
                self.connection.setText("   ●  服务就绪")
                self.connection.setStyleSheet("color:" + MINT + ";font-size:13px")
                self.info.setText(
                    self.service.currentText()
                    + " 适配器已加载。实际额度和登录状态以任务返回为准。"
                )
            elif k == "dead":
                self.ready = False
                self.connection.setText("   未连接")
                self.info.setText(v)
                self.tip.setText(v)
            elif k == "plan":
                self.log.appendPlainText("  " + v)
                if v.startswith("done"):
                    text = v[4:].strip()
                    try:
                        text = json.loads(text)
                    except Exception:
                        pass
                    self.answer = str(text)
                    self.reply.setText(self.answer[:140])
                    self.island.show_reply(self.answer, self.last_query)
            elif k in ("msg", "error"):
                self.log.appendPlainText(v)
                self.reply.setText(v[:140])
                self.answer = v
                self.say("任务未完成 · 可右键切换服务" if k == "error" else v[:46])
            elif k == "finish":
                self.busy = False
                if not self.answer:
                    self.reply.setText("会话结束，请在记录中核对操作。")
            elif k == "mic":
                self.hearing = True
                self.live_text = ""
                self.tip.setText(
                    (
                        self.target.currentText()
                        if self.target.currentIndex() > 0
                        else "本地转写"
                    )
                    + " · "
                    + self.lang.currentText()
                )
            elif k == "partial" and not self.busy:
                self.notice = ""
                self.live_text = "我：" + v
                self.tip.setText(v[:56])
                self.island.sync()
            elif k == "micend":
                self.off()
                if not self.island.caption_active() and not self.busy:
                    self.say(self.reply.text()[:40])
            elif k == "said":
                self.live_text = "我：" + v
                self.last_query = v
                self.tip.setText(v[:56])
                if v.lower().strip("。.!？?") in (
                    "停止",
                    "停止监听",
                    "电脑停止监听",
                    "电脑停止",
                    "停止操作",
                    "stop listening",
                    "stop",
                    "stop recording",
                ):
                    self.stop_all()
                    continue
                if self.busy:
                    continue
                if self.mode.currentIndex() == 2:
                    ok = island_api["insert"](self.bound, v)
                    self.off()
                    if not ok:
                        self.input.setPlainText(v)
                        self.page(0)
                        self.expand()
                    self.say(
                        "已输入，请核对后发送" if ok else "焦点已变化，转写已留在控制台"
                    )
                    continue
                if (
                    self.bound
                    and self.granted
                    and self.bound[0] != island_api["u"].GetForegroundWindow()
                ):
                    self.off()
                    self.say("已切换应用，请重新接听")
                    continue
                text = re.sub(r"^(电脑|computer)[，,、。 ]*", "", v, flags=re.I).strip()
                if not text:
                    continue
                self.input.setPlainText(text)
                if re.search(
                    "删除|付款|转账|购买|发送邮件|密码|关机|格式化|提交订单|delete|purchase|transfer money|password",
                    text,
                    re.I,
                ):
                    self.off()
                    self.expand()
                    self.say("请手动核对敏感操作")
                    continue
                if not self.ready or self.target.currentIndex() < 1:
                    self.off()
                    self.page(0)
                    self.expand()
                    self.say("已转写，请选择应用后发送")
                    continue
                if not self.granted:
                    self.expand()
                    self.page(0)
                    if not self.allowed(True):
                        self.off()
                        continue
                    if self.mic is not src:
                        continue
                    self.granted = True
                    self.compact()
                    # Discard audio captured during consent.
                    while not self.q.empty():
                        item = self.q.get()
                        if item[0] is not src or item[1] == "micend":
                            self.q.put(item)
                            break
                self.input.clear()
                self.request(text)
        locked = self.busy or bool(self.mic)
        if self.wave.active != (locked and self.isVisible()):
            self.wave.animate(locked and self.isVisible())
        if not self.busy:
            self.head.setText("正在聆听" if self.mic else "今天，想让我做什么？")
            if not self.mic and self.ready and self.target.currentIndex() > 0:
                self.tip.setText("点击接听后直接说话，或在下方输入任务")
        for w in (self.mode, self.target, self.refreshBtn, self.lang):
            w.setEnabled(not locked)
        self.service.setEnabled(not locked)
        for i, b in enumerate(self.profiles):
            b.setEnabled(not locked)
            b.setChecked(self.service.currentIndex() == i)
        self.mbutton.setText("关闭语音" if self.mic else "开启语音")
        self.send.setEnabled(
            self.ready
            and not self.busy
            and self.mode.currentIndex() != 2
            and not self.mic
        )
        self.stop.setEnabled(locked)

    def closeEvent(self, event):
        if not self.quitting:
            event.ignore()
            self.compact()

    def shutdown(self):
        self.hotkey.close()
        self.quitting = True
        self.off()
        self.engine.close()
        self.tray.hide()
        self.island.hide()
        self.dock.hide()
        QApplication.quit()


STYLE = """
QWidget{background:#08142a;color:#f7f1e6;font:14px "Microsoft YaHei UI";}
QLabel{background:transparent;}
QLineEdit{padding:9px 12px;background:#101e36;border:1px solid #223554;border-radius:10px;color:#fffaf0;}
QLineEdit:focus{border-color:#e8ca8b;}
#side{background:#0b1830;border-right:1px solid #1a2c4a;}
QPushButton,QComboBox{padding:8px 14px;border:1px solid #233758;background:#101e36;border-radius:10px;min-height:22px;color:#f7f1e6;}
QPushButton:checked{background:#23283a;border-color:#e8ca8b;color:#f4d9a6;font-weight:600;}
QPushButton:hover,QComboBox:hover{background:#16294a;border-color:#4c4b47;}
QPushButton:disabled,QComboBox:disabled{color:#6d7b92;background:#0d192e;border-color:#1a2a45;}
QComboBox::drop-down{border:0;width:26px;}
QComboBox QAbstractItemView{background:#0d1b34;color:#f7f1e6;border:1px solid #3d3e44;border-radius:10px;selection-background-color:#26334a;selection-color:#f4d9a6;outline:0;padding:6px;}
QComboBox QAbstractItemView::item{padding:7px 12px;border-radius:7px;min-height:22px;}
#nav{border:1px solid transparent;background:transparent;text-align:left;padding:11px 13px;border-radius:10px;color:#aeb8cb;}
#nav:checked{background:#182742;border:1px solid rgba(232,202,139,0.28);color:#f4d9a6;font-weight:600;}
#nav:hover{background:#12223d;color:#fffaf0;}
#go{background:#e8ca8b;border:0;color:#10203b;font-weight:600;padding:9px 18px;border-radius:10px;}
#go:hover{background:#f4d9a6;}
#go:disabled{background:#4b473d;color:#9b978c;}
#link{border:0;color:#f4d9a6;background:transparent;padding:3px;}
#link:hover{color:#fffaf0;}
#composer,#log{border:1px solid #223554;background:#101e36;border-radius:16px;}
#log{padding:14px;}
QPlainTextEdit#draft{background:#101e36;border:1px solid #223554;border-radius:12px;padding:10px;}
QPlainTextEdit{background:transparent;border:0;color:#f7f1e6;font-size:15px;selection-background-color:#3a4a66;}
QCheckBox{spacing:8px;color:#dbe2ef;}
QCheckBox::indicator{width:16px;height:16px;border-radius:4px;border:1px solid #354b70;background:#101e36;}
QCheckBox::indicator:checked{background:#e8ca8b;border-color:#e8ca8b;}
QSlider::groove:horizontal{height:5px;background:#192c4d;border-radius:3px;}
QSlider::sub-page:horizontal{background:#e8ca8b;border-radius:3px;}
QSlider::handle:horizontal{width:15px;height:15px;margin:-5px 0;border-radius:7px;background:#f4d9a6;border:1px solid #10203b;}
QScrollBar:vertical{background:transparent;width:8px;margin:2px;}
QScrollBar::handle:vertical{background:#253a5e;border-radius:4px;min-height:24px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}
"""
if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon("sona.ico"))
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    app.setQuitOnLastWindowClosed(False)
    ctypes.windll.kernel32.CreateMutexW.restype = ctypes.c_void_p
    lock = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\SonaDesk-Voice-0.1")
    if ctypes.windll.kernel32.GetLastError() == 183 and "--preview" not in sys.argv:
        sys.exit(0)
    w = Desk()
    if "--preview" in sys.argv:
        w.show()
        w.island.force_show = True
        w.island.show_reply(
            "已为你整理好当前窗口的重点内容。接下来可以继续语音提问，或切换到电脑操控模式执行操作。",
            "帮我概括一下当前页面",
        )
        w.island.sync()

        def save():
            w.grab().scaledToWidth(820, Qt.SmoothTransformation).save(sys.argv[-1])
            w.island.grab().save(str(Path(sys.argv[-1]).with_name("pill.png")))
            w.shutdown()

        QTimer.singleShot(2200, save)
    sys.exit(app.exec())
