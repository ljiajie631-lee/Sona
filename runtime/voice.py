"""Local X-ASR, Whisper and Vosk engines for the Sona speech bridge."""
import os
from pathlib import Path
import re
import sys
import threading

ROOT = Path(os.environ.get("SONADESK_RUNTIME") or Path(__file__).resolve().parent).resolve()
PACKAGES = str(ROOT / "voicepkgs")
if PACKAGES not in sys.path:
    sys.path.insert(0, PACKAGES)

from opencc import OpenCC

_to_simplified = OpenCC("t2s")
_engines = {}
_lock = threading.RLock()


def clean(text):
    normalized = re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", (text or "").strip())
    return _to_simplified.convert(normalized) if normalized and not normalized.isascii() else normalized


def _load(key):
    if key == "Vosk":
        import vosk
        vosk.SetLogLevel(-1)
        return ("vosk", vosk.Model(str(ROOT / "vosk-model-small-cn-0.22")))
    import sherpa_onnx as so
    if key == "X-ASR":
        root = ROOT / "xasr"
        return ("xasr", so.OnlineRecognizer.from_transducer(
            tokens=str(root / "tokens.txt"),
            encoder=str(root / "encoder.int8.onnx"),
            decoder=str(root / "decoder.onnx"),
            joiner=str(root / "joiner.int8.onnx"),
            num_threads=3, sample_rate=16000, feature_dim=80,
            enable_endpoint_detection=True, decoding_method="greedy_search",
            provider="cpu",
        ))
    if key in ("auto", "en", "zh"):
        root = ROOT / "whisper"
        return ("whisper", so.OfflineRecognizer.from_whisper(
            encoder=str(root / "base-encoder.int8.onnx"),
            decoder=str(root / "base-decoder.int8.onnx"),
            tokens=str(root / "base-tokens.txt"),
            language="" if key == "auto" else key,
            task="transcribe", num_threads=3, provider="cpu",
        ))
    raise ValueError(f"Unknown local model: {key}")


def _get_engine(key):
    with _lock:
        if key not in _engines:
            _engines[key] = _load(key)
        return _engines[key]


def warmup(key="X-ASR"):
    _get_engine(key)
