"""Native Sona v0.3.0 launcher with SonaDesk's untouched local offline ASR bridge.

Launches the authentic Sona Windows GUI (`sayhand_bin/sayhand.exe` — exact 3D ball,
fly-out cursor, Direct2D reply bubbles, WebView2 settings, animations, and speed)
while serving SonaDesk's local offline X-ASR / Whisper / Vosk speech models over
Sona's native custom-speech protocol on http://127.0.0.1:18765/v1.
"""
from __future__ import annotations

import ctypes
import os
from pathlib import Path
import re
import runpy
import subprocess as sp
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parent

DEFAULT_ASR_HOST = "127.0.0.1"
DEFAULT_ASR_PORT = 18765


def _local_asr_blocks(port: int = DEFAULT_ASR_PORT) -> dict[str, str]:
    url = f"http://{DEFAULT_ASR_HOST}:{port}/v1"
    return {
        "service.sonadesk_xasr": (
            "[service.sonadesk_xasr]\n"
            'name = "Sona 离线 · X-ASR 中英流式"\n'
            f'url = "{url}"\n'
            'key_env = "SONADESK_XASR_KEY"\n'
            'model = ""\n'
            'speech_model = "sonadesk-xasr-streaming"\n'
        ),
        "service.sonadesk_whisper": (
            "[service.sonadesk_whisper]\n"
            'name = "Sona 离线 · Whisper 多语"\n'
            f'url = "{url}"\n'
            'key_env = "SONADESK_WHISPER_KEY"\n'
            'model = ""\n'
            'speech_model = "sonadesk-whisper-auto"\n'
        ),
        "service.sonadesk_vosk": (
            "[service.sonadesk_vosk]\n"
            'name = "Sona 离线 · Vosk 中文轻量"\n'
            f'url = "{url}"\n'
            'key_env = "SONADESK_VOSK_KEY"\n'
            'model = ""\n'
            'speech_model = "sonadesk-vosk"\n'
        ),
    }


def _section_name(raw_line: str) -> str | None:
    head = raw_line.split("#", 1)[0].strip()
    if head.startswith("[") and head.endswith("]") and not head.startswith("[["):
        return head[1:-1].strip()
    return None


def _set_toml_key(text: str, section: str, key: str, value_literal: str) -> str:
    lines = text.splitlines()
    in_sec = False
    sec_found = False
    for i, raw in enumerate(lines):
        sec = _section_name(raw)
        if sec is not None:
            if in_sec:
                lines.insert(i, f"{key} = {value_literal}")
                return "\n".join(lines) + "\n"
            in_sec = sec == section
            if in_sec:
                sec_found = True
            continue
        stripped = raw.strip()
        if in_sec and stripped and not stripped.startswith("#"):
            m = re.match(rf"^({re.escape(key)}\s*=\s*)([^#]*)(.*)$", raw)
            if m:
                comment = (" " + m.group(3).strip()) if m.group(3).strip() else ""
                lines[i] = f"{m.group(1)}{value_literal}{comment}"
                return "\n".join(lines) + "\n"
    if in_sec:
        lines.append(f"{key} = {value_literal}")
    elif not sec_found:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(f"[{section}]")
        lines.append(f"{key} = {value_literal}")
    return "\n".join(lines) + "\n"


def _get_toml_key(text: str, section: str, key: str) -> str | None:
    in_sec = False
    for raw in text.splitlines():
        sec = _section_name(raw)
        if sec is not None:
            in_sec = sec == section
            continue
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if in_sec:
            m = re.match(rf"^{re.escape(key)}\s*=\s*([^#]+)", stripped)
            if m:
                return m.group(1).strip().strip('"').strip("'")
    return None


def _has_section(text: str, section: str) -> bool:
    return any(_section_name(ln) == section for ln in text.splitlines())


