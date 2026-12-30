"""Unit and protocol tests for ui/local_asr_server.py and ui/sonadesk_native.py."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import socket
import struct
import tempfile
import tomllib
import unittest
import urllib.request
import wave

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("SONA_TEST_PAYLOAD") or ROOT)
asr_mod = runpy.run_path(str(APP / "ui/local_asr_server.py"))
native_mod = runpy.run_path(str(APP / "ui/sonadesk_native.py"))


def _ws_send_masked(sock: socket.socket, opcode: int, payload: bytes):
    mask = b"\x12\x34\x56\x78"
    header = bytearray([0x80 | (opcode & 0x0F)])
    n = len(payload)
    if n < 126:
        header.append(0x80 | n)
    elif n < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", n))
    header.extend(mask)
    masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
    sock.sendall(bytes(header) + masked)


def _ws_recv_frame(sock: socket.socket) -> tuple[int, bytes]:
    def exact(n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                raise EOFError("socket closed")
            buf.extend(chunk)
        return bytes(buf)

    h = exact(2)
    opcode = h[0] & 0x0F
    length = h[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", exact(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", exact(8))[0]
    return opcode, exact(length)


def _ws_connect(host: str, port: int, path: str = "/v1/realtime?intent=transcription") -> socket.socket:
    sock = socket.create_connection((host, port), timeout=10.0)
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    req = (
        f"GET {path} HTTP/1.1\r\n"
        f"Host: {host}:{port}\r\n"
        f"Upgrade: websocket\r\n"
        f"Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        f"Sec-WebSocket-Version: 13\r\n\r\n"
    ).encode("ascii")
    sock.sendall(req)
    resp = bytearray()
    while b"\r\n\r\n" not in resp:
        resp.extend(sock.recv(1024))
    head = bytes(resp[: resp.index(b"\r\n\r\n")]).decode("latin-1")
    expected = base64.b64encode(hashlib.sha1((key + asr_mod["WS_GUID"]).encode("ascii")).digest()).decode("ascii")
    if "101 " not in head or expected not in head:
        sock.close()
        raise AssertionError(f"Bad WS handshake: {head}")
    return sock


class _FakeSession:
    def __init__(self):
        self.model = ""
        self.rate = 0
        self.total_bytes = 0
        self.commits = 0

    def configure(self, model_name=None, sample_rate=None):
        self.model = model_name or ""
        self.rate = int(sample_rate or 0)

    def reset(self):
        self.total_bytes = 0

    def append_pcm16(self, pcm_bytes: bytes):
        self.total_bytes += len(pcm_bytes)
        return f"已收到{self.total_bytes}字节"

    def commit(self):
        self.commits += 1
        res = f"最终转写#{self.commits}:{self.model}@{self.rate}"
        self.total_bytes = 0
        return res


class LocalASRAndNativeSonaTests(unittest.TestCase):
    def test_http_health_models_and_multipart_transcription(self):
        seen = []

        def fake_transcribe(wav_bytes: bytes, model_name: str) -> str:
            seen.append((len(wav_bytes), model_name))
            return "请帮我打开记事本"

        srv = asr_mod["LocalASRServer"]("127.0.0.1", 0, transcribe_wav_fn=fake_transcribe)
        port = srv.start(warmup=False)
        try:
            self.assertTrue(asr_mod["is_server_healthy"]("127.0.0.1", port))
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as r:
                health = json.loads(r.read().decode("utf-8"))
            self.assertEqual(health["status"], "ok")
            self.assertIn("warmed", health)
            self.assertGreaterEqual(health["hotwords"], 20)
            self.assertEqual(
                asr_mod["apply_hotwords"]("把显影 sonar desk 改成吉皮提和迪普西克"),
                "把Sona 改成GPT和DeepSeek",
            )
            self.assertEqual(asr_mod["apply_hotwords"]("查看显影液配方"), "查看显影液配方")
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=5) as r:
                models = json.loads(r.read().decode("utf-8"))
            ids = [item["id"] for item in models["data"]]
            self.assertIn("sonadesk-xasr-streaming", ids)
            self.assertIn("sonadesk-whisper-auto", ids)
            self.assertIn("sonadesk-vosk", ids)

            # Warm GET /v1/realtime without WS upgrade returns 200
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/realtime", timeout=5) as r:
                self.assertEqual(r.status, 200)

            # Multipart form matching Sona's transcriber::form()
            boundary = "----form-7d1f0c52a94be36880"
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(b"\x00\x00" * 1600)
            wav_bytes = buf.getvalue()
            body = (
                f"--{boundary}\r\n"
                'Content-Disposition: form-data; name="model"\r\n\r\n'
                "sonadesk-xasr-streaming\r\n"
                f"--{boundary}\r\n"
                'Content-Disposition: form-data; name="file"; filename="speech.wav"\r\n'
                "Content-Type: audio/wav\r\n\r\n"
            ).encode("utf-8") + wav_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/v1/audio/transcriptions",
                data=body,
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as r:
                data = json.loads(r.read().decode("utf-8"))
            self.assertEqual(data["text"], "请帮我打开记事本")
            self.assertEqual(seen, [(len(wav_bytes), "sonadesk-xasr-streaming")])
        finally:
            srv.stop()

    def test_websocket_realtime_streaming_ping_and_multi_utterance_reuse(self):
        srv = asr_mod["LocalASRServer"]("127.0.0.1", 0, session_factory=_FakeSession)
        port = srv.start(warmup=False)
        try:
            sock = _ws_connect("127.0.0.1", port)
            try:
                opening = {
                    "type": "session.update",
                    "session": {
                        "type": "transcription",
                        "audio": {
                            "input": {
                                "format": {"type": "audio/pcm", "rate": 24000},
                                "transcription": {"model": "sonadesk-xasr-streaming"},
                                "turn_detection": None,
                            }
                        },
                    },
                }
                _ws_send_masked(sock, 0x1, json.dumps(opening).encode("utf-8"))
                op, data = _ws_recv_frame(sock)
                self.assertEqual(op, 0x1)
                self.assertEqual(json.loads(data)["type"], "session.updated")

                # Ping -> Pong keepalive (used by Sona write_along::rest)
                _ws_send_masked(sock, 0x9, b"hi")
                op, data = _ws_recv_frame(sock)
                self.assertEqual((op, data), (0xA, b"hi"))

                # Two back-to-back utterances on the same persistent socket
                for idx in (1, 2):
                    append = {"type": "input_audio_buffer.append", "audio": base64.b64encode(b"\x01\x00" * 600).decode("ascii")}
                    _ws_send_masked(sock, 0x1, json.dumps(append).encode("utf-8"))
                    op, data = _ws_recv_frame(sock)
                    ev = json.loads(data)
                    self.assertEqual(ev["type"], "conversation.item.input_audio_transcription.text")
                    self.assertIn("1200", ev["text"])

                    _ws_send_masked(sock, 0x1, json.dumps({"type": "input_audio_buffer.commit"}).encode("utf-8"))
                    _, d1 = _ws_recv_frame(sock)
                    _, d2 = _ws_recv_frame(sock)
                    ev1, ev2 = json.loads(d1), json.loads(d2)
                    self.assertEqual(ev1["type"], "input_audio_buffer.committed")
                    self.assertEqual(ev2["type"], "conversation.item.input_audio_transcription.completed")
                    self.assertEqual(ev1["item_id"], ev2["item_id"])
                    self.assertEqual(ev2["transcript"], f"最终转写#{idx}:sonadesk-xasr-streaming@24000")
            finally:
                sock.close()
        finally:
            srv.stop()

    def test_simplified_transcripts(self):
        self.assertEqual(asr_mod["clean_text"]("請幫我打開記事本。"), "请帮我打开记事本。")
        self.assertEqual(asr_mod["clean_text"]("Hello, Sona!"), "Hello, Sona!")
        wav = (ROOT / "tests" / "voice-sample.wav").read_bytes()
        for model in ("sonadesk-xasr-streaming", "sonadesk-whisper-auto", "sonadesk-whisper-zh", "sonadesk-vosk"):
            with self.subTest(model=model):
                text = asr_mod["transcribe_wav_bytes"](wav, model)
                self.assertIn("北京", text)
                self.assertIn("天气", text)
                self.assertNotRegex(text, "[請紹氣]")

    def test_real_offline_xasr_over_websocket_stream(self):
        sample = ROOT / "tests" / "voice-sample.wav"
        self.assertTrue(sample.is_file())
        with wave.open(str(sample), "rb") as wf:
            rate = wf.getframerate()
            pcm = wf.readframes(wf.getnframes())

        srv = asr_mod["LocalASRServer"]("127.0.0.1", 0)
        port = srv.start(warmup=False)
        try:
            sock = _ws_connect("127.0.0.1", port)
            try:
                opening = {
                    "type": "session.update",
                    "session": {
                        "type": "transcription",
                        "audio": {
                            "input": {
                                "format": {"type": "audio/pcm", "rate": rate},
                                "transcription": {"model": "sonadesk-xasr-streaming"},
                            }
                        },
                    },
                }
                _ws_send_masked(sock, 0x1, json.dumps(opening).encode("utf-8"))
                _ws_recv_frame(sock)  # session.updated

                # Stream in 3200-byte chunks like a real live mic
                for off in range(0, len(pcm), 3200):
                    chunk = pcm[off : off + 3200]
                    msg = {"type": "input_audio_buffer.append", "audio": base64.b64encode(chunk).decode("ascii")}
                    _ws_send_masked(sock, 0x1, json.dumps(msg).encode("utf-8"))

                _ws_send_masked(sock, 0x1, json.dumps({"type": "input_audio_buffer.commit"}).encode("utf-8"))
                partials = []
                completed = None
                while completed is None:
                    _, raw = _ws_recv_frame(sock)
                    ev = json.loads(raw)
                    if ev["type"] == "conversation.item.input_audio_transcription.text":
                        partials.append(ev["text"])
                    elif ev["type"] == "conversation.item.input_audio_transcription.completed":
                        completed = ev["transcript"]
                self.assertTrue(partials, "expected live partial transcripts while streaming")
                self.assertIn("北京", completed)
                self.assertIn("天气", completed)
            finally:
                sock.close()
        finally:
            srv.stop()

    def test_ensure_native_sayhand_config_valid_toml_and_preserves_user_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            defaults = ws / "sayhand_core" / "defaults"
            defaults.mkdir(parents=True)
            (defaults / "settings.toml").write_text(
                (APP / "sayhand_core" / "defaults" / "settings.toml").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            cfg = native_mod["ensure_native_sayhand_config"](workspace=ws, port=18765)
            parsed = tomllib.loads(cfg.read_text(encoding="utf-8-sig"))
            self.assertEqual(parsed["app"]["language"], "zh")
            self.assertEqual(parsed["hear"]["by"], "custom")
            self.assertEqual(parsed["transcribe"]["custom"]["service"], "sonadesk_xasr")
            self.assertEqual(parsed["screen"]["stop_button"], True)
            self.assertEqual(parsed["service"]["sonadesk_xasr"]["speech_model"], "sonadesk-xasr-streaming")
            self.assertEqual(parsed["service"]["sonadesk_whisper"]["speech_model"], "sonadesk-whisper-auto")
            self.assertEqual(parsed["service"]["sonadesk_vosk"]["speech_model"], "sonadesk-vosk")

            # Simulate user changing hotkeys & switching to whisper in Sona Settings UI
            edited = cfg.read_text(encoding="utf-8-sig").replace('talk    = "f8"', 'talk    = "right_ctrl"')
            edited = edited.replace('service = "sonadesk_xasr"', 'service = "sonadesk_whisper"')
            cfg.write_text(edited, encoding="utf-8-sig")

            # Re-running ensure_native_sayhand_config preserves user's choices!
            native_mod["ensure_native_sayhand_config"](workspace=ws, port=18765)
            parsed2 = tomllib.loads(cfg.read_text(encoding="utf-8-sig"))
            self.assertEqual(parsed2["hotkeys"]["talk"], "right_ctrl")
            self.assertEqual(parsed2["transcribe"]["custom"]["service"], "sonadesk_whisper")


if __name__ == "__main__":
    unittest.main()
