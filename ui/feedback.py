"""Local feedback surface. Run directly for a standalone SonaDesk Codex panel."""
import runpy
from functools import lru_cache
from pathlib import Path
from PySide6.QtCore import Qt, QRect, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QShortcut, QKeySequence
import time
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QPlainTextEdit
)


@lru_cache(maxsize=None)
def component(filename, name):
    # Keep one Python type per Qt meta-object across repeated panel openings.
    return runpy.run_path(str(Path(__file__).with_name(filename)))[name]


def placement(area, size, avoid=(), anchor=None):
    """Logical screen coordinates. Prefer known free corners; never inspect other apps."""
    w, h = min(area.width(), size.width()), min(area.height(), size.height())
    left, top = area.x(), area.y()
    right, bottom = left + area.width() - w, top + area.height() - h
    def bounded(x, y):
        return QRect(max(left, min(x, right)), max(top, min(y, bottom)), w, h)
    if anchor is not None:
        return bounded(anchor.x(), anchor.y())
    candidates = [bounded(x, y) for y in (bottom - 24, top + 66)
                  for x in (right - 24, left + 24)]
    def overlap(rect):
        pieces = [rect.intersected(r) for r in avoid]
        return sum(p.width() * p.height() for p in pieces if not p.isEmpty())
    return min(candidates, key=overlap)


class FeedbackBox(QWidget):
    stop_requested = Signal()
    copy_requested = Signal()
    local_titles = {"listening": "语音输入", "draft": "待确认", "discard": "未提交"}
    titles = {"start": "处理中", "ready": "就绪", "stream": "正在回复",
              "progress": "处理中", "done": "已完成", "cancelled": "已中断",
              "error": "未完成", "closed": "会话结束"}

    def __init__(self, source, owner=None):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint |
                         Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.source, self.owner = source, owner
        self.anchor = self.drag = None
        self.dismissed = False
        self.last = None
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setObjectName("feedback")
        self.setStyleSheet("""
        #card {background:#0c0d0f; border:1px solid #393b40; border-radius:17px}
        #card QLabel {background:transparent;color:#babec6;font:600 13px "Microsoft YaHei UI"}
        #card QPlainTextEdit {background:transparent;color:white;border:none;font:16px "Microsoft YaHei UI"}
        #card QPushButton {background:#282a2e;color:white;border:none;border-radius:13px;font:18px "Segoe UI"}
        #card QPushButton#pill {border-radius:11px;padding:0 10px;font:600 12px "Microsoft YaHei UI"}
        #card QPushButton#pill:hover {background:#494d54}
        #card QPushButton:hover {background:#494d54}
        #card QScrollBar:vertical {width:6px;background:transparent}
        #card QScrollBar::handle:vertical {background:#62666c;border-radius:3px;min-height:16px}
        """)
        frame = QVBoxLayout(self)
        frame.setContentsMargins(0, 0, 0, 0)
        card = QWidget()
        card.setObjectName("card")
        frame.addWidget(card)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(19, 12, 14, 16)
        layout.setSpacing(7)
        header = QHBoxLayout()
        header.setSpacing(6)
        self.label = QLabel()
        self.label.setTextFormat(Qt.PlainText)
        self.label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.stop_btn = QPushButton("中断")
        self.stop_btn.setObjectName("pill")
        self.stop_btn.setFixedHeight(24)
        self.stop_btn.setFocusPolicy(Qt.NoFocus)
        self.stop_btn.setToolTip("中断当前任务或取消录音")
        self.stop_btn.clicked.connect(self.stop_requested.emit)
        self.stop_btn.hide()
        self.copy_btn = QPushButton("复制")
        self.copy_btn.setObjectName("pill")
        self.copy_btn.setFixedHeight(24)
        self.copy_btn.setFocusPolicy(Qt.NoFocus)
        self.copy_btn.setToolTip("复制当前已完成回复")
        self.copy_btn.clicked.connect(self.copy_requested.emit)
        self.copy_btn.hide()
        self.cross = QPushButton("×")
        self.cross.setFixedSize(26, 26)
        self.cross.setFocusPolicy(Qt.NoFocus)
        self.cross.setAccessibleName("关闭反馈框")
        self.cross.setToolTip("关闭反馈框，不中断任务")
        self.cross.clicked.connect(self.close)
        header.addWidget(self.label, 1)
        header.addWidget(self.stop_btn)
        header.addWidget(self.copy_btn)
        header.addWidget(self.cross)
        layout.addLayout(header)
        self.body = QPlainTextEdit()
        self.body.setReadOnly(True)
        self.body.setFocusPolicy(Qt.NoFocus)
        self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body.document().setDocumentMargin(0)
        layout.addWidget(self.body)
        self.resize(406, 132)

    def present(self, phase, text):
        previous_phase = self.last[0] if self.last else None
        self.last = phase, text
        if phase == "start" or (phase == "listening" and previous_phase != "listening"):
            self.dismissed = False
        if self.dismissed:
            return
        if phase in self.local_titles:
            self.label.setText("Sona 本地    ·    " + self.local_titles[phase])
        else:
            self.label.setText(f"{self.source}    ·    {self.titles.get(phase, phase)}")
        self.stop_btn.setText("取消" if phase == "listening" else "中断")
        self.stop_btn.setVisible(phase in ("start", "stream", "progress", "listening"))
        self.copy_btn.setVisible(phase == "done" and bool(text.strip()))
        previous = self.body.toPlainText()
        if text.startswith(previous):
            cursor = self.body.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            cursor.insertText(text[len(previous):])
        else:
            self.body.setPlainText(text)
        bar = self.body.verticalScrollBar()
        bar.setValue(bar.maximum() if phase == "stream" else 0)
        if not self.isVisible():
            self.reposition()
            self.show()

    def reposition(self):
        screen = QGuiApplication.screenAt(self.anchor) if self.anchor is not None else None
        if screen is None:
            screen = self.owner.screen() if self.owner else QGuiApplication.primaryScreen()
        avoid = [w.frameGeometry() for w in QApplication.topLevelWidgets()
                 if w is not self and w.isVisible()]
        self.setGeometry(placement(screen.availableGeometry(), self.size(), avoid, self.anchor))

    def reopen(self):
        self.dismissed = False
        if self.last:
            self.present(*self.last)

    def closeEvent(self, event):
        self.dismissed = True
        super().closeEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.drag = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event):
        if self.drag is not None and event.buttons() & Qt.LeftButton:
            self.anchor = event.globalPosition().toPoint() - self.drag
            self.reposition()
            self.anchor = self.pos()

    def mouseReleaseEvent(self, event):
        self.drag = None


