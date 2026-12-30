"""Locate the local offline speech runtime directory (`voice.py` + ONNX ASR models)."""
from __future__ import annotations

import os
from pathlib import Path


def runtime_dir() -> Path:
    configured = os.environ.get("SONADESK_RUNTIME")
    if configured:
        return Path(configured).resolve()
    here = Path(__file__).resolve().parent
    if (here / "voice.py").is_file() and (here / "xasr").is_dir():
        return here
    return here.parent / "runtime"


def missing_voice_files(root: Path) -> list[str]:
    required = (
        "voice.py",
        "xasr/tokens.txt",
        "xasr/encoder.int8.onnx",
        "xasr/decoder.onnx",
        "xasr/joiner.int8.onnx",
        "voicepkgs/opencc/__init__.py",
        "voicepkgs/sounddevice.py",
        "voicepkgs/numpy/__init__.py",
        "voicepkgs/sherpa_onnx/__init__.py",
    )
    return [name for name in required if not (root / name).is_file()]
