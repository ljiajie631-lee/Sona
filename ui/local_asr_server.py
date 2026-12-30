"""Local offline streaming ASR server connecting runtime/voice.py to native Sona.

Speaks Sona's native custom-speech protocols on http://127.0.0.1:18765/v1:
- WS  /v1/realtime?intent=transcription  (Way::Line — live streaming while holding talk key)
- POST /v1/audio/transcriptions          (Way::Form — multipart WAV fallback & Whisper/Vosk)
- GET  /v1/models                        (OpenAI-compatible model listing)
- GET  /health                           (liveness probe)

Zero extra third-party server dependencies: pure Python stdlib asyncio + RFC 6455 WebSocket,
loading the bundled offline X-ASR / Whisper / Vosk models via runtime voice.py.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import runpy
import struct
import sys
import threading
import time
import wave

HERE = Path(__file__).resolve().parent
# Source checkouts and embedded Python both use the same local dependencies.
_packages = Path(os.environ.get("SONADESK_RUNTIME") or HERE.parent / "runtime") / "voicepkgs"
if _packages.is_dir() and str(_packages) not in sys.path:
    sys.path.insert(0, str(_packages))

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 18765
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

MODEL_MAP = {
    "sonadesk-xasr-streaming": "X-ASR",
    "x-asr": "X-ASR",
    "xasr": "X-ASR",
    "sonadesk-whisper-auto": "auto",
    "whisper-auto": "auto",
    "sonadesk-whisper-zh": "zh",
    "whisper-zh": "zh",
    "sonadesk-whisper-en": "en",
    "whisper-en": "en",
    "sonadesk-vosk": "Vosk",
    "vosk": "Vosk",
}

ADVERTISED_MODELS = (
    "sonadesk-xasr-streaming",
    "sonadesk-whisper-auto",
    "sonadesk-whisper-zh",
    "sonadesk-whisper-en",
    "sonadesk-vosk",
)

_VOICE_LOCK = threading.Lock()
_VOICE_MOD = None
_DECODE_LOCK = threading.Lock()
_HOTWORDS_PATH = HERE / "asr_hotwords.json"
_HOTWORDS_LOCK = threading.Lock()
_HOTWORDS_CACHE: dict[str, object] = {"mtime": None, "rules": []}
_WARMUP_STATE: dict[str, object] = {"warmed": False, "warmup_ms": None, "model": None}


def _compile_hotword_rules(mapping: dict[str, str]) -> list[tuple[re.Pattern[str], str]]:
    pairs = [
        (str(k).strip(), str(v).strip())
        for k, v in mapping.items()
        if str(k).strip() and str(v).strip()
    ]
    pairs.sort(key=lambda kv: len(kv[0]), reverse=True)
    rules: list[tuple[re.Pattern[str], str]] = []
    for src, dst in pairs:
        esc = re.escape(src)
        if src.isascii():
            pat = re.compile(rf"(?<![A-Za-z0-9]){esc}(?![A-Za-z0-9])", re.IGNORECASE)
        else:
            pat = re.compile(esc, re.IGNORECASE)
        rules.append((pat, dst))
    return rules


def load_hotwords(path: Path | None = None) -> list[tuple[re.Pattern[str], str]]:
    target = path or _HOTWORDS_PATH
    try:
        mtime = target.stat().st_mtime
    except OSError:
        return []
    if path is not None:
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            raw = data.get("replacements") if isinstance(data, dict) else {}
            return _compile_hotword_rules(raw if isinstance(raw, dict) else {})
        except Exception:
            return []
    with _HOTWORDS_LOCK:
        if _HOTWORDS_CACHE["mtime"] == mtime:
            return _HOTWORDS_CACHE["rules"]  # type: ignore[return-value]
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            raw = data.get("replacements") if isinstance(data, dict) else {}
            rules = _compile_hotword_rules(raw if isinstance(raw, dict) else {})
        except Exception:
            rules = []
        _HOTWORDS_CACHE["mtime"] = mtime
        _HOTWORDS_CACHE["rules"] = rules
        return rules


def apply_hotwords(text: str, path: Path | None = None) -> str:
    if not text:
        return ""
    out = text
    for pat, dst in load_hotwords(path):
        out = pat.sub(dst, out)
    return out


def resolve_voice_path() -> Path:
    local = HERE / "voice.py"
    if local.is_file():
        return local
    dictation = HERE / "dictation.py"
    if dictation.is_file():
        rt = Path(runpy.run_path(str(dictation))["runtime_dir"]())
        cand = rt / "voice.py"
        if cand.is_file():
            return cand
    bundled = HERE.parent / "runtime" / "voice.py"
    if bundled.is_file():
        return bundled
    raise FileNotFoundError("未找到 Sona 离线语音引擎 runtime/voice.py，请重新安装完整版")


def get_voice_module():
    global _VOICE_MOD
    with _VOICE_LOCK:
        if _VOICE_MOD is None:
            _VOICE_MOD = runpy.run_path(str(resolve_voice_path()))
        return _VOICE_MOD


def resolve_model_key(model_name: str | None) -> str:
    raw = (model_name or "").strip().lower()
    if raw in MODEL_MAP:
        return MODEL_MAP[raw]
    if "vosk" in raw:
        return "Vosk"
    if "whisper" in raw:
        if raw.endswith("-en") or raw.endswith("_en"):
            return "en"
        if raw.endswith("-zh") or raw.endswith("_zh"):
            return "zh"
        return "auto"
    return "X-ASR"


def clean_text(text: str) -> str:
    try:
        cleaned = get_voice_module()["clean"](text)
    except Exception:
        cleaned = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", (text or "").strip()).strip(
            "，。！？、,.!? "
        )
    return apply_hotwords(cleaned)


def join_segments(segments: list[str], tail: str = "") -> str:
    parts = [s.strip() for s in segments if s and s.strip()]
    if tail and tail.strip():
        parts.append(tail.strip())
    out = ""
    for part in parts:
        if out and out[-1].isascii() and out[-1].isalnum() and part[0].isascii() and part[0].isalnum():
            out += " " + part
        else:
            out += part
    return clean_text(out)


def pcm16_to_float32_16k(pcm_bytes: bytes, sample_rate: int, channels: int = 1):
    import numpy as np

    if not pcm_bytes:
        return np.zeros(0, dtype=np.float32)
    usable = len(pcm_bytes) - (len(pcm_bytes) % (2 * max(1, channels)))
    if usable <= 0:
        return np.zeros(0, dtype=np.float32)
    arr = np.frombuffer(pcm_bytes[:usable], dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        arr = arr.reshape(-1, channels).mean(axis=1)
    if sample_rate == 16000 or len(arr) == 0:
        return arr
    dst_len = max(1, int(round(len(arr) * 16000.0 / float(sample_rate))))
    src_x = np.linspace(0.0, 1.0, len(arr), endpoint=False)
    dst_x = np.linspace(0.0, 1.0, dst_len, endpoint=False)
    return np.interp(dst_x, src_x, arr).astype(np.float32)


def float32_to_pcm16_bytes(samples) -> bytes:
    import numpy as np

    if len(samples) == 0:
        return b""
    clipped = np.clip(samples * 32768.0, -32768.0, 32767.0).astype("<i2")
    return clipped.tobytes()


def warmup_offline_asr(model_name: str = "sonadesk-xasr-streaming") -> bool:
    t0 = time.perf_counter()
    try:
        mod = get_voice_module()
        key = resolve_model_key(model_name)
        mod["warmup"](key)
        engine = mod["_get_engine"](key)
        # Run a tiny dummy silence pass so ONNX Runtime threadpool & kernels are hot before first speech.
        if engine and engine[0] == "xasr":
            import numpy as np

            with _DECODE_LOCK:
                rec = engine[1]
                stream = rec.create_stream()
                stream.accept_waveform(16000, np.zeros(2400, dtype=np.float32))
                stream.input_finished()
                while rec.is_ready(stream):
                    rec.decode_stream(stream)
        _WARMUP_STATE["warmed"] = True
        _WARMUP_STATE["warmup_ms"] = int((time.perf_counter() - t0) * 1000)
        _WARMUP_STATE["model"] = key
        return True
    except Exception:
        return False


def transcribe_samples_16k(samples, model_name: str = "sonadesk-xasr-streaming") -> str:
    import numpy as np

    if len(samples) == 0:
        return ""
    mod = get_voice_module()
    key = resolve_model_key(model_name)
    engine = mod["_get_engine"](key)
    kind = engine[0]

    with _DECODE_LOCK:
        if kind == "xasr":
            rec = engine[1]
            stream = rec.create_stream()
            segments: list[str] = []
            step = 1600
            for off in range(0, len(samples), step):
                stream.accept_waveform(16000, samples[off : off + step])
                while rec.is_ready(stream):
                    rec.decode_stream(stream)
                if rec.is_endpoint(stream):
                    seg = clean_text(rec.get_result(stream))
                    if seg:
                        segments.append(seg)
                    rec.reset(stream)
            stream.accept_waveform(16000, np.zeros(8000, dtype=np.float32))
            stream.input_finished()
            while rec.is_ready(stream):
                rec.decode_stream(stream)
            tail = clean_text(rec.get_result(stream))
            return join_segments(segments, tail)

        if kind == "whisper":
            rec = engine[1]
            segments = []
            chunk_len = 16000 * 19
            for off in range(0, len(samples), chunk_len):
                piece = samples[off : off + chunk_len]
                if len(piece) == 0:
                    continue
                stream = rec.create_stream()
                stream.accept_waveform(16000, piece)
                rec.decode_stream(stream)
                seg = clean_text(stream.result.text)
                if seg:
                    segments.append(seg)
            return join_segments(segments)

        # Vosk
        import vosk

        rec = vosk.KaldiRecognizer(engine[1], 16000)
        pcm = float32_to_pcm16_bytes(samples)
        segments = []
        for off in range(0, len(pcm), 3200):
            if rec.AcceptWaveform(pcm[off : off + 3200]):
                txt = clean_text(json.loads(rec.Result()).get("text", ""))
                if txt:
                    segments.append(txt)
        tail = clean_text(json.loads(rec.FinalResult()).get("text", ""))
        return join_segments(segments, tail)


def transcribe_wav_bytes(wav_bytes: bytes, model_name: str = "sonadesk-xasr-streaming") -> str:
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        rate = wf.getframerate()
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        frames = wf.readframes(wf.getnframes())
    if sampwidth != 2:
        raise ValueError(f"Unsupported WAV sample width: {sampwidth}")
    samples = pcm16_to_float32_16k(frames, rate, channels)
    return transcribe_samples_16k(samples, model_name=model_name)


class StreamingSession:
    """Per-WebSocket incremental offline recognizer supporting multi-utterance reuse."""

    def __init__(self, model_name: str = "sonadesk-xasr-streaming", sample_rate: int = 24000):
        self.model_name = model_name
        self.sample_rate = max(8000, int(sample_rate or 24000))
        self._engine = None
        self._kind = ""
        self._stream = None
        self._vosk_rec = None
        self._whisper_chunks: list = []
        self._segments: list[str] = []
        self._last_emitted = ""

    def configure(self, model_name: str | None = None, sample_rate: int | None = None):
        if model_name:
            self.model_name = model_name
        if sample_rate:
            self.sample_rate = max(8000, int(sample_rate))
        self.reset()

    def _ensure_ready(self):
        if self._engine is None:
            mod = get_voice_module()
            self._engine = mod["_get_engine"](resolve_model_key(self.model_name))
            self._kind = self._engine[0]
        if self._kind == "xasr" and self._stream is None:
            self._stream = self._engine[1].create_stream()
        elif self._kind == "vosk" and self._vosk_rec is None:
            import vosk

            self._vosk_rec = vosk.KaldiRecognizer(self._engine[1], 16000)

    def reset(self):
        self._segments.clear()
        self._whisper_chunks.clear()
        self._last_emitted = ""
        self._stream = None
        self._vosk_rec = None

    def append_pcm16(self, pcm_bytes: bytes) -> str | None:
        if not pcm_bytes:
            return None
        self._ensure_ready()
        samples = pcm16_to_float32_16k(pcm_bytes, self.sample_rate, 1)
        if len(samples) == 0:
            return None

        with _DECODE_LOCK:
            if self._kind == "xasr":
                rec = self._engine[1]
                self._stream.accept_waveform(16000, samples)
                while rec.is_ready(self._stream):
                    rec.decode_stream(self._stream)
                cur = clean_text(rec.get_result(self._stream))
                if rec.is_endpoint(self._stream):
                    if cur:
                        self._segments.append(cur)
                    rec.reset(self._stream)
                    cur = ""
                combined = join_segments(self._segments, cur)
                if combined and combined != self._last_emitted:
                    self._last_emitted = combined
                    return combined
                return None

            if self._kind == "vosk":
                pcm16k = float32_to_pcm16_bytes(samples)
                if self._vosk_rec.AcceptWaveform(pcm16k):
                    seg = clean_text(json.loads(self._vosk_rec.Result()).get("text", ""))
                    if seg:
                        self._segments.append(seg)
                    cur = ""
                else:
                    cur = clean_text(json.loads(self._vosk_rec.PartialResult()).get("partial", ""))
                combined = join_segments(self._segments, cur)
                if combined and combined != self._last_emitted:
                    self._last_emitted = combined
                    return combined
                return None

            # Whisper offline: buffer until commit
            self._whisper_chunks.append(samples)
            return None

    def commit(self) -> str:
        import numpy as np

        self._ensure_ready()
        try:
            with _DECODE_LOCK:
                if self._kind == "xasr":
                    rec = self._engine[1]
                    self._stream.accept_waveform(16000, np.zeros(4800, dtype=np.float32))
                    self._stream.input_finished()
                    while rec.is_ready(self._stream):
                        rec.decode_stream(self._stream)
                    tail = clean_text(rec.get_result(self._stream))
                    return join_segments(self._segments, tail)

                if self._kind == "vosk":
                    tail = clean_text(json.loads(self._vosk_rec.FinalResult()).get("text", ""))
                    return join_segments(self._segments, tail)

                if not self._whisper_chunks:
                    return ""
                audio = np.concatenate(self._whisper_chunks)
                rec = self._engine[1]
                segs: list[str] = []
                chunk_len = 16000 * 19
                for off in range(0, len(audio), chunk_len):
                    piece = audio[off : off + chunk_len]
                    if len(piece) == 0:
                        continue
                    stream = rec.create_stream()
                    stream.accept_waveform(16000, piece)
                    rec.decode_stream(stream)
                    seg = clean_text(stream.result.text)
                    if seg:
                        segs.append(seg)
                return join_segments(segs)
        finally:
            self.reset()


# ---------------------------------------------------------------------------
# Pure-stdlib HTTP/1.1 + RFC 6455 WebSocket server
# ---------------------------------------------------------------------------

def _extract_boundary(content_type: str) -> bytes | None:
    m = re.search(r"boundary=(?:\"([^\"]+)\"|([^;\s]+))", content_type or "", re.IGNORECASE)
    if not m:
        return None
    raw = m.group(1) or m.group(2)
    return raw.encode("latin-1")


def parse_multipart_form(body: bytes, content_type: str) -> tuple[dict[str, str], dict[str, bytes]]:
    fields: dict[str, str] = {}
    files: dict[str, bytes] = {}
    boundary = _extract_boundary(content_type)
    if not boundary:
        return fields, files
    delim = b"--" + boundary
    for part in body.split(delim)[1:]:
        if part.startswith(b"--"):
            break
        if part.startswith(b"\r\n"):
            part = part[2:]
        if part.endswith(b"\r\n"):
            part = part[:-2]
        sep = part.find(b"\r\n\r\n")
        if sep < 0:
            continue
        head = part[:sep].decode("latin-1", errors="replace")
        payload = part[sep + 4 :]
        m_name = re.search(r'name="([^"]+)"', head)
        if not m_name:
            continue
        name = m_name.group(1)
        if 'filename="' in head:
            files[name] = payload
        else:
            fields[name] = payload.decode("utf-8", errors="replace").strip()
    return fields, files


def _ws_encode_frame(opcode: int, payload: bytes) -> bytes:
    header = bytearray([0x80 | (opcode & 0x0F)])
    n = len(payload)
    if n < 126:
        header.append(n)
    elif n < 65536:
        header.append(126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", n))
    return bytes(header) + payload


def _unmask_bytes(data: bytes, mask: bytes) -> bytes:
    if not data:
        return b""
    try:
        import numpy as np

        arr = np.frombuffer(data, dtype=np.uint8)
        m = np.frombuffer(mask, dtype=np.uint8)
        idx = np.arange(len(arr)) & 3
        return np.bitwise_xor(arr, m[idx]).tobytes()
    except Exception:
        return bytes(b ^ mask[i & 3] for i, b in enumerate(data))


async def _ws_read_frame(reader: asyncio.StreamReader) -> tuple[bool, int, bytes] | None:
    try:
        head = await reader.readexactly(2)
    except asyncio.IncompleteReadError:
        return None
    b1, b2 = head[0], head[1]
    fin = bool(b1 & 0x80)
    opcode = b1 & 0x0F
    masked = bool(b2 & 0x80)
    length = b2 & 0x7F
    if length == 126:
        length = struct.unpack("!H", await reader.readexactly(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", await reader.readexactly(8))[0]
    mask = await reader.readexactly(4) if masked else b""
    payload = await reader.readexactly(length) if length > 0 else b""
    if masked:
        payload = _unmask_bytes(payload, mask)
    return fin, opcode, payload


async def _ws_read_message(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> tuple[int, bytes] | None:
    buf = bytearray()
    msg_opcode = None
    while True:
        frame = await _ws_read_frame(reader)
        if frame is None:
            return None
        fin, opcode, payload = frame
        if opcode == 0x8:  # Close
            try:
                writer.write(_ws_encode_frame(0x8, payload[:2]))
                await writer.drain()
            except Exception:
                pass
            return None
        if opcode == 0x9:  # Ping
            writer.write(_ws_encode_frame(0xA, payload))
            await writer.drain()
            continue
        if opcode == 0xA:  # Pong
            continue
        if opcode != 0x0:
            msg_opcode = opcode
            buf.clear()
        buf.extend(payload)
        if fin and msg_opcode is not None:
            return msg_opcode, bytes(buf)


def _http_response(status: int, reason: str, payload: dict) -> bytes:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    head = (
        f"HTTP/1.1 {status} {reason}\r\n"
        f"Content-Type: application/json; charset=utf-8\r\n"
        f"Content-Length: {len(body)}\r\n"
        f"Connection: close\r\n\r\n"
    ).encode("ascii")
    return head + body


class LocalASRServer:
    """Background asyncio server providing local offline Sona speech endpoints."""

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        transcribe_wav_fn=None,
        session_factory=None,
    ):
        self.host = host
        self.port = int(port)
        self._transcribe_wav = transcribe_wav_fn or transcribe_wav_bytes
        self._session_factory = session_factory or StreamingSession
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server: asyncio.AbstractServer | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._error: Exception | None = None

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}/v1"

    def start(self, warmup: bool = True, timeout: float = 5.0) -> int:
        if self._thread is not None and self._thread.is_alive():
            return self.port
        self._ready.clear()
        self._error = None
        self._thread = threading.Thread(target=self._run_loop, name="sonadesk-local-asr", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout=timeout):
            raise TimeoutError("本地离线语音服务启动超时")
        if self._error is not None:
            raise self._error
        if warmup:
            threading.Thread(target=warmup_offline_asr, daemon=True).start()
        return self.port

    def stop(self):
        loop = self._loop
        srv = self._server
        if loop is not None and not loop.is_closed():
            def _shutdown():
                if srv is not None:
                    srv.close()
                loop.stop()

            try:
                loop.call_soon_threadsafe(_shutdown)
            except RuntimeError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None

    def _run_loop(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            srv = loop.run_until_complete(
                asyncio.start_server(self._handle_client, self.host, self.port, limit=16 * 1024 * 1024)
            )
            self._server = srv
            sock = srv.sockets[0]
            self.port = sock.getsockname()[1]
            self._ready.set()
            loop.run_forever()
        except Exception as exc:
            self._error = exc
            self._ready.set()
        finally:
            try:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.close()
            except Exception:
                pass
            self._loop = None
            self._server = None

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            raw_head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=15.0)
        except Exception:
            writer.close()
            return

        lines = raw_head[:-4].decode("latin-1", errors="replace").split("\r\n")
        if not lines:
            writer.close()
            return
        req_parts = lines[0].split(" ")
        if len(req_parts) < 2:
            writer.close()
            return
        method = req_parts[0].upper()
        target = req_parts[1]
        path = target.split("?", 1)[0].rstrip("/") or "/"

        headers: dict[str, str] = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        if headers.get("upgrade", "").lower() == "websocket":
            await self._handle_websocket(reader, writer, headers)
            return

        body = b""
        content_len = int(headers.get("content-length", "0") or "0")
        if content_len > 0:
            try:
                body = await asyncio.wait_for(reader.readexactly(content_len), timeout=30.0)
            except Exception:
                writer.close()
                return
        elif "chunked" in headers.get("transfer-encoding", "").lower():
            chunks = bytearray()
            try:
                while True:
                    sz_line = await reader.readuntil(b"\r\n")
                    sz = int(sz_line.strip().split(b";", 1)[0], 16)
                    if sz == 0:
                        await reader.readuntil(b"\r\n")
                        break
                    chunks.extend(await reader.readexactly(sz))
                    await reader.readexactly(2)
                body = bytes(chunks)
            except Exception:
                writer.close()
                return

        try:
            if method == "GET" and path in ("/health", "/v1/health"):
                resp = _http_response(
                    200,
                    "OK",
                    {
                        "status": "ok",
                        "warmed": bool(_WARMUP_STATE["warmed"]),
                        "warmup_ms": _WARMUP_STATE["warmup_ms"],
                        "hotwords": len(load_hotwords()),
                        "models": list(ADVERTISED_MODELS),
                    },
                )
            elif method == "GET" and path in ("/v1/models", "/models"):
                resp = _http_response(
                    200,
                    "OK",
                    {
                        "object": "list",
                        "data": [{"id": mid, "object": "model", "owned_by": "sonadesk-offline"} for mid in ADVERTISED_MODELS],
                    },
                )
            elif method == "GET" and path.endswith("/realtime"):
                resp = _http_response(200, "OK", {"status": "ready"})
            elif method == "POST" and (path.endswith("/audio/transcriptions") or path.endswith("/tools/asr")):
                fields, files = parse_multipart_form(body, headers.get("content-type", ""))
                wav_data = files.get("file") or next(iter(files.values()), b"")
                model_name = fields.get("model", "sonadesk-xasr-streaming")
                if not wav_data:
                    resp = _http_response(400, "Bad Request", {"error": {"message": "missing audio file"}})
                else:
                    text = await asyncio.to_thread(self._transcribe_wav, wav_data, model_name)
                    resp = _http_response(200, "OK", {"text": text})
            else:
                resp = _http_response(404, "Not Found", {"error": {"message": f"unknown path: {path}"}})
        except Exception as exc:
            resp = _http_response(500, "Internal Server Error", {"error": {"message": str(exc)}})

        try:
            writer.write(resp)
            await writer.drain()
        finally:
            writer.close()

    async def _handle_websocket(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        headers: dict[str, str],
    ):
        ws_key = headers.get("sec-websocket-key", "")
        if not ws_key:
            writer.write(_http_response(400, "Bad Request", {"error": {"message": "missing Sec-WebSocket-Key"}}))
            await writer.drain()
            writer.close()
            return

        accept = base64.b64encode(hashlib.sha1((ws_key + WS_GUID).encode("ascii")).digest()).decode("ascii")
        handshake = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
        ).encode("ascii")
        writer.write(handshake)
        await writer.drain()

        session = self._session_factory()
        item_seq = 0

        async def send_json(obj: dict):
            data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            writer.write(_ws_encode_frame(0x1, data))
            await writer.drain()

        try:
            while True:
                msg = await _ws_read_message(reader, writer)
                if msg is None:
                    break
                opcode, payload = msg
                if opcode != 0x1:
                    continue
                try:
                    ev = json.loads(payload.decode("utf-8"))
                except Exception:
                    continue
                ev_type = ev.get("type", "")
                if ev_type == "session.update":
                    sess = ev.get("session") or {}
                    inp = (sess.get("audio") or {}).get("input") or {}
                    fmt = inp.get("format") or {}
                    trans = inp.get("transcription") or {}
                    rate = fmt.get("rate") or sess.get("sample_rate") or 24000
                    model_name = trans.get("model") or "sonadesk-xasr-streaming"
                    session.configure(model_name=model_name, sample_rate=int(rate))
                    await send_json({"type": "session.updated", "session": {"model": model_name, "rate": int(rate)}})
                elif ev_type == "input_audio_buffer.append":
                    b64 = ev.get("audio") or ""
                    if b64:
                        pcm = base64.b64decode(b64)
                        partial = await asyncio.to_thread(session.append_pcm16, pcm)
                        if partial:
                            await send_json(
                                {
                                    "type": "conversation.item.input_audio_transcription.text",
                                    "text": partial,
                                    "stash": "",
                                }
                            )
                elif ev_type == "input_audio_buffer.clear":
                    session.reset()
                elif ev_type == "input_audio_buffer.commit":
                    item_seq += 1
                    item_id = f"sonadesk_item_{item_seq}"
                    transcript = await asyncio.to_thread(session.commit)
                    await send_json({"type": "input_audio_buffer.committed", "item_id": item_id})
                    await send_json(
                        {
                            "type": "conversation.item.input_audio_transcription.completed",
                            "item_id": item_id,
                            "transcript": transcript,
                        }
                    )
        except Exception as exc:
            try:
                await send_json({"type": "error", "error": {"message": str(exc)}})
            except Exception:
                pass
        finally:
            try:
                writer.close()
            except Exception:
                pass


def is_server_healthy(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, timeout: float = 0.6) -> bool:
    import urllib.request

    try:
        with urllib.request.urlopen(f"http://{host}:{port}/health", timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


if __name__ == "__main__":
    port = int(os.environ.get("SONADESK_ASR_PORT", str(DEFAULT_PORT)))
    srv = LocalASRServer(DEFAULT_HOST, port)
    actual_port = srv.start(warmup=True)
    print(f"SonaDesk local offline ASR server listening on http://{DEFAULT_HOST}:{actual_port}/v1", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        srv.stop()