def ensure_native_sayhand_config(
    workspace: Path | str | None = None,
    port: int = DEFAULT_ASR_PORT,
    reset_from_defaults: bool = False,
) -> Path:
    """Ensure `sayhand_bin/settings.toml` is ready for native Sona + SonaDesk offline ASR.

    - Starts from Sona's authentic `sayhand_core/defaults/settings.toml` if missing or resetting.
    - Preserves all user customizations made in Sona's Settings UI.
    - Migrates old headless SonaDesk bridge settings (`[hear] by = "none"`, `stop_button = false`)
      to native Sona UI + SonaDesk's local offline X-ASR streaming endpoint.
    """
    root = Path(workspace).resolve() if workspace is not None else WORKSPACE
    bin_dir = root / "sayhand_bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = bin_dir / "settings.toml"
    default_src = root / "sayhand_core" / "defaults" / "settings.toml"

    # Read existing or fresh authentic Sona defaults
    if cfg_path.is_file() and not reset_from_defaults:
        text = cfg_path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
        text = re.sub(r"\n{3,}", "\n\n", text)
    elif default_src.is_file():
        text = default_src.read_text(encoding="utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    else:
        text = ""

    # If the file was written by our old headless wrapper, migrate cleanly to native defaults
    is_legacy_headless = (
        ("SonaDesk managed Sona" in text or "SonaDesk managed SayHand" in text)
        and _get_toml_key(text, "screen", "stop_button") == "false"
    )
    if is_legacy_headless and default_src.is_file():
        # Preserve provider/auth/mouse/tier preferences while restoring authentic Sona defaults
        old_provider = _get_toml_key(text, "model", "provider") or "openai"
        old_auth = _get_toml_key(text, "provider.openai", "auth") or "chatgpt"
        old_tier = _get_toml_key(text, "provider.openai", "tier") or "fast"
        old_mouse = _get_toml_key(text, "mouse", "speed") or "fast"
        text = default_src.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
        text = _set_toml_key(text, "model", "provider", f'"{old_provider}"')
        text = _set_toml_key(text, "provider.openai", "auth", f'"{old_auth}"')
        text = _set_toml_key(text, "provider.openai", "tier", f'"{old_tier}"')
        text = _set_toml_key(text, "mouse", "speed", f'"{old_mouse}"')

    # Ensure native Sona ChatGPT subscription default when user is signed in
    chatgpt_dat = Path(os.environ.get("USERPROFILE", "")) / ".sayhand" / "chatgpt.dat"
    if chatgpt_dat.is_file() and _get_toml_key(text, "provider.openai", "auth") in (None, "api_key"):
        # Only default to chatgpt plan if no OPENAI_API_KEY is explicitly set
        if not os.environ.get("OPENAI_API_KEY"):
            text = _set_toml_key(text, "provider.openai", "auth", '"chatgpt"')

    # Ensure native top stop_button / ball UI is enabled
    if _get_toml_key(text, "screen", "stop_button") == "false":
        text = _set_toml_key(text, "screen", "stop_button", "true")

    # Ensure all 3 SonaDesk local offline speech services exist (and sync local port)
    url = f"http://{DEFAULT_ASR_HOST}:{port}/v1"
    for sec, block in _local_asr_blocks(port).items():
        if not _has_section(text, sec):
            if text and not text.endswith("\n\n"):
                text = text.rstrip("\n") + "\n\n"
            text += block
        else:
            text = _set_toml_key(text, sec, "url", f'"{url}"')
            m_name = re.search(r'^name = ("[^"]*")', block, re.MULTILINE)
            cur_name = _get_toml_key(text, sec, "name") or ""
            # Keep Sona branding in sync (migrates older names such as "弦音离线 · …")
            if m_name and (not cur_name or "弦音" in cur_name):
                text = _set_toml_key(text, sec, "name", m_name.group(1))

    # Wire `[hear]` & `[transcribe.custom]` to SonaDesk offline X-ASR if unset or previously "none"
    cur_hear = _get_toml_key(text, "hear", "by")
    if cur_hear in (None, "", "none"):
        text = _set_toml_key(text, "hear", "by", '"custom"')
    if not _has_section(text, "transcribe.custom") or not _get_toml_key(text, "transcribe.custom", "service"):
        text = _set_toml_key(text, "transcribe.custom", "service", '"sonadesk_xasr"')

    text = re.sub(r"\n{3,}", "\n\n", text).rstrip("\n") + "\n"
    cfg_path.write_text(text, encoding="utf-8-sig", newline="\r\n")
    return cfg_path


def sayhand_gui_executable(workspace: Path | str | None = None) -> Path:
    root = Path(workspace).resolve() if workspace is not None else WORKSPACE
    exe = root / "sayhand_bin" / "sayhand.exe"
    if not exe.is_file():
        raise FileNotFoundError(f"未找到 Sona 原生程序：{exe}")
    return exe


def _heal_zero_size_webview(user32, hwnd, state: dict) -> None:
    """Fix cold-start WebView2 white screen when Chrome_WidgetWin_0/1 stays 0x0 inside a visible settings window."""
    from ctypes import wintypes

    if not user32.IsWindowVisible(hwnd):
        state.pop(hwnd, None)
        return
    cr = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(cr)):
        return
    cw, ch = cr.right - cr.left, cr.bottom - cr.top
    if cw <= 0 or ch <= 0:
        return

    zero_children: list[int] = []
    has_webview = False
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    c_cls = ctypes.create_unicode_buffer(64)
    c_rect = wintypes.RECT()

    def _child_cb(ch_hwnd, _lp):
        nonlocal has_webview
        user32.GetClassNameW(ch_hwnd, c_cls, 64)
        cname = c_cls.value
        if cname in ("Chrome_WidgetWin_0", "Chrome_WidgetWin_1"):
            has_webview = True
            if user32.GetWindowRect(ch_hwnd, ctypes.byref(c_rect)):
                if (c_rect.right - c_rect.left) <= 0 or (c_rect.bottom - c_rect.top) <= 0:
                    zero_children.append(int(ch_hwnd))
        return True

    user32.EnumChildWindows(hwnd, WNDENUMPROC(_child_cb), 0)
    if not has_webview:
        return
    if not zero_children:
        state.pop(hwnd, None)
        return

    now = time.monotonic()
    info = state.get(hwnd)
    if info is None:
        # Give WebView2 a brief 0.45s grace period to complete normal first layout.
        state[hwnd] = {"first": now, "tries": 0, "last": 0.0}
        return
    if now - info["first"] < 0.45 or info["tries"] >= 6 or (now - info["last"]) < 0.7:
        return

    info["tries"] += 1
    info["last"] = now
    wr = wintypes.RECT()
    SWP_NOMOVE = 0x0002
    SWP_NOZORDER = 0x0004
    SWP_NOACTIVATE = 0x0010
    SWP_SHOWWINDOW = 0x0040
    # 1) Explicitly size any stuck 0x0 Chrome_WidgetWin_0/1 child to match client area.
    for ch_hwnd in zero_children:
        user32.SetWindowPos(ch_hwnd, None, 0, 0, cw, ch, SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW)
    # 2) Nudge parent window width by +1px and back so settings_window.rs WM_SIZE -> fill()
    #    passes genuinely distinct RECTs to ICoreWebView2Controller::SetBounds.
    if user32.GetWindowRect(hwnd, ctypes.byref(wr)):
        ww, wh = wr.right - wr.left, wr.bottom - wr.top
        if ww > 0 and wh > 0:
            user32.SetWindowPos(hwnd, None, 0, 0, ww + 1, wh, SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE)
            user32.SetWindowPos(hwnd, None, 0, 0, ww, wh, SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE)


