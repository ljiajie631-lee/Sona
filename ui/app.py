"""Sona Windows entrypoint launched by Sona.exe.

Starts the local offline ASR HTTP/WebSocket bridge and launches the native Rust kernel (`sayhand_bin/sayhand.exe`).
"""
from __future__ import annotations

import os
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent


def main(argv: list[str] | None = None) -> int:
    os.chdir(HERE)
    args = list(sys.argv[1:] if argv is None else argv)
    native = runpy.run_path(str(HERE / "sonadesk_native.py"))
    return int(native["run_native_sonadesk"](extra_args=args))


if __name__ == "__main__":
    sys.exit(main())
