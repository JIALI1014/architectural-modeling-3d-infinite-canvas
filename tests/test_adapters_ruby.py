"""Run the actual Ruby adapter against explicit SDK doubles when Ruby is present."""
import json
from pathlib import Path
import shutil
import subprocess
import unittest


RUBY = shutil.which("ruby")
ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(RUBY, "Ruby CLI is not installed; native SketchUp behavior is not inferred from a Python test")
class RubyAdapterTests(unittest.TestCase):
    def test_actual_ruby_adapter_with_sdk_double(self):
        result = subprocess.run([RUBY, str(ROOT / "tests/sketchup_adapter_contract.rb")], capture_output=True, text=True, encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(len(report["checks"]), 7)
        self.assertFalse(report["live_sketchup_tested"])


if __name__ == "__main__":
    unittest.main()
