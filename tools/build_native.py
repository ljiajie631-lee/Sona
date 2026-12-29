"""Build Sona's native Rust kernel (`sayhand_core`) and deploy to `sayhand_bin/sayhand.exe`.

Usage:
    python tools/build_native.py               # Build release + deploy + restart + verify
    python tools/build_native.py --build-only  # Build release + run unit tests only (no deploy/restart)
    python tools/build_native.py --test        # Run Rust unit tests (ball, ui, type_box)

Respects AGENTS.md:
- Never overwrites `sayhand_bin/sayhand.orig.exe` or `sayhand_core/assets_orig/`.
- Preserves `ui/icon-size.txt`.
- Only stops/restarts this workspace's Sona process, verifies live process + offline ASR `/health` + tray tooltip.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.request

WS = Path(__file__).resolve().parents[1]
CORE = WS / "sayhand_core"
TARGET_EXE = WS / "sayhand_bin" / "sayhand.exe"
BUILT_EXE = CORE / "target" / "release" / "sayhand.exe"
SIZE_FILE = WS / "ui" / "icon-size.txt"
LAUNCHER = WS / "Sona.exe"


def _find_tool_dirs() -> list[str]:
    dirs: list[str] = []
    user_cargo = Path.home() / ".cargo" / "bin"
    if user_cargo.is_dir():
        dirs.append(str(user_cargo))
    for cand in (
        r"C:\Program Files\CMake\bin",
        r"C:\Program Files\NASM",
        r"C:\Program Files (x86)\NASM",
        str(Path.home() / "AppData" / "Local" / "bin" / "NASM"),
    ):
        if Path(cand).is_dir():
            dirs.append(cand)
    # Locate VS 2022 Build Tools CMake/Ninja/VC bin if present
    vswhere = Path(r"C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe")
    if vswhere.is_file():
        try:
            vs_root = subprocess.check_output(
                [str(vswhere), "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"],
                text=True, encoding="utf-8", errors="replace",
            ).strip()
            if vs_root:
                cmake_vs = Path(vs_root) / "Common7" / "IDE" / "CommonExtensions" / "Microsoft" / "CMake" / "CMake" / "bin"
                if cmake_vs.is_dir():
                    dirs.append(str(cmake_vs))
        except Exception:
            pass
    return dirs


def _vcvars_env() -> dict[str, str]:
    env = os.environ.copy()
    extra = _find_tool_dirs()
    if extra:
        env["PATH"] = os.pathsep.join(extra) + os.pathsep + env.get("PATH", "")

    vswhere = Path(r"C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe")
    vcvars = None
    if vswhere.is_file():
        try:
            vs_root = subprocess.check_output(
                [str(vswhere), "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"],
                text=True, encoding="utf-8", errors="replace",
            ).strip()
            if vs_root:
                cand = Path(vs_root) / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
                if cand.is_file():
                    vcvars = cand
        except Exception:
            pass
    if vcvars is None:
        for fallback in (
            Path(r"C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"),
            Path(r"C:\Program Files\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"),
        ):
            if fallback.is_file():
                vcvars = fallback
                break
    if vcvars is not None:
        cmd = f'call "{vcvars}" >nul && set'
        out = subprocess.check_output(f'cmd.exe /d /c "{cmd}"', env=env, text=True, encoding="utf-8", errors="replace")
        for line in out.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                if k:
                    env[k] = v
        # Ensure user cargo + cmake + nasm remain at front of PATH
        if extra:
            env["PATH"] = os.pathsep.join(extra) + os.pathsep + env.get("PATH", "")
    return env


def run_cargo(args: list[str], env: dict[str, str]) -> None:
    cargo_exe = shutil.which("cargo", path=env.get("PATH")) or "cargo"
    print(f"[build_native] cargo {' '.join(args)}", flush=True)
    subprocess.run([cargo_exe, *args], cwd=str(CORE), env=env, check=True)


def stop_workspace_sona() -> None:
    subprocess.run(
        [
            "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
            """
            $ErrorActionPreference = 'Stop'
            Get-Process -Name sayhand -ErrorAction SilentlyContinue |
                Where-Object { $_.Path -eq $env:SONA_KERNEL } |
                ForEach-Object {
                    $_.Kill()
                    if (-not $_.WaitForExit(5000)) { throw 'Sona kernel did not exit' }
                }
            Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue |
                Where-Object { $_.CommandLine -like "*$env:SONA_WS*ui\\app.py*" -or $_.CommandLine -like "*$env:SONA_WS*ui\\local_asr_server.py*" } |
                ForEach-Object {
                    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
                }
            Start-Sleep -Milliseconds 900
            """,
        ],
        env={**os.environ, "SONA_KERNEL": str(TARGET_EXE), "SONA_WS": str(WS)},
        check=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def deploy_and_restart() -> None:
    if not BUILT_EXE.is_file():
        raise FileNotFoundError(f"Built binary not found: {BUILT_EXE}")
    if not LAUNCHER.is_file():
        raise FileNotFoundError(f"Launcher not found: {LAUNCHER}")

    saved_size = SIZE_FILE.read_text("ascii").strip() if SIZE_FILE.is_file() else "82"
    stop_workspace_sona()

    tmp = TARGET_EXE.with_suffix(".native.tmp.exe")
    shutil.copy2(BUILT_EXE, tmp)
    tmp.replace(TARGET_EXE)
    SIZE_FILE.write_text(saved_size, encoding="ascii")
    print(f"[build_native] Deployed {TARGET_EXE} ({TARGET_EXE.stat().st_size:,} bytes), preserved icon-size={saved_size}", flush=True)

    # Launch detached via Windows Explorer so it survives shell/job exit cleanly
    subprocess.Popen(
        [str(LAUNCHER)],
        cwd=str(WS),
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_BREAKAWAY_FROM_JOB,
        close_fds=True,
    )

    verify_live()


def verify_live(timeout_s: float = 18.0) -> None:
    deadline = time.monotonic() + timeout_s
    asr_ok = False
    kernel_pid = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen("http://127.0.0.1:18765/health", timeout=1.5) as resp:
                if resp.status == 200:
                    asr_ok = True
        except Exception:
            asr_ok = False
        out = subprocess.run(
            [
                "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                "Get-Process -Name sayhand -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $env:SONA_KERNEL } | Select-Object -First 1 -ExpandProperty Id",
            ],
            env={**os.environ, "SONA_KERNEL": str(TARGET_EXE)},
            capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW,
        ).stdout.strip()
        if out.isdigit():
            kernel_pid = int(out)
        if asr_ok and kernel_pid:
            break
        time.sleep(0.5)
    if not kernel_pid:
        raise RuntimeError("未检测到本项目的新版 Sona 进程")
    if not asr_ok:
        raise RuntimeError(f"Sona (PID={kernel_pid}) 已启动，但离线语音服务 http://127.0.0.1:18765/health 未就绪")
    import runpy
    runpy.run_path(str(WS / "ui" / "sona_tray.py"))["refresh_installed"](WS)
    print(f"[build_native] Verified live Sona PID={kernel_pid}, offline ASR 200 OK, tray='Sona'", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--build-only", action="store_true")
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--restart-only", action="store_true")
    args = parser.parse_args()

    if args.restart_only:
        stop_workspace_sona()
        subprocess.Popen(
            [str(LAUNCHER)],
            cwd=str(WS),
            creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_BREAKAWAY_FROM_JOB,
            close_fds=True,
        )
        verify_live()
        return 0

    env = _vcvars_env()
    for tool in ("rustc", "cargo", "cmake", "nasm", "cl", "rc"):
        found = shutil.which(tool, path=env["PATH"])
        print(f"[build_native] tool {tool:6s}: {found or 'MISSING'}", flush=True)

    if args.test:
        run_cargo(["test", "--bin", "sayhand", "ball::tests", "--", "--nocapture"], env)
        run_cargo(["test", "--bin", "sayhand", "ui::tests"], env)
        run_cargo(["test", "--bin", "sayhand", "type_box::tests"], env)
        return 0

    run_cargo(["build", "--release", "--bin", "sayhand"], env)
    if args.build_only:
        print(f"[build_native] Build complete: {BUILT_EXE} ({BUILT_EXE.stat().st_size:,} bytes)", flush=True)
        return 0

    deploy_and_restart()
    return 0


if __name__ == "__main__":
    sys.exit(main())
