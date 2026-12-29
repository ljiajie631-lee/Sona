"""Re-apply custom PNG/ICO assets and settings.html edits from `sayhand_core/assets/` into `sayhand_bin/sayhand.exe`.

Usage (restarts this workspace after installation):
    python tools/rebrand_kernel.py

How it works without needing a Rust/MSVC toolchain:
1. Reads pristine byte slices from `sayhand_core/assets_orig/` and `sayhand_bin/sayhand.orig.exe`.
2. Packs updated PNG assets (`ball.png`, `ball-off.png`, `light.png`, `pen.png`, `pen-off.png`)
   using valid PNG `tEXt` chunk padding so each slice matches its original byte length exactly.
3. Packs `sayhand_core/assets/settings.html` (must be <= original length; padded with spaces
   at end of HTML if shorter, or fails loudly if longer).
4. Updates Win32 PE `RT_GROUP_ICON` (#1 active, #2 paused) and `RT_ICON` (#1..#22) cleanly
   from `sayhand_core/assets/icon.ico` and `icon-off.ico` using kernel32 `UpdateResourceW`.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import io
from pathlib import Path
import subprocess
import os
import struct
import zlib
from PIL import Image

WS = Path(__file__).resolve().parents[1]
ORIG_EXE = WS / "sayhand_bin" / "sayhand.orig.exe"
TARGET_EXE = WS / "sayhand_bin" / "sayhand.exe"
ORIG_ASSETS = WS / "sayhand_core" / "assets_orig"
CUR_ASSETS = WS / "sayhand_core" / "assets"


SIZE_FILE = WS / "ui" / "icon-size.txt"
# Matches sayhand_core/src/ball.rs: strip height HIGH=44 (left cap center x+22, y+22),
# ball image 70x70 drawn at (x-12.0, y-10.3), so (34.0/70.0, 32.3/70.0) centers the icon
# concentrically on the expanding dialog box at every zoom level.
BALL_ANCHOR_U = 34.0 / 70.0
BALL_ANCHOR_V = 32.3 / 70.0


def icon_size():
    try:
        return min(100, max(60, int(SIZE_FILE.read_text("ascii"))))
    except (OSError, ValueError):
        return 82


def brand(data):
    # Preserve the single-instance mutex, WebView profile and upstream URLs.
    for encoding, label in [("utf-16le", "Sona\0\0\0"), ("utf8", "Sona   ")]:
        old = "SayHand".encode(encoding)
        new = label.encode(encoding)
        assert len(old) == len(new)
        pos = 0
        while (pos := data.find(old, pos)) >= 0:
            before = data[max(0, pos-32):pos]
            if not before.endswith(("Local\\".encode(encoding), b"Lenfaa/", b"LOCALAPPDATA?")):
                data[pos:pos+len(old)] = new
            pos += len(old)
    return data


def encode_png_exact_size(src_png: Path, target_bytes: int, zoom=100) -> bytes:
    img = Image.open(src_png).convert("RGBA")
    if src_png.name in ("ball.png", "ball-off.png", "light.png"):
        n = max(2, 2 * round(img.width * zoom / 200))
        scaled = img if n == img.width else img.resize((n, n), Image.Resampling.LANCZOS)
        layer = Image.new("RGBA", img.size)
        px = round(img.width * BALL_ANCHOR_U - n / 2)
        py = round(img.height * BALL_ANCHOR_V - n / 2)
        layer.paste(scaled, (px, py))
        img = layer
    raw = b""
    for sz in (img.width, 256, 224, 192, 160):
        cand = img if sz == img.width else img.resize((sz, sz), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        cand.save(buf, format="PNG", optimize=True, compress_level=9)
        data = buf.getvalue()
        if len(data) <= target_bytes - 16 or len(data) == target_bytes:
            raw = data
            break
    if not raw:
        cand = img.resize((256, 256), Image.Resampling.LANCZOS).quantize(colors=256, method=Image.Quantize.FASTOCTREE)
        buf = io.BytesIO()
        cand.save(buf, format="PNG", optimize=True, compress_level=9)
        raw = buf.getvalue()
    if len(raw) > target_bytes:
        raise ValueError(f"{src_png.name} exceeds byte budget ({len(raw)} > {target_bytes})")
    if len(raw) == target_bytes:
        return raw

    iend = b"\x00\x00\x00\x00IEND\xaeB`\x82"
    if not raw.endswith(iend):
        raise ValueError(f"{src_png.name} missing PNG IEND chunk")
    need = target_bytes - len(raw)
    if need < 12:
        raise ValueError(f"{src_png.name} padding gap < 12 bytes ({need}); shrink resolution slightly")
    payload_len = need - 12
    prefix = b"Sona\x00"
    payload = (prefix + b" " * (payload_len - len(prefix))) if payload_len >= len(prefix) else (b" " * payload_len)
    crc = zlib.crc32(b"tEXt" + payload) & 0xFFFFFFFF
    pad_chunk = struct.pack(">I", payload_len) + b"tEXt" + payload + struct.pack(">I", crc)
    packed = raw[:-12] + pad_chunk + iend
    Image.open(io.BytesIO(packed)).load()
    assert len(packed) == target_bytes
    return packed


def pad_html_exact_size(src_html: Path, target_bytes: int, zoom=100) -> bytes:
    # The same anchored/zoomed asset is used in the 200x200 settings WebView hero.
    # Compensate both zoom and (BALL_ANCHOR_U, BALL_ANCHOR_V) so it stays dead-center.
    scale_pct = 10000.0 / zoom
    s_px = 200.0 * (100.0 / zoom)
    bg_x = 100.0 - s_px * BALL_ANCHOR_U
    bg_y = 100.0 - s_px * BALL_ANCHOR_V
    bg_rule = f"{bg_x:.2f}px {bg_y:.2f}px/{scale_pct:.3f}% no-repeat".encode("ascii")
    raw = src_html.read_bytes().replace(b"center/100% no-repeat", bg_rule)
    if len(raw) > target_bytes:
        raise ValueError(f"settings.html too large ({len(raw)} > {target_bytes}); trim {len(raw) - target_bytes} bytes")
    if len(raw) == target_bytes:
        return raw
    return raw + b" " * (target_bytes - len(raw))


def parse_ico_entries(ico_bytes: bytes):
    reserved, typ, count = struct.unpack_from("<HHH", ico_bytes, 0)
    assert reserved == 0 and typ == 1
    out = []
    for i in range(count):
        w, h, cc, res, planes, bpp, size, offset = struct.unpack_from("<BBBBHHII", ico_bytes, 6 + i * 16)
        out.append((w, h, cc, res, planes, bpp, ico_bytes[offset : offset + size]))
    return out


def build_grp_icon_dir(entries, first_icon_id: int) -> bytes:
    parts = [struct.pack("<HHH", 0, 1, len(entries))]
    for idx, (w, h, cc, res, planes, bpp, blob) in enumerate(entries):
        parts.append(struct.pack("<BBBBHHIH", w, h, cc, res, planes, bpp, len(blob), first_icon_id + idx))
    return b"".join(parts)


def get_resource_lang(exe_path: Path, res_type: int, res_id: int) -> int:
    k32 = ctypes.windll.kernel32
    k32.LoadLibraryExW.argtypes = [wintypes.LPCWSTR, wintypes.HANDLE, wintypes.DWORD]
    k32.LoadLibraryExW.restype = wintypes.HMODULE
    k32.FreeLibrary.argtypes = [wintypes.HMODULE]
    ENUM_LANG = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMODULE, ctypes.c_void_p, ctypes.c_void_p, wintypes.WORD, wintypes.LPARAM)
    k32.EnumResourceLanguagesW.argtypes = [wintypes.HMODULE, ctypes.c_void_p, ctypes.c_void_p, ENUM_LANG, wintypes.LPARAM]
    h = k32.LoadLibraryExW(str(exe_path), None, 0x2)
    langs: list[int] = []
    if h:
        def cb(_hm, _rt, _rn, lang, _lp):
            langs.append(int(lang))
            return True
        k32.EnumResourceLanguagesW(h, res_type, res_id, ENUM_LANG(cb), 0)
        k32.FreeLibrary(h)
    return langs[0] if langs else 0x0409


def update_pe_icons(exe_path: Path, icon_on: bytes, icon_off: bytes):
    lang = get_resource_lang(exe_path, 14, 1)
    on_e = parse_ico_entries(icon_on)
    off_e = parse_ico_entries(icon_off)
    k32 = ctypes.windll.kernel32
    k32.BeginUpdateResourceW.argtypes = [wintypes.LPCWSTR, wintypes.BOOL]
    k32.BeginUpdateResourceW.restype = wintypes.HANDLE
    k32.UpdateResourceW.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, wintypes.WORD, ctypes.c_void_p, wintypes.DWORD]
    k32.UpdateResourceW.restype = wintypes.BOOL
    k32.EndUpdateResourceW.argtypes = [wintypes.HANDLE, wintypes.BOOL]
    k32.EndUpdateResourceW.restype = wintypes.BOOL

    h_upd = k32.BeginUpdateResourceW(str(exe_path), False)
    if not h_upd:
        raise OSError(f"BeginUpdateResourceW failed (err={ctypes.GetLastError()})")
    try:
        for group_id, start_id, entries in ((1, 1, on_e), (2, 12, off_e)):
            for i, entry in enumerate(entries):
                blob = entry[6]
                buf = ctypes.create_string_buffer(blob, len(blob))
                if not k32.UpdateResourceW(h_upd, 3, start_id + i, lang, buf, len(blob)):
                    raise OSError(f"UpdateResourceW RT_ICON {start_id + i} failed")
            grp = build_grp_icon_dir(entries, start_id)
            gbuf = ctypes.create_string_buffer(grp, len(grp))
            if not k32.UpdateResourceW(h_upd, 14, group_id, lang, gbuf, len(grp)):
                raise OSError(f"UpdateResourceW RT_GROUP_ICON {group_id} failed")
        if not k32.EndUpdateResourceW(h_upd, False):
            raise OSError(f"EndUpdateResourceW failed (err={ctypes.GetLastError()})")
    except Exception:
        k32.EndUpdateResourceW(h_upd, True)
        raise


def main(zoom=None, *, stage=False, force_orig=False):
    zoom = icon_size() if zoom is None else zoom
    assert 60 <= zoom <= 100
    native_exe = WS / "sayhand_core" / "target" / "release" / "sayhand.exe"
    if native_exe.is_file() and not force_orig:
        raise RuntimeError(
            "检测到已编译的原生 Rust 内核 (sayhand_core/target/release/sayhand.exe)。"
            "为避免用原版资源覆盖原生改动，请运行 `python tools/build_native.py`（或 `--restart-only`）。"
        )
    if not ORIG_EXE.is_file() or not ORIG_ASSETS.is_dir():
        raise FileNotFoundError("Missing sayhand_bin/sayhand.orig.exe or sayhand_core/assets_orig/")

    data = bytearray(ORIG_EXE.read_bytes())
    for name in ("ball.png", "ball-off.png", "light.png", "pen.png", "pen-off.png", "settings.html"):
        old_b = (ORIG_ASSETS / name).read_bytes()
        new_b = (
            pad_html_exact_size(CUR_ASSETS / name, len(old_b), zoom)
            if name.endswith(".html")
            else encode_png_exact_size(CUR_ASSETS / name, len(old_b), zoom)
        )
        pos = 0
        hits = 0
        while True:
            idx = data.find(old_b, pos)
            if idx < 0:
                break
            data[idx : idx + len(old_b)] = new_b
            hits += 1
            pos = idx + len(old_b)
        print(f"Patched {name:14s}: {hits} hit(s), {len(new_b)} bytes")
        assert hits >= 1

    tmp = TARGET_EXE.with_suffix(".tmp.exe")
    tmp.write_bytes(brand(data))
    update_pe_icons(tmp, (CUR_ASSETS / "icon.ico").read_bytes(), (CUR_ASSETS / "icon-off.ico").read_bytes())
    if stage:
        return tmp
    restart(tmp, zoom)


def restart(tmp=None, zoom=None):
    # Stop only this installation. Its Python bridge exits when the kernel exits.
    launcher = WS / "Sona.exe"
    if not launcher.is_file():
        raise FileNotFoundError(launcher)
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", """
        $ErrorActionPreference = 'Stop'
        Get-Process -Name sayhand,sayhand.pre-motion,sayhand.before-size -ErrorAction SilentlyContinue |
            Where-Object { $_.Path -in @($env:SONA_KERNEL, $env:SONA_OLD, $env:SONA_BACKUP) } |
            ForEach-Object {
                $_.Kill()
                if (-not $_.WaitForExit(5000)) { throw 'Sona did not exit' }
                Start-Sleep -Milliseconds 1500
            }
        exit 0
    """], env={**os.environ, "SONA_KERNEL": str(TARGET_EXE), "SONA_OLD": str(TARGET_EXE.with_suffix(".pre-motion.bak")), "SONA_BACKUP": str(TARGET_EXE.with_suffix(".before-size.bak"))}, check=True,
        creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        if tmp is not None:
            tmp.replace(TARGET_EXE)
            SIZE_FILE.write_text(str(zoom), encoding="ascii")
    finally:
        if TARGET_EXE.exists():
            subprocess.Popen([str(launcher)], cwd=WS)
    verify_restart()
    import runpy
    runpy.run_path(str(WS / "ui" / "sona_tray.py"))["refresh_installed"](WS)
    print(f"Running {TARGET_EXE}")


def verify_restart():
    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", """
        $deadline = [DateTime]::UtcNow.AddSeconds(15)
        $lastPid = 0
        do {
            Start-Sleep -Milliseconds 600
            $kernel = Get-Process -Name sayhand -ErrorAction SilentlyContinue |
                Where-Object { $_.Path -eq $env:SONA_KERNEL } | Select-Object -First 1
            if ($kernel -and $kernel.Id -eq $lastPid) {
                try {
                    $r = Invoke-WebRequest -UseBasicParsing -Uri http://127.0.0.1:18765/health -TimeoutSec 1 -ErrorAction Stop
                    if ($r.StatusCode -eq 200) { exit 0 }
                } catch {}
            }
            $lastPid = $kernel.Id
        } while ([DateTime]::UtcNow -lt $deadline)
        if ($kernel) { exit 2 }
        exit 3
    """], env={**os.environ, "SONA_KERNEL": str(TARGET_EXE)},
        creationflags=subprocess.CREATE_NO_WINDOW, timeout=25)
    if result.returncode:
        raise RuntimeError("Sona 已启动，离线语音服务未通过检查" if result.returncode == 2
                           else "未检测到本项目的 Sona 进程，无法确认重启成功")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--restart-only", action="store_true")
    if parser.parse_args().restart_only:
        restart()
    else:
        main()
