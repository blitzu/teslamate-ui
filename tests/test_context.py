"""Contextul modulelor (Faza D): fiecare modul din features/ isi declara in NEEDS / PROVIDES ce nume foloseste din server; vederea impune declaratia."""
import os
import subprocess
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DATA_DIR', tempfile.mkdtemp(prefix='tesla-ui-ctx-'))
os.environ.setdefault('DEMO_ONLY', '1')
sys.path.insert(0, ROOT)
from core.context import AppContext, ContextError  # noqa: E402


class ContextTests(unittest.TestCase):
    def backing(self):
        m = types.SimpleNamespace(q=lambda: 'real', X=1, log=lambda *a: self.logged.append(a))
        self.logged = []
        return m

    def test_declared_names_read_the_current_value_and_stores_reach_the_server(self):
        b = self.backing()
        v = AppContext(b, strict=True).view('m', {'q', 'X'}, {'PUB'})
        self.assertEqual(v.q(), 'real')
        b.q = lambda: 'patched'                                                    # un test care inlocuieste S.q pe server e vazut de modul
        self.assertEqual(v.q(), 'patched')
        v.PUB = 5
        self.assertEqual(b.PUB, 5)

    def test_strict_refuses_undeclared_names_even_through_getattr_default(self):
        b = self.backing()
        ctx = AppContext(b, strict=True)
        v = ctx.view('m', {'q'})
        with self.assertRaises(ContextError):
            v.X
        with self.assertRaises(ContextError):
            getattr(v, 'X', None)                                                 # nu e AttributeError: valoarea implicita nu-l ascunde
        with self.assertRaises(ContextError):
            v.NOU = 1
        self.assertEqual(ctx.report(), {'m': ['NOU', 'X']})

    def test_lenient_mode_lets_it_through_and_reports_once(self):
        b = self.backing()
        ctx = AppContext(b, strict=False)
        v = ctx.view('m', {'q'})
        self.assertEqual((v.X, v.X), (1, 1))
        self.assertEqual(ctx.report(), {'m': ['X']})
        self.assertEqual(len(self.logged), 1)

    def test_module_without_declaration_is_unrestricted(self):
        v = AppContext(self.backing(), strict=True).view('m', None)
        self.assertEqual(v.X, 1)

    def test_every_module_declares_its_dependencies_and_they_are_up_to_date(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'gen_needs.py'), '--check'], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr + ' (ruleaza: python tools/gen_needs.py)')
        import features
        for name in features.MODULES:
            src = open(os.path.join(ROOT, 'features', name + '.py'), encoding='utf-8').read()
            self.assertIn('NEEDS = (', src, name)

    def test_started_server_has_no_undeclared_names(self):
        import server as S
        self.assertEqual(S.APPCTX.report(), {})


if __name__ == '__main__':
    unittest.main()
