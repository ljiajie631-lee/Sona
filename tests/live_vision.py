"""Opt-in visual test. Render first, visually inspect, then allow one exact JPEG per run."""
import argparse
import base64
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import runpy
import time
from unittest.mock import patch
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest

ROOT = Path(__file__).resolve().parents[1]


def wait_until(check, seconds=30):
    end = time.monotonic() + seconds
    while not check():
        if time.monotonic() >= end:
            raise TimeoutError("No confirmed response. Not retrying.")
        QTest.qWait(15)


def build_report(case, digest, interrupt, observed, phase, model_point, field_matched, click_count,
                 readback_ok, note, status, verdict_reason=None):
    """Desensitized structured summary for opt-in synthetic vision runs only."""
    return {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "case": case,
        "jpeg_sha256": digest,
        "interrupt": bool(interrupt),
        "observed_items": list(observed),
        "phase": phase,
        "model_point": [model_point.x(), model_point.y()] if model_point is not None else None,
        "verdict_reason": verdict_reason,
        "field_matched": bool(field_matched),
        "click_count": int(click_count),
        "readback_ok": bool(readback_ok),
        "note_prefix": str(note)[:150],
        "status": status,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=("fill", "verify"))
    parser.add_argument("--approved-sha256", help="Opt into one real call after visually checking the JPEG")
    parser.add_argument("--interrupt", action="store_true")
    parser.add_argument("--report", help="Optional path to save a desensitized JSON run summary")
    args = parser.parse_args()
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    panel = runpy.run_path(str(ROOT / "ui/feedback.py"))["CodexPanel"]()
    panel.setAttribute(Qt.WA_DontShowOnScreen)
    panel.box.setAttribute(Qt.WA_DontShowOnScreen)
    s = panel.session
    observed = []
    original = s.receive

    def observe(obj):
        if isinstance(obj, dict) and obj.get("method") == "item/started":
            observed.append(obj["params"]["item"]["type"])
        original(obj)

    s.receive = observe
    report = None
    try:
        if args.approved_sha256:
            panel.start.click()
            wait_until(lambda: s.state in ("ready", "off"), 40)
            if s.state != "ready" or not s.tools_checked:
                raise RuntimeError("Server preflight refused: " + panel.output.toPlainText()[:140])
        # The fixture is created locally. No file or user-provided image can be sent.
        with patch("secrets.randbelow", return_value=5874):
            panel.trial_button.click()
        t = panel.trial
        sample = t.sample
        QTest.qWait(50)
        if not t.testAttribute(Qt.WA_DontShowOnScreen) or t.isActiveWindow():
            raise RuntimeError("Requires hidden target")
        if args.case == "verify":
            sample.field.setPlainText(sample.code)
        t.capture.click()
        wait_until(lambda: t.proc is None)
        if t.phase != "preview" or t.action != args.case:
            raise RuntimeError(t.note.text())
        jpeg = base64.b64decode(t.image.split(",", 1)[1], validate=True)
        digest = hashlib.sha256(jpeg).hexdigest()
        print(args.case, digest, sample.field.geometry(), sample.verify.geometry(), flush=True)
        if not args.approved_sha256:
            (ROOT / "docs" / ("vision-" + args.case + ".jpg")).write_bytes(jpeg)
            report = build_report(args.case, digest, args.interrupt, observed, t.phase, None,
                                  sample.field.toPlainText() == sample.code, sample.count,
                                  False, t.note.text(), "fixture_rendered")
            return
        if args.approved_sha256 != digest:
            raise RuntimeError("Image mismatch. Nothing submitted.")
        before = (sample.field.toPlainText(), sample.count)
        t.ask.click()
        if args.interrupt:
            t.stop.click()
        wait_until(lambda: t.phase not in ("planning", "cancelling"), 42)
        print("events", observed, "phase", t.phase, t.note.text()[:150], flush=True)
        if before != (sample.field.toPlainText(), sample.count):
            raise RuntimeError("Changed before confirmation")
        if args.interrupt:
            ok = t.phase == "idle" and "已确认中断" in t.note.text()
            report = build_report(args.case, digest, True, observed, t.phase, t.model_point,
                                  sample.field.toPlainText() == sample.code, sample.count,
                                  False, t.note.text(), "interrupted" if ok else "interrupt_unconfirmed")
            if not ok:
                raise RuntimeError("No confirmed interrupt")
            return
        if t.phase != "armed" or t.model_point is None:
            reason = t.last_verdict.reason_code if t.last_verdict is not None else None
            report = build_report(args.case, digest, False, observed, t.phase, t.model_point,
                                  sample.field.toPlainText() == sample.code, sample.count,
                                  False, t.note.text(), "rejected", verdict_reason=reason)
            raise RuntimeError("No validated plan. Nothing executed.")
        point = t.model_point
        reason = t.last_verdict.reason_code if t.last_verdict is not None else None
        if input("Confirm this one local step by typing " + args.case + ": ").strip() != args.case:
            t.cancel()
            report = build_report(args.case, digest, False, observed, t.phase, point,
                                  sample.field.toPlainText() == sample.code, sample.count,
                                  False, t.note.text(), "declined", verdict_reason=reason)
            return
        app.processEvents()
        t.apply.click()
        print(t.note.text(), "field", sample.field.toPlainText(), "clicks", sample.count, flush=True)
        readback_ok = (sample.field.toPlainText() == sample.code
                       and sample.count == int(args.case == "verify")
                       and "回读" in t.note.text())
        report = build_report(args.case, digest, False, observed, t.phase, point,
                              sample.field.toPlainText() == sample.code, sample.count,
                              readback_ok, t.note.text(), "verified" if readback_ok else "readback_failed",
                              verdict_reason=reason)
        if not readback_ok:
            raise RuntimeError("Readback not confirmed")
    finally:
        if args.report and report is not None:
            Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        panel.shutdown()


if __name__ == "__main__":
    main()
