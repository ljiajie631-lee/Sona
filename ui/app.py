"""SonaDesk 0.3 for Windows — Sona 3D UI + Rust kernel + Adaptive Translucent Smart Note + Offline ASR.

- Top floating 3D ball (spring-animated): left-click to type desktop commands,
  double-click or Ctrl+Alt+Space for SonaDesk offline X-ASR/Whisper/Vosk speech,
  right-click for light menu (AI Q&A, Smart Note Preview, Mode, Settings, Exit).
- Adaptive translucent smart note overlay (`SmartNoteOverlay`): appears in
  text-free empty space on the active screen, auto-flips white/black polarity
  against dark/light backgrounds, auto-fades short replies, keeps multi-step
  explanations visible with a hover-only top-right circular `×` close button.
"""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import queue
import runpy
import sys
import threading

D = Path(__file__).resolve().parent
os.chdir(D)

if __name__ == "__main__":
    _legacy_flags = {"--legacy-ui", "--settings", "--demo-note", "--demo-short", "--preview"}
    if not any(flag in sys.argv[1:] for flag in _legacy_flags):
        _native = runpy.run_path(str(D / "sonadesk_native.py"))
        _extra = [a for a in sys.argv[1:] if a != "--native-sayhand"]
        sys.exit(_native["run_native_sonadesk"](extra_args=_extra))

from PySide6.QtCore import QPoint, QSettings, Qt, QTimer
from PySide6.QtGui import QCursor, QFont
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QSystemTrayIcon,
    QWidget,
)


def _resolve_helper(name: str) -> Path:
    local = D / name
    if local.is_file():
        return local
    dictation_path = D / "dictation.py"
    if dictation_path.is_file():
        try:
            rt = Path(runpy.run_path(str(dictation_path))["runtime_dir"]())
            cand = rt / name
            if cand.is_file():
                return cand
        except Exception:
            pass
    return local


voice_api = runpy.run_path(str(_resolve_helper("voice.py")))
listen = voice_api["listen"]
warmup = voice_api["warmup"]

island_api = runpy.run_path(str(D / "island.py"))
Hotkey = island_api["Hotkey"]
insert_text = island_api["insert"]

routes = runpy.run_path(str(_resolve_helper("routes.py")))

sayhand_api = runpy.run_path(str(D / "sayhand_engine.py"))
Engine = sayhand_api["SonaEngine"]
PROVIDER_LABELS = sayhand_api["PROVIDER_LABELS"]
read_sayhand_prefs = sayhand_api["read_sayhand_prefs"]
update_sayhand_prefs = sayhand_api["update_sayhand_prefs"]
custom_instructions_path = sayhand_api["custom_instructions_path"]

ui_api = runpy.run_path(str(D / "sayhand_ui.py"))
SonaBall = ui_api["SonaBall"]
SonaSettingsWindow = ui_api["SonaSettingsWindow"]
SmartNoteOverlay = ui_api["SmartNoteOverlay"]
load_app_icon = ui_api["load_app_icon"]
LIGHT_MENU_STYLE = ui_api["LIGHT_MENU_STYLE"]


ASR_ITEMS = (
    ("中英流式 · X-ASR", "X-ASR"),
    ("Whisper · 多语自动", "auto"),
    ("Whisper · 中文", "zh"),
    ("Whisper · 英文", "en"),
    ("Vosk · 中文轻量", "Vosk"),
)

MODE_ITEMS = ("只读分析", "电脑操控", "语音输入")


class _HiddenStub:
    """Minimal no-op placeholder so host shutdown/test hooks stay clean."""

    def hide(self):
        pass

    def show(self):
        pass


