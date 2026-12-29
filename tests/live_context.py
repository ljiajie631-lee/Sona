"""Opt-in, read-only live check. Up to four short prompts, no UI or private inputs."""
from pathlib import Path
import runpy
import secrets
import time
from PySide6.QtCore import QCoreApplication, QEventLoop
from PySide6.QtTest import QTest


def main():
    app = QCoreApplication([])
    module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "ui/codex_session.py"))
    session = module["Session"]()
    events = []
    session.feedback.connect(lambda phase, text: events.append((phase, text)))

    def wait(check, seconds=55):
        deadline = time.monotonic() + seconds
        while not check():
            if events and events[-1][0] == "error":
                raise RuntimeError("Codex failed (details omitted for privacy)")
            if time.monotonic() >= deadline:
                raise TimeoutError(session.state)
            QTest.qWait(20)

    try:
        session.start()
        wait(lambda: session.state == "ready")
        thread = session.thread_id
        marker = "LIME" + secrets.token_hex(3).upper()
        for index, prompt in enumerate((
            f"Remember code {marker} for this conversation. Reply only OK. No tools.",
            "Reply only with the code I asked you to remember. No tools.",
            "Count from 1 to 20 in words. No tools.",
            "What code did I give in the first message? Reply only with that code. No tools."
        )):
            events.clear()
            if not session.submit(prompt):
                raise RuntimeError("submission refused")
            if index == 2:
                session.interrupt()
            wait(lambda: session.state in ("ready", "off"))
            phase, text = events[-1]
            passed = (session.thread_id == thread and
                      (phase == "cancelled" if index == 2 else
                       phase == "done" and text.strip() == ("OK" if index == 0 else marker)))
            print(index + 1, phase, "stream", sum(k == "stream" for k, _ in events),
                  "same thread", session.thread_id == thread, "pass", passed, flush=True)
            if not passed:
                raise RuntimeError("unexpected live result")
    finally:
        session.stop()
        if session.proc and not session.proc.waitForFinished(5000) and session.proc:
            session.proc.kill()
            session.proc.waitForFinished(2000)
        print("stopped", session.state == "off")


if __name__ == "__main__":
    main()