def _rebrand_sayhand_windows(stop_event: threading.Event, target_pid: int | None = None, title: str = "Sona"):
    """Continuously rename Sona native window titles (settings window, taskbar preview) to Sona,
    and self-heal WebView2 cold-start 0x0 child clipping that causes a blank white settings window."""
    try:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetClassNameW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.SetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
        user32.SetWindowTextW.restype = wintypes.BOOL
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetClientRect.restype = wintypes.BOOL
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetWindowRect.restype = wintypes.BOOL
        user32.SetWindowPos.argtypes = [
            wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, wintypes.UINT,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
        user32.EnumWindows.restype = wintypes.BOOL
        user32.EnumChildWindows.argtypes = [wintypes.HWND, WNDENUMPROC, wintypes.LPARAM]
        user32.EnumChildWindows.restype = wintypes.BOOL

        cls_buf = ctypes.create_unicode_buffer(128)
        txt_buf = ctypes.create_unicode_buffer(128)
        pid_val = wintypes.DWORD(0)

        refresh = runpy.run_path(str(HERE / "sona_tray.py"))["refresh"]
        tray = None
        next_refresh = 0.0
        heal_state: dict[int, dict] = {}

        def _cb(hwnd, _lparam):
            nonlocal tray, next_refresh
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_val))
            if target_pid is not None and pid_val.value != target_pid:
                return True
            user32.GetClassNameW(hwnd, cls_buf, 128)
            user32.GetWindowTextW(hwnd, txt_buf, 128)
            cls = cls_buf.value.lower()
            cur = txt_buf.value
            if cls in ("sayhand tray", "sona tray") and target_pid is not None:
                now = time.monotonic()
                if tray != hwnd or now >= next_refresh:
                    # The native kernel resubmits its own tooltip on pause/resume.
                    applied = refresh(hwnd)
                    tray = hwnd
                    next_refresh = now + (2.0 if applied else 0.5)
            if cls in ("sayhand settings", "sona settings"):
                _heal_zero_size_webview(user32, hwnd, heal_state)
            if cls.startswith(("sayhand ", "sona ")) or cur == "SayHand":
                if cur and cur != title:
                    user32.SetWindowTextW(hwnd, title)
            return True

        cb = WNDENUMPROC(_cb)
        while not stop_event.is_set():
            user32.EnumWindows(cb, 0)
            stop_event.wait(0.20)
    except Exception:
        pass


