"""Sona v0.3.0 Rust kernel adapter for SonaDesk (persistent warm daemon).

Keeps one long-lived `sayhand.exe run --start` process warm in the background
(pre-authenticated, DXGI 30 FPS capture warm, HTTP/2 connection warm) so
commands written over UTF-8 stdin execute at native Sona latency (~0.8s)
instead of paying a 3-6s cold-start penalty on every utterance.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import threading


HERE = Path(__file__).resolve().parent
WORKSPACE_ROOT = HERE.parent

# Map SonaDesk provider ids (including legacy aliases) to Sona CLI flags.
PROVIDER_SPECS = {
    "chatgpt": ("openai", "chatgpt"),
    "codex": ("openai", "chatgpt"),
    "openai": ("openai", "api_key"),
    "deepseek": ("deepseek", "api_key"),
    "dsh": ("deepseek", "api_key"),
    "custom": ("custom", "api_key"),
    "gemini": ("custom", "api_key"),
    "agy": ("custom", "api_key"),
}

PROVIDER_LABELS = (
    ("ChatGPT 订阅", "chatgpt"),
    ("DeepSeek API", "deepseek"),
    ("OpenAI API", "openai"),
    ("自定义 API (Gemini 等)", "custom"),
)

HEADLESS_SETTINGS_TEMPLATE = """# SonaDesk managed Sona v0.3.0 configuration.
# API keys are never stored here; use `sayhand login`, Windows DPAPI settings UI,
# environment variables, or a local `.env` beside this file.

[app]
language = "zh"
proxy = ""

[memory]
keep_days = 7

[model]
provider = "openai"
session = true
film = true
hedge_ms = 2500

[provider.openai]
auth = "chatgpt"
model = "gpt-6.1-terra"
effort = "none"
think = "medium"
tier = "fast"
small_height = 600
keep_tokens = 32000
url = "https://api.openai.com/v1"
key_env = "OPENAI_API_KEY"

[provider.deepseek]
model = "deepseek-flash"
effort = "none"
think = "high"
small_height = 0
speed = "fast"
show_press = true
second_look = true
second_look_times = 1
precise = false
red_cross = true
keep_tokens = 48000
url = "https://api.deepseek.com"
key_env = "DEEPSEEK_API_KEY"

[service.gemini]
name = "Gemini"
url = "https://generativelanguage.googleapis.com/v1beta/openai"
key_env = "GEMINI_API_KEY"
model = "gemini-2.5-flash"

[provider.custom]
service = "gemini"
precise = false
speed = "normal"

[hear]
# SonaDesk owns local offline ASR (X-ASR / Whisper / Vosk) and pipes text into Sona.
by = "none"
always = false

[mouse]
size = 20
rest_s = 4.0
speed = "fast"
still_ms = 50
patience_ms = 2000

[keyboard]
letter_ms = 15

[screen]
# SonaDesk draws its own top floating 3D ball; disable Sona's duplicate bar while keeping cursor overlay.
stop_button = false
jpeg_quality = 85
fps = 30
quiet_ms = 150
first_change_ms = 350
max_settle_ms = 1500

[session]
ask_first = true
go_on_s = 0.8
stand_by_s = 60
task_clear_s = 45

[hotkeys]
toggle = "ctrl+alt+shift+f9"
confirm = "ctrl+alt+shift+enter"
talk = "f8"

