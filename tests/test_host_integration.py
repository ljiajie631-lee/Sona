"""Offscreen host-integration tests between Desk (ui/app.py) and CodexPanel."""
import os
from pathlib import Path
import runpy
import sys
import time
import unittest
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "ui"
app_qt = QApplication.instance() or QApplication([])
app_qt.setQuitOnLastWindowClosed(False)

_real_run_path = runpy.run_path


def _load_ui(path):
    name = Path(path).name
    if name == "voice.py":
        return {"listen": None, "warmup": None}
    if name == "routes.py":
        return {}
    return _real_run_path(path)


with patch.object(os, "chdir"), patch.object(runpy, "run_path", _load_ui):
    app_mod = _real_run_path(str(UI / "app.py"))

Desk = app_mod["Desk"]


def wait_until(check, seconds=8):
    deadline = time.monotonic() + seconds
    while not check():
        if time.monotonic() > deadline:
            raise AssertionError("host integration wait timed out")
        QTest.qWait(15)


class HostIntegrationTests(unittest.TestCase):
    def make_host(self):
        desk = MagicMock()
        desk.codex_panel = None
        desk.mic = None
        desk.busy = False
        desk.quitting = False
        desk.testAttribute.side_effect = lambda attr: attr == Qt.WA_DontShowOnScreen
        return desk

    def cleanup_panel(self, desk):
        panel = desk.codex_panel
        if panel is not None:
            panel.shutdown()
            panel.box.deleteLater()
            panel.deleteLater()
            desk.codex_panel = None
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            app_qt.processEvents()

    def test_open_codex_panel_stops_desk_mic_reuses_instance_and_stays_hidden(self):
        desk = self.make_host()
        desk.mic = object()
        self.addCleanup(self.cleanup_panel, desk)
        first = Desk.open_codex_panel(desk)
        self.assertIsNotNone(first)
        desk.off.assert_called_once()
        self.assertTrue(first.testAttribute(Qt.WA_DontShowOnScreen))
        self.assertTrue(first.box.testAttribute(Qt.WA_DontShowOnScreen))
        second = Desk.open_codex_panel(desk)
        self.assertIs(first, second)

    def test_open_codex_panel_handles_missing_module_gracefully(self):
        desk = self.make_host()
        with patch.dict(Desk.open_codex_panel.__globals__, D=ROOT / "missing-ui"):
            result = Desk.open_codex_panel(desk)
        self.assertIsNone(result)
        self.assertIsNone(desk.codex_panel)
        desk.say.assert_called_once()

    def test_stop_all_triggers_emergency_stop_for_trial_and_chat(self):
        desk = self.make_host()
        self.addCleanup(self.cleanup_panel, desk)
        panel = Desk.open_codex_panel(desk)
        cmd = (sys.executable, ["-B", "-u", str(ROOT / "tests/fake_server.py"), "late-plan"])
        with patch.dict(panel.session.start.__globals__, installed_server=lambda: cmd):
            panel.start.click()
        wait_until(lambda: panel.session.state == "ready")
        with patch("secrets.randbelow", return_value=2048):
            panel.trial_button.click()
        trial = panel.trial
        trial.capture.click()
        wait_until(lambda: trial.proc is None)
        trial.ask.click()
        wait_until(lambda: panel.session.state == "running")

        Desk.stop_all(desk)
        desk.off.assert_called()
        desk.engine.stop.assert_called_once()
        self.assertEqual(trial.phase, "cancelling")
        wait_until(lambda: trial.phase == "idle")
        self.assertIn("规划先完成，结果已丢弃", trial.note.text())
        self.assertEqual(trial.sample.field.toPlainText(), "")
        trial.close()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

        # Ordinary chat turn interrupted by host stop_all as well.
        panel.input.setPlainText("hold")
        panel.send.click()
        wait_until(lambda: panel.session.state == "running")
        Desk.stop_all(desk)
        wait_until(lambda: panel.session.state == "ready")
        self.assertIn("已中断", panel.output.toPlainText())

    def test_desk_voice_cancels_active_codex_panel_dictation(self):
        desk = self.make_host()
        desk.target.findText.return_value = 0
        self.addCleanup(self.cleanup_panel, desk)
        panel = Desk.open_codex_panel(desk)
        panel.voice.start(ROOT / "tests/voice-sample.wav")
        self.assertIsNotNone(panel.voice.proc)
        with patch.object(app_mod["threading"], "Thread") as thread_cls:
            Desk.voice(desk)
        thread_cls.assert_called_once()
        wait_until(lambda: panel.voice.proc is None)
        self.assertIn("主界面开始接听", panel.hint.text())

    def test_desk_shutdown_is_idempotent_and_cleans_up_codex_panel(self):
        desk = self.make_host()
        panel = Desk.open_codex_panel(desk)
        cmd = (sys.executable, ["-B", "-u", str(ROOT / "tests/fake_server.py"), "trial"])
        with patch.dict(panel.session.start.__globals__, installed_server=lambda: cmd):
            panel.start.click()
        wait_until(lambda: panel.session.state == "ready")
        panel.trial_button.click()
        self.assertIsNotNone(panel.trial)
        with patch.object(app_mod["QApplication"], "quit") as quit_mock:
            Desk.shutdown(desk)
            Desk.shutdown(desk)
        self.assertEqual(quit_mock.call_count, 2)
        self.assertIsNone(desk.codex_panel)
        self.assertEqual(panel.session.state, "off")
        self.assertIsNone(panel.trial)
        panel.box.deleteLater()
        panel.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app_qt.processEvents()

    def test_host_feedback_mirror_respects_visibility_and_busy_state(self):
        desk = self.make_host()
        self.addCleanup(self.cleanup_panel, desk)
        panel = Desk.open_codex_panel(desk)
        panel.last_prompt = "测试提问"
        # Visible panel does not mirror completed reply to island.
        self.assertTrue(panel.isVisible())
        Desk._on_codex_feedback(desk, "done", "最终回复")
        desk.island.show_reply.assert_not_called()
        # Hidden panel mirrors reply to island.
        panel.hide()
        Desk._on_codex_feedback(desk, "done", "最终回复")
        desk.island.show_reply.assert_called_once_with("最终回复", "测试提问")
        # Cancelled / error emit short notice without leaking raw detail.
        Desk._on_codex_feedback(desk, "cancelled", "raw detail")
        desk.say.assert_called_with("Codex 独立会话已中断")
        Desk._on_codex_feedback(desk, "error", "PRIVATE_ERR_TEXT")
        desk.say.assert_called_with("Codex 独立会话未完成，请打开面板查看")
        # Busy or quitting host ignores mirrored events.
        desk.island.show_reply.reset_mock()
        desk.say.reset_mock()
        desk.busy = True
        Desk._on_codex_feedback(desk, "done", "ignored")
        Desk._on_codex_feedback(desk, "error", "ignored")
        desk.island.show_reply.assert_not_called()
        desk.say.assert_not_called()


if __name__ == "__main__":
    unittest.main()
