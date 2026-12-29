"""Read-only dry-run planner for assembling SonaDesk + Sona v0.3.0 into a fresh output dir.

Never writes, copies, deploys, or touches the running portable directory.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy
import sys

HERE = Path(__file__).resolve().parent
DEFAULT_WORKSPACE = HERE.parent

PROTOTYPE_UI_FILES = (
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
    "check_setup.py",
)
HOST_UI_FILES = (
    "app.py",
    "island.py",
    "spring.py",
    "sona.ico",
)
ROOT_LAUNCHER_FILES = (
    "SonaDesk-Codex.cmd",
)
SAYHAND_REQUIRED_FILES = (
    "sayhand_bin/sayhand.exe",
    "sayhand_bin/sayhand.com",
    "sayhand_core/Cargo.toml",
    "notices/sayhand-LICENSE.txt",
    "ui/assets/ball.png",
    "ui/assets/pen.png",
    "ui/assets/icon.ico",
)
RUNTIME_REQUIRED_FILES = (
    "voice.py",
    "routes.py",
    "xasr/tokens.txt",
    "xasr/encoder.int8.onnx",
    "xasr/decoder.onnx",
    "xasr/joiner.int8.onnx",
)
EXCLUDED_PARTS = frozenset((
    "__pycache__",
    ".git",
    "tests",
    "docs",
    "backup",
))
EXCLUDED_SUFFIXES = frozenset((".pyc", ".pyo", ".wav", ".log"))
SENSITIVE_NAME_RE = re.compile(
    r"(^\.env(\.|$)|auth\.json$|client-consent\.json$|secret|credential|token|cookie)",
    re.I,
)


def _is_overlapping(path_a, path_b):
    a = Path(path_a).resolve()
    b = Path(path_b).resolve()
    return a == b or a in b.parents or b in a.parents


def is_excluded_path(rel_path):
    parts = Path(rel_path).parts
    if not parts:
        return True
    if any(part in EXCLUDED_PARTS for part in parts):
        return True
    name = parts[-1]
    if Path(name).suffix.lower() in EXCLUDED_SUFFIXES:
        return True
    # Allow ASR vocabulary file xasr/tokens.txt while blocking credential/token files elsewhere.
    if rel_path.replace("\\", "/") != "xasr/tokens.txt" and SENSITIVE_NAME_RE.search(name):
        return True
    return False


def validate_target_dir(output_dir, workspace_root, runtime_root):
    if not output_dir or not str(output_dir).strip():
        raise ValueError("必须指定全新的目标输出目录。")
    target = Path(output_dir).resolve()
    workspace = Path(workspace_root).resolve()
    runtime = Path(runtime_root).resolve()
    if _is_overlapping(target, workspace):
        raise ValueError("目标目录不能与当前源码工作区重叠。")
    if _is_overlapping(target, runtime) or _is_overlapping(target, runtime.parent):
        raise ValueError("目标目录不能位于或覆盖正在使用的便携运行目录。")
    if target.exists():
        if not target.is_dir():
            raise ValueError("目标路径已存在且不是目录。")
        if any(target.iterdir()):
            raise ValueError("目标输出目录必须为空，禁止原地覆盖。")
    return target


def _file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_integration_plan(output_dir, workspace_root=None, runtime_root=None):
    workspace = Path(workspace_root).resolve() if workspace_root is not None else DEFAULT_WORKSPACE
    if runtime_root is None:
        dictation = runpy.run_path(str(workspace / "ui/dictation.py"))
        runtime = dictation["runtime_dir"]().resolve()
    else:
        runtime = Path(runtime_root).resolve()
    target = validate_target_dir(output_dir, workspace, runtime)

    entries = []
    missing = []

    def add_entry(category, src, dest_rel):
        if is_excluded_path(dest_rel):
            raise ValueError("被禁止的文件路径进入计划: " + dest_rel)
        if not src.is_file():
            missing.append(dest_rel)
            return
        entries.append({
            "category": category,
            "source": str(src),
            "dest_rel": dest_rel,
            "size": src.stat().st_size,
            "sha256": _file_sha256(src),
        })

    for name in PROTOTYPE_UI_FILES:
        add_entry("prototype_ui", workspace / "ui" / name, "runtime/" + name)
    for name in HOST_UI_FILES:
        add_entry("host_ui", workspace / "ui" / name, "runtime/" + name)
    for name in ROOT_LAUNCHER_FILES:
        add_entry("launcher", workspace / name, name)
    for rel in SAYHAND_REQUIRED_FILES:
        add_entry("sayhand_core", workspace / rel, rel)

    runtime_checks = []
    for rel in RUNTIME_REQUIRED_FILES:
        if is_excluded_path(rel):
            raise ValueError("被禁止的运行库路径: " + rel)
        src = runtime / rel
        present = src.is_file()
        runtime_checks.append({"rel": rel, "present": present})
        if not present:
            missing.append("runtime/" + rel)

    return {
        "dry_run": True,
        "target_dir": str(target),
        "workspace_dir": str(workspace),
        "runtime_dir": str(runtime),
        "entries": entries,
        "runtime_checks": runtime_checks,
        "missing": missing,
        "ready": not missing,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read-only dry-run integration planner.")
    parser.add_argument("--output", required=True, help="Fresh empty output directory to plan for")
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)
    try:
        plan = build_integration_plan(args.output)
    except ValueError as exc:
        print("计划被拒绝:", exc, file=sys.stderr)
        return 1
    if args.as_json:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
    else:
        print("只读干跑整合计划（未写入任何文件，未改动现有便携版）")
        print("目标目录:", plan["target_dir"])
        print("源码与 Sona 内核条目:", len(plan["entries"]), "项")
        print("语音运行库校验:", sum(1 for item in plan["runtime_checks"] if item["present"]),
              "/", len(plan["runtime_checks"]))
        if plan["missing"]:
            print("缺失项:", ", ".join(plan["missing"]))
        print("整合准备状态:", "就绪（仅干跑计划）" if plan["ready"] else "未就绪")
    return 0 if plan["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
