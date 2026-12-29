"""Unit, warm-daemon reuse, and live-offline-check tests for ui/sayhand_engine.py."""
from pathlib import Path
import queue
import runpy
import tempfile
import unittest
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
mod = runpy.run_path(str(ROOT / "ui/sayhand_engine.py"))


class _StreamingFakeProc:
    def __init__(self, responses):
        self.responses = list(responses)
        self.sent = []
        self._out = queue.Queue()
        self._out.put("● 已开始，仅支持文字输入\n")
        self._closed = False
        self.returncode = None

        class _Stdin:
            def __init__(self, owner):
                self._owner = owner

            def write(self, data):
                text = data.strip()
                self._owner.sent.append(text)
                if text == "停":
                    self._owner._out.put("■ 已停止\n")
                elif self._owner.responses:
                    for line in self._owner.responses.pop(0):
                        self._owner._out.put(line + "\n")

            def flush(self):
                pass

        self.stdin = _Stdin(self)

    @property
    def stdout(self):
        while True:
            item = self._out.get()
            if item is None:
                return
            yield item

    def poll(self):
        return 0 if self._closed else None

    def terminate(self):
        self._closed = True
        self.returncode = 0
        self._out.put(None)

    def wait(self, timeout=None):
        return 0


class SonaEngineTests(unittest.TestCase):
    def test_workspace_has_sayhand_core_and_binary(self):
        exe = mod["sayhand_executable"](ROOT)
        src = mod["sayhand_source_dir"](ROOT)
        self.assertIsNotNone(exe)
        self.assertTrue(exe.is_file())
        self.assertIsNotNone(src)
        self.assertTrue((src / "Cargo.toml").is_file())
        self.assertTrue((ROOT / "notices" / "sayhand-LICENSE.txt").is_file())

    def test_provider_mapping_and_cli_args(self):
        self.assertEqual(mod["resolve_provider"]("chatgpt"), ("openai", "chatgpt"))
        self.assertEqual(mod["resolve_provider"]("codex"), ("openai", "chatgpt"))
        self.assertEqual(mod["resolve_provider"]("deepseek"), ("deepseek", "api_key"))
        self.assertEqual(mod["resolve_provider"]("dsh"), ("deepseek", "api_key"))
        self.assertEqual(mod["resolve_provider"]("custom"), ("custom", "api_key"))
        self.assertEqual(mod["resolve_provider"]("gemini"), ("custom", "api_key"))

        dry = mod["build_run_args"]("sayhand.exe", "settings.toml", "chatgpt", act=False)
        self.assertNotIn("--execute", dry)
        self.assertIn("--start", dry)
        live = mod["build_run_args"]("sayhand.exe", "settings.toml", "chatgpt", act=True)
        self.assertIn("--execute", live)

    def test_stdout_parser(self):
        cases = {
            "● 已开始，仅支持文字输入": ("session_ready", "● 已开始，仅支持文字输入"),
            "◆ 打开记事本": ("task", "打开记事本"),
            "→ 回复：已打开": ("reply", "已打开"),
            "→ 点击 按钮": ("step", "点击 按钮"),
            "→ 点击 按钮（失败）": ("step_failed", "点击 按钮（失败）"),
            "需要确认：清空回收站？": ("confirm", "清空回收站？"),
            "✓ 完成": ("done", ""),
            "■ 已停止": ("stopped", "■ 已停止"),
            "模型请求失败：HTTP 401": ("error", "模型请求失败：HTTP 401"),
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(mod["parse_sayhand_line"](raw), expected)

    def test_ensure_config_and_pref_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = mod["ensure_sayhand_config"](config_dir=tmp, workspace=ROOT)
            self.assertTrue(cfg.is_file())
            text = cfg.read_text(encoding="utf-8")
            self.assertIn('by = "none"', text)
            self.assertIn("always = false", text)
            self.assertIn("stop_button = false", text)
            self.assertTrue((Path(tmp) / "prompts" / "openai" / "system.md").is_file())
            updated = mod["update_sayhand_prefs"](
                {"mouse_speed": "slow", "response_speed": "normal", "precise": True, "ask_first": False},
                config_path=cfg,
                workspace=ROOT,
            )
            self.assertEqual(updated, {
                "mouse_speed": "slow",
                "response_speed": "normal",
                "precise": True,
                "ask_first": False,
            })

    def test_persistent_warm_worker_reuses_single_process_across_tasks(self):
        events = []
        engine = mod["SonaEngine"](
            lambda k, v: events.append((k, v)),
            "chatgpt",
            workspace=ROOT,
            act=True,
            warm=True,
        )
        fake = _StreamingFakeProc([
            ["◆ 第一步", "→ 回复：第一次完成", "✓ 完成"],
            ["◆ 第二步", "→ 回复：第二次完成", "✓ 完成"],
        ])
        engine.spawn = MagicMock(return_value=fake)
        try:
            engine.request("dummy", "打开记事本", True)
            engine.request("dummy", "输入你好", True)
            self.assertEqual(engine.spawn.call_count, 1)
            self.assertEqual(fake.sent, ["打开记事本", "输入你好"])
            finishes = [v for k, v in events if k == "finish"]
            self.assertEqual(finishes, [("success", "第一次完成"), ("success", "第二次完成")])
        finally:
            engine.close()

    def test_boot_runs_real_sayhand_offline_check(self):
        events = []
        engine = mod["SonaEngine"](
            lambda k, v: events.append((k, v)),
            "chatgpt",
            workspace=ROOT,
            warm=False,
        )
        with tempfile.TemporaryDirectory() as tmp:
            cfg = mod["ensure_sayhand_config"](config_dir=tmp, workspace=ROOT)
            engine.config_path = cfg
            orig = mod["ensure_sayhand_config"]
            try:
                engine.boot.__globals__["ensure_sayhand_config"] = lambda **kw: cfg
                engine.boot()
            finally:
                engine.boot.__globals__["ensure_sayhand_config"] = orig
        self.assertEqual(events, [("ready", "chatgpt")])

    def test_smart_note_classify_persistence(self):
        ui = runpy.run_path(str(ROOT / "ui/sayhand_ui.py"))
        classify = ui["classify_persistence"]

        persist, ms = classify("已帮你打开记事本。")
        self.assertFalse(persist)
        self.assertGreaterEqual(ms, 3600)
        self.assertLessEqual(ms, 6800)

        persist_long, ms_long = classify("这是一段比较详细的说明内容，包含完整的上下文与操作指引，因此需要持续保留在屏幕上供阅读，直到操作者主动把鼠标移到右上角点击关闭。")
        self.assertTrue(persist_long)
        self.assertEqual(ms_long, 0)

        persist_list, ms_list = classify("操作步骤：\n1. 打开设置\n2. 选择服务")
        self.assertTrue(persist_list)
        self.assertEqual(ms_list, 0)

    def test_smart_note_empty_space_placement_and_contrast_polarity(self):
        from PIL import Image, ImageDraw
        from PySide6.QtCore import QRect

        ui = runpy.run_path(str(ROOT / "ui/sayhand_ui.py"))
        analyze = ui["analyze_placement_and_theme"]
        sample_theme = ui["sample_region_theme"]
        screen_rect = QRect(0, 0, 1440, 860)

        # Case 1: Dark screen with dense white text-like lines on the LEFT half, blank on RIGHT half
        dark_img = Image.new("RGB", (1440, 860), (16, 18, 24))
        draw = ImageDraw.Draw(dark_img)
        for y in range(40, 820, 14):
            for x in range(30, 700, 16):
                draw.rectangle((x, y, x + 9, y + 6), fill=(235, 238, 245))
        pos_d, theme_d, luma_d = analyze(dark_img, screen_rect, 340, 160)
        self.assertEqual(theme_d, "light")  # dark background -> white card, black text
        self.assertLess(luma_d, 80.0)
        self.assertGreaterEqual(pos_d.x(), 680)  # placed on blank right half!

        # Case 2: Light screen with dense dark text-like lines on the RIGHT half, blank on LEFT half
        light_img = Image.new("RGB", (1440, 860), (244, 246, 250))
        draw2 = ImageDraw.Draw(light_img)
        for y in range(40, 820, 14):
            for x in range(740, 1410, 16):
                draw2.rectangle((x, y, x + 9, y + 6), fill=(24, 28, 36))
        pos_l, theme_l, luma_l = analyze(light_img, screen_rect, 340, 160)
        self.assertEqual(theme_l, "dark")  # light background -> black card, white text
        self.assertGreater(luma_l, 180.0)
        self.assertLessEqual(pos_l.x() + 340, 780)  # placed on blank left half!

        # Case 3: Split screen drag re-sampling polarity flip
        split = Image.new("RGB", (1440, 860), (18, 20, 26))
        ImageDraw.Draw(split).rectangle((720, 0, 1440, 860), fill=(245, 247, 250))
        self.assertEqual(sample_theme(split, screen_rect, QRect(100, 100, 300, 140)), "light")
        self.assertEqual(sample_theme(split, screen_rect, QRect(900, 100, 300, 140)), "dark")

    def test_sayhand_ui_widgets_instantiate_and_animate_offscreen(self):
        from PIL import Image
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        ui = runpy.run_path(str(ROOT / "ui/sayhand_ui.py"))
        desk = MagicMock()
        desk.ready = True
        desk.busy = False
        desk.mic = None
        desk.live_text = ""
        desk.task_label = ""
        desk.status_detail = "已就绪"
        desk.current_provider.return_value = "chatgpt"
        desk.current_asr.return_value = "X-ASR"
        desk.current_mode_index.return_value = 1
        desk.read_kernel_prefs.return_value = {
            "mouse_speed": "fast", "response_speed": "fast", "precise": False, "ask_first": True,
        }
        desk.provider_items.return_value = list(mod["PROVIDER_LABELS"])
        desk.asr_items.return_value = [("X-ASR", "X-ASR")]
        hud = ui["SmartNoteOverlay"](desk)
        hud.setAttribute(Qt.WA_DontShowOnScreen)
        desk.hud = hud
        ball = ui["SonaBall"](desk)
        ball.setAttribute(Qt.WA_DontShowOnScreen)
        settings = ui["SonaSettingsWindow"](desk)
        settings.setAttribute(Qt.WA_DontShowOnScreen)
        try:
            ball.show_notice("测试通知")
            ball._tick()
            ball.ask_confirm("清空回收站？")
            ball._tick()
            settings.mode_seg.set_index(0, animate=True)
            settings.mode_seg._step()

            # Short reply -> auto-dismiss timer active on dark background -> white theme
            dark_bg = Image.new("RGB", (640, 400), (18, 20, 26))
            hud.show_smart_note("已帮你打开记事本", screen_image=dark_bg)
            self.assertEqual(hud.theme, "light")
            self.assertFalse(hud.is_persistent)
            self.assertTrue(hud._dismiss_timer.isActive())
            self.assertIn("已帮你打开记事本", hud.body.toPlainText())

            # Multi-step reply -> persistent, no auto-dismiss timer, light bg -> dark theme
            light_bg = Image.new("RGB", (640, 400), (245, 247, 250))
            hud.show_smart_note("说明：\n1. 第一步\n2. 第二步", screen_image=light_bg, reposition=True)
            self.assertEqual(hud.theme, "dark")
            self.assertTrue(hud.is_persistent)
            self.assertFalse(hud._dismiss_timer.isActive())

            # Hover bottom-left -> close icon stays hidden; hover top-right corner -> close icon fades in
            cr = hud._card_rect()
            hud._update_hover(QPointF(cr.left() + 10, cr.bottom() - 10))
            self.assertFalse(hud._in_close_zone)
            hud._update_hover(hud._close_rect().center())
            self.assertTrue(hud._in_close_zone)
            self.assertTrue(hud._hover_close)
            for _ in range(12):
                hud._tick_anim()
            self.assertGreater(hud._close_alpha, 0.8)

            # Fade out works cleanly
            hud.fade_out()
            self.assertTrue(hud.dismissed)
            self.assertEqual(hud._tgt_opacity, 0.0)
        finally:
            ball._anim.stop()
            hud._fade_timer.stop()
            hud._dismiss_timer.stop()
            settings.mode_seg._timer.stop()
            hud.close()
            ball.close()
            settings.close()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
