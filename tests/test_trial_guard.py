"""Offscreen unit tests for TargetGuard, ShareNotice, and strict plan parsing."""
import hashlib
from pathlib import Path
import runpy
import unittest

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton, QVBoxLayout, QWidget

ROOT = Path(__file__).resolve().parents[1]
guard_mod = runpy.run_path(str(ROOT / "ui/trial_guard.py"))
TargetGuard = guard_mod["TargetGuard"]
build_share_notice = guard_mod["build_share_notice"]
is_sensitive_widget = guard_mod["is_sensitive_widget"]
parse_strict_plan = guard_mod["parse_strict_plan"]

app = QApplication.instance() or QApplication([])
app.setQuitOnLastWindowClosed(False)


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.host = QWidget()
        self.host.setAttribute(Qt.WA_DontShowOnScreen)
        self.host.setAttribute(Qt.WA_ShowWithoutActivating)
        outer = QVBoxLayout(self.host)
        self.surface = QWidget(self.host)
        self.surface.setFixedSize(300, 160)
        inner = QVBoxLayout(self.surface)
        self.edit = QLineEdit(self.surface)
        self.button = QPushButton("核对", self.surface)
        inner.addWidget(self.edit)
        inner.addWidget(self.button)
        outer.addWidget(self.surface)
        self.host.show()
        app.processEvents()
        self.reasons = []
        self.guard = TargetGuard(
            self.host, self.surface, (self.edit, self.button), self.reasons.append
        )
        self.addCleanup(self.host.close)

    def test_forbids_fullscreen_or_unbound_targets(self):
        with self.assertRaises(ValueError):
            TargetGuard(None, self.surface, (self.edit,), self.reasons.append)
        with self.assertRaises(ValueError):
            TargetGuard(self.host, None, (self.edit,), self.reasons.append)
        with self.assertRaises(ValueError):
            TargetGuard(self.host, self.surface, (), self.reasons.append)

    def test_refuses_password_sensitive_readonly_and_disabled_widgets(self):
        self.assertTrue(self.guard.can_bind())
        self.edit.setEchoMode(QLineEdit.Password)
        self.assertTrue(is_sensitive_widget(self.edit))
        self.assertFalse(self.guard.bind("fill", ("snap",), 30))
        self.edit.setEchoMode(QLineEdit.Normal)
        self.edit.setProperty("sensitive", True)
        self.assertTrue(is_sensitive_widget(self.edit))
        self.assertFalse(self.guard.bind("fill", ("snap",), 30))
        self.edit.setProperty("sensitive", False)
        self.edit.setReadOnly(True)
        self.assertFalse(self.guard.can_bind())
        self.edit.setReadOnly(False)
        self.button.setEnabled(False)
        self.assertFalse(self.guard.can_bind())

    def test_focus_loss_and_window_state_change_invalidate(self):
        # Inactive guard ignores focus loss.
        QCoreApplication.sendEvent(self.host, QEvent(QEvent.WindowDeactivate))
        self.assertEqual(self.reasons, [])
        self.assertTrue(self.guard.bind("fill", ("snap",), 30))
        QCoreApplication.sendEvent(self.host, QEvent(QEvent.WindowDeactivate))
        self.assertEqual(len(self.reasons), 1)
        self.assertIn("失去焦点", self.reasons[0])
        QCoreApplication.sendEvent(self.host, QEvent(QEvent.WindowStateChange))
        self.assertEqual(len(self.reasons), 2)
        self.assertIn("目标已变化", self.reasons[1])

    def test_parse_strict_plan_rejects_nan_infinity_duplicates_and_oversized(self):
        bad_payloads = (
            None,
            "",
            "[]",
            "null",
            '{"action":"fill","action":"fill","code":"SONA-2048","target":"field","x":1,"y":1}',
            '{"action":"fill","code":"SONA-2048","target":"field","x":NaN,"y":1}',
            '{"action":"fill","code":"SONA-2048","target":"field","x":Infinity,"y":1}',
            '{"action":"fill","code":"SONA-2048","target":"field","x":-Infinity,"y":1}',
            '{"a":"' + ("x" * 17000) + '"}',
        )
        for text in bad_payloads:
            with self.subTest(text=str(text)[:40]):
                self.assertIsNone(parse_strict_plan(text))
        valid = parse_strict_plan('{"action":"fill","code":"SONA-2048","target":"field","x":10,"y":20}')
        self.assertEqual(valid["x"], 10)

    def test_validate_plan_and_share_notice(self):
        self.assertTrue(self.guard.bind("verify", ("snap",), 30))
        center = self.button.geometry().center()
        point = self.guard.validate_plan(
            {"action": "verify", "code": "SONA-1111", "target": "button",
             "x": center.x(), "y": center.y()},
            "SONA-1111",
            self.button,
        )
        self.assertEqual(point, QPoint(center.x(), center.y()))
        jpeg = b"\xff\xd8\xff\xe0test-jpeg"
        notice = build_share_notice("自建窗口", "Codex", (300, 160), jpeg, 30)
        self.assertEqual(notice.image_sha256, hashlib.sha256(jpeg).hexdigest())
        self.assertIn(notice.image_sha256[:12], notice.summary())
        self.assertIn("不可撤回", notice.summary())
        with self.assertRaises(ValueError):
            build_share_notice("", "Codex", (300, 160), jpeg, 30)
        with self.assertRaises(ValueError):
            build_share_notice("自建窗口", "Codex", (0, 160), jpeg, 30)

    def test_evaluate_plan_returns_exact_reason_codes(self):
        v = self.guard.evaluate_plan({}, "SONA-1111", self.button)
        self.assertEqual((v.ok, v.reason_code), (False, "guard_inactive"))
        self.assertTrue(self.guard.bind("verify", ("snap",), 30))
        center = self.button.geometry().center()
        base = {"action": "verify", "code": "SONA-1111", "target": "button",
                "x": center.x(), "y": center.y()}
        cases = (
            (None, "malformed_json"),
            ({"action": "verify"}, "schema_mismatch"),
            ({**base, "extra": 1}, "schema_mismatch"),
            ({**base, "action": "none", "target": "none"}, "model_declined_none"),
            ({**base, "action": "fill"}, "action_mismatch"),
            ({**base, "target": "field"}, "target_mismatch"),
            ({**base, "code": "SONA-9999"}, "code_mismatch"),
            ({**base, "x": True}, "coord_type_error"),
            ({**base, "x": 300}, "coord_out_of_bounds"),
            ({**base, "x": self.edit.geometry().center().x(), "y": self.edit.geometry().center().y()},
             "coord_outside_safe_zone"),
        )
        for plan, expected_code in cases:
            with self.subTest(expected_code=expected_code):
                verdict = self.guard.evaluate_plan(plan, "SONA-1111", self.button)
                self.assertFalse(verdict.ok)
                self.assertEqual(verdict.reason_code, expected_code)
                self.assertIsNone(verdict.point)
        good = self.guard.evaluate_plan(base, "SONA-1111", self.button)
        self.assertTrue(good.ok)
        self.assertEqual(good.reason_code, "ok")
        self.assertEqual(good.point, center)


if __name__ == "__main__":
    unittest.main()
