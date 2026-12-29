"""Read-only unit tests for ui/integration_plan.py (strictly dry-run, never writes/deploys)."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import runpy
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
plan_mod = runpy.run_path(str(ROOT / "ui/integration_plan.py"))
dictation_mod = runpy.run_path(str(ROOT / "ui/dictation.py"))
build_integration_plan = plan_mod["build_integration_plan"]
is_excluded_path = plan_mod["is_excluded_path"]
validate_target_dir = plan_mod["validate_target_dir"]


class IntegrationPlanTests(unittest.TestCase):
    def test_dry_run_plan_on_fresh_target_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            fresh = Path(tmp) / "SonaDesk-Next"
            plan = build_integration_plan(fresh)
            self.assertTrue(plan["dry_run"])
            self.assertTrue(plan["ready"], plan["missing"])
            self.assertEqual(plan["missing"], [])
            self.assertGreaterEqual(len(plan["entries"]), 12)
            for item in plan["entries"]:
                self.assertEqual(len(item["sha256"]), 64)
                self.assertFalse(is_excluded_path(item["dest_rel"]))
            self.assertFalse(fresh.exists())

    def test_refuses_workspace_portable_and_nonempty_targets(self):
        runtime = dictation_mod["runtime_dir"]().resolve()
        with tempfile.TemporaryDirectory() as tmp:
            non_empty = Path(tmp) / "existing"
            non_empty.mkdir()
            (non_empty / "keep.txt").write_text("x", encoding="utf-8")
            for bad in (ROOT, ROOT / "ui", ROOT.parent, runtime, runtime.parent, non_empty, ""):
                with self.subTest(bad=str(bad)):
                    with self.assertRaises(ValueError):
                        validate_target_dir(bad, ROOT, runtime)

    def test_sensitive_and_dev_artifact_exclusion(self):
        blocked = (
            "__pycache__/feedback.cpython-313.pyc",
            "runtime/feedback.pyc",
            "tests/fake_server.py",
            "docs/vision-fill.jpg",
            "backup/app.py",
            ".env",
            "runtime/auth.json",
            "runtime/client-consent.json",
            "runtime/user_token.json",
            "runtime/voice-sample.wav",
        )
        for rel in blocked:
            with self.subTest(rel=rel):
                self.assertTrue(is_excluded_path(rel))
        for allowed in ("xasr/tokens.txt", "runtime/feedback.py", "SonaDesk-Codex.cmd"):
            with self.subTest(rel=allowed):
                self.assertFalse(is_excluded_path(allowed))

    def test_missing_runtime_and_cli_json_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            fresh = Path(tmp) / "Out"
            plan = build_integration_plan(fresh, ROOT, Path(tmp) / "portable" / "no-runtime")
            self.assertFalse(plan["ready"])
            self.assertTrue(any("voice.py" in m for m in plan["missing"]))
            self.assertFalse(fresh.exists())
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = plan_mod["main"](["--output", str(fresh), "--json"])
            self.assertEqual(code, 0)
            parsed = json.loads(buf.getvalue())
            self.assertTrue(parsed["dry_run"])
            self.assertFalse(fresh.exists())


if __name__ == "__main__":
    unittest.main()
