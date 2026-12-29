"""Real Qt windows, synthetic input directed only to these widgets, fake stdio server."""
import runpy
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest

ROOT = Path(__file__).resolve().parents[1]
ui = runpy.run_path(str(ROOT / "ui/feedback.py"))
qt = QApplication.instance() or QApplication([])
qt.setQuitOnLastWindowClosed(False)


def wait_for(check, seconds=6):
    until = time.monotonic() + seconds
    while not check():
        if time.monotonic() > until:
            raise AssertionError("Timed out waiting for local test window")
        QTest.qWait(15)


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.panel = ui["CodexPanel"]()
        self.panel.setAttribute(Qt.WA_ShowWithoutActivating)
        self.box = self.panel.box
        self.session = self.panel.session
        self.events = []
        self.session.feedback.connect(lambda kind, text: self.events.append((kind, text)))
        self.panel.show()
        self.addCleanup(self.panel.shutdown)
        QTest.qWait(40)

    def start(self):
        cmd = (sys.executable, ["-B", "-u", str(ROOT / "tests/fake_server.py")])
        with patch.dict(self.session.start.__globals__, installed_server=lambda: cmd):
            self.panel.start.click()
        wait_for(lambda: self.session.state == "ready")

    def send(self, text):
        self.panel.input.setPlainText(text)
        self.panel.send.click()

    @unittest.skipIf(qt.platformName() == "offscreen", "native focus requires a desktop")
    def test_native_window_focus(self):
        self.box.present("start", "本地测试")
        QTest.qWait(80)
        self.assertFalse(self.box.isActiveWindow())

    def test_local_window(self):
        if qt.platformName() == "offscreen":
            self.panel.move(5, 5)
        b = self.box
        b.present("start", "Sona 正在处理…")
        QTest.qWait(80)
        self.assertTrue(b.isVisible())
        self.assertTrue(b.testAttribute(Qt.WA_ShowWithoutActivating))
        self.assertTrue(b.windowFlags() & Qt.WindowDoesNotAcceptFocus)
        self.assertTrue(b.screen().availableGeometry().contains(b.frameGeometry()))
        self.assertFalse(self.panel.frameGeometry().intersects(b.frameGeometry()))
        pos = b.pos()
        b.present("stream", "这是一条本地测试反馈。")
        self.assertEqual(b.body.toPlainText(), "这是一条本地测试反馈。")
        self.assertEqual(pos, b.pos())
        QTest.mousePress(b, Qt.LeftButton, pos=QPoint(22, 17))
        QTest.mouseMove(b, QPoint(-36, -30))
        QTest.mouseRelease(b, Qt.LeftButton, pos=QPoint(22, 17))
        self.assertNotEqual(pos, b.pos())
        self.assertTrue(b.screen().availableGeometry().contains(b.frameGeometry()))
        pos = b.pos()
        b.present("done", "<b>纯文本</b>" * 120)
        self.assertTrue(b.body.toPlainText().startswith("<b>"))
        self.assertEqual(pos, b.pos())
        QTest.mouseClick(b.cross, Qt.LeftButton)
        b.present("done", "更新")
        self.assertFalse(b.isVisible())
        b.reopen()
        self.assertEqual(b.body.toPlainText(), "更新")
        self.assertTrue(b.isVisible())

    def test_bounds(self):
        area = QRect(-1200, -300, 1200, 800)
        place = ui["placement"]
        size = QSize(406, 132)
        first = place(area, size)
        self.assertFalse(place(area, size, [first]).intersects(first))
        for p in [QPoint(-1900, -500), QPoint(900, 600)]:
            self.assertTrue(area.contains(place(area, size, anchor=p)))

    def test_stream_and_second_turn(self):
        self.start()
        self.send("hello")
        wait_for(lambda: self.session.state == "ready")
        self.assertEqual([t for k,t in self.events if k == "stream"], ["第一", "第一段"])
        self.assertEqual(self.box.body.toPlainText(), "最终文字")
        self.send("fail")
        wait_for(lambda: self.events[-1][0] == "error")
        self.assertIn("test failure", self.box.body.toPlainText())
        self.panel.end.click()
        wait_for(lambda: self.session.state == "off")
        self.assertFalse(self.box.isVisible())

    def test_interrupt_before_id(self):
        self.start()
        self.send("hold")
        self.panel.cancel.click()
        self.assertEqual(self.session.state, "interrupting")
        wait_for(lambda: self.events[-1][0] == "cancelled")
        self.assertEqual(self.session.state, "ready")

    def test_hide_then_interrupt(self):
        self.start()
        self.send("hold")
        wait_for(lambda: self.session.state == "running")
        self.box.cross.click()
        self.assertFalse(self.session.submit("duplicate"))
        self.panel.cancel.click()
        wait_for(lambda: self.events[-1][0] == "cancelled")
        self.assertFalse(self.box.isVisible())
        self.panel.reveal.click()
        self.assertIn("已确认中断", self.box.body.toPlainText())

    def test_protocol_errors(self):
        for prompt in ("reject", "bad", "crash"):
            self.start()
            self.send(prompt)
            wait_for(lambda: self.session.state == "off")
            self.assertEqual(self.events[-1][0], "error")

    def test_timeout(self):
        self.start()
        self.send("hold")
        wait_for(lambda: self.session.state == "running")
        self.session._timeout()
        self.assertEqual(self.session.state, "interrupting")
        wait_for(lambda: self.events[-1][0] == "cancelled")
        self.assertIn("超时", self.events[-1][1])
        self.assertEqual(self.panel.input.toPlainText(), "hold")
        self.assertEqual(self.session.state, "ready")

    def test_thread_close_while_idle(self):
        self.start()
        self.panel.input.setPlainText("draft")
        self.session.receive({"method": "thread/closed", "params": {"threadId": "other"}})
        self.assertEqual(self.session.state, "ready")
        self.session.receive({"method": "thread/closed", "params": {"threadId": "t"}})
        wait_for(lambda: self.session.state == "off")
        self.assertIn("无可继续", self.panel.output.toPlainText())
        self.assertEqual(self.panel.input.toPlainText(), "draft")

    def test_missing_executable_keeps_draft(self):
        self.panel.input.setPlainText("draft")
        with patch.dict(self.session.start.__globals__, installed_server=lambda: (
                str(ROOT / "tests/missing-server.exe"), [])):
            self.panel.start.click()
        wait_for(lambda: self.session.state == "off")
        self.assertIn("启动失败", self.panel.output.toPlainText())
        self.assertEqual(self.panel.input.toPlainText(), "draft")
        self.assertTrue(self.panel.start.isEnabled())

    def test_reject_unsafe_policy(self):
        self.session.pending[7] = "thread/start"
        self.session.receive({"id": 7, "result": {"sandbox": {"type": "workspaceWrite"}}})
        self.assertIn("只读", self.session.failure)
        self.assertFalse(self.session.submit("no"))

    def test_reject_unexpected_mcp_tools(self):
        cmd = (sys.executable, ["-B", "-u", str(ROOT / "tests/fake_server.py"), "tools"])
        with patch.dict(self.session.start.__globals__, installed_server=lambda: cmd):
            self.panel.start.click()
        wait_for(lambda: self.session.state == "off")
        self.assertFalse(self.session.tools_checked)
        self.assertIn("MCP", self.events[-1][1])
        self.assertFalse(self.session.propose_trial("data:image/jpeg;base64,/9j/"))

    def test_lock_servers_disables_configured_entries(self):
        lock = self.session.start.__globals__["lock_servers"]
        args = ["app-server", "--listen", "stdio://", "--disable", "apps"]
        payload = b'[{"name":"beta"},{"name":"alpha-1"}]'
        with patch("subprocess.check_output", return_value=payload):
            names = lock("codex.exe", args)
        self.assertEqual(names, {"alpha-1", "beta"})
        self.assertEqual(args[-4:], ["-c", "mcp_servers.alpha-1.enabled=false",
                                     "-c", "mcp_servers.beta.enabled=false"])
        for bad in (b'{"not":"list"}', b'[{"name":"bad.name"}]', b'[{"name":""}]'):
            with patch("subprocess.check_output", return_value=bad):
                with self.assertRaises(RuntimeError):
                    lock("codex.exe", ["app-server", "--listen", "stdio://"])

    def test_mcp_status_rejects_cursor_and_malformed_entries(self):
        for payload in ({"data": [], "nextCursor": "more"}, {"data": ["not-a-dict"]}):
            with self.subTest(payload=payload):
                self.session.failure = ""
                self.session.tools_checked = False
                self.session.pending[9] = "mcpServerStatus/list"
                self.session.receive({"id": 9, "result": payload})
                self.assertIn("MCP", self.session.failure)
                self.assertFalse(self.session.tools_checked)
        self.session.pending[10] = "mcpServerStatus/list"
        with self.assertRaises(ValueError):
            self.session.receive({"id": 10, "result": []})

    def test_multiturn_interrupt_and_new_session(self):
        self.start()
        self.send("save melon")
        wait_for(lambda: self.events[-1][0] == "done")
        self.send("hold")
        wait_for(lambda: self.session.state == "running")
        self.panel.cancel.click()
        wait_for(lambda: self.events[-1][0] == "cancelled")
        self.assertEqual(self.panel.input.toPlainText(), "hold")
        self.send("recall")
        wait_for(lambda: self.events[-1][0] == "done")
        self.assertEqual(self.events[-1][1], "melon")
        self.panel.end.click()
        wait_for(lambda: self.session.state == "off")
        self.assertIsNone(self.session.thread_id)
        self.start()
        self.send("recall")
        wait_for(lambda: self.events[-1][0] == "done")
        self.assertEqual(self.events[-1][1], "empty")

    def test_retry_is_explicit_once(self):
        self.start()
        self.send("retry")
        wait_for(lambda: self.events[-1][0] == "error")
        self.assertEqual(self.panel.input.toPlainText(), "retry")
        self.assertEqual(self.panel.send.text(), "重新发送")
        self.assertIn("原会话", self.events[-1][1])
        QTest.qWait(60)
        self.assertEqual(self.session.serial, 4)
        self.panel.send.click()
        self.panel.send.click()
        wait_for(lambda: self.events[-1][0] == "done")
        self.assertEqual(self.events[-1][1], "2")
        self.assertEqual(self.session.serial, 5)

    def test_disconnect_keep_both_drafts(self):
        self.start()
        self.send("drop")
        wait_for(lambda: self.session.state == "running")
        self.panel.input.setPlainText("new draft")
        self.session.proc.kill()  # Only the fake local peer.
        wait_for(lambda: self.session.state == "off")
        self.assertIn("结果未知", self.events[-1][1])
        self.assertEqual(self.panel.input.toPlainText(), "new draft")
        self.panel.swap.click()
        self.assertEqual(self.panel.input.toPlainText(), "drop")
        self.start()
        self.assertEqual(self.events[-1][0], "ready")
        self.assertEqual(self.panel.input.toPlainText(), "drop")
        self.panel.swap.click()
        self.assertEqual(self.panel.input.toPlainText(), "new draft")

    def test_submission_timeout(self):
        self.start()
        self.send("no-ack")
        self.session._timeout()
        wait_for(lambda: self.session.state == "off")
        self.assertIn("提交确认超时", self.events[-1][1])
        self.assertEqual(self.panel.input.toPlainText(), "no-ack")
        self.assertFalse(self.panel.send.isEnabled())

    def test_no_interrupt_confirmation(self):
        self.start()
        self.send("ignore-interrupt")
        wait_for(lambda: self.session.state == "running")
        self.panel.cancel.click()
        wait_for(lambda: not self.session.pending)
        self.assertEqual(self.session.state, "interrupting")
        self.session._timeout()
        wait_for(lambda: self.session.state == "off")
        self.assertIn("中断确认超时", self.events[-1][1])
        self.assertNotIn("cancelled", [k for k, _ in self.events])

    def test_completion_beats_interrupt(self):
        self.start()
        self.send("race")
        self.panel.cancel.click()
        wait_for(lambda: self.session.state == "ready")
        self.assertEqual(self.events[-1], ("done", "finished first"))

    def test_early_events_and_stale_turn(self):
        self.start()
        self.send("early")
        wait_for(lambda: self.session.state == "ready")
        self.assertIn(("stream", "early"), self.events)
        self.assertEqual(self.events[-1], ("done", "最终文字"))

    def test_no_success_from_partial(self):
        self.start()
        self.send("partial")
        wait_for(lambda: self.events[-1][0] == "error")
        self.assertIn("最终文字", self.events[-1][1])
        self.assertEqual(self.panel.input.toPlainText(), "partial")

    def test_stop_during_reply(self):
        self.start()
        self.send("hold")
        wait_for(lambda: self.session.state == "running")
        self.panel.end.click()
        wait_for(lambda: self.session.state == "off")
        self.assertIn("未确认中断", self.events[-1][1])
        self.assertEqual(self.panel.input.toPlainText(), "hold")

    def test_launch_timeout_and_late_id(self):
        self.panel.input.setPlainText("keep")
        cmd = (sys.executable, ["-B", "-u", "-c", "import sys; sys.stdin.read()"])
        with patch.dict(self.session.start.__globals__, installed_server=lambda: cmd):
            self.panel.start.click()
        self.session._timeout()
        wait_for(lambda: self.session.state == "off")
        self.assertIn("启动超时", self.events[-1][1])
        self.assertEqual(self.panel.input.toPlainText(), "keep")
        self.start()
        self.session.receive({"id": 1, "result": {}})
        self.assertEqual(self.session.state, "ready")

    def wav_click(self):
        voice = self.panel.voice
        with patch.object(voice, "start", side_effect=lambda start=voice.start:
                          start(ROOT / "tests/voice-sample.wav")):
            self.panel.record.click()

    def test_local_asr_confirm_stream(self):
        self.start()
        p = self.panel
        partial = []
        p.voice.progress.connect(partial.append)
        self.wav_click()
        self.assertTrue(p.input.isReadOnly())
        self.assertFalse(p.send.isEnabled())
        wait_for(lambda: not p.voice.proc, 40)
        self.assertGreater(len(partial), 1)
        self.assertEqual(p.input.toPlainText(), "请介绍一下北京的天气")
        self.assertEqual(self.events[-1][0], "ready")
        self.assertIn("待确认", self.box.label.text())
        p.input.insertPlainText("谢谢")
        expected = p.input.toPlainText()
        p.send.click()
        wait_for(lambda: self.events[-1][0] == "done")
        self.assertEqual(self.box.body.toPlainText(), "测试回显：" + expected)
        self.assertTrue(self.box.isVisible())
        self.assertIn("stream", [e[0] for e in self.events])

    def test_local_draft_then_interrupt(self):
        p = self.panel
        p.input.setPlainText("hold")
        self.wav_click()
        wait_for(lambda: not p.voice.proc, 40)
        self.assertEqual(p.input.toPlainText(), "hold\n请介绍一下北京的天气")
        self.assertFalse(p.send.isEnabled())
        self.start()
        p.send.click()
        wait_for(lambda: self.session.state == "running")
        self.assertFalse(p.record.isEnabled())
        p.cancel.click()
        wait_for(lambda: self.events[-1][0] == "cancelled")
        self.assertIn("已确认中断", self.box.body.toPlainText())

    def test_cancel_recording_preserves_draft(self):
        self.start()
        self.panel.input.setPlainText("保留")
        self.wav_click()
        self.panel.submit()
        self.panel.interrupt()
        wait_for(lambda: not self.panel.voice.proc)
        self.assertEqual(self.panel.input.toPlainText(), "保留")
        self.assertIn("取消", self.panel.hint.text())
        self.assertEqual(self.events[-1][0], "ready")

    def test_close_discards_late_voice(self):
        self.wav_click()
        self.panel.close()
        wait_for(lambda: not self.panel.voice.proc)
        self.panel.voice.finished.emit("迟到的转写", "")
        self.assertFalse(self.box.isVisible())
        self.assertEqual(self.panel.input.toPlainText(), "")

    def test_missing_voice_runtime(self):
        with patch.dict("os.environ", SONADESK_RUNTIME=str(ROOT / "no-such-runtime")):
            self.wav_click()
        self.assertIn("SONADESK_RUNTIME", self.panel.hint.text())
        self.assertFalse(self.panel.input.isReadOnly())

    def test_in_memory_multiturn_history_and_new_session_reset(self):
        self.start()
        self.send("save melon")
        wait_for(lambda: self.events[-1][0] == "done")
        self.send("hold")
        wait_for(lambda: self.session.state == "running")
        self.panel.cancel.click()
        wait_for(lambda: self.events[-1][0] == "cancelled")
        self.send("recall")
        wait_for(lambda: self.events[-1][0] == "done")
        transcript = self.panel.output.toPlainText()
        for expected in ("你\nsave melon", "Codex\n最终文字", "你\nhold", "已中断", "你\nrecall", "Codex\nmelon"):
            self.assertIn(expected, transcript)
        self.assertEqual(self.box.body.toPlainText(), "melon")
        self.panel.end.click()
        wait_for(lambda: self.session.state == "off")
        self.assertIn("melon", self.panel.output.toPlainText())
        self.start()
        self.assertNotIn("melon", self.panel.output.toPlainText())

    def test_ctrl_enter_shortcut_submits_and_plain_newline_does_not(self):
        self.start()
        self.panel.input.setPlainText("第一行\n第二行")
        self.assertEqual(self.session.state, "ready")
        self.panel.send_shortcuts[0].activated.emit()
        wait_for(lambda: self.events[-1][0] == "done")
        self.assertIn("第一行\n第二行", self.panel.output.toPlainText())
        self.assertEqual(self.panel.input.toPlainText(), "")

    def test_placement_avoids_multiple_windows_and_clamps_small_area(self):
        place = ui["placement"]
        area = QRect(0, 0, 1000, 700)
        size = QSize(406, 132)
        br = place(area, size)
        bl = place(area, size, [br])
        tr = place(area, size, [br, bl])
        for rect in (br, bl):
            self.assertFalse(tr.intersects(rect))
        tiny = QRect(10, 20, 200, 80)
        clamped = place(tiny, size, anchor=QPoint(500, 500))
        self.assertEqual(clamped, tiny)

    def test_voice_timeout_and_worker_anomalies_preserve_draft(self):
        from PySide6.QtCore import QProcess
        p = self.panel
        p.input.setPlainText("原草稿")
        # 1) 35s timeout callback discards utterance and preserves draft.
        self.wav_click()
        p.voice.limit.timeout.emit()
        wait_for(lambda: not p.voice.proc)
        self.assertEqual(p.input.toPlainText(), "原草稿")
        self.assertIn("超时", p.hint.text())
        self.assertIn("未提交", self.box.label.text())
        # 2) Isolated dummy worker anomalies (malformed JSON, non-zero exit, silent exit) never touch mic.
        cases = (
            ("print('not-json', flush=True)", "数据异常"),
            ("import sys; sys.exit(2)", "意外退出"),
            ("print('[\"mic\", \"\"]', flush=True)", "没有识别到完整语句"),
        )
        for script, expected in cases:
            with self.subTest(expected=expected):
                v = p.voice
                v.text = v.error = ""
                proc = v.proc = QProcess(v)
                proc.setStandardErrorFile(QProcess.nullDevice())
                proc.started.connect(v._started)
                proc.readyReadStandardOutput.connect(v._read)
                proc.finished.connect(v._finish)
                proc.errorOccurred.connect(v._process_error)
                p.controls()
                proc.start(sys.executable, ["-B", "-u", "-c", script])
                wait_for(lambda: not v.proc)
                self.assertEqual(p.input.toPlainText(), "原草稿")
                self.assertIn(expected, p.hint.text())

    def test_check_setup_preflight_branches(self):
        import io
        import json
        from contextlib import redirect_stdout
        mod = runpy.run_path(str(ROOT / "ui/check_setup.py"))
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = mod["check"](manifest=True)
        self.assertEqual(code, 0)
        self.assertIn("只核对文件与模块", buf.getvalue())
        self.assertIn("原型模块语法检查通过", buf.getvalue())
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = mod["check"](as_json=True)
        self.assertEqual(code, 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["syntax_errors"], [])
        self.assertTrue(payload["ready_standalone"])
        # Missing Codex returns non-zero without starting any server.
        real_run = runpy.run_path
        def fake_run(path, *args, **kwargs):
            data = real_run(path, *args, **kwargs)
            if Path(path).name == "codex_session.py":
                data["installed_server"] = lambda: (_ for _ in ()).throw(RuntimeError("no codex"))
            if Path(path).name == "dictation.py":
                data["runtime_dir"] = lambda: ROOT / "missing-runtime"
            if Path(path).name == "sayhand_engine.py":
                data["sayhand_executable"] = lambda _ws=None: None
                data["sayhand_source_dir"] = lambda _ws=None: None
            return data
        buf = io.StringIO()
        with patch.object(mod["runpy"], "run_path", side_effect=fake_run), redirect_stdout(buf):
            code = mod["check"](manifest=True)
        self.assertEqual(code, 1)
        out = buf.getvalue()
        self.assertIn("无法启动文字会话", out)
        self.assertIn("缺少 Sona 执行内核", out)
        self.assertIn("可选语音组件缺失", out)
        self.assertIn("未完整", out)

    def test_copy_last_reply_and_clean_idle_close_hint(self):
        from PySide6.QtGui import QGuiApplication
        self.assertFalse(self.panel.copy_reply.isEnabled())
        self.start()
        self.send("hello")
        wait_for(lambda: self.events[-1][0] == "done")
        self.assertTrue(self.panel.copy_reply.isEnabled())
        copied = []
        fake_clip = type("Clip", (), {"setText": lambda _, s: copied.append(s)})()
        with patch.object(QGuiApplication, "clipboard", return_value=fake_clip):
            self.panel.copy_reply.click()
        self.assertEqual(copied, ["最终文字"])
        self.assertIn("剪贴板", self.panel.hint.text())
        self.panel.end.click()
        wait_for(lambda: self.session.state == "off")
        self.assertIn("独立会话已结束", self.panel.hint.text())
        self.assertNotIn("录音已关闭", self.panel.hint.text())
        self.assertNotIn("未自动重发", self.panel.hint.text())
        self.start()
        self.assertFalse(self.panel.copy_reply.isEnabled())

    def test_elapsed_status_timer_tracks_active_turn_and_stops_on_ready(self):
        self.start()
        self.assertFalse(self.panel.elapsed_timer.isActive())
        self.send("hold")
        wait_for(lambda: self.session.state == "running")
        self.assertTrue(self.panel.elapsed_timer.isActive())
        self.panel.turn_started -= 5.2
        self.panel.update_status_text()
        self.assertIn("5s", self.panel.status.text())
        self.panel.cancel.click()
        wait_for(lambda: self.session.state == "ready")
        self.assertFalse(self.panel.elapsed_timer.isActive())
        self.assertNotIn("5s", self.panel.status.text())

    def test_oversized_single_line_fails_closed(self):
        self.start()
        self.session.buffer.extend(b"{" + (b"a" * 8_000_005) + b"}\n")
        with patch.object(self.session.proc, "readAllStandardOutput", return_value=b""):
            self.session._read()
        wait_for(lambda: self.session.state == "off")
        self.assertIn("通知过长", self.events[-1][1])

    def test_feedback_box_stop_and_copy_buttons_keep_no_focus(self):
        from PySide6.QtGui import QGuiApplication
        b = self.box
        for btn in (b.stop_btn, b.copy_btn, b.cross):
            self.assertEqual(btn.focusPolicy(), Qt.NoFocus)
        self.start()
        self.send("hold")
        wait_for(lambda: self.session.state == "running")
        self.assertFalse(b.stop_btn.isHidden())
        self.assertEqual(b.stop_btn.text(), "中断")
        self.assertTrue(b.copy_btn.isHidden())
        b.stop_btn.click()
        wait_for(lambda: self.session.state == "ready")
        self.assertTrue(b.stop_btn.isHidden())

        self.panel.input.setPlainText("保底草稿")
        self.wav_click()
        self.assertFalse(b.stop_btn.isHidden())
        self.assertEqual(b.stop_btn.text(), "取消")
        b.stop_btn.click()
        wait_for(lambda: not self.panel.voice.proc)
        self.assertEqual(self.panel.input.toPlainText(), "保底草稿")

        self.send("hello")
        wait_for(lambda: self.events[-1][0] == "done")
        self.assertTrue(b.stop_btn.isHidden())
        self.assertFalse(b.copy_btn.isHidden())
        copied = []
        fake_clip = type("Clip", (), {"setText": lambda _, s: copied.append(s)})()
        with patch.object(QGuiApplication, "clipboard", return_value=fake_clip):
            b.copy_btn.click()
        self.assertEqual(copied, ["最终文字"])

    def test_session_diagnostics_is_desensitized(self):
        import json
        self.assertEqual(self.session.diagnostics()["state"], "off")
        self.assertFalse(self.session.diagnostics()["tools_checked"])
        self.start()
        self.send("SECRET_USER_PROMPT")
        wait_for(lambda: self.events[-1][0] == "done")
        diag = self.session.diagnostics()
        dumped = json.dumps(diag, ensure_ascii=False)
        self.assertEqual(diag["state"], "ready")
        self.assertTrue(diag["tools_checked"])
        self.assertTrue(diag["has_thread"])
        self.assertFalse(diag["has_active_turn"])
        self.assertNotIn("SECRET_USER_PROMPT", dumped)
        self.assertNotIn("最终文字", dumped)

    def test_panel_status_summary_is_desensitized(self):
        import json
        self.panel.input.setPlainText("SECRET_DRAFT_LINE")
        self.start()
        self.send("SECRET_TURN_PROMPT")
        wait_for(lambda: self.events[-1][0] == "done")
        summary = self.panel.status_summary()
        dumped = json.dumps(summary, ensure_ascii=False)
        self.assertEqual(summary["source"], "Codex")
        self.assertEqual(summary["state"], "ready")
        self.assertFalse(summary["recording"])
        self.assertFalse(summary["trial_open"])
        self.assertTrue(summary["has_reply"])
        self.assertGreaterEqual(summary["history_entries"], 2)
        self.assertTrue(summary["capabilities"]["vision_trial"])
        self.assertNotIn("SECRET_DRAFT_LINE", dumped)
        self.assertNotIn("SECRET_TURN_PROMPT", dumped)
        self.assertNotIn("最终文字", dumped)


if __name__ == "__main__":
    unittest.main()

