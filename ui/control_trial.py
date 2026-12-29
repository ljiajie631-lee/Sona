"""Explicit, one-shot actions on a dedicated SonaDesk test surface only."""
import base64
import json
from pathlib import Path
import runpy
import secrets
import sys
import time

from PySide6.QtCore import QBuffer, QEvent, QIODevice, QPointF, QProcess, Qt, QTimer, QTime
from PySide6.QtGui import QColor, QKeySequence, QMouseEvent, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QVBoxLayout, QWidget)

HERE = Path(__file__).resolve().parent
TrialField = runpy.run_path(str(HERE / "local_trial.py"))["TrialField"]
runtime_dir = runpy.run_path(str(HERE / "dictation.py"))["runtime_dir"]
_guard = runpy.run_path(str(HERE / "trial_guard.py"))
TargetGuard = _guard["TargetGuard"]
build_share_notice = _guard["build_share_notice"]
parse_strict_plan = _guard["parse_strict_plan"]


def label(text):
    view = QLabel(text)
    view.setTextFormat(Qt.PlainText)
    view.setWordWrap(True)
    return view


class Sample(QWidget):
    """All capture and interaction is restricted to this widget and its children."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(342, 202)
        self.code = f"SONA-{secrets.randbelow(10000):04d}"
        self.count = 0
        self.received = ""
        layout = QVBoxLayout(self)
        self.title = label("测试码   " + self.code)
        self.title.setStyleSheet("font: 600 19px 'Segoe UI'; color:#b6d9ff")
        self.field = TrialField()
        self.field.setFocusPolicy(Qt.NoFocus)
        self.field.setContextMenuPolicy(Qt.NoContextMenu)
        self.field.setAcceptDrops(False)
        self.field.setPlaceholderText("空白测试框")
        self.verify = QPushButton("核对测试码")
        self.verify.setFocusPolicy(Qt.NoFocus)
        self.verify.clicked.connect(self.record)
        self.result = label("未核对")
        for w in (self.title, self.field, self.verify, self.result):
            layout.addWidget(w)

    def record(self):
        self.count += 1
        self.received = self.field.toPlainText()
        self.result.setText("已核对 · " + self.code if self.received == self.code else "不匹配")

    def reset(self):
        self.code = f"SONA-{secrets.randbelow(10000):04d}"
        self.count = 0
        self.received = ""
        self.title.setText("测试码   " + self.code)
        self.field.revoke()
        self.field.clear()
        self.result.setText("未核对")

    def png(self):
        # QWidget rendering only; never grab a screen, desktop or native window ID.
        data = QBuffer()
        data.open(QIODevice.WriteOnly)
        pix = self.grab().scaled(self.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        pix.setDevicePixelRatio(1.0)
        if not pix.save(data, "PNG"):
            raise ValueError("render")
        return bytes(data.data())

    def snapshot(self):
        return (self.window(), self.code, self.field.toPlainText(), self.count, self.received,
                self.verify.geometry(), self.field.geometry(), self.field.isReadOnly(),
                self.verify.isEnabled(), self.field.isEnabled(), self.png())

    def local_click(self, center):
        if self.childAt(center) is not self.verify:
            return False
        local = QPointF(self.verify.mapFrom(self, center))
        for kind, buttons in ((QEvent.MouseButtonPress, Qt.LeftButton),
                              (QEvent.MouseButtonRelease, Qt.NoButton)):
            event = QMouseEvent(kind, local, local, Qt.LeftButton, buttons, Qt.NoModifier)
            QApplication.sendEvent(self.verify, event)
        return True


class TrialWindow(QWidget):
    def __init__(self, panel):
        super().__init__(panel, Qt.Dialog)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowModality(Qt.WindowModal)
        self.setWindowTitle("Sona  ·  单窗口操控试验")
        self.session = panel.session
        self.phase = "idle"
        self.proc = self.token = self.image = self.events = None
        self.preview_pixmap = None
        self.model_point = None
        self.last_verdict = None
        self.notice = None
        self.audit_entries = []
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.expire)
        self.sample = Sample()
        self.guard = TargetGuard(
            self, self.sample, (self.sample.field, self.sample.verify), self.changed
        )
        self.preview = label("点击读取，仅渲染左侧测试区")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setFixedSize(self.sample.size())
        self.preview.setStyleSheet("background:#10151c;border:1px solid #455160;border-radius:12px")
        self.stage_label = label("")
        self.stage_label.setStyleSheet("font: 600 13px 'Microsoft YaHei UI'; color:#c0dfff")
        self.share_info = label("未生成待共享画面。本地预演无需联网；共享前可核对范围与摘要。")
        self.share_info.setStyleSheet("color:#9eb3c8;font-size:12px")
        self.note = label("")
        self.note.setMinimumHeight(46)
        self.audit_view = QPlainTextEdit()
        self.audit_view.setReadOnly(True)
        self.audit_view.setFocusPolicy(Qt.NoFocus)
        self.audit_view.setFixedHeight(68)
        self.audit_view.setPlaceholderText("本次试验操作记录仅留在内存中，关闭即清空。")
        self.audit_view.setStyleSheet(
            "background:#10151c;border:1px solid #303a47;border-radius:8px;"
            "padding:6px;color:#b8c7d9;font:12px 'Microsoft YaHei UI'"
        )
        self.capture = QPushButton("读取测试区")
        self.local = QPushButton("本地预演")
        self.ask = QPushButton("共享预览给 Codex 规划")
        self.apply = QPushButton("确认执行一次")
        self.stop = QPushButton("中断")
        self.reset_btn = QPushButton("新开一轮")
        self.reset_btn.setToolTip("仅在当前试验结束后可用，生成新测试码并清空本轮状态。")
        self.apply.setObjectName("submit")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)
        layout.addWidget(label("仅限本窗口  ·  左侧是测试控件，右侧是待共享的静态图。"))
        layout.addWidget(self.stage_label)
        row = QHBoxLayout()
        row.addWidget(self.sample)
        row.addWidget(self.preview)
        layout.addLayout(row)
        layout.addWidget(self.share_info)
        layout.addWidget(self.note)
        layout.addWidget(self.audit_view)
        row = QHBoxLayout()
        for button, slot in ((self.capture, self.read), (self.local, self.plan_local),
                             (self.ask, self.plan_remote), (self.apply, self.confirm),
                             (self.stop, self.cancel), (self.reset_btn, self.reset_trial)):
            row.addWidget(button)
            button.clicked.connect(slot)
        layout.addLayout(row)
        self.escape = QShortcut(QKeySequence("Esc"), self)
        self.escape.activated.connect(self.cancel)
        self.session.trial_feedback.connect(self.response)
        self.session.changed.connect(self.session_changed)
        self.sample.field.textChanged.connect(self.changed)
        self.sample.verify.clicked.connect(self.changed)
        self.set_phase("idle", "先读取测试区。每次只允许填入测试码或点击一次核对。")

    @property
    def deadline(self):
        return self.guard.deadline

    @deadline.setter
    def deadline(self, value):
        self.guard.deadline = value

    @property
    def snapshot(self):
        return self.guard.snapshot

    @snapshot.setter
    def snapshot(self, value):
        self.guard.snapshot = value

    def stage_text(self):
        s = self.sample
        if self.phase == "finished":
            if (s.count == 1 and s.received == s.code
                    and s.field.toPlainText() == s.code
                    and s.result.text() == "已核对 · " + s.code):
                return "步骤 2/2 已完成  ·  已独立回读确认"
            return "试验已终止  ·  结果未知（不自动重试）"
        step = "步骤 2/2：核对测试码" if s.field.toPlainText() == s.code else "步骤 1/2：填入测试码"
        badges = {
            "idle": "待读取",
            "reading": "本地预演中",
            "preview": "预览就绪（30 秒内有效）",
            "planning": "等待 Codex 规划",
            "armed": "待你确认执行",
            "applying": "执行并回读中",
            "cancelling": "正在撤销并中断",
        }
        return f"{step}  ·  {badges.get(self.phase, self.phase)}"

    def record_audit(self, text):
        entry = QTime.currentTime().toString("HH:mm:ss") + "  " + text
        self.audit_entries.append(entry)
        self.audit_view.setPlainText("\n".join(self.audit_entries))
        bar = self.audit_view.verticalScrollBar()
        bar.setValue(bar.maximum())

    def reset_trial(self):
        if self.phase != "finished" or self.proc:
            return
        self.last_verdict = None
        self.sample.reset()
        self.clear("已生成新测试码，请重新读取测试区。", "idle")
        self.record_audit("新开一轮：" + self.sample.code)

    def set_phase(self, phase, message):
        self.phase = phase
        self.note.setText(message)
        self.stage_label.setText(self.stage_text())
        self.controls()

    def controls(self):
        caps = self.session.capabilities() if hasattr(self.session, "capabilities") else {}
        vision_ready = caps.get("vision_trial",
                                self.session.state == "ready" and self.session.tools_checked)
        self.capture.setEnabled(self.phase == "idle" and not self.proc and
                                self.session.state in ("off", "ready"))
        self.local.setEnabled(self.phase == "preview")
        self.ask.setEnabled(self.phase == "preview" and vision_ready)
        self.ask.setToolTip("请先在主面板启动会话" if not vision_ready else "只共享右侧图片")
        self.apply.setEnabled(self.phase == "armed")
        self.stop.setEnabled(self.phase in ("reading", "preview", "planning", "armed"))
        self.reset_btn.setEnabled(self.phase == "finished" and not self.proc)

    def session_changed(self, state):
        if state in ("closing", "interrupting") and self.phase == "planning":
            self.clear("已撤销动作，正在等待会话结果。", "cancelling")
        elif state in ("closing", "off", "interrupting") and self.phase == "armed":
            self.clear("会话已变更，已撤销动作。")
        self.controls()

    def changed(self, reason=None):
        if self.phase in ("reading", "preview", "planning", "armed"):
            message = reason if isinstance(reason, str) and reason else "目标已变化，已取消。请重新读取。"
            self.abort(message)

    def valid(self):
        return self.guard.is_valid(self.sample.snapshot())

    def read(self):
        if not self.capture.isEnabled() or self.phase != "idle":
            return
        s = self.sample
        if s.field.toPlainText() not in ("", s.code) or s.count or not self.guard.can_bind():
            self.clear("目标不是初始状态，未读取。请关闭后重新打开试验。")
            return
        exe = Path(sys.executable)
        worker = HERE / "trial_sayhand.py"
        if not exe.is_file() or not worker.is_file():
            self.clear("找不到本地预演组件，请检查运行环境与 ui/trial_sayhand.py。")
            return
        self.action = "verify" if s.field.toPlainText() else "fill"
        self.last_verdict = None
        snap = s.snapshot()
        if not self.guard.bind(self.action, snap, 30):
            self.clear(self.guard.last_reason or "目标不可绑定，未读取。")
            return
        self.center = s.verify.geometry().center()
        self.timer.start(30000)
        self.set_phase("reading", "正在用本地 Sona 干跑引擎处理测试图并预演…")
        p = self.proc = QProcess(self)
        p.setStandardErrorFile(QProcess.nullDevice())
        p.finished.connect(self.prepared)
        p.errorOccurred.connect(self.worker_error)
        p.start(str(exe), ["-B", "-X", "utf8", str(worker),
                           self.action, s.code, str(self.center.x()), str(self.center.y())])
        p.write(snap[-1])
        p.closeWriteChannel()

    def worker_error(self, code):
        if code == QProcess.FailedToStart:
            self.prepared(-1)

    def prepared(self, code, *args):
        p, self.proc = self.proc, None
        if not p:
            return
        p.deleteLater()
        self.controls()
        if self.phase != "reading":
            return
        if code or not self.valid():
            self.clear("本地预演失败或目标已变更，未执行。请检查运行环境。")
            return
        try:
            data = json.loads(bytes(p.readAllStandardOutput()))
            self.events = data["events"]
            self.image = data["image"]
            pix = QPixmap()
            if not self.image.startswith("data:image/jpeg;base64,"):
                raise ValueError
            jpeg_bytes = base64.b64decode(self.image.split(",", 1)[1], validate=True)
            if (not pix.loadFromData(jpeg_bytes)
                    or pix.size() != self.sample.size() or not self.allowed_events()):
                raise ValueError
        except (KeyError, ValueError, TypeError, AttributeError):
            self.clear("未确认预演事件或图像，已拒绝。")
            return
        service = (self.session.capabilities().get("name", "Codex")
                   if hasattr(self.session, "capabilities") else "Codex")
        self.notice = build_share_notice(
            "Sona 自建测试区（无外部桌面）",
            service + "（独立只读临时线程）",
            (pix.width(), pix.height()),
            jpeg_bytes,
            max(1, self.guard.remaining_seconds()),
        )
        self.share_info.setText(self.notice.summary())
        self.preview_pixmap = pix
        self.preview.setPixmap(pix)
        self.record_audit(f"已读取 {self.action} 预览 · sha256={self.notice.image_sha256[:12]}")
        self.set_phase("preview", "请核对右图，再选择本地预演或共享给 Codex。30 秒内有效。")

    def allowed_events(self):
        if self.action == "fill":
            return self.events == [["unicode", None, None, "left", self.sample.code]]
        return self.events == [[kind, self.center.x() + .5, self.center.y() + .5, "left", None]
                               for kind in ("mouse_move", "mouse_down", "mouse_up")]

    def plan_local(self):
        if self.phase == "preview":
            self.arm("本地")

    def plan_remote(self):
        if self.phase != "preview" or not self.ask.isEnabled():
            return
        if not self.valid():
            if self.guard.is_expired():
                self.expire()
            else:
                self.changed()
            return
        self.set_phase("planning", "正在等待 Codex，尚未执行。")
        if not self.session.propose_trial(self.image):
            self.clear("未能确认规划请求，已撤销。不会自动重发。")

    def matches_target(self, point):
        widget = self.sample.field if self.action == "fill" else self.sample.verify
        return self.guard.matches_widget_point(widget, point)

    def evaluate_plan(self, plan):
        widget = self.sample.field if self.action == "fill" else self.sample.verify
        return self.guard.evaluate_plan(plan, self.sample.code, widget)

    def checked_point(self, plan):
        return self.evaluate_plan(plan).point

    def response(self, phase, text):
        if self.phase == "cancelling" and phase in ("done", "error", "cancelled", "closed"):
            result = "规划先完成，结果已丢弃。" if phase == "done" else text[:120]
            self.record_audit("已撤销：" + result)
            self.clear("本地动作已撤销。" + result)
            return
        if self.phase != "planning":
            return
        if phase in ("error", "cancelled", "closed"):
            self.record_audit("规划中止：" + text[:80])
            self.clear("规划未完成，未执行。 " + text[:120])
        elif phase == "done":
            plan = parse_strict_plan(text)
            verdict = self.evaluate_plan(plan)
            self.last_verdict = verdict
            self.model_point = verdict.point
            if not verdict.ok or self.model_point is None:
                self.record_audit(f"拒绝规划（{verdict.reason_code}）：{verdict.message}")
                self.clear(f"规划不匹配（{verdict.message}），未执行。")
                return
            self.arm("Codex")

    def render_preview_overlay(self):
        if self.preview_pixmap is None:
            return
        annotated = QPixmap(self.preview_pixmap)
        annotated.setDevicePixelRatio(1.0)
        painter = QPainter(annotated)
        painter.setRenderHint(QPainter.Antialiasing)
        target = self.sample.field if self.action == "fill" else self.sample.verify
        rect = target.geometry()
        safe = rect.adjusted(4, 4, -4, -4)
        painter.setPen(QPen(QColor("#7ec8ff"), 2))
        painter.setBrush(QColor(126, 200, 255, 28))
        painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 6, 6)
        painter.setPen(QPen(QColor("#9ae6b4"), 1, Qt.DashLine))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(safe)
        point = self.model_point if self.model_point is not None else rect.center()
        color = QColor("#ffd166") if self.model_point is not None else QColor("#9ae6b4")
        painter.setPen(QPen(color, 2))
        painter.drawEllipse(point, 7, 7)
        painter.drawLine(point.x() - 11, point.y(), point.x() + 11, point.y())
        painter.drawLine(point.x(), point.y() - 11, point.x(), point.y() + 11)
        painter.end()
        self.preview.setPixmap(annotated)

    def arm(self, source):
        if not self.valid() or not self.allowed_events():
            if self.guard.is_expired():
                self.expire()
            else:
                self.changed()
            return
        if self.action == "fill":
            self.token, text = self.sample.field.propose(self.events[0][4])
            summary = "向左侧空框填入 " + text
        else:
            summary = "点击左侧「核对测试码」一次，检查回读值 " + self.sample.code
        if self.model_point is not None:
            source += f" ({self.model_point.x()}, {self.model_point.y()})"
        self.render_preview_overlay()
        self.record_audit(f"待确认（{source}）：{self.action}")
        self.set_phase("armed", source + " 提议：" + summary + "。确认前不会执行。")

    def confirm(self):
        if self.phase != "armed":
            return
        if (not self.valid() or not self.allowed_events()
                or (self.model_point is not None and not self.matches_target(self.model_point))):
            if self.guard.is_expired():
                self.expire()
            else:
                self.changed()
            return
        self.timer.stop()
        self.set_phase("applying", "正在核对…")
        s = self.sample
        try:
            if self.action == "fill":
                ok = s.field.confirm(self.token) and s.field.toPlainText() == s.code and not s.count
                message = "输入已回读：" + s.code + "。重新读取后可预览核对动作。"
            else:
                ok = (s.local_click(self.center) and s.count == 1 and s.received == s.code
                      and s.field.toPlainText() == s.code and s.result.text() == "已核对 · " + s.code)
                message = "已点击一次，测试窗口回读一致：" + s.received
        except Exception:
            ok = False
        self.record_audit(("回读通过：" + self.action) if ok else ("回读未知：" + self.action))
        self.clear(message if ok else "执行结果未知，请检查测试窗口。不会自动重试。",
                   "idle" if ok and self.action == "fill" else "finished")

    def clear(self, message, phase="idle"):
        self.timer.stop()
        self.guard.revoke()
        self.token = self.events = self.image = None
        self.preview_pixmap = None
        self.model_point = None
        self.notice = None
        self.sample.field.revoke()
        self.share_info.setText("未生成待共享画面。本地预演无需联网；共享前可核对范围与摘要。")
        self.preview.setText("无待共享画面")
        self.set_phase(phase, message)

    def abort(self, message):
        interrupt = self.phase == "planning" and self.session.trial_active
        if self.phase in ("reading", "preview", "planning", "armed"):
            self.record_audit("中止：" + message)
        self.clear(message, "cancelling" if interrupt else "idle")
        if self.proc:
            self.proc.kill()
        if interrupt:
            self.session.interrupt()
            if self.phase == "cancelling":
                suffix = (" 已请求中断，不能撤回已共享的图片。"
                          if self.session.state == "interrupting"
                          else " 中断请求未送达，正在结束会话。")
                self.note.setText(message + suffix)

    def expire(self):
        self.abort("预览已过期，未执行。")

    def cancel(self):
        if self.stop.isEnabled():
            self.abort("已取消本地动作。")

    def closeEvent(self, event):
        self.abort("试验结束。")
        if self.proc:
            self.proc.waitForFinished(1500)
        if self.parent().trial is self:
            self.parent().trial_closed()
        super().closeEvent(event)