[log]
dir = "logs"
text = false
thoughts = false
keep_days = 14
max_total_mb = 200
pictures = false
"""

ERROR_PREFIXES = (
    "模型请求失败：",
    "无法连接模型",
    "订阅中没有模型",
    "未设置",
    "Error:",
    "error:",
    "登录已过期",
    "HTTP 401",
    "HTTP 402",
    "已达到费用上限",
)


def sayhand_bin_dir(workspace: Path | str | None = None) -> Path:
    configured = os.environ.get("SONADESK_SAYHAND")
    if configured:
        path = Path(configured).expanduser().resolve()
        return path.parent if path.is_file() else path
    root = Path(workspace).resolve() if workspace is not None else WORKSPACE_ROOT
    candidates = (
        root / "sayhand_bin",
        root / "sayhand_core" / "target" / "release",
        HERE / "sayhand_bin",
        HERE.parent / "sayhand_bin",
    )
    for cand in candidates:
        if (cand / "sayhand.exe").is_file():
            return cand
    return root / "sayhand_bin"


def sayhand_executable(workspace: Path | str | None = None) -> Path | None:
    configured = os.environ.get("SONADESK_SAYHAND")
    if configured:
        path = Path(configured).expanduser().resolve()
        if path.is_file():
            return path
        if (path / "sayhand.exe").is_file():
            return path / "sayhand.exe"
    exe = sayhand_bin_dir(workspace) / "sayhand.exe"
    return exe if exe.is_file() else None


def sayhand_source_dir(workspace: Path | str | None = None) -> Path | None:
    root = Path(workspace).resolve() if workspace is not None else WORKSPACE_ROOT
    core = root / "sayhand_core"
    return core if (core / "Cargo.toml").is_file() else None


def ensure_sayhand_config(
    config_dir: Path | str | None = None,
    workspace: Path | str | None = None,
) -> Path:
    root = Path(workspace).resolve() if workspace is not None else WORKSPACE_ROOT
    target_dir = Path(config_dir).resolve() if config_dir is not None else sayhand_bin_dir(root)
    target_dir.mkdir(parents=True, exist_ok=True)
    prompts_dst = target_dir / "prompts"
    prompts_src = root / "sayhand_core" / "defaults" / "prompts"
    if not prompts_dst.exists() and prompts_src.is_dir():
        shutil.copytree(prompts_src, prompts_dst)
    cfg_path = target_dir / "settings.toml"
    if not cfg_path.is_file():
        cfg_path.write_text(HEADLESS_SETTINGS_TEMPLATE, encoding="utf-8")
    return cfg_path


def _read_toml_value(text: str, section: str, key: str, default: str = "") -> str:
    in_sec = False
    sec_header = f"[{section}]"
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            in_sec = stripped == sec_header
            continue
        if in_sec:
            m = re.match(rf"^{re.escape(key)}\s*=\s*([^#]+)", stripped)
            if m:
                return m.group(1).strip().strip('"').strip("'")
    return default


def _write_toml_value(text: str, section: str, key: str, formatted_value: str) -> str:
    lines = text.splitlines()
    sec_header = f"[{section}]"
    in_sec = False
    sec_idx = -1
    for i, raw in enumerate(lines):
        stripped = raw.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_sec:
                lines.insert(i, f"{key} = {formatted_value}")
                return "\n".join(lines) + "\n"
            in_sec = stripped == sec_header
            if in_sec:
                sec_idx = i
            continue
        if in_sec and not stripped.startswith("#"):
            m = re.match(rf"^({re.escape(key)}\s*=\s*)([^#]*)(.*)$", raw)
            if m:
                tail = (" " + m.group(3).strip()) if m.group(3).strip() else ""
                lines[i] = f"{m.group(1)}{formatted_value}{tail}"
                return "\n".join(lines) + "\n"
    if in_sec:
        lines.append(f"{key} = {formatted_value}")
    elif sec_idx < 0:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(sec_header)
        lines.append(f"{key} = {formatted_value}")
    return "\n".join(lines) + "\n"


def read_sayhand_prefs(config_path: Path | str | None = None, workspace: Path | str | None = None) -> dict:
    cfg = Path(config_path) if config_path else ensure_sayhand_config(workspace=workspace)
    text = cfg.read_text(encoding="utf-8") if cfg.is_file() else HEADLESS_SETTINGS_TEMPLATE
    mouse_speed = _read_toml_value(text, "mouse", "speed", "fast")
    gpt_tier = _read_toml_value(text, "provider.openai", "tier", "fast")
    ds_precise = _read_toml_value(text, "provider.deepseek", "precise", "false").lower() == "true"
    custom_precise = _read_toml_value(text, "provider.custom", "precise", "false").lower() == "true"
    ask_first = _read_toml_value(text, "session", "ask_first", "true").lower() == "true"
    return {
        "mouse_speed": "slow" if mouse_speed == "slow" else "fast",
        "response_speed": "normal" if gpt_tier in ("default", "normal") else "fast",
        "precise": ds_precise or custom_precise,
        "ask_first": ask_first,
    }


def update_sayhand_prefs(
    updates: dict,
    config_path: Path | str | None = None,
    workspace: Path | str | None = None,
) -> dict:
    cfg = Path(config_path) if config_path else ensure_sayhand_config(workspace=workspace)
    text = cfg.read_text(encoding="utf-8") if cfg.is_file() else HEADLESS_SETTINGS_TEMPLATE
    if "mouse_speed" in updates:
        val = "slow" if updates["mouse_speed"] == "slow" else "fast"
        text = _write_toml_value(text, "mouse", "speed", f'"{val}"')
    if "response_speed" in updates:
        fast = updates["response_speed"] == "fast"
        text = _write_toml_value(text, "provider.openai", "tier", '"fast"' if fast else '"default"')
        text = _write_toml_value(text, "provider.deepseek", "speed", '"fast"' if fast else '"normal"')
        text = _write_toml_value(text, "provider.custom", "speed", '"fast"' if fast else '"normal"')
    if "precise" in updates:
        flag = "true" if updates["precise"] else "false"
        text = _write_toml_value(text, "provider.deepseek", "precise", flag)
        text = _write_toml_value(text, "provider.custom", "precise", flag)
    if "ask_first" in updates:
        flag = "true" if updates["ask_first"] else "false"
        text = _write_toml_value(text, "session", "ask_first", flag)
    cfg.write_text(text, encoding="utf-8")
    return read_sayhand_prefs(cfg, workspace=workspace)


def custom_instructions_path() -> Path:
    return Path.home() / ".sayhand" / "instructions.md"


def resolve_provider(provider: str | None) -> tuple[str, str]:
    key = (provider or "chatgpt").strip().lower()
    if key in PROVIDER_SPECS:
        return PROVIDER_SPECS[key]
    return key, "api_key"


def build_check_args(exe: Path | str, config_path: Path | str, provider: str | None) -> list[str]:
    prov, auth = resolve_provider(provider)
    return [
        str(exe),
        "check",
        "--config",
        str(config_path),
        "--provider",
        prov,
        "--auth",
        auth,
    ]


def build_run_args(
    exe: Path | str,
    config_path: Path | str,
    provider: str | None,
    act: bool = False,
) -> list[str]:
    prov, auth = resolve_provider(provider)
    args = [
        str(exe),
        "run",
        "--config",
        str(config_path),
        "--provider",
        prov,
        "--auth",
        auth,
        "--start",
    ]
    if act:
        args.append("--execute")
    return args


def format_task_prompt(app: str | None, text: str) -> str:
    clean_text = " ".join((text or "").splitlines()).strip()
    clean_app = (app or "").strip()
    if clean_app and clean_app.lower() not in ("dummy", "desktop", "当前桌面", "全部", "none"):
        return f"目标应用：{clean_app}。{clean_text}"
    return clean_text


def parse_sayhand_line(raw: str) -> tuple[str, str]:
    line = (raw or "").strip().lstrip("\ufeff")
    if not line:
        return "empty", ""
    if line.startswith("● 已开始") or line.startswith("● 会话已开始"):
        return "session_ready", line
    if line.startswith("◆ "):
        return "task", line[2:].strip()
    if line.startswith("→ 回复："):
        return "reply", line.split("→ 回复：", 1)[1].strip()
    if line.startswith("→ ") and line.endswith("（失败）"):
        return "step_failed", line[2:].strip()
    if line.startswith("→ "):
        return "step", line[2:].strip()
    if line.startswith("需要确认："):
        return "confirm", line.split("需要确认：", 1)[1].strip()
    if line == "✓ 完成" or line.startswith("✓ 完成"):
        return "done", ""
    if line == "■ 已停止" or line.startswith("■ 已停止"):
        return "stopped", line
    if line.startswith("‖ 已暂停"):
        return "paused", line
    if line.startswith("○ 会话已关闭"):
        return "closed", line
    if any(line.startswith(prefix) for prefix in ERROR_PREFIXES) or "，已停止当前任务" in line:
        return "error", line
    return "info", line


class SonaEngine:
    """Persistent warm Sona v0.3.0 backend matching SonaDesk Desk's Engine contract."""

    def __init__(self, post, provider="chatgpt", workspace=None, timeout=140, act=True, warm=True):
        self.provider = provider or "chatgpt"
        self.post = post
        self.workspace = Path(workspace).resolve() if workspace is not None else WORKSPACE_ROOT
        self.timeout = timeout
        self.act = bool(act)
        self.warm = bool(warm)
        self.client = None
        self.brain = None
        self.closed = False
        self.cancel = threading.Event()
        self.env = dict(os.environ, RUST_BACKTRACE="0")
        self.exe = sayhand_executable(self.workspace)
        self.config_path = None

        # Persistent warm daemon state
        self._lock = threading.Lock()
        self._worker = None
        self._worker_act: bool | None = None
        self._worker_ready = threading.Event()
        self._task_active = False
        self._task_done = threading.Event()
        self._task_outcome: tuple[str, str] | None = None
        self._task_reply = ""
        self._task_failed = ""
        self._last_lines: list[str] = []

    def spawn(self, args, with_stdin=True):
        cwd = str(self.config_path.parent) if self.config_path else str(sayhand_bin_dir(self.workspace))
        return sp.Popen(
            [str(a) for a in args],
            cwd=cwd,
            env=self.env,
            stdin=sp.PIPE if with_stdin else sp.DEVNULL,
            stdout=sp.PIPE,
            stderr=sp.STDOUT,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(sp, "CREATE_NO_WINDOW", 0),
        )

    def _start_warm_worker(self, act: bool) -> bool:
        """Spawn and keep a persistent warm `sayhand.exe run --start` process ready."""
        self._stop_warm_worker()
        if self.closed or self.exe is None:
            return False
        if self.config_path is None:
            self.config_path = ensure_sayhand_config(workspace=self.workspace)
        args = build_run_args(self.exe, self.config_path, self.provider, act=bool(act))
        self._worker_ready.clear()
        self._last_lines = []
        proc = self.spawn(args, with_stdin=True)
        with self._lock:
            self._worker = proc
            self._worker_act = bool(act)
            self.brain = proc
        t = threading.Thread(target=self._pump_worker, args=(proc,), daemon=True)
        t.start()
        return True

    def _pump_worker(self, proc):
        stdout = getattr(proc, "stdout", None)
        if stdout is None:
            return
        try:
            for raw in stdout:
                line = raw.rstrip("\r\n")
                if line:
                    self._last_lines.append(line)
                    if len(self._last_lines) > 40:
                        self._last_lines = self._last_lines[-40:]
                kind, payload = parse_sayhand_line(line)
                if kind == "session_ready":
                    self._worker_ready.set()
                    continue
                with self._lock:
                    active = self._task_active
                if not active:
                    continue
                if kind == "reply":
                    with self._lock:
                        self._task_reply = payload
                    self.post("plan", "done " + json.dumps(payload, ensure_ascii=False))
                elif kind == "task":
                    self.post("plan", "任务：" + payload)
                elif kind == "step":
                    self.post("plan", payload)
                elif kind == "confirm":
                    self.post("plan", "需要确认：" + payload)
                elif kind == "step_failed":
                    with self._lock:
                        self._task_failed = payload
                    self.post("plan", payload)
                elif kind == "error":
                    with self._lock:
                        self._task_failed = payload
                        self._task_outcome = ("failed", "执行结果未确认，请核对目标应用。" + payload[:190])
                        self._task_active = False
                    self.post("error", payload)
                    self._task_done.set()
                elif kind == "done":
                    with self._lock:
                        if self._task_failed:
                            self._task_outcome = (
                                "failed",
                                "执行结果未确认，请核对目标应用。" + self._task_failed[:190],
                            )
                        else:
                            self._task_outcome = ("success", self._task_reply)
                        self._task_active = False
                    self._task_done.set()
                elif kind == "stopped":
                    with self._lock:
                        self._task_outcome = (
                            "cancelled",
                            "任务已停止。已执行的操作不会撤销，请核对目标应用。",
                        )
                        self._task_active = False
                    self._task_done.set()
        finally:
            with self._lock:
                is_current = self._worker is proc
                if is_current:
                    self._worker = None
                    self._worker_act = None
                    if self.brain is proc:
                        self.brain = None
                    self._worker_ready.clear()
                if self._task_active and is_current:
                    if self.cancel.is_set():
                        self._task_outcome = (
                            "cancelled",
                            "任务已停止。已执行的操作不会撤销，请核对目标应用。",
                        )
                    elif self._task_failed:
                        self._task_outcome = (
                            "failed",
                            "执行结果未确认，请核对目标应用。" + self._task_failed[:190],
                        )
                    else:
                        detail = next(
                            (ln[:160] for ln in reversed(self._last_lines) if ln.strip()),
                            "Sona 后台会话已退出",
                        )
                        self._task_outcome = ("failed", "执行结果未确认，请核对目标应用。" + detail)
                    self._task_active = False
                    self._task_done.set()

    def _stop_warm_worker(self):
        with self._lock:
            proc = self._worker
            self._worker = None
            self._worker_act = None
            self._worker_ready.clear()
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except OSError:
                    pass

    def boot(self):
        try:
            self.exe = sayhand_executable(self.workspace)
            if self.exe is None or not self.exe.is_file():
                if not self.closed:
                    self.post("dead", "未找到 Sona 内核 (sayhand_bin/sayhand.exe)。")
                return
            self.config_path = ensure_sayhand_config(workspace=self.workspace)
            args = build_check_args(self.exe, self.config_path, self.provider)
            proc = self.spawn(args, with_stdin=False)
            self.brain = proc
            output, _ = proc.communicate(timeout=15)
            self.brain = None
            if self.closed:
                return
            if proc.returncode != 0:
                non_empty = [ln.strip() for ln in (output or "").splitlines() if ln.strip()]
                detail = " · ".join(non_empty[-2:]) if non_empty else f"退出码 {proc.returncode}"
                self.post("dead", "Sona 自检未通过：" + detail[:160])
                return

            # Mark ready immediately, then pre-warm persistent Sona daemon in background
            # so DXGI capture, ChatGPT auth, and HTTP/2 stay hot for sub-second response!
            self.post("ready", self.provider)
            if self.warm and not self.closed:
                try:
                    self._start_warm_worker(self.act)
                except Exception:
                    pass
        except Exception as exc:
            if not self.closed:
                self.post("dead", f"Sona 内核启动失败：{exc}")

    def set_act_mode(self, act: bool):
        """Pre-warm daemon for the selected mode (dry-run vs execute) before the next command."""
        target = bool(act)
        if self.act == target and self._worker is not None and self._worker.poll() is None:
            return
        self.act = target
        if self.warm and not self.closed and not self._task_active and self.exe is not None:
            threading.Thread(target=self._start_warm_worker, args=(target,), daemon=True).start()

    def confirm(self, yes: bool = True) -> bool:
        target = self.client or self._worker
        if target and target.poll() is None and getattr(target, "stdin", None):
            try:
                target.stdin.write(("确认\n" if yes else "不要\n"))
                target.stdin.flush()
                return True
            except OSError:
                return False
        return False

    def request(self, app, text, act):
        # Publish one terminal event; partial replies/steps arrive via ("plan", ...).
        try:
            outcome = self._execute(app, text, act)
        except Exception as exc:
            outcome = ("failed", f"执行异常，结果未确认。{exc}")
        finally:
            self.client = None
        self.post("finish", outcome)

    def _send_line(self, proc, line: str) -> bool:
        stdin = getattr(proc, "stdin", None)
        if stdin is None:
            return False
        try:
            stdin.write(line + "\n")
            stdin.flush()
            return True
        except OSError:
            return False

    def _terminate_quietly(self, proc) -> bool:
        if proc is None or proc.poll() is not None:
            return True
        try:
            proc.terminate()
        except OSError:
            self.post("stopping", "停止请求失败，Sona 进程可能仍在运行。请再次点击停止。")
            return False
        try:
            proc.wait(timeout=3)
            return True
        except sp.TimeoutExpired:
            return False

    def _execute_warm(self, prompt: str, act: bool) -> tuple[str, str]:
        with self._lock:
            worker = self._worker
            same_mode = self._worker_act == bool(act)
        if worker is None or worker.poll() is not None or not same_mode:
            if not self._start_warm_worker(bool(act)):
                return "failed", "无法启动 Sona 常驻内核。"
            with self._lock:
                worker = self._worker

        # Wait up to 20s for initial cold auth if user spoke immediately after launch.
        if not self._worker_ready.wait(timeout=20):
            if self.cancel.is_set() or self.closed:
                return "cancelled", "任务已取消，未启动执行。"
            if worker is None or worker.poll() is not None:
                detail = next(
                    (ln[:160] for ln in reversed(self._last_lines) if ln.strip()),
                    "Sona 会话未能就绪，请检查登录或网络。",
                )
                return "failed", detail
            return "timeout", "Sona 初始化超时，请检查网络或代理。"

        if self.cancel.is_set() or self.closed:
            return "cancelled", "任务已取消，未启动执行。"

        with self._lock:
            self._task_reply = ""
            self._task_failed = ""
            self._task_outcome = None
            self._task_done.clear()
            self._task_active = True
            self.client = worker

        if not self._send_line(worker, prompt):
            with self._lock:
                self._task_active = False
            self._stop_warm_worker()
            return "failed", "无法向 Sona 管道发送指令，已重置连接，请重试。"

        finished = self._task_done.wait(timeout=self.timeout)
        if not finished:
            # Timeout: hard-stop worker and wait for exit confirmation.
            self.stop()
            if not self._task_done.wait(timeout=3):
                self._terminate_quietly(worker)
            with self._lock:
                self._task_active = False
            return "timeout", "任务超时，Sona 执行进程已退出。请核对已执行的操作。"

        with self._lock:
            outcome = self._task_outcome or ("failed", "Sona 未返回完成确认，请核对目标应用。")
            self._task_active = False
        return outcome

    def _execute(self, app, text, act):
        if self.closed or self.cancel.is_set():
            return "cancelled", "任务已取消，未启动执行。"
        exe = self.exe or sayhand_executable(self.workspace)
        if exe is None:
            return "failed", "未找到 Sona 内核，无法执行。"
        if self.config_path is None:
            self.config_path = ensure_sayhand_config(workspace=self.workspace)
        prompt = format_task_prompt(app, text)
        if not prompt:
            return "failed", "指令为空，未发送。"

        # Fast path: use persistent warm daemon whenever enabled (unless bypassed by one-shot mock tests).
        if getattr(self, "warm", False) and hasattr(self, "_lock"):
            return self._execute_warm(prompt, bool(act))

        # One-shot fallback path (also used by unit tests mocking self.spawn directly).
        args = build_run_args(exe, self.config_path, self.provider, act=bool(act))
        self.client = proc = self.spawn(args, with_stdin=True)
        if self.closed or self.cancel.is_set():
            self.stop()
            return "cancelled", "任务已停止。已执行的操作不会撤销，请核对目标应用。"

        timed_out = threading.Event()

        def on_timeout():
            timed_out.set()
            self.stop()

        watchdog = threading.Timer(self.timeout, on_timeout)
        watchdog.daemon = True
        watchdog.start()

        sent = False
        saw_done = False
        saw_failed = ""
        last_reply = ""
        lines: list[str] = []

        try:
            stdout = getattr(proc, "stdout", None)
            if stdout is not None:
                for raw in stdout:
                    line = raw.rstrip("\r\n")
                    if line:
                        lines.append(line)
                    kind, payload = parse_sayhand_line(line)
                    if kind == "session_ready" and not sent:
                        self._send_line(proc, prompt)
                        sent = True
                    elif kind == "reply":
                        last_reply = payload
                        self.post("plan", "done " + json.dumps(payload, ensure_ascii=False))
                    elif kind == "task":
                        self.post("plan", "任务：" + payload)
                    elif kind == "step":
                        self.post("plan", payload)
                    elif kind == "confirm":
                        self.post("plan", "需要确认：" + payload)
                    elif kind == "step_failed":
                        saw_failed = payload
                        self.post("plan", payload)
                    elif kind == "error":
                        saw_failed = payload
                        self.post("error", payload)
                        self._terminate_quietly(proc)
                        break
                    elif kind == "done":
                        saw_done = True
                        self._terminate_quietly(proc)
                        break
                    elif kind == "stopped":
                        self._terminate_quietly(proc)
                        break
                    if timed_out.is_set() or self.cancel.is_set():
                        break
            else:
                result = proc.communicate(input=prompt + "\n", timeout=self.timeout)[0] or ""
                for line in result.splitlines():
                    lines.append(line)
                    kind, payload = parse_sayhand_line(line)
                    if kind == "reply":
                        last_reply = payload
                        self.post("plan", "done " + json.dumps(payload, ensure_ascii=False))
                    elif kind == "done":
                        saw_done = True
                    elif kind in ("error", "step_failed"):
                        saw_failed = payload
        except sp.TimeoutExpired:
            timed_out.set()
            self.stop()
        finally:
            watchdog.cancel()

        if timed_out.is_set():
            try:
                proc.wait(timeout=3)
            except sp.TimeoutExpired:
                self.post("stopping", "任务超时，尚未确认 Sona 进程退出。可再次点击停止。")
                proc.wait()
            return "timeout", "任务超时，Sona 执行进程已退出。请核对已执行的操作。"

        if self.cancel.is_set():
            try:
                if proc.poll() is None:
                    proc.wait(timeout=3)
            except sp.TimeoutExpired:
                pass
            return "cancelled", "任务已停止。已执行的操作不会撤销，请核对目标应用。"

        if saw_done and not saw_failed:
            return "success", last_reply

        if saw_failed:
            return "failed", "执行结果未确认，请核对目标应用。" + saw_failed[:190]

        code = proc.poll()
        if code is None:
            self._terminate_quietly(proc)
            code = proc.poll()
        if code not in (0, None):
            detail = next((ln[:190] for ln in reversed(lines) if ln.strip()), f"退出码 {code}")
            return "failed", "执行结果未确认，请核对目标应用。" + detail
        if last_reply:
            return "success", last_reply
        return "failed", "Sona 未返回完成确认，请核对目标应用。"

    def stop(self):
        self.cancel.set()
        client = self.client
        worker = getattr(self, "_worker", None)
        if client and client is worker and client.poll() is None:
            # Soft-stop current task first so the warm daemon stays alive for instant next task!
            self._send_line(client, "停")
            return
        if client and client.poll() is None:
            self._send_line(client, "停")
            try:
                client.terminate()
            except OSError:
                self.post("stopping", "停止请求失败，Sona 进程可能仍在运行。请再次点击停止。")

    def close(self):
        self.closed = True
        self.cancel.set()
        self._stop_warm_worker()
        client = self.client
        if client and client.poll() is None:
            try:
                client.terminate()
            except OSError:
                pass
        if self.brain and self.brain.poll() is None:
            try:
                self.brain.terminate()
            except OSError:
                pass

    def open_settings_gui(self) -> sp.Popen | None:
        exe = self.exe or sayhand_executable(self.workspace)
        if exe is None:
            return None
        return sp.Popen([str(exe)], cwd=str(exe.parent))
