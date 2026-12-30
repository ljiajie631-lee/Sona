"""Build a self-contained Windows x64 installer from a clean source checkout."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "packaging"
OUT = ROOT / "dist"
EXE = "Sona-Setup-x64.exe"
VERSION = tomllib.loads((ROOT / "sayhand_core/Cargo.toml").read_text("utf8"))["package"]["version"]


def digest(p):
    with p.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def download(cache, entry):
    path = cache / entry["file"]
    if path.is_file() and digest(path) == entry["hash"]:
        return path
    print("Downloading", path.name, flush=True)
    tmp = path.with_suffix(path.suffix + ".part")
    for attempt in range(4):
        try:
            with urllib.request.urlopen(entry["url"], timeout=120) as response, tmp.open("wb") as f:
                shutil.copyfileobj(response, f)
            if digest(tmp) != entry["hash"]:
                raise ValueError("SHA256 mismatch: " + path.name)
            tmp.replace(path)
            return path
        except (OSError, ValueError):
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)


def unpack_onnx(archive, target, names):
    target.mkdir(parents=True, exist_ok=True)
    missing = set(names)
    with tarfile.open(archive, "r|bz2") as tf:
        for item in tf:
            name = Path(item.name).name
            if not item.isfile() or name not in missing:
                continue
            with tf.extractfile(item) as src, (target / name).open("wb") as dst:
                shutil.copyfileobj(src, dst)
            missing.remove(name)
    if missing:
        raise ValueError(f"{archive}: missing {missing}")


def add_runtime(stage, files):
    rt = stage / "runtime"
    py = rt / "python"
    libs = rt / "voicepkgs"
    py.mkdir(parents=True)
    shutil.copy2(ROOT / "runtime/voice.py", rt)
    with zipfile.ZipFile(files["embedded.zip"]) as z:
        z.extractall(py)
    (py / "python312._pth").write_text("python312.zip\n.\n../voicepkgs\n", encoding="ascii")
    subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                    "--require-hashes", "--no-compile", "--target", str(libs),
                    "-r", str(SPEC / "requirements-win64.txt")], check=True)
    # pip console entry points contain the build machine's interpreter path.
    for sub in ("bin", "Scripts"):
        if (libs / sub).is_dir():
            shutil.rmtree(libs / sub)
    unpack_onnx(files["xasr.tar.bz2"], rt / "xasr",
                ("tokens.txt", "encoder.int8.onnx", "decoder.onnx", "joiner.int8.onnx", "bpe.model"))
    unpack_onnx(files["whisper.tar.bz2"], rt / "whisper",
                ("base-tokens.txt", "base-encoder.int8.onnx", "base-decoder.int8.onnx"))
    shutil.copy2(files["silero_vad.onnx"], rt / "whisper")
    with zipfile.ZipFile(files["vosk.zip"]) as z:
        z.extractall(rt)


def add_app(stage):
    for name in ("LICENSE", "README.md", "SOURCES.md", "SonaDesk.cmd", "sayhand_core/LICENSE",
                 "sayhand_core/defaults/settings.toml", "ui/app.py", "ui/dictation.py",
                 "ui/local_asr_server.py", "ui/sona_tray.py", "ui/sonadesk_native.py",
                 "ui/sona.ico", "ui/icon-size.txt", "ui/asr_hotwords.json"):
        (stage / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, stage / name)
    (stage / "notices").mkdir()
    for doc in (ROOT / "notices").glob("*.txt"):
        shutil.copy2(doc, stage / "notices")
    (stage / "sayhand_bin").mkdir()
    shutil.copy2(ROOT / "sayhand_core/target/release/sayhand.exe", stage / "sayhand_bin")
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([csc, "/nologo", "/codepage:65001", "/target:winexe", f"/out:{stage / 'Sona.exe'}",
                    "/win32icon:sayhand_core/assets/icon.ico", "/reference:System.Windows.Forms.dll",
                    "Launcher.cs"], cwd=ROOT, check=True)


def verify(stage):
    env = os.environ.copy()
    env.update(SONADESK_RUNTIME=str(stage / "runtime"), NO_PROXY="localhost,127.0.0.1",
               SONA_TEST_PAYLOAD=str(stage))
    py = stage / "runtime/python/python.exe"
    subprocess.run([py, "-I", "-B", "-X", "utf8", ROOT / "tests/test_local_asr_native.py", "-v"],
                   check=True, cwd=ROOT, env=env)
    for p in stage.rglob("*"):
        if p.name.lower() in {".env", ".git", "chatgpt.dat", "logs", "__pycache__", "direct_url.json"}:
            raise ValueError(f"Unexpected file {p}")
    if set(p.name for p in (stage / "sayhand_bin").iterdir()) != {"sayhand.exe"}:
        raise ValueError("Unexpected runtime state in sayhand_bin")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, default=ROOT / ".package-cache")
    args = parser.parse_args()
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or sys.maxsize <= 2**32:
        raise SystemExit("Use Windows x64 and 64-bit Python 3.12")
    cache = args.cache.resolve()
    cache.mkdir(exist_ok=True, parents=True)
    OUT.mkdir(exist_ok=True)
    files = {e["file"]: download(cache, e) for e in json.loads((SPEC / "downloads.json").read_text("utf8"))}
    with tempfile.TemporaryDirectory(prefix="build-", dir=OUT) as tmp:
        stage = Path(tmp) / "payload"
        add_runtime(stage, files)
        add_app(stage)
        verify(stage)
        with zipfile.ZipFile(files["is7.zip"]) as z:
            z.extractall(tmp)
        subprocess.run([Path(tmp) / "tools/ISCC.exe", f"/DPayload={stage}", f"/DSonaVersion={VERSION}",
                        f"/O{OUT}", SPEC / "Sona.iss"], check=True)
    checksum = digest(OUT / EXE)
    (OUT / (EXE + ".sha256")).write_text(f"{checksum}  {EXE}\n", encoding="ascii", newline="\n")
    print(f"Sona {VERSION}: {checksum}  {EXE}")


if __name__ == "__main__":
    main()
