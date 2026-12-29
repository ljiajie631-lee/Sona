"""Opt-in live test. Sends one fixed, non-private prompt to the signed-in Codex."""
import runpy
import time
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest

root = Path(__file__).resolve().parents[1]
ui = runpy.run_path(str(root / "ui/feedback.py"))
app = QApplication([])
panel = ui["CodexPanel"]()
panel.setAttribute(Qt.WA_ShowWithoutActivating)
events = []


def observe(phase, text):
    events.append(phase)
    print(phase, text[:120] if phase in ("error", "done") else "", flush=True)


def wait_for(check, seconds=45):
    end = time.monotonic() + seconds
    while not check():
        if "error" in events or time.monotonic() > end:
            raise RuntimeError("Real Codex validation failed")
        QTest.qWait(25)


panel.session.feedback.connect(observe)
try:
    panel.show()
    panel.start.click()
    wait_for(lambda: panel.send.isEnabled() or panel.session.state == "ready")
    panel.input.setPlainText("Reply only with SONA_OK. No tools.")
    panel.send.click()
    wait_for(lambda: "done" in events, 90)
    QTest.qWait(120)
    box = panel.box
    assert "stream" in events and box.isVisible()
    assert box.body.toPlainText().strip() == "SONA_OK"
    assert box.screen().availableGeometry().contains(box.frameGeometry())
    assert not box.frameGeometry().intersects(panel.frameGeometry())
    assert not box.isActiveWindow()
    print("box", box.geometry(), "visible, within work area, unfocused")
    box.grab().save(str(root / "docs/feedback-codex.png"))
    box.cross.click()
    assert not box.isVisible() and panel.session.state == "ready"
    panel.end.click()
    wait_for(lambda: "closed" in events, 10)
    assert panel.session.proc is None
finally:
    panel.shutdown()
