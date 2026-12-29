"""Exercise the SonaEngine adapter and Qt Desk event handler without launching apps."""
import io
import os
import queue
import runpy
import subprocess
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1] / "ui"
load = runpy.run_path


def load_ui(path):
    # The UI workspace omits the portable voice and routing modules.
    if Path(path).name == "voice.py":
        return {"listen": None, "warmup": None}
    if Path(path).name == "routes.py":
        return {}
    return load(path)


with patch.object(os, "chdir"), patch.object(runpy, "run_path", load_ui):
    app = load(str(ROOT / "app.py"))


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        d = self.desk = MagicMock()
        d.q = queue.Queue()
        d.busy, d.mic, d.ready = True, None, True
        d.answer = d.pending_reply = ""
        d.last_query = "sample"
        d.profiles = []
        d.target.currentIndex.return_value = 1
        d.service.currentIndex.return_value = 0
        e = self.engine = d.engine = app["Engine"].__new__(app["Engine"])
        e.provider = "chatgpt"
        e.workspace = ROOT.parent
        e.timeout = 140
        e.closed = False
        e.client = None
        e.brain = None
        e.exe = ROOT.parent / "sayhand_bin" / "sayhand.exe"
        e.config_path = ROOT.parent / "sayhand_bin" / "settings.toml"
        e.cancel = threading.Event()
        e.post = lambda k, v: d.q.put((e, k, v))
        c = self.client = MagicMock()
        c.returncode = 0
        c.poll.return_value = None
        c.stdin = io.StringIO()
        c.stdout = None
        c.communicate.return_value = ("● 已开始，按住 F8\n→ 回复：proposed\n✓ 完成\n", None)
        e.spawn = MagicMock(return_value=c)

    def drain_plans(self):
        # Forward any plan/error/stopping messages emitted before finish.
        kept = []
        while not self.desk.q.empty():
            item = self.desk.q.get()
            if item[1] == "finish":
                kept.append(item)
            else:
                self.desk.q.put(item)
                break
        if not kept:
            return
        for item in kept:
            self.desk.q.put(item)

    def finish(self, expected):
        self.engine.request("dummy", "sample", True)
        d = self.desk
        events = []
        while not d.q.empty():
            events.append(d.q.get())
        finishes = [ev for ev in events if ev[1] == "finish"]
        self.assertEqual(len(finishes), 1)
        outcome = finishes[0][2]
        self.assertEqual(outcome[0], expected)
        for ev in events:
            d.q.put(ev)
        app["Desk"].poll(d)
        self.assertFalse(d.busy)
        self.assertIsNone(self.engine.client)
        self.assertLessEqual(self.engine.spawn.call_count, 1)
        d.reply.setText.assert_called_with(d.answer[:140])
        if expected != "success":
            self.engine.post("plan", 'done "late"')
            app["Desk"].poll(d)
            self.assertEqual(d.answer, outcome[1])
            d.say.assert_called_with(d.answer[:46])
            d.log.appendPlainText.assert_called_with(d.answer)

    def test_verified_success(self):
        self.finish("success")
        self.desk.island.show_reply.assert_called_once_with("proposed", "sample")

    def test_streaming_stdout_sends_stdin_and_finishes(self):
        sent_lines = []

        class FakeStdin:
            def write(self, data):
                sent_lines.append(data)

            def flush(self):
                pass

        self.client.stdin = FakeStdin()
        self.client.stdout = iter([
            "● 已开始，仅支持文字输入\n",
            "◆ 打开记事本\n",
            "→ 点击 开始\n",
            "→ 回复：已打开记事本\n",
            "✓ 完成\n",
        ])
        self.finish("success")
        self.assertEqual(sent_lines, ["sample\n"])
        self.desk.island.show_reply.assert_called_once_with("已打开记事本", "sample")

    def test_partial_failure(self):
        self.client.communicate.return_value = ("→ 点击 确定（失败）\n", None)
        self.finish("failed")
        self.assertIn("失败", self.desk.answer)

    def test_spawn_failure(self):
        self.engine.spawn.side_effect = OSError("missing")
        self.finish("failed")
        self.assertIn("missing", self.desk.answer)

    def test_cancel_before_start(self):
        self.engine.stop()
        self.finish("cancelled")
        self.engine.spawn.assert_not_called()

    def test_stop_during_execution(self):
        def interrupt(input=None, timeout=None):
            self.engine.stop()
            return "✓ 完成\n", None

        self.client.communicate.side_effect = interrupt
        self.finish("cancelled")
        self.client.terminate.assert_called_once()

    def test_timeout(self):
        self.client.communicate.side_effect = subprocess.TimeoutExpired("sayhand", 140)
        self.finish("timeout")
        self.client.terminate.assert_called_once()
        self.client.wait.assert_called_once_with(timeout=3)
        self.assertIn("已退出", self.desk.answer)

    def test_timeout_without_confirmed_exit(self):
        self.client.communicate.side_effect = subprocess.TimeoutExpired("sayhand", 140)

        def wait(timeout=None):
            if timeout is not None:
                raise subprocess.TimeoutExpired("sayhand", timeout)
            app["Desk"].poll(self.desk)
            self.assertTrue(self.desk.busy)
            self.assertIs(self.engine.client, self.client)
            self.assertIn("尚未确认", self.desk.reply.setText.call_args.args[0])
            self.engine.stop()
            return 1

        self.client.wait.side_effect = wait
        self.finish("timeout")
        self.assertEqual(self.client.terminate.call_count, 2)

    def test_termination_denied(self):
        self.client.terminate.side_effect = OSError("denied")

        def interrupt(input=None, timeout=None):
            self.engine.stop()
            app["Desk"].poll(self.desk)
            self.assertTrue(self.desk.busy)
            self.assertIn("停止请求失败", self.desk.reply.setText.call_args.args[0])
            return "", None

        self.client.communicate.side_effect = interrupt
        self.finish("cancelled")


if __name__ == "__main__":
    unittest.main()
