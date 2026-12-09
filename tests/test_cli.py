import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from monitor_doctor.cli import main
from monitor_doctor.config import load_config

ROOT = Path(__file__).resolve().parent.parent
DEMO = str(ROOT / "examples" / "demo_monitors.json")
EXAMPLE_CFG = str(ROOT / "examples" / "monitor-doctor.example.toml")


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(args))
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def test_text_report(self):
        code, out, _ = run("audit", "--input", DEMO, "--config", EXAMPLE_CFG)
        self.assertEqual(code, 0)
        self.assertIn("Scanned 10 monitors", out)

    def test_json_report_and_fail_on(self):
        code, out, _ = run("audit", "--input", DEMO, "--config", EXAMPLE_CFG, "--format", "json", "--fail-on", "high")
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertEqual(data["summary"]["monitors_scanned"], 10)
        self.assertEqual(data["summary"]["clean_monitors"], 2)

    def test_html_and_fixes(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "r.html"
            fixes = Path(tmp) / "fixes"
            code, _, _ = run("audit", "--input", DEMO, "--config", EXAMPLE_CFG,
                             "--format", "html", "--out", str(report), "--fix-dir", str(fixes))
            self.assertEqual(code, 0)
            self.assertIn("monitor health report", report.read_text())
            files = sorted(p.name for p in fixes.iterdir())
            self.assertTrue(files)
            for f in fixes.iterdir():
                self.assertNotIn("id", json.loads(f.read_text()))

    def test_missing_keys_message(self):
        env = {k: os.environ.pop(k) for k in ("DD_API_KEY", "DD_APP_KEY") if k in os.environ}
        try:
            code, _, err = run("audit", "--config", EXAMPLE_CFG)
        finally:
            os.environ.update(env)
        self.assertEqual(code, 2)
        self.assertIn("DD_API_KEY", err)

    def test_config_rejects_keys(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as fh:
            fh.write('[datadog]\napi_key = "x"\n')
        try:
            with self.assertRaises(ValueError):
                load_config(fh.name)
        finally:
            os.unlink(fh.name)

    def test_rules_command(self):
        code, out, _ = run("rules")
        self.assertEqual(code, 0)
        self.assertIn("MD009", out)


if __name__ == "__main__":
    unittest.main()
