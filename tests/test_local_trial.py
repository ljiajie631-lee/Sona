"""Direct Qt calls on a dedicated field only. No activation or OS input."""
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QPushButton, QLabel

TrialField = runpy.run_path(str(Path(__file__).resolve().parents[1] / "ui/local_trial.py"))["TrialField"]
app = QApplication.instance() or QApplication([])
app.setQuitOnLastWindowClosed(False)


class LocalTrial(unittest.TestCase):
    def setUp(self):
        self.window = QWidget()
        self.window.setAttribute(Qt.WA_ShowWithoutActivating)
        self.window.setWindowTitle("Sona 本地写入测试")
        layout = QVBoxLayout(self.window)
        self.field = TrialField()
        self.preview = QLabel()
        self.preview.setTextFormat(Qt.PlainText)
        self.apply = QPushButton("确认填入本地测试框")
        for widget in (self.field, self.preview, self.apply):
            layout.addWidget(widget)
        self.window.show()
        self.addCleanup(self.window.close)
        app.processEvents()
        self.token, text = self.field.propose("本地确认测试")
        self.preview.setText(text)
        self.results = []
        self.apply.clicked.connect(lambda: self.results.append(self.field.confirm(self.token)))

    def test_confirm_once_and_verify(self):
        self.assertEqual(self.field.toPlainText(), "")
        self.apply.click()
        self.assertEqual(self.field.toPlainText(), self.preview.text())
        self.apply.click()
        self.assertEqual(self.results, [True, False])

    def test_cancel(self):
        self.field.revoke()
        self.apply.click()
        self.assertEqual(self.results, [False])
        self.assertFalse(self.field.toPlainText())

    def test_target_changed(self):
        self.field.setPlainText("保留用户输入")
        self.apply.click()
        self.assertEqual(self.results, [False])
        self.assertEqual(self.field.toPlainText(), "保留用户输入")

    def test_expired(self):
        with patch("time.monotonic", return_value=float("inf")):
            self.apply.click()
        self.assertEqual(self.results, [False])

    def test_hidden_or_invalid(self):
        self.window.hide()
        self.assertFalse(self.field.confirm(self.token))
        self.window.show()
        for text in ("", "abc\n", "x" * 201):
            with self.assertRaises(ValueError):
                self.field.propose(text)

    def test_no_retry_on_mismatch(self):
        self.field.textChanged.connect(lambda: self.field.clear() if self.field.toPlainText() else None)
        self.apply.click()
        self.apply.click()
        self.assertEqual(self.results, [False, False])

    def test_rejects_control_chars_and_disabled_or_readonly(self):
        for bad in ("a\rb", "a\nb", "a\tb", "a\x00b", "   "):
            with self.assertRaises(ValueError):
                self.field.propose(bad)
        self.field.setReadOnly(True)
        with self.assertRaises(ValueError):
            self.field.propose("valid")
        self.field.setReadOnly(False)
        self.field.setEnabled(False)
        with self.assertRaises(ValueError):
            self.field.propose("valid")
        self.field.setEnabled(True)
        self.field.setPlainText("occupied")
        with self.assertRaises(ValueError):
            self.field.propose("valid")