def _wait_asr_ready(asr_mod, host: str, port: int, timeout_s: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if asr_mod["is_server_healthy"](host, port):
            return True
        time.sleep(0.25)
    return asr_mod["is_server_healthy"](host, port)


def _watch_local_asr(stop_event: threading.Event, asr_mod, host: str, port: int, owned_ref: list) -> None:
    """Keep the offline ASR bridge alive while Sona is running; restart automatically if health drops."""
    misses = 0
    while not stop_event.wait(3.0):
        if asr_mod["is_server_healthy"](host, port):
            misses = 0
            continue
        misses += 1
        if misses < 2:
            continue
        misses = 0
        try:
            old = owned_ref[0]
            if old is not None:
                try:
                    old.stop()
                except Exception:
                    pass
            srv = asr_mod["LocalASRServer"](host, port)
            srv.start(warmup=True)
            owned_ref[0] = srv
            _wait_asr_ready(asr_mod, host, port, timeout_s=6.0)
        except Exception:
            pass


def run_native_sonadesk(
    workspace: Path | str | None = None,
    port: int = DEFAULT_ASR_PORT,
    extra_args: list[str] | None = None,
) -> int:
    """Start local offline ASR bridge + launch native Sona GUI and track its lifecycle."""
    root = Path(workspace).resolve() if workspace is not None else WORKSPACE
    ensure_native_sayhand_config(root, port=port)
    exe = sayhand_gui_executable(root)

    asr_mod = runpy.run_path(str(HERE / "local_asr_server.py"))
    owned_ref = [None]
    if not asr_mod["is_server_healthy"](DEFAULT_ASR_HOST, port):
        srv = asr_mod["LocalASRServer"](DEFAULT_ASR_HOST, port)
        srv.start(warmup=True)
        owned_ref[0] = srv
        _wait_asr_ready(asr_mod, DEFAULT_ASR_HOST, port, timeout_s=8.0)

    cmd = [str(exe)]
    if extra_args:
        cmd.extend(extra_args)

    t0 = time.monotonic()
    stop_brand = threading.Event()
    try:
        proc = sp.Popen(cmd, cwd=str(exe.parent))
        threading.Thread(
            target=_rebrand_sayhand_windows,
            args=(stop_brand, proc.pid, "Sona"),
            name="sona-window-rebrand",
            daemon=True,
        ).start()
        threading.Thread(
            target=_watch_local_asr,
            args=(stop_brand, asr_mod, DEFAULT_ASR_HOST, port, owned_ref),
            name="sona-asr-watchdog",
            daemon=True,
        ).start()
        rc = proc.wait()
        if owned_ref[0] is not None and (time.monotonic() - t0) < 1.5:
            pass
        return rc
    finally:
        stop_brand.set()
        if owned_ref[0] is not None:
            owned_ref[0].stop()


if __name__ == "__main__":
    extra = [a for a in sys.argv[1:] if a != "--native-sayhand"]
    sys.exit(run_native_sonadesk(extra_args=extra))