class Desk(QWidget):
    """Minimal Sona-style host bridging SonaDesk offline ASR, Sona core, and Black AI Chat HUD."""

    def __init__(self):
        super().__init__()
        self.setObjectName("desk")
        self.setWindowTitle("Sona")
        self.setWindowIcon(load_app_icon(True))
        self.hide()

        self.prefs = QSettings("SonaDesk", "Voice")
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self.ready = False
        self.quitting = False
        self.mic: threading.Event | None = None
        self.hearing = False
        self.bound = None
        self.codex_panel = None

        # Built-in Codex multi-turn session for the floating obsidian '小黑框' AI chat
        self.chat_session = None
        self._pending_chat_prompt: str | None = None
        self._voice_for_chat = False

        self.live_text = ""
        self.last_query = ""
        self.answer = ""
        self.pending_reply = ""
        self.task_label = ""
        self._task_steps: list[str] = []
        self.notice = ""
        self.status_detail = "正在检查 Sona 内核…"

        # In-memory state holders preserving test & host API compatibility.
        self.log = QPlainTextEdit()
        self.reply = QLabel("")
        self.tip = QLabel("")
        self.target = QComboBox()
        self.target.addItem("当前桌面", "")
        self.service = QComboBox()
        for label, pid in PROVIDER_LABELS:
            self.service.addItem(label, pid)
        self.mode = QComboBox()
        for label in MODE_ITEMS:
            self.mode.addItem(label)
        self.lang = QComboBox()
        for label, code in ASR_ITEMS:
            self.lang.addItem(label, code)

        # Restore saved preferences (migrating legacy provider ids cleanly).
        saved_provider = self.prefs.value("provider", "chatgpt")
        legacy_map = {"codex": "chatgpt", "dsh": "deepseek", "agy": "chatgpt"}
        saved_provider = legacy_map.get(saved_provider, saved_provider)
        self.service.setCurrentIndex(max(0, self.service.findData(saved_provider)))

        saved_mode = int(self.prefs.value("modeIndex", 1))
        self.mode.setCurrentIndex(max(0, min(saved_mode, len(MODE_ITEMS) - 1)))

        saved_asr = self.prefs.value("lang", "X-ASR")
        self.lang.setCurrentIndex(max(0, self.lang.findData(saved_asr)))

        # Adaptive translucent topmost smart note overlay (empty-space + auto contrast).
        self.hud = SmartNoteOverlay(self)

        # Sona-style top floating 3D ball + frameless pure-white settings window.
        self.island = SonaBall(self)
        self.island.x_offset = int(self.prefs.value("ballOffsetX", 0))
        self.island._sync_geometry(instant=True)
        self.dock = _HiddenStub()
        self.settings_win = SonaSettingsWindow(self)

        # Tray icon using Sona's iconic 3D ball+cursor ICO.
        self.tray = QSystemTrayIcon(load_app_icon(True), self)
        self.tray.setToolTip("Sona")
        self.tray_menu = QMenu()
        self.tray_menu.setStyleSheet(LIGHT_MENU_STYLE)
        self.tray_menu.aboutToShow.connect(self._populate_tray_menu)
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

        # Global Windows hotkey Ctrl+Alt+Space (reused untouched from island.py).
        self.hotkey = Hotkey(self)

        # Boot persistent warm Sona Rust kernel & warm up local offline ASR.
        self.connect_engine()
        if warmup is not None:
            threading.Thread(
                target=warmup, args=(self.current_asr(),), daemon=True
            ).start()

        self.t = QTimer(self)
        self.t.timeout.connect(self.poll)
        self.t.start(35)

        self.island.show()

    # ---- Settings accessors used by SonaSettingsWindow ----

    def provider_items(self):
        return list(PROVIDER_LABELS)

    def current_provider(self) -> str:
        return self.service.currentData() or "chatgpt"

    def set_provider(self, provider_id: str):
        idx = self.service.findData(provider_id)
        if idx >= 0 and idx != self.service.currentIndex():
            self.service.setCurrentIndex(idx)
            self.prefs.setValue("provider", provider_id)
            self.connect_engine()

    def asr_items(self):
        return list(ASR_ITEMS)

    def current_asr(self) -> str:
        return self.lang.currentData() or "X-ASR"

    def set_asr(self, code: str):
        idx = self.lang.findData(code)
        if idx >= 0:
            self.lang.setCurrentIndex(idx)
            self.prefs.setValue("lang", code)
            if warmup is not None:
                threading.Thread(target=warmup, args=(code,), daemon=True).start()

    def current_mode_index(self) -> int:
        return self.mode.currentIndex()

    def set_mode_index(self, idx: int):
        if 0 <= idx < self.mode.count():
            self.mode.setCurrentIndex(idx)
            self.prefs.setValue("modeIndex", idx)
            if hasattr(self, "engine") and hasattr(self.engine, "set_act_mode"):
                self.engine.set_act_mode(idx == 1)
            self.say(f"已切换到：{MODE_ITEMS[idx]}")

    def read_kernel_prefs(self) -> dict:
        try:
            return read_sayhand_prefs()
        except Exception:
            return {"mouse_speed": "fast", "response_speed": "fast", "precise": False, "ask_first": True}

    def update_kernel_pref(self, key: str, value):
        try:
            update_sayhand_prefs({key: value})
            self.settings_win.refresh()
            if not self.busy and hasattr(self, "engine"):
                self.connect_engine()
        except Exception as exc:
            self.say("保存设置失败：" + str(exc)[:30])

    def instructions_path(self) -> Path:
        return custom_instructions_path()

    def save_ball_offset(self, x_offset: int):
        self.prefs.setValue("ballOffsetX", int(x_offset))

    # ---- Adaptive Translucent Smart Note & Quick AI Q&A ----

    def _ensure_chat_session(self):
        if self.chat_session is not None:
            return self.chat_session
        path = D / "codex_session.py"
        if not path.is_file():
            return None
        try:
            cls = runpy.run_path(str(path))["Session"]
            sess = cls(self)
            sess.feedback.connect(self._on_ai_feedback)
            sess.changed.connect(self._on_ai_state)
            self.chat_session = sess
            return sess
        except Exception as exc:
            self.hud.present("AI 问答", "error", f"无法加载 Codex 会话模块：{exc}", force_show=True)
            return None

    def ask_ai_quick(self):
        """Open the sleek top ball input in pure AI Q&A mode (reply floats in empty space)."""
        sess = self._ensure_chat_session()
        if sess is not None and sess.state == "off":
            sess.start()
        self.island.open_typing(
            placeholder="问 AI 一个问题，回答将浮现在空白处…",
            on_submit=self.submit_ai_question,
        )

    def open_black_chat(self):
        self.ask_ai_quick()

    def voice_for_black_chat(self):
        self._voice_for_chat = True
        self.voice()

    def submit_ai_question(self, text: str):
        clean = (text or "").strip()
        if not clean:
            return
        self.last_query = clean
        self.log.appendPlainText("AI 问答 · 我：" + clean)
        sess = self._ensure_chat_session()
        if sess is None:
            self.request(clean)
            return
        if sess.state == "ready":
            self._pending_chat_prompt = None
            self.say("AI 思考中…")
            sess.submit(clean)
        elif sess.state == "off":
            self._pending_chat_prompt = clean
            self.say("正在连接 AI 会话…")
            sess.start()
        elif sess.state == "starting":
            self._pending_chat_prompt = clean
            self.say("等待 AI 会话就绪…")
        else:
            self.say("上一条还在回复中，可按 Esc×2 中断")

    submit_black_chat = submit_ai_question

    def _on_ai_state(self, state: str):
        if state == "ready" and self._pending_chat_prompt and self.chat_session is not None:
            prompt = self._pending_chat_prompt
            self._pending_chat_prompt = None
            self.say("AI 思考中…")
            self.chat_session.submit(prompt)

    def _on_ai_feedback(self, phase: str, text: str):
        if self.quitting:
            return
        if phase == "ready":
            return
        if phase == "done":
            self.log.appendPlainText("AI：" + text)
            self.answer = text
            self.reply.setText(text[:140])
            self.hud.present("AI", "done", text, force_show=True)
        elif phase == "stream":
            self.hud.present("AI", "stream", text, force_show=True)
        elif phase in ("error", "cancelled"):
            self.hud.present("AI", phase, text, force_show=True)

    def preview_smart_note(self, short: bool = False):
        """Show a live sample of the adaptive empty-space floating note."""
        if short:
            self.hud.show_smart_note("已帮你完成当前操作，这条简短提示将在几秒后自动淡出。", persistent=False, reposition=True)
            return
        sample = (
            "智能文字浮窗已启用：\n"
            "1. 自动避开文字区域，出现在当前页面的空白处\n"
            "2. 自动感应底层明暗：深色背景白底黑字，浅色背景黑底白字\n"
            "3. 简短回答会自动淡出，多步说明常驻显示\n"
            "4. 鼠标移到右上角浮现圆形 × 即可关闭，拖动也会自动反色"
        )
        self.hud.show_smart_note(sample, persistent=True, reposition=True)

    # ---- UI actions ----

    def expand(self):
        """Show the frameless pure-white Sona settings window."""
        self.settings_win.refresh()
        self.settings_win.showNormal()
        self.settings_win.raise_()
        self.settings_win.activateWindow()

    def open_settings(self):
        self.expand()

    def open_sayhand_settings(self):
        if hasattr(self, "engine") and hasattr(self.engine, "open_settings_gui"):
            proc = self.engine.open_settings_gui()
            if proc is None:
                self.say("未找到 Sona 内核 (sayhand_bin/sayhand.exe)")

    def say(self, text: str):
        self.notice = text or ""
        if hasattr(self, "island") and hasattr(self.island, "show_notice"):
            self.island.show_notice(self.notice)

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            self.island.open_typing()

    def _build_menu(self, menu: QMenu):
        menu.clear()
        menu.addAction("打字操控桌面", self.island.open_typing)
        menu.addAction("AI 提问（自适应浮窗）", self.ask_ai_quick)
        if self.mic is None:
            menu.addAction("离线语音聆听  (Ctrl+Alt+Space)", self.voice)
        else:
            menu.addAction("停止离线语音", self.off)
        if self.busy:
            menu.addAction("停止当前任务  (Esc×2)", self.stop_all)
        menu.addSeparator()
        for idx, label in enumerate(MODE_ITEMS):
            act = menu.addAction(f"模式：{label}")
            act.setCheckable(True)
            act.setChecked(self.mode.currentIndex() == idx)
            act.setEnabled(not self.busy)
            act.triggered.connect(lambda _=False, i=idx: self.set_mode_index(i))
        menu.addSeparator()
        menu.addAction("预览智能文字浮窗", self.preview_smart_note)
        menu.addAction("设置…", self.open_settings)
        menu.addAction("Codex 试验面板", self.open_codex_panel)
        menu.addAction("Sona 登录与高级设置", self.open_sayhand_settings)
        menu.addSeparator()
        menu.addAction("退出 Sona", self.shutdown)

    def _populate_tray_menu(self):
        self._build_menu(self.tray_menu)

    def show_context_menu(self, global_pos: QPoint | None = None):
        menu = QMenu()
        menu.setStyleSheet(LIGHT_MENU_STYLE)
        self._build_menu(menu)
        menu.exec(global_pos or QCursor.pos())

    # ---- Sona persistent warm engine lifecycle ----

    def connect_engine(self):
        self.off()
        if hasattr(self, "engine") and self.engine is not None:
            self.engine.close()
        self.ready = False
        self.status_detail = "正在检查 Sona 内核…"
        self.tray.setIcon(load_app_icon(False))
        self.engine = e = Engine(
            lambda k, v: self.q.put((e, k, v)),
            self.current_provider(),
            act=(self.mode.currentIndex() == 1),
        )
        threading.Thread(target=e.boot, daemon=True).start()
        if hasattr(self, "settings_win"):
            self.settings_win.refresh()

    def confirm_action(self, yes: bool):
        if hasattr(self, "engine") and hasattr(self.engine, "confirm"):
            self.engine.confirm(yes)

    def submit_text(self, text: str):
        clean = (text or "").strip()
        if not clean:
            return
        self.last_query = clean
        if self.mode.currentIndex() == 2:
            if not insert_text(self.bound, clean):
                self.say("请先点好目标输入框")
            return
        self.request(clean)

    def request(self, text: str):
        if self.busy:
            return
        if not self.ready:
            self.say("内核未就绪，请右键打开设置检查")
            return
        self.busy = True
        self.engine.cancel.clear()
        self.pending_reply = ""
        self.task_label = text[:18]
        self._task_steps = [f"我：{text}"]
        self.notice = ""
        self.island.clear_confirm()
        self.log.appendPlainText("我：" + text)
        act = self.mode.currentIndex() == 1
        app_target = self.target.currentData() or ""
        threading.Thread(
            target=self.engine.request,
            args=(app_target, text, act),
            daemon=True,
        ).start()
        self.island.sync()

    # ---- Offline voice (SonaDesk X-ASR / Whisper / Vosk — untouched!) ----

    def voice(self, window=None):
        if self.busy:
            return self.say("请等待当前任务结束")
        if self.codex_panel is not None and self.codex_panel.voice.proc:
            self.codex_panel.voice.cancel("主界面开始接听，已取消独立面板录音。")
        if self.mic is not None:
            return self.commit_listening()
        self.bound = window or ctypes.windll.user32.GetForegroundWindow()
        self.notice = ""
        self.live_text = ""
        halt = threading.Event()
        self.mic = halt
        self.hearing = False
        self.island.sync()
        threading.Thread(
            target=listen,
            args=(
                lambda k, v: self.q.put((halt, k, v)),
                halt,
                None,
                self.current_asr(),
            ),
            daemon=True,
        ).start()

    def commit_listening(self):
        """Immediately submit current live ASR text without waiting for trailing silence."""
        text = (self.live_text or "").removeprefix("我：").strip()
        for_chat = self._voice_for_chat
        self._voice_for_chat = False
        self.off()
        if text:
            if for_chat:
                self.submit_black_chat(text)
            else:
                self.submit_text(text)

    def off(self):
        if self.mic is not None:
            self.mic.set()
            self.mic = None
        self.hearing = False
        self.live_text = ""
        if hasattr(self, "island"):
            self.island.sync()

    def stop_all(self):
        self._voice_for_chat = False
        self.off()
        if self.codex_panel is not None:
            self.codex_panel.emergency_stop()
        if getattr(self, "chat_session", None) is not None and self.chat_session.state in ("running", "sending"):
            self.chat_session.interrupt()
        if hasattr(self, "engine") and self.engine is not None:
            self.engine.stop()

    # ---- Codex standalone trial panel (kept intact for tests & trial window) ----

    def open_codex_panel(self):
        if self.mic:
            self.off()
        if self.codex_panel is None:
            path = D / "feedback.py"
            if not path.is_file():
                self.say("未找到 Codex 独立会话模块。")
                return None
            try:
                panel = runpy.run_path(str(path))["CodexPanel"]
                self.codex_panel = panel()
            except Exception as exc:
                self.log.appendPlainText("无法打开 Codex 独立会话：" + str(exc))
                self.say("无法打开 Codex 独立会话")
                return None
            if self.testAttribute(Qt.WA_DontShowOnScreen):
                self.codex_panel.setAttribute(Qt.WA_DontShowOnScreen)
                self.codex_panel.box.setAttribute(Qt.WA_DontShowOnScreen)
            self.codex_panel.session.feedback.connect(self._on_codex_feedback)
        if self.testAttribute(Qt.WA_DontShowOnScreen):
            self.codex_panel.show()
        else:
            self.codex_panel.showNormal()
            self.codex_panel.raise_()
            self.codex_panel.activateWindow()
        return self.codex_panel

    def _on_codex_feedback(self, phase, text):
        if self.quitting or self.busy or self.codex_panel is None:
            return
        if phase == "done" and not self.codex_panel.isVisible():
            self.island.show_reply(text, getattr(self.codex_panel, "last_prompt", ""))
        elif phase == "cancelled":
            self.say("Codex 独立会话已中断")
        elif phase == "error":
            self.say("Codex 独立会话未完成，请打开面板查看")

    # ---- Main Qt event pump ----

    def poll(self):
        while not self.q.empty():
            src, k, v = self.q.get()
            if src is not self.engine and src is not self.mic:
                continue
            hud = getattr(self, "hud", None)
            if k == "ready":
                self.ready = True
                self.status_detail = "已就绪"
                if hasattr(self, "tray"):
                    self.tray.setIcon(load_app_icon(True))
                if hasattr(self, "settings_win"):
                    self.settings_win.refresh()
                self.island.sync()
            elif k == "dead":
                self.ready = False
                self.status_detail = str(v)
                if hasattr(self, "tray"):
                    self.tray.setIcon(load_app_icon(False))
                if hasattr(self, "settings_win"):
                    self.settings_win.refresh()
                self.tip.setText(str(v))
                self.say(str(v)[:46])
            elif k == "plan":
                if not self.busy or self.engine.cancel.is_set():
                    continue
                if v == "done" or v.startswith("done "):
                    text = v[4:].strip()
                    try:
                        text = json.loads(text)
                    except ValueError:
                        pass
                    self.pending_reply = str(text)
                elif v.startswith("需要确认："):
                    question = v.split("需要确认：", 1)[1].strip()
                    self.log.appendPlainText("  " + v)
                    if hasattr(self.island, "ask_confirm"):
                        self.island.ask_confirm(question)
                    if hud is not None:
                        hud.present("Sona", "confirm", f"需要确认：{question}", force_show=True)
                else:
                    if v.startswith("任务："):
                        self.task_label = v[3:].strip()
                    else:
                        self.task_label = v[:22]
                    self.log.appendPlainText("  " + v)
                    steps = getattr(self, "_task_steps", None)
                    if isinstance(steps, list):
                        steps.append("· " + v)
                    self.island.sync()
            elif k in ("msg", "error"):
                self.log.appendPlainText(v)
                self.reply.setText(v[:140])
                self.answer = v
                self.say("任务未完成 · 可右键切换服务" if k == "error" else v[:46])
                if hud is not None:
                    hud.present("Sona", "error", str(v))
            elif k == "stopping":
                self.pending_reply = ""
                self.log.appendPlainText(v)
                self.reply.setText(v)
                self.say(v)
            elif k == "finish":
                status, message = v
                self.busy = False
                self.task_label = ""
                if hasattr(self.island, "clear_confirm"):
                    self.island.clear_confirm()
                if status == "success":
                    self.answer = self.pending_reply or self.answer or "已完成，请在目标窗口核对操作。"
                    if self.pending_reply:
                        self.island.show_reply(self.answer, self.last_query)
                    elif hud is not None:
                        hud.present("Sona", "done", self.answer)
                else:
                    self.answer = message
                    self.island.clear_reply()
                    self.say(message[:46])
                    if hud is not None:
                        hud.present("Sona", "cancelled" if status == "cancelled" else "error", message)
                self.pending_reply = ""
                self.log.appendPlainText(self.answer)
                self.reply.setText(self.answer[:140])
                self.island.sync()
            elif k == "mic":
                self.hearing = True
                self.live_text = ""
                self.island.sync()
            elif k == "partial" and not self.busy:
                self.notice = ""
                self.live_text = "我：" + v
                self.tip.setText(v[:56])
                self.island.sync()
            elif k == "micend":
                self.off()
            elif k == "said":
                self.live_text = "我：" + v
                self.last_query = v
                self.tip.setText(v[:56])
                lower = v.lower().strip("。.!？?")
                if lower in (
                    "停止",
                    "停止监听",
                    "电脑停止监听",
                    "电脑停止",
                    "停止操作",
                    "停",
                    "stop listening",
                    "stop",
                    "stop recording",
                ):
                    self.stop_all()
                    continue
                if self.busy:
                    if lower in ("确认", "好", "好的", "是", "confirm", "yes"):
                        self.confirm_action(True)
                    elif lower in ("不要", "取消", "算了", "cancel", "no"):
                        self.confirm_action(False)
                    continue
                for_chat = self._voice_for_chat
                self._voice_for_chat = False
                self.off()
                if for_chat:
                    self.submit_black_chat(v)
                elif self.mode.currentIndex() == 2:
                    if not insert_text(self.bound, v):
                        self.say("填入失败，已复制到剪贴板")
                        QApplication.clipboard().setText(v)
                else:
                    self.request(v)

    def shutdown(self):
        self.hotkey.close()
        self.quitting = True
        if self.codex_panel is not None:
            panel, self.codex_panel = self.codex_panel, None
            panel.shutdown()
        if getattr(self, "chat_session", None) is not None:
            try:
                self.chat_session.stop()
            except Exception:
                pass
            self.chat_session = None
        self.off()
        self.engine.close()
        self.tray.hide()
        self.island.hide()
        self.dock.hide()
        if getattr(self, "hud", None) is not None:
            self.hud.hide()
        if hasattr(self, "settings_win"):
            self.settings_win.hide()
        QApplication.quit()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setWindowIcon(load_app_icon(True))
    app.setStyle("Fusion")
    font = QFont("Microsoft YaHei UI", 10)
    font.setStyleStrategy(QFont.PreferAntialias)
    app.setFont(font)
    app.setQuitOnLastWindowClosed(False)

    ctypes.windll.kernel32.CreateMutexW.restype = ctypes.c_void_p
    lock = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\SonaDesk-Voice-0.1")
    if ctypes.windll.kernel32.GetLastError() == 183 and "--preview" not in sys.argv:
        sys.exit(0)

    w = Desk()
    if "--settings" in sys.argv:
        w.open_settings()
    if "--demo-note" in sys.argv:
        QTimer.singleShot(250, w.preview_smart_note)
    elif "--demo-short" in sys.argv:
        QTimer.singleShot(250, lambda: w.preview_smart_note(short=True))
    sys.exit(app.exec())