class CodexPanel(QWidget):
    def __init__(self, session=None):
        super().__init__()
        if session is None:
            session = component("codex_session.py", "Session")(self)
        self.session = session
        self.trial = None
        # Keep recovery data and session transcript in this panel only. Never write to disk.
        self.inflight = None
        self.recovered = []
        self.retry_text = None
        self.last_prompt = ""
        self.last_reply = ""
        self.history = []
        self.active_entry = None
        self.turn_started = None
        self.elapsed_timer = QTimer(self)
        self.elapsed_timer.setInterval(1000)
        self.elapsed_timer.timeout.connect(self.update_status_text)
        self.voice = component("dictation.py", "Dictation")(self)
        self.voice.progress.connect(self.voice_progress)
        self.voice.finished.connect(self.voice_finished)
        self.discard_voice = False
        self.source_name = (session.capabilities().get("name", "Codex")
                            if hasattr(session, "capabilities") else "Codex")
        self.box = FeedbackBox(self.source_name, self)
        self.box.stop_requested.connect(self.interrupt)
        self.box.copy_requested.connect(self.copy_last_reply)
        self.setWindowTitle("Sona  ·  Codex 独立会话")
        self.resize(620, 476)
        self.setStyleSheet("""
        QWidget{background:#171b21;color:#eff3fa;font:14px "Microsoft YaHei UI"}
        QPlainTextEdit{background:#222932;border:1px solid #39414a;border-radius:12px;padding:10px}
        QPushButton{background:#303a47;border-radius:9px;padding:8px 13px}
        QPushButton:hover{background:#425267}
        QPushButton:disabled{background:#252b34;color:#808998}
        QPushButton#submit:enabled{background:#c0dfff;color:#132033;font-weight:600}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        row = QHBoxLayout()
        self.status = QLabel()
        row.addWidget(self.status, 1)
        self.start = QPushButton("启动会话")
        self.end = QPushButton("结束会话")
        self.trial_button = QPushButton("操控试验")
        self.trial_button.setToolTip("仅限 Sona 自建测试区，可离线预演。不会操作其他窗口。")
        row.addWidget(self.trial_button)
        row.addWidget(self.start)
        row.addWidget(self.end)
        layout.addLayout(row)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setPlaceholderText(
            "需要已登录的 Windows 商店版 Codex。启动会话后，点击发送才会提交文字，可能消耗额度。"
            "普通对话不采集屏幕。操控试验仅能读取自建测试区。\n\n本地语音需要 Sona 运行库和麦克风。草稿仅保留在本次运行中，退出程序后清除。")
        layout.addWidget(self.output, 1)
        self.hint = QLabel("语音可离线转写。启动会话并核对文字后，点击发送给 Codex。")
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color:#bdcadd;font-size:13px")
        layout.addWidget(self.hint)
        self.input = QPlainTextEdit()
        self.input.setFixedHeight(88)
        self.input.setPlaceholderText("输入指令，支持连续提问（Ctrl+Enter 发送）")
        layout.addWidget(self.input)
        row = QHBoxLayout()
        self.reveal = QPushButton("显示反馈框")
        self.copy_reply = QPushButton("复制回复")
        self.copy_reply.setToolTip("复制最后一条已完成的 Codex 回复（Ctrl+Shift+C）")
        self.swap = QPushButton()
        self.swap.setToolTip("取回之前的草稿，同时保留当前草稿。不会发送。")
        self.record = QPushButton("语音输入")
        self.record.setToolTip("只在点击后开启本地麦克风。停顿后自动结束，文字追加到草稿。")
        self.cancel = QPushButton("中断")
        self.send = QPushButton("发送")
        self.send.setObjectName("submit")
        self.send.setToolTip("发送当前草稿给 Codex（Ctrl+Enter）")
        row.addWidget(self.reveal)
        row.addWidget(self.copy_reply)
        row.addWidget(self.swap)
        row.addStretch()
        row.addWidget(self.record)
        row.addWidget(self.cancel)
        row.addWidget(self.send)
        layout.addLayout(row)
        self.start.clicked.connect(session.start)
        self.trial_button.clicked.connect(self.open_trial)
        self.end.clicked.connect(self.stop_session)
        self.reveal.clicked.connect(self.box.reopen)
        self.copy_reply.clicked.connect(self.copy_last_reply)
        self.swap.clicked.connect(self.swap_draft)
        self.record.clicked.connect(self.toggle_voice)
        self.cancel.clicked.connect(self.interrupt)
        self.escape = QShortcut(QKeySequence("Esc"), self)
        self.escape.activated.connect(self.interrupt)
        self.copy_shortcut = QShortcut(QKeySequence("Ctrl+Shift+C"), self)
        self.copy_shortcut.activated.connect(self.copy_last_reply)
        self.send_shortcuts = [QShortcut(QKeySequence(key), self) for key in ("Ctrl+Return", "Ctrl+Enter")]
        for shortcut in self.send_shortcuts:
            shortcut.activated.connect(self.submit)
        self.send.clicked.connect(self.submit)
        self.input.textChanged.connect(self.controls)
        session.changed.connect(self.controls)
        session.feedback.connect(self.display)
        self.controls()

    def open_trial(self):
        if self.trial or self.voice.proc or self.session.state not in ("ready", "off"):
            return
        trial_type = component("control_trial.py", "TrialWindow")
        self.trial = trial_type(self)
        self.trial.setAttribute(Qt.WA_DeleteOnClose)
        if self.testAttribute(Qt.WA_DontShowOnScreen):
            self.trial.setAttribute(Qt.WA_DontShowOnScreen)
        self.trial.show()
        self.controls()

    def trial_closed(self):
        self.trial = None
        self.controls()

    def update_status_text(self):
        state = self.session.state
        title = {"off": "未启动", "starting": "启动中", "ready": "就绪", "sending": "提交中",
                 "running": "回复中", "interrupting": "中断中", "closing": "关闭中"}[state]
        suffix = ""
        if self.turn_started is not None and state in ("starting", "sending", "running", "interrupting"):
            elapsed = max(0, int(time.monotonic() - self.turn_started))
            if elapsed >= 1:
                suffix = f"   ·   {elapsed}s"
        self.status.setText(self.source_name + "   /   只读   ·   " + title + suffix)

    def controls(self):
        state = self.session.state
        recording = self.voice.proc is not None
        trial_open = self.trial is not None
        if state in ("starting", "sending", "running", "interrupting"):
            if self.turn_started is None:
                self.turn_started = time.monotonic()
            if not self.elapsed_timer.isActive():
                self.elapsed_timer.start()
        else:
            self.turn_started = None
            self.elapsed_timer.stop()
        self.update_status_text()
        self.start.setEnabled(state == "off" and not recording and not trial_open)
        self.trial_button.setEnabled(not trial_open and not recording and state in ("ready", "off"))
        self.end.setEnabled(state not in ("off", "closing"))
        self.record.setText("取消录音" if recording else "语音输入")
        self.record.setEnabled(state in ("ready", "off") and not trial_open)
        self.input.setReadOnly(recording)
        self.cancel.setEnabled(state in ("running", "sending"))
        self.send.setEnabled(not recording and not trial_open and state == "ready"
                             and bool(self.input.toPlainText().strip()))
        self.send.setText("重新发送" if self.input.toPlainText() == self.retry_text else "发送")
        self.swap.setVisible(bool(self.recovered))
        self.swap.setText(f"切换草稿 ({len(self.recovered)})")
        self.swap.setEnabled(not recording and not trial_open and state in ("ready", "off"))
        self.reveal.setEnabled(bool(self.box.last))
        self.copy_reply.setEnabled(bool(self.last_reply))

    def copy_last_reply(self):
        if not self.last_reply:
            return False
        clipboard = QGuiApplication.clipboard()
        if clipboard is None:
            return False
        clipboard.setText(self.last_reply)
        self.hint.setText("已复制最后一条回复到剪贴板。")
        return True

    def status_summary(self):
        """Desensitized live panel summary for host integration. Never includes drafts or replies."""
        caps = self.session.capabilities() if hasattr(self.session, "capabilities") else {}
        diag = self.session.diagnostics() if hasattr(self.session, "diagnostics") else {}
        return {
            "source": self.source_name,
            "state": self.session.state,
            "recording": self.voice.proc is not None,
            "trial_open": self.trial is not None,
            "trial_phase": self.trial.phase if self.trial is not None else None,
            "recovered_count": len(self.recovered),
            "has_reply": bool(self.last_reply),
            "history_entries": len(self.history),
            "capabilities": caps,
            "diagnostics": diag,
        }

    def toggle_voice(self):
        if self.voice.proc:
            self.voice.cancel()
        elif not self.trial and self.session.state in ("off", "ready"):
            self.discard_voice = False
            self.voice.start()
            self.controls()

    def voice_progress(self, text):
        if not self.discard_voice:
            self.hint.setText("本地识别中，停顿后结束。点击取消录音可丢弃本句。")
            self.box.present("listening", text)
            self.reveal.setEnabled(True)

    def voice_finished(self, text, error):
        if not self.discard_voice:
            if error:
                self.hint.setText(error)
                self.box.present("discard", error)
            else:
                self.input.appendPlainText(text)
                self.hint.setText("已追加到草稿，尚未发送。" + (
                    "请先启动会话，再核对文字并发送。" if self.session.state == "off"
                    else "请核对全部文字后再发送。"))
                self.box.present("draft", text)
        self.controls()

    def interrupt(self):
        if self.voice.proc:
            self.voice.cancel()
        else:
            self.session.interrupt()

    def emergency_stop(self):
        """Host-callable single stop entry: cancel trial, stop dictation, and interrupt Codex."""
        if self.trial:
            self.trial.cancel()
        if self.voice.proc:
            self.voice.cancel()
        if self.session.state in ("sending", "running"):
            self.session.interrupt()

    def stop_session(self):
        was_recording = self.voice.proc is not None
        self.discard_voice = True
        self.voice.cancel()
        self.hint.setText("录音已关闭，未发送的草稿保留在本机。" if was_recording
                          else "正在结束独立会话，未发送的草稿保留在本机。")
        self.session.stop()

    def swap_draft(self):
        if not self.recovered or self.voice.proc:
            return
        draft = self.input.toPlainText()
        next_text = self.recovered.pop(0)
        if draft:
            self.recovered.append(draft)
        self.input.setPlainText(next_text)
        self.controls()

    def recover(self):
        text, self.inflight = self.inflight, None
        if text is None:
            return
        self.retry_text = text
        current = self.input.toPlainText()
        if not current:
            self.input.setPlainText(text)
        elif text != current and text not in self.recovered:
            self.recovered.insert(0, text)
        self.controls()

    def submit(self):
        if self.trial or self.voice.proc or self.inflight is not None or self.session.state != "ready":
            return
        text = self.input.toPlainText()
        if not text.strip():
            return
        self.inflight = text
        if self.session.submit(text):
            self.last_prompt = text
            self.input.clear()
            self.hint.setText("已提交文字。可点击中断或按 Esc，等待 Codex 确认。")
        else:
            self.recover()

    def render_history(self, scroll_end=False):
        blocks = [f"{role}\n{content}" if role else content for role, content in self.history]
        self.output.setPlainText("\n\n".join(blocks))
        if scroll_end:
            bar = self.output.verticalScrollBar()
            bar.setValue(bar.maximum())

    def record_history(self, phase, text):
        if phase == "start":
            if self.inflight is not None:
                if len(self.history) == 1 and not self.history[0][0]:
                    self.history.clear()
                self.history.append(["你", self.inflight])
                self.history.append(["Codex（回复中）", text])
                self.active_entry = len(self.history) - 1
            else:
                self.history = [["", text]]
                self.active_entry = None
        elif phase == "ready":
            self.history = [["", text]]
            self.active_entry = None
        elif phase in ("stream", "progress"):
            role = "Codex（回复中）" if phase == "stream" else "Codex（处理中）"
            if self.active_entry is not None:
                self.history[self.active_entry] = [role, text]
            else:
                self.history.append([role, text])
                self.active_entry = len(self.history) - 1
        elif phase == "done":
            if self.active_entry is not None:
                self.history[self.active_entry] = ["Codex", text]
            else:
                self.history.append(["Codex", text])
            self.active_entry = None
        elif phase in ("cancelled", "error"):
            role = "已中断" if phase == "cancelled" else "未完成"
            if self.active_entry is not None:
                self.history[self.active_entry] = [role, text]
            elif len(self.history) == 1 and not self.history[0][0]:
                self.history = [["", text]]
            else:
                self.history.append([role, text])
            self.active_entry = None
        self.render_history(scroll_end=phase in ("start", "stream", "progress", "done", "cancelled", "error"))

    def display(self, phase, text):
        if phase in ("closed", "error") and self.voice.proc:
            self.discard_voice = True
            self.voice.cancel()
        had_inflight = self.inflight is not None
        if phase in ("error", "cancelled", "closed"):
            self.recover()
            if phase == "closed" and not had_inflight:
                self.hint.setText("独立会话已结束。重新启动会话后将使用全新上下文。")
            else:
                context = ("可在当前会话继续。" if self.session.state == "ready"
                           else "旧上下文不可继续，需启动新会话。")
                self.hint.setText(context + ("可切换草稿。" if self.recovered else "") +
                                  "未自动重发，请核对后再发送。")
        elif phase == "done":
            self.inflight = None
            self.retry_text = None
            self.last_reply = text
            self.controls()
            self.hint.setText("回复已完成，可在同一会话继续提问。")
        elif phase == "ready":
            self.last_prompt = ""
            self.last_reply = ""
            self.controls()
            self.hint.setText("新会话不含旧上下文。请核对草稿，需要时补充背景再发送。")
        if phase == "closed":
            self.active_entry = None
            self.box.close()
            return
        self.box.present(phase, text)
        self.reveal.setEnabled(True)
        self.record_history(phase, text)

    def closeEvent(self, event):
        self.elapsed_timer.stop()
        if self.trial:
            self.trial.close()
        self.box.close()
        self.stop_session()
        super().closeEvent(event)

    def shutdown(self):
        self.close()
        if self.voice.proc:
            self.voice.proc.waitForFinished(2000)
        proc = self.session.proc
        if proc and not proc.waitForFinished(4200) and self.session.proc is proc:
            proc.kill()
            proc.waitForFinished(2000)


if __name__ == "__main__":
    app = QApplication([])
    panel = CodexPanel()
    panel.show()
    app.exec()
    panel.shutdown()
