"""Preflight only. Do not start a server, consult credentials, or open audio devices."""
import ast
import json
from pathlib import Path
import runpy
import sys

PROTOTYPE_MODULES = (
    "feedback.py",
    "codex_session.py",
    "dictation.py",
    "local_trial.py",
    "trial_guard.py",
    "control_trial.py",
    "trial_sayhand.py",
    "sayhand_engine.py",
    "sayhand_ui.py",
    "sona_tray.py",
)
HOST_RUNTIME_FILES = (
    "voice.py",
    "routes.py",
)


def _syntax_errors(root, names):
    bad = []
    for name in names:
        path = root / name
        if not path.is_file():
            continue
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, SyntaxError, UnicodeDecodeError):
            bad.append(name)
    return bad


def inspect_setup(root=None):
    root = Path(root) if root is not None else Path(__file__).resolve().parent
    workspace = root.parent
    missing_core = [name for name in PROTOTYPE_MODULES if not (root / name).is_file()]
    syntax_bad = _syntax_errors(root, PROTOTYPE_MODULES)
    info = {
        "python": sys.version.split()[0],
        "executable": sys.executable,
        "ui_dir": str(root),
        "missing_core": missing_core,
        "syntax_errors": syntax_bad,
        "pyside6": None,
        "pillow": False,
        "codex": None,
        "codex_error": "",
        "sayhand_exe": None,
        "sayhand_source": None,
        "missing_sayhand": [],
        "runtime_dir": None,
        "missing_voice": [],
        "trial_ready": False,
        "missing_trial": [],
        "host_app_present": (root / "app.py").is_file(),
        "missing_host_runtime": [],
        "ready_standalone": False,
        "ready_host_merge": False,
    }
    if missing_core or syntax_bad:
        return info
    try:
        import PySide6
        from PySide6 import QtCore, QtGui, QtWidgets  # noqa: F401
        info["pyside6"] = PySide6.__version__
    except (ImportError, OSError):
        return info
    try:
        from PIL import Image  # noqa: F401
        info["pillow"] = True
    except (ImportError, OSError):
        info["pillow"] = False
    session = runpy.run_path(str(root / "codex_session.py"))
    try:
        info["codex"] = session["installed_server"]()[0]
    except (RuntimeError, OSError) as exc:
        info["codex_error"] = str(exc)

    sayhand = runpy.run_path(str(root / "sayhand_engine.py"))
    exe = sayhand["sayhand_executable"](workspace)
    src = sayhand["sayhand_source_dir"](workspace)
    info["sayhand_exe"] = str(exe) if exe else None
    info["sayhand_source"] = str(src) if src else None
    missing_sayhand = []
    if exe is None:
        missing_sayhand.append("sayhand_bin/sayhand.exe")
    if src is None:
        missing_sayhand.append("sayhand_core/Cargo.toml")
    info["missing_sayhand"] = missing_sayhand

    voice = runpy.run_path(str(root / "dictation.py"))
    runtime = voice["runtime_dir"]()
    info["runtime_dir"] = str(runtime)
    info["missing_voice"] = list(voice["missing_voice_files"](runtime))

    missing_trial = []
    if not info["pillow"]:
        missing_trial.append("PIL.Image (Pillow)")
    if not (root / "trial_sayhand.py").is_file():
        missing_trial.append("ui/trial_sayhand.py")
    info["missing_trial"] = missing_trial
    info["trial_ready"] = not missing_trial
    info["missing_host_runtime"] = [rel for rel in HOST_RUNTIME_FILES if not (runtime / rel).is_file()]
    info["ready_standalone"] = bool(info["codex"])
    info["ready_host_merge"] = bool(
        info["ready_standalone"]
        and info["host_app_present"]
        and not info["missing_sayhand"]
        and not info["missing_voice"]
        and info["trial_ready"]
        and not info["missing_host_runtime"]
    )
    return info


def check(manifest=False, as_json=False):
    info = inspect_setup()
    if as_json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0 if info["ready_standalone"] else 1
    print("Python", info["python"], info["executable"])
    if info["missing_core"]:
        print("缺少程序文件", ", ".join(info["missing_core"]))
        return 1
    if info["syntax_errors"]:
        print("程序文件语法检查失败", ", ".join(info["syntax_errors"]))
        return 1
    if not info["pyside6"]:
        print("当前 Python 无法加载 PySide6。请用 SONADESK_PYTHON 指定已有完整环境。")
        return 1
    print("PySide6", info["pyside6"])
    status = 0
    if info["codex"]:
        print("Codex", info["codex"])
    else:
        print("无法启动文字会话", info["codex_error"])
        status = 1
    if info["sayhand_exe"]:
        print("Sona 内核", info["sayhand_exe"])
    else:
        print("缺少 Sona 执行内核:", ", ".join(info["missing_sayhand"]))
    if info["sayhand_source"]:
        print("Sona 源码", info["sayhand_source"])
    print("语音目录", info["runtime_dir"])
    if info["missing_voice"]:
        print("可选语音组件缺失，文字功能不受影响。请检查 SONADESK_RUNTIME。", ", ".join(info["missing_voice"]))
    else:
        print("已找到本地离线语音组件文件。")
    if info["trial_ready"]:
        print("已找到原生单窗口操控预演组件（零 Freefall 依赖）。")
    else:
        print("操控试验组件不完整:", ", ".join(info["missing_trial"]))
    if manifest:
        print("原型模块语法检查通过:", ", ".join(PROTOTYPE_MODULES))
        if info["missing_host_runtime"] or info["missing_sayhand"]:
            print("整合进全新便携输出目录前缺少文件:", ", ".join(info["missing_host_runtime"] + info["missing_sayhand"]))
        else:
            print("运行库与 Sona 内核核对完整（可作为未来全新输出目录的依赖来源，不修改现有便携版）。")
        print("整合准备状态:", "就绪（仅限新建输出目录，不原地覆盖）" if info["ready_host_merge"] else "未完整")
    print("只核对文件与模块，未验证登录、额度、联网、麦克风或推理。")
    return status


if __name__ == "__main__":
    flags = set(sys.argv[1:])
    raise SystemExit(check(manifest="--manifest" in flags, as_json="--json" in flags))
