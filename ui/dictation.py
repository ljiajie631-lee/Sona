"""One utterance per isolated local X-ASR process. Never connects to Codex."""
import json
import os
from pathlib import Path
import runpy
import sys
import threading


def runtime_dir():
    # The workspace intentionally contains no bundled interpreter or ASR weights.
    configured = os.environ.get("SONADESK_RUNTIME")
    if configured:
        return Path(configured).resolve()
    here = Path(__file__).resolve().parent
    if (here / "voice.py").is_file() and (here / "xasr").is_dir():
        return here
    if (here.parent / "runtime").is_dir():
        return here.parent / "runtime"
    codex_root = Path.home() / "Documents" / "Codex"
    if codex_root.is_dir():
        matches = sorted(codex_root.glob("*/*/outputs/SonaDesk-0.2/runtime"), reverse=True)
        for cand in matches:
            if (cand / "voice.py").is_file():
                return cand
    return here.parent / "runtime"


def voice_python(root=None):
    current = Path(sys.executable)
    if current.is_file():
        return current
    if root is not None:
        bundled = Path(root) / "brain/python/python.exe"
        if bundled.is_file():
            return bundled
    return current


def missing_voice_files(root):
    files = ("voice.py", "xasr/tokens.txt",
             "xasr/encoder.int8.onnx", "xasr/decoder.onnx", "xasr/joiner.int8.onnx",
             "voicepkgs/sounddevice.py", "voicepkgs/numpy/__init__.py",
             "voicepkgs/sherpa_onnx/__init__.py")
    return [name for name in files if not (root / name).is_file()]


def worker(runtime, source=None):
    halt = threading.Event()

    def push(kind, text):
        if halt.is_set() or kind == "micend":
            return
        if kind in ("said", "msg"):
            halt.set()
        print(json.dumps([kind, text]), flush=True)

    try:
        listen = runpy.run_path(str(runtime / "voice.py"))["listen"]
        listen(push, halt, source, "X-ASR")
    except Exception:
        push("msg", "本地识别组件加载失败。")


if __name__ == "__main__":
    # A WAV test source is never allowed to fall back to a live microphone.
    if len(sys.argv) not in (2, 3):
        sys.exit(2)
    worker(Path(sys.argv[1]), Path(sys.argv[2]) if len(sys.argv) == 3 else None)
else:
    from PySide6.QtCore import QObject, QProcess, QTimer, Signal

    class Dictation(QObject):
        progress = Signal(str)
        finished = Signal(str, str)

        def __init__(self, parent=None):
            super().__init__(parent)
            self.proc = None
            self.limit = QTimer(self)
            self.limit.setSingleShot(True)
            self.limit.timeout.connect(lambda: self.cancel("录音超时，未提交。"))

        def start(self, source=None):
            if self.proc:
                return
            root = runtime_dir()
            exe = voice_python(root)
            if not exe.is_file() or missing_voice_files(root):
                self.finished.emit("", "语音组件缺失，可用文字。请检查 SONADESK_RUNTIME。")
                return
            args = ["-B", "-u", "-X", "utf8", str(Path(__file__).resolve()), str(root)]
            if source is not None:
                args.append(str(Path(source).resolve()))
            self.text = self.error = ""
            p = self.proc = QProcess(self)
            p.setStandardErrorFile(QProcess.nullDevice())
            p.started.connect(self._started)
            p.readyReadStandardOutput.connect(self._read)
            p.finished.connect(self._finish)
            p.errorOccurred.connect(self._process_error)
            self.limit.start(35000)
            self.progress.emit("正在加载本地语音识别…")
            p.start(str(exe), args)

        def _started(self):
            # A cancel can arrive before Windows has assigned the child handle.
            if self.error and self.proc:
                self.proc.kill()

        def _read(self):
            p = self.proc
            while p and p.canReadLine():
                line = bytes(p.readLine())
                if self.error or self.text:
                    continue
                try:
                    kind, value = json.loads(line)
                    if not isinstance(value, str):
                        raise ValueError
                except (ValueError, TypeError):
                    self.cancel("本地语音数据异常，未提交。")
                    return
                if kind == "mic":
                    self.progress.emit("正在听，请说一句话，停顿后自动结束。")
                elif kind == "partial":
                    self.progress.emit(value)
                elif kind == "said":
                    self.text = value.strip()
                elif kind == "msg":
                    self.error = "识别失败，请检查麦克风、设备占用和本地模型。"

        def _process_error(self, code):
            if code == QProcess.FailedToStart:
                self.error = "本地语音进程无法启动。"
                self._finish(-1)

        def cancel(self, reason="已取消录音，未提交。"):
            if self.proc:
                self.error = reason
                self.proc.kill()

        def _finish(self, code=0, *args):
            if not self.proc:
                return
            self.limit.stop()
            self._read()
            self.proc.deleteLater()
            self.proc = None
            if code and not self.error:
                self.error = "语音进程意外退出，未提交。"
            if not self.text and not self.error:
                self.error = "没有识别到完整语句，请再试一次。"
            self.finished.emit("" if self.error else self.text, self.error)
