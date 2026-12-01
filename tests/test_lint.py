"""Nume nedefinite in features/ si core/ (mutarile din server.py in module le pot lasa in urma): se vad doar la rularea functiei respective, deci le cautam static cu pyflakes (sarit daca nu e instalat)."""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Lint(unittest.TestCase):
    def test_no_undefined_names_in_features_and_core(self):
        try:
            import pyflakes  # noqa: F401
        except ImportError:
            self.skipTest('pyflakes nu e instalat')
        r = subprocess.run([sys.executable, '-m', 'pyflakes', 'features', 'core'], cwd=ROOT, capture_output=True, text=True, timeout=120)
        bad = [l for l in (r.stdout + r.stderr).splitlines() if 'undefined name' in l]
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
