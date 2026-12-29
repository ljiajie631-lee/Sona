"""Direct subprocess security tests for ui/trial_sayhand.py (zero Freefall, Pillow dry-run)."""
import base64
import json
from pathlib import Path
import subprocess
import sys
import unittest

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage

ROOT = Path(__file__).resolve().parents[1]


def make_png(width, height):
    img = QImage(width, height, QImage.Format_ARGB32)
    img.fill(QColor("#1e2530"))
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    assert img.save(buf, "PNG")
    return bytes(buf.data())


class TrialSonaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.python = Path(sys.executable)
        cls.script = ROOT / "ui/trial_sayhand.py"
        cls.valid_png = make_png(342, 202)

    def run_worker(self, *args, stdin_bytes=None):
        return subprocess.run(
            [str(self.python), "-B", "-X", "utf8", str(self.script), *args],
            input=self.valid_png if stdin_bytes is None else stdin_bytes,
            capture_output=True,
            timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

    def test_valid_fill_and_verify_dry_run_events(self):
        fill = self.run_worker("fill", "SONA-2048", "171", "152")
        self.assertEqual(fill.returncode, 0, fill.stderr.decode("utf-8", "replace"))
        data = json.loads(fill.stdout)
        self.assertEqual(data["engine"], "sayhand-dry-run")
        self.assertTrue(data["image"].startswith("data:image/jpeg;base64,"))
        jpeg = base64.b64decode(data["image"].split(",", 1)[1], validate=True)
        self.assertTrue(jpeg.startswith(b"\xff\xd8"))
        self.assertEqual(data["events"], [["unicode", None, None, "left", "SONA-2048"]])

        verify = self.run_worker("verify", "SONA-2048", "171", "152")
        self.assertEqual(verify.returncode, 0, verify.stderr.decode("utf-8", "replace"))
        vdata = json.loads(verify.stdout)
        self.assertEqual(
            vdata["events"],
            [[kind, 171.5, 152.5, "left", None] for kind in ("mouse_move", "mouse_down", "mouse_up")],
        )

    def test_rejects_invalid_actions_code_injection_and_oob_coords(self):
        cases = (
            ("shell", "SONA-2048", "10", "10"),
            ("key", "SONA-2048", "10", "10"),
            ("fill", 'SONA-2048"\nclick 1 1', "10", "10"),
            ("fill", "SONA-123", "10", "10"),
            ("fill", "EVIL-9999", "10", "10"),
            ("verify", "SONA-2048", "-1", "10"),
            ("verify", "SONA-2048", "342", "10"),
            ("verify", "SONA-2048", "10", "-1"),
            ("verify", "SONA-2048", "10", "202"),
        )
        for args in cases:
            with self.subTest(args=args):
                res = self.run_worker(*args)
                self.assertNotEqual(res.returncode, 0)
                self.assertEqual(res.stdout.strip(), b"")

    def test_rejects_non_png_and_oversized_images(self):
        oversized_w = make_png(1025, 100)
        oversized_h = make_png(100, 769)
        for label, payload in (("garbage", b"not-a-png"),
                               ("jpeg_header", b"\xff\xd8\xff\xe0fake"),
                               ("too_wide", oversized_w),
                               ("too_tall", oversized_h)):
            with self.subTest(case=label):
                res = self.run_worker("fill", "SONA-2048", "10", "10", stdin_bytes=payload)
                self.assertNotEqual(res.returncode, 0)
                self.assertEqual(res.stdout.strip(), b"")


if __name__ == "__main__":
    unittest.main()
