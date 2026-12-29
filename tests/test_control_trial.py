"""Hidden self-owned Qt target + native Sona dry-run trial + isolated fake Codex peer."""
import runpy
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest

ROOT = Path(__file__).resolve().parents[1]
ui = runpy.run_path(str(ROOT / "ui/feedback.py"))
app = QApplication.instance() or QApplication([])
app.setQuitOnLastWindowClosed(False)


def wait(check):
    deadline = time.monotonic() + 8
    while not check():
        if time.monotonic() > deadline:
            raise AssertionError("local trial timed out")
        QTest.qWait(15)


class TrialTests(unittest.TestCase):
    def setUp(self):
        self.panel = ui["CodexPanel"]()
        self.panel.setAttribute(Qt.WA_DontShowOnScreen)
        self.panel.box.setAttribute(Qt.WA_DontShowOnScreen)
        self.panel.input.setPlainText("PRIVATE_DRAFT")
        self.session = self.panel.session
        self.addCleanup(self.cleanup_panel)

    def cleanup_panel(self):
        self.panel.shutdown()
        self.panel.box.deleteLater()
        self.panel.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()

    def open(self, mode=None):
        if mode:
            cmd = (sys.executable, ["-B", "-u", str(ROOT / "tests/fake_server.py"), mode])
            with patch.dict(self.session.start.__globals__, installed_server=lambda: cmd):
                self.panel.start.click()
            wait(lambda: self.session.state == "ready")
        # Prevent creation of a visible native surface even on the Windows Qt backend.
        with patch("secrets.randbelow", return_value=2048):
            self.panel.trial_button.click()
        self.t = self.panel.trial
        self.s = self.t.sample
        QTest.qWait(25)
        self.assertTrue(self.t.testAttribute(Qt.WA_DontShowOnScreen))

    def capture(self):
        self.t.capture.click()
        wait(lambda: self.t.proc is None)
        self.assertEqual(self.t.phase, "preview", self.t.note.text())
        self.assertEqual(self.t.preview.pixmap().size(), self.s.size())
        self.assertTrue(self.t.image.startswith("data:image/jpeg;base64,"))
        self.assertFalse(self.t.apply.isEnabled())

    def prepare(self, remote=False):
        self.capture()
        if remote:
            self.t.ask.click()
            wait(lambda: self.t.phase != "planning")
        else:
            self.t.local.click()
        self.assertEqual(self.t.phase, "armed", self.t.note.text())

    def exercise(self, remote):
        self.prepare(remote)
        self.assertEqual(self.s.field.toPlainText(), "")
        self.assertIn("SONA-2048", self.t.note.text())
        self.assertEqual(self.t.events[0][0], "unicode")
        self.t.apply.click()
        self.assertEqual(self.s.field.toPlainText(), "SONA-2048")
        self.assertEqual(self.s.count, 0)
        self.assertIsNone(self.t.image)
        self.prepare(remote)
        self.assertEqual([e[0] for e in self.t.events], ["mouse_move", "mouse_down", "mouse_up"])
        self.assertEqual(self.s.count, 0)
        self.t.apply.click()
        self.t.confirm()
        self.assertEqual(self.s.count, 1)
        self.assertEqual(self.s.received, "SONA-2048")
        self.assertIn("回读一致", self.t.note.text())
        self.assertEqual(self.panel.input.toPlainText(), "PRIVATE_DRAFT")
        self.assertEqual(self.t.phase, "finished")

    def test_local_fill_click_readback(self):
        self.open()
        self.assertFalse(self.t.ask.isEnabled())
        self.exercise(False)
        self.assertIsNone(self.session.proc)

    def test_fake_codex_preview_and_chat_isolation(self):
        self.open("trial")
        self.exercise(True)
        self.assertEqual(self.session.serial, 5)
        self.assertEqual(self.session.state, "ready")
        self.assertFalse(self.session.trial_active)
        self.assertFalse(self.panel.inflight)
        self.assertNotIn("action", self.panel.output.toPlainText())

    def test_change_and_cancel(self):
        self.open()
        self.prepare()
        self.s.field.setPlainText("changed")
        self.assertEqual(self.t.phase, "idle")
        self.t.confirm()
        self.assertEqual(self.s.field.toPlainText(), "changed")
        self.s.field.clear()
        self.prepare()
        self.t.stop.click()
        self.t.confirm()
        self.assertEqual(self.s.field.toPlainText(), "")
        self.assertIsNone(self.t.token)

    def test_geometry_change_and_expiry(self):
        self.open()
        self.prepare()
        self.s.verify.move(0, 0)
        self.t.confirm()
        self.assertFalse(self.s.field.toPlainText())
        self.assertFalse(self.t.apply.isEnabled())
        self.prepare()
        self.t.deadline = 0
        self.t.confirm()
        self.assertFalse(self.s.field.toPlainText())

    def test_model_cannot_supply_other_actions(self):
        self.open("unsafe")
        self.capture()
        self.t.ask.click()
        wait(lambda: self.t.phase == "idle")
        self.assertIn("不匹配", self.t.note.text())
        self.assertFalse(self.t.apply.isEnabled())
        self.assertFalse(self.s.field.toPlainText())

    def test_wrong_code_and_late_response(self):
        self.open("wrong")
        self.capture()
        self.t.ask.click()
        wait(lambda: self.t.phase == "idle")
        self.session.trial_feedback.emit("done", '{"action":"fill","code":"SONA-2048"}')
        self.assertFalse(self.t.apply.isEnabled())
        self.assertFalse(self.s.field.toPlainText())

    def test_interrupt_and_ignore_late_plan(self):
        self.open("hold")
        self.capture()
        self.t.ask.click()
        wait(lambda: self.session.state == "running")
        self.t.stop.click()
        wait(lambda: self.t.phase == "idle")
        self.assertIn("已确认中断", self.t.note.text())
        self.assertEqual(self.session.state, "ready")
        self.assertFalse(self.t.apply.isEnabled())
        self.assertFalse(self.s.field.toPlainText())

    def test_change_during_planning(self):
        self.open("hold")
        self.capture()
        self.t.ask.click()
        self.s.field.setPlainText("changed")
        wait(lambda: self.session.state == "ready")
        self.assertEqual(self.t.phase, "idle")
        self.assertEqual(self.s.field.toPlainText(), "changed")

    def test_failed_readback_never_retries(self):
        self.open()
        self.prepare()
        self.t.apply.click()
        self.prepare()
        self.s.verify.clicked.connect(lambda: self.s.result.setText("mismatch"))
        self.t.apply.click()
        self.assertIn("未知", self.t.note.text())
        self.t.confirm()
        self.t.capture.click()
        self.assertEqual(self.s.count, 1)
        self.assertEqual(self.t.phase, "finished")

    def test_worker_cancel(self):
        self.open()
        self.t.capture.click()
        self.t.stop.click()
        wait(lambda: self.t.proc is None)
        self.assertEqual(self.t.phase, "idle")
        self.assertIsNone(self.t.image)

    def test_lost_server_drops_plan(self):
        self.open("crash")
        self.capture()
        self.t.ask.click()
        wait(lambda: self.session.state == "off")
        self.assertEqual(self.t.phase, "idle")
        self.assertIn("未知", self.t.note.text())
        self.assertEqual(self.session.serial, 4)
        self.assertFalse(self.t.apply.isEnabled())

    def test_missing_runtime(self):
        self.open()
        with patch.dict(self.t.read.__globals__, HERE=ROOT / "missing"):
            self.t.capture.click()
        self.assertIn("预演组件", self.t.note.text())
        self.assertFalse(self.t.apply.isEnabled())

    def test_reopen_revokes_pending_actions(self):
        self.open()
        for _ in range(4):
            self.prepare()
            self.t.close()
            self.assertIsNone(self.panel.trial)
            self.assertIsNone(self.t.token)
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            self.open()
            self.assertEqual(self.t.phase, "idle")
            self.assertFalse(self.s.field.toPlainText())

    def test_changed_back_still_revoked(self):
        self.open()
        self.prepare()
        self.s.field.setReadOnly(True)
        self.s.field.setReadOnly(False)
        self.t.confirm()
        self.assertFalse(self.s.field.toPlainText())
        self.assertFalse(self.t.apply.isEnabled())

    def test_denies_modified_event(self):
        self.open()
        self.prepare()
        self.t.events.append(["key_down", None, None, "left", "Enter"])
        self.t.confirm()
        self.assertFalse(self.s.field.toPlainText())
        self.assertEqual(self.t.phase, "idle")

    def test_normal_chat_never_arms(self):
        self.open("trial")
        self.capture()
        self.session.feedback.emit("done", '{"action":"fill","code":"SONA-2048"}')
        self.assertEqual(self.t.phase, "preview")
        self.assertFalse(self.t.apply.isEnabled())
        self.assertEqual(self.session.serial, 3)

    def test_reject_out_of_bounds_and_wrong_target_coordinates(self):
        for mode in ("outside", "wrong-target", "margin"):
            with self.subTest(mode=mode):
                self.open(mode)
                self.capture()
                self.t.ask.click()
                wait(lambda: self.t.phase == "idle")
                self.assertIn("不匹配", self.t.note.text())
                self.assertIsNone(self.t.model_point)
                self.assertFalse(self.t.apply.isEnabled())
                self.assertFalse(self.s.field.toPlainText())
                self.assertEqual(self.s.count, 0)
                self.t.close()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                self.panel.end.click()
                wait(lambda: self.session.state == "off")

    def test_checked_point_boundary_and_format_matrix(self):
        self.open()
        self.capture()
        self.assertEqual(self.t.action, "fill")
        bad_plans = [
            None,
            [],
            "not a dict",
            {"action": "fill", "code": "SONA-2048", "target": "field", "x": 171},  # missing y
            {"action": "fill", "code": "SONA-2048", "target": "field", "x": -1, "y": 85},
            {"action": "fill", "code": "SONA-2048", "target": "field", "x": 171, "y": -1},
            {"action": "fill", "code": "SONA-2048", "target": "field", "x": 342, "y": 85},
            {"action": "fill", "code": "SONA-2048", "target": "field", "x": 171, "y": 202},
            {"action": "fill", "code": "SONA-2048", "target": "field", "x": 10**30, "y": 85},
            {"action": "fill", "code": "SONA-2048", "target": "field", "x": 171, "y": 15},  # on title
            {"action": "fill", "code": "SONA-2048", "target": "field", "x": 171, "y": 185},  # on result
            {"action": "fill", "code": "SONA-2048", "target": "button", "x": 171, "y": 85},
            {"action": "verify", "code": "SONA-2048", "target": "field", "x": 171, "y": 85},
            {"action": "fill", "code": "SONA-2048", "target": "field", "x": True, "y": 85},
            {"action": "fill", "code": "SONA-2048", "target": "field", "x": 171.0, "y": 85},
            {"action": "fill", "code": "SONA-2048", "target": "field", "x": "171", "y": 85},
        ]
        for plan in bad_plans:
            with self.subTest(plan=plan):
                self.assertIsNone(self.t.checked_point(plan))
        # Valid point on fill field passes, then fails after verify phase switches expected target.
        self.assertIsNotNone(self.t.checked_point(
            {"action": "fill", "code": "SONA-2048", "target": "field", "x": 171, "y": 85}))
        self.t.local.click()
        self.t.apply.click()
        self.capture()
        self.assertEqual(self.t.action, "verify")
        self.assertIsNone(self.t.checked_point(
            {"action": "verify", "code": "SONA-2048", "target": "button", "x": 171, "y": 85}))
        self.assertIsNone(self.t.checked_point(
            {"action": "verify", "code": "SONA-2048", "target": "button", "x": 10, "y": 144}))
        self.assertIsNotNone(self.t.checked_point(
            {"action": "verify", "code": "SONA-2048", "target": "button", "x": 171, "y": 152}))

    def test_reject_malformed_and_nonfinal_plans_over_wire(self):
        cases = (
            ("malformed", "不匹配"),
            ("duplicate-key", "不匹配"),
            ("bool-coord", "不匹配"),
            ("none-action", "不匹配"),
            ("commentary", "未收到可确认的最终文字"),
            ("partial", "未收到可确认的最终文字"),
        )
        for mode, expected_text in cases:
            with self.subTest(mode=mode):
                self.open(mode)
                self.capture()
                self.t.ask.click()
                wait(lambda: self.t.phase == "idle")
                self.assertIn(expected_text, self.t.note.text())
                self.assertIsNone(self.t.model_point)
                self.assertFalse(self.t.apply.isEnabled())
                self.assertFalse(self.s.field.toPlainText())
                self.assertEqual(self.s.count, 0)
                self.assertEqual(self.session.state, "ready")
                self.t.close()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                self.panel.end.click()
                wait(lambda: self.session.state == "off")

    def test_late_plan_after_interrupt_is_discarded(self):
        self.open("late-plan")
        self.capture()
        self.t.ask.click()
        wait(lambda: self.session.state == "running")
        self.t.stop.click()
        self.assertEqual(self.t.phase, "cancelling")
        wait(lambda: self.t.phase == "idle")
        self.assertIn("规划先完成，结果已丢弃", self.t.note.text())
        self.assertEqual(self.session.state, "ready")
        self.assertFalse(self.session.trial_active)
        self.assertIsNone(self.t.model_point)
        self.assertFalse(self.t.apply.isEnabled())
        self.assertFalse(self.s.field.toPlainText())
        self.assertEqual(self.s.count, 0)

    def test_interrupt_before_turn_id_and_late_plan_discard(self):
        self.open("late-plan")
        self.capture()
        self.t.ask.click()
        self.assertEqual(self.session.state, "sending")
        self.assertIsNone(self.session.turn_id)
        self.t.stop.click()
        self.assertEqual(self.t.phase, "cancelling")
        self.assertEqual(self.session.state, "interrupting")
        wait(lambda: self.t.phase == "idle")
        self.assertIn("规划先完成，结果已丢弃", self.t.note.text())
        self.assertEqual(self.session.state, "ready")
        self.assertFalse(self.t.apply.isEnabled())
        self.assertFalse(self.s.field.toPlainText())

    def test_interrupt_before_turn_id_confirmed(self):
        self.open("hold")
        self.capture()
        self.t.ask.click()
        self.assertEqual(self.session.state, "sending")
        self.t.stop.click()
        wait(lambda: self.t.phase == "idle")
        self.assertIn("已确认中断", self.t.note.text())
        self.assertEqual(self.session.state, "ready")
        self.assertFalse(self.t.apply.isEnabled())
        self.assertFalse(self.s.field.toPlainText())

    def test_interrupt_timeout_closes_session_without_applying(self):
        self.open("ignore-interrupt")
        self.capture()
        self.t.ask.click()
        wait(lambda: self.session.state == "running")
        self.t.stop.click()
        wait(lambda: not self.session.pending)
        self.assertEqual(self.t.phase, "cancelling")
        self.assertEqual(self.session.state, "interrupting")
        self.session._timeout()
        wait(lambda: self.session.state == "off")
        self.assertEqual(self.t.phase, "idle")
        self.assertIn("中断确认超时", self.t.note.text())
        self.assertFalse(self.t.apply.isEnabled())
        self.assertFalse(self.s.field.toPlainText())

    def test_expire_during_planning_discards_late_plan(self):
        self.open("late-plan")
        self.capture()
        self.t.ask.click()
        wait(lambda: self.session.state == "running")
        self.t.expire()
        self.assertEqual(self.t.phase, "cancelling")
        wait(lambda: self.t.phase == "idle")
        self.assertIn("规划先完成，结果已丢弃", self.t.note.text())
        self.assertFalse(self.t.apply.isEnabled())
        self.assertFalse(self.s.field.toPlainText())

    def test_stale_turn_plan_is_ignored(self):
        self.open("stale-plan")
        self.capture()
        self.t.ask.click()
        wait(lambda: self.t.phase == "idle")
        self.assertIn("不匹配", self.t.note.text())
        self.assertFalse(self.t.apply.isEnabled())
        self.assertFalse(self.s.field.toPlainText())
        self.assertEqual(self.session.state, "ready")

    def test_unexpected_item_and_client_approval_fail_closed(self):
        for mode, expected in (("unexpected-item", "非文字操作"), ("approval", "额外能力")):
            with self.subTest(mode=mode):
                self.open(mode)
                self.capture()
                self.t.ask.click()
                wait(lambda: self.session.state == "off")
                self.assertEqual(self.t.phase, "idle")
                self.assertIn(expected, self.t.note.text())
                self.assertFalse(self.t.apply.isEnabled())
                self.assertFalse(self.s.field.toPlainText())
                self.assertEqual(self.s.count, 0)
                self.t.close()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_session_stop_revokes_planning_and_armed_actions(self):
        self.open("hold")
        self.capture()
        self.t.ask.click()
        wait(lambda: self.session.state == "running")
        self.session.stop()
        wait(lambda: self.session.state == "off")
        self.assertEqual(self.t.phase, "idle")
        self.assertFalse(self.t.apply.isEnabled())
        self.assertFalse(self.s.field.toPlainText())
        self.t.close()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.open("trial")
        self.prepare(True)
        self.assertEqual(self.t.phase, "armed")
        self.session.stop()
        wait(lambda: self.session.state == "off")
        self.assertEqual(self.t.phase, "idle")
        self.assertFalse(self.t.apply.isEnabled())
        self.t.confirm()
        self.assertFalse(self.s.field.toPlainText())

    def test_tools_unchecked_disables_remote_plan(self):
        self.open("trial")
        self.capture()
        self.session.tools_checked = False
        self.t.controls()
        self.assertFalse(self.t.ask.isEnabled())
        self.assertFalse(self.session.propose_trial(self.t.image))

    def test_abort_write_failure_reports_unsent_interrupt(self):
        self.open("hold")
        self.capture()
        self.t.ask.click()
        wait(lambda: self.session.state == "running")
        with patch.object(self.session.proc, "write", return_value=-1):
            self.t.stop.click()
        self.assertNotIn("已请求中断", self.t.note.text())
        self.assertIn("未送达", self.t.note.text())
        self.assertFalse(self.t.apply.isEnabled())
        self.assertFalse(self.s.field.toPlainText())
        wait(lambda: self.session.state == "off")
        self.assertEqual(self.t.phase, "idle")

    def test_expired_deadline_on_confirm_reports_expiry(self):
        self.open("trial")
        self.prepare(True)
        self.t.deadline = 0.0
        self.t.confirm()
        self.assertIn("已过期", self.t.note.text())
        self.assertFalse(self.s.field.toPlainText())
        self.assertEqual(self.t.phase, "idle")

    def test_close_during_planning_interrupts_and_keeps_target_clean(self):
        self.open("late-plan")
        self.capture()
        mutations = []
        self.s.field.textChanged.connect(lambda: mutations.append("text"))
        self.s.verify.clicked.connect(lambda: mutations.append("click"))
        self.t.ask.click()
        wait(lambda: self.session.state == "running")
        self.t.close()
        self.assertIsNone(self.panel.trial)
        self.assertFalse(self.panel.trial_button.isEnabled())
        wait(lambda: self.session.state == "ready")
        self.assertFalse(self.session.trial_active)
        self.assertTrue(self.panel.trial_button.isEnabled())
        self.assertEqual(mutations, [])
        self.assertNotIn("action", self.panel.output.toPlainText())

    def test_armed_preview_draws_overlay_without_mutating_jpeg(self):
        self.open("trial")
        self.capture()
        raw_jpeg = self.t.image
        clean_image = self.t.preview_pixmap.toImage()
        self.t.ask.click()
        wait(lambda: self.t.phase == "armed")
        self.assertEqual(self.t.image, raw_jpeg)
        shown = self.t.preview.pixmap()
        self.assertEqual(shown.size(), self.s.size())
        self.assertEqual(shown.devicePixelRatio(), 1.0)
        self.assertNotEqual(shown.toImage(), clean_image)
        self.assertEqual(self.t.preview_pixmap.toImage(), clean_image)
        self.t.stop.click()
        self.assertIsNone(self.t.preview_pixmap)

    def test_high_dpi_grab_normalizes_to_logical_size(self):
        from PySide6.QtGui import QColor, QImage, QPixmap
        self.open("trial")
        hires = QImage(684, 404, QImage.Format_ARGB32)
        hires.fill(QColor("#2c3540"))
        pix = QPixmap.fromImage(hires)
        pix.setDevicePixelRatio(2.0)
        with patch.object(self.s, "grab", return_value=pix):
            png = self.s.png()
            decoded = QImage.fromData(png, "PNG")
            self.assertEqual((decoded.width(), decoded.height()), (342, 202))
            self.capture()
        self.assertEqual(self.t.preview.pixmap().size(), self.s.size())
        self.assertIsNotNone(self.t.checked_point(
            {"action": "fill", "code": "SONA-2048", "target": "field", "x": 171, "y": 85}))

    def test_trial_open_blocks_chat_and_voice_collision(self):
        self.open("trial")
        self.assertFalse(self.panel.send.isEnabled())
        self.assertFalse(self.panel.record.isEnabled())
        self.assertTrue(self.panel.end.isEnabled())
        self.panel.submit()
        self.panel.toggle_voice()
        self.assertIsNone(self.panel.inflight)
        self.assertIsNone(self.panel.voice.proc)
        self.assertEqual(self.session.serial, 3)
        self.t.close()
        self.assertTrue(self.panel.send.isEnabled())
        self.assertTrue(self.panel.record.isEnabled())

    def test_live_vision_build_report_is_desensitized(self):
        from PySide6.QtCore import QPoint
        mod = runpy.run_path(str(ROOT / "tests/live_vision.py"))
        data = mod["build_report"]("fill", "abc123", False, ["agentMessage"], "armed",
                                   QPoint(171, 85), True, 0, True, "x" * 200, "verified")
        self.assertEqual(data["case"], "fill")
        self.assertEqual(data["model_point"], [171, 85])
        self.assertEqual(len(data["note_prefix"]), 150)
        self.assertEqual(data["status"], "verified")
        empty = mod["build_report"]("verify", "def456", True, [], "idle", None, False, 0, False, "ok", "interrupted")
        self.assertIsNone(empty["model_point"])
        self.assertTrue(empty["interrupt"])

    def test_focus_loss_during_armed_and_planning_revokes_immediately(self):
        self.open("trial")
        self.prepare(True)
        QCoreApplication.sendEvent(self.t, QEvent(QEvent.WindowDeactivate))
        self.assertEqual(self.t.phase, "idle")
        self.assertIn("失去焦点", self.t.note.text())
        self.assertFalse(self.t.apply.isEnabled())
        self.t.confirm()
        self.assertEqual(self.s.field.toPlainText(), "")
        self.t.close()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.panel.end.click()
        wait(lambda: self.session.state == "off")

        self.open("late-plan")
        self.capture()
        self.t.ask.click()
        wait(lambda: self.session.state == "running")
        QCoreApplication.sendEvent(self.t, QEvent(QEvent.WindowDeactivate))
        self.assertEqual(self.t.phase, "cancelling")
        wait(lambda: self.t.phase == "idle")
        self.assertIn("规划先完成，结果已丢弃", self.t.note.text())
        self.assertFalse(self.t.apply.isEnabled())
        self.assertEqual(self.s.field.toPlainText(), "")

    def test_sensitive_widget_refused_and_share_notice_tracks_jpeg(self):
        import base64
        import hashlib
        self.open("trial")
        self.assertTrue(self.session.capabilities()["vision_trial"])
        self.s.field.setProperty("sensitive", True)
        self.t.capture.click()
        self.assertEqual(self.t.phase, "idle")
        self.assertIsNone(self.t.notice)
        self.s.field.setProperty("sensitive", False)
        self.capture()
        jpeg = base64.b64decode(self.t.image.split(",", 1)[1], validate=True)
        digest = hashlib.sha256(jpeg).hexdigest()
        self.assertIsNotNone(self.t.notice)
        self.assertEqual(self.t.notice.image_sha256, digest)
        self.assertIn(digest[:12], self.t.share_info.text())
        self.assertIn("不可撤回", self.t.share_info.text())
        self.t.stop.click()
        self.assertIsNone(self.t.notice)

    def test_stage_label_tracks_steps_and_readback_outcomes(self):
        self.open("trial")
        self.assertIn("步骤 1/2", self.t.stage_label.text())
        self.assertIn("待读取", self.t.stage_label.text())
        self.capture()
        self.assertIn("预览就绪", self.t.stage_label.text())
        self.t.ask.click()
        wait(lambda: self.t.phase == "armed")
        self.assertIn("待你确认执行", self.t.stage_label.text())
        self.t.apply.click()
        self.assertIn("步骤 2/2", self.t.stage_label.text())
        self.assertIn("待读取", self.t.stage_label.text())
        self.prepare(True)
        self.assertIn("步骤 2/2", self.t.stage_label.text())
        self.assertIn("待你确认执行", self.t.stage_label.text())
        self.t.apply.click()
        self.assertIn("步骤 2/2 已完成", self.t.stage_label.text())
        self.assertIn("回读确认", self.t.stage_label.text())
        self.t.close()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.panel.end.click()
        wait(lambda: self.session.state == "off")

        self.open()
        self.prepare()
        self.t.apply.click()
        self.prepare()
        self.s.verify.clicked.connect(lambda: self.s.result.setText("mismatch"))
        self.t.apply.click()
        self.assertIn("结果未知", self.t.stage_label.text())

    def test_audit_trail_and_explicit_reset_only_when_finished(self):
        self.open("trial")
        self.assertFalse(self.t.reset_btn.isEnabled())
        self.prepare(True)
        self.assertFalse(self.t.reset_btn.isEnabled())
        self.t.apply.click()
        self.assertFalse(self.t.reset_btn.isEnabled())
        self.prepare(True)
        self.t.apply.click()
        self.assertEqual(self.t.phase, "finished")
        self.assertTrue(self.t.reset_btn.isEnabled())
        self.assertFalse(self.t.capture.isEnabled())
        log_text = self.t.audit_view.toPlainText()
        self.assertIn("sha256=", log_text)
        self.assertIn("Codex (171, 85)", log_text)
        self.assertIn("回读通过：verify", log_text)
        self.assertNotIn("PRIVATE_DRAFT", log_text)
        with patch("secrets.randbelow", return_value=7391):
            self.t.reset_btn.click()
        self.assertEqual(self.t.phase, "idle")
        self.assertFalse(self.t.reset_btn.isEnabled())
        self.assertTrue(self.t.capture.isEnabled())
        self.assertEqual(self.s.code, "SONA-7391")
        self.assertEqual(self.s.field.toPlainText(), "")
        self.assertEqual(self.s.count, 0)
        self.assertEqual(self.s.result.text(), "未核对")
        self.assertIn("新开一轮：SONA-7391", self.t.audit_view.toPlainText())

    def test_verdict_reason_codes_logged_across_rejections(self):
        cases = (
            ("outside", "coord_out_of_bounds"),
            ("margin", "coord_outside_safe_zone"),
            ("none-action", "model_declined_none"),
            ("bool-coord", "coord_type_error"),
            ("malformed", "malformed_json"),
        )
        for mode, expected_reason in cases:
            with self.subTest(mode=mode):
                self.open(mode)
                self.capture()
                self.t.ask.click()
                wait(lambda: self.t.phase == "idle")
                self.assertIsNotNone(self.t.last_verdict)
                self.assertFalse(self.t.last_verdict.ok)
                self.assertEqual(self.t.last_verdict.reason_code, expected_reason)
                self.assertIn(expected_reason, self.t.audit_view.toPlainText())
                self.t.close()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                self.panel.end.click()
                wait(lambda: self.session.state == "off")
        mod = runpy.run_path(str(ROOT / "tests/live_vision.py"))
        rep = mod["build_report"]("fill", "abc", False, [], "idle", None, False, 0, False,
                                  "rejected", "rejected", verdict_reason="coord_outside_safe_zone")
        self.assertEqual(rep["verdict_reason"], "coord_outside_safe_zone")


if __name__ == "__main__":
    unittest.main()
