"""Plasa de siguranta pentru refactorizarea backend-ului (Faza A): inventarul rutelor HTTP.

1. `routes_manifest.json` = rutele inregistrate de module (metoda, cale, PIN, rol), inghetate. O ruta noua sau una cu rol/PIN schimbat strica testul pana cand
   manifestul e actualizat constient (`UPDATE_MANIFEST=1 python -m unittest tests.test_routes`): nicio schimbare de drepturi nu trece neobservata in refactor.
2. Tot ce apeleaza interfata (`/api/...` in static/*.js) trebuie sa existe in server: rute inregistrate, rute scrise in `server.py` sau prefixe cunoscute.
"""
import json
import os
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='tesla-ui-routes-')
os.environ['DATA_DIR'] = TMP
os.environ['DEMO_ONLY'] = '1'
sys.path.insert(0, ROOT)
import server as S  # noqa: E402

MANIFEST = os.path.join(ROOT, 'tests', 'routes_manifest.json')


def read_server():
    with open(os.path.join(ROOT, 'server.py'), encoding='utf-8') as f:
        return f.read()


def read_text(p):
    with open(p, encoding='utf-8') as f:
        return f.read()


DUMP = """
import json, os, sys
sys.path.insert(0, %r)
import server as S
rows = [[m, p, bool(o['pin']), o['role'], False] for (m, p), (fn, o) in S.ROUTES.items()]
rows += [[m, pre, bool(o['pin']), o['role'], True] for m, pre, fn, o in S.PREFIX_ROUTES]
print(json.dumps(sorted(rows)))
"""


def registered():
    """Rutele dupa pornirea modulelor, intr-un proces curat (alte teste inregistreaza rute in procesul curent)."""
    import subprocess
    env = dict(os.environ, DATA_DIR=TMP, DEMO_ONLY='1')
    out = subprocess.run([sys.executable, '-I', '-c', DUMP % ROOT], env=env, capture_output=True, text=True, timeout=120, check=True).stdout
    return json.loads(out.strip().splitlines()[-1])


def server_literals():
    """Caile /api/... scrise direct in server.py (rutele vechi, tratate in do_GET / do_POST / api())."""
    src = read_server()
    return set(re.findall(r"""['"](/api/[A-Za-z0-9_/.\-]+)['"]""", src))


def server_prefixes():
    """Prefixe tratate direct in server.py: `path.startswith('/api/...')`."""
    src = read_server()
    return set(re.findall(r"""startswith\(['"](/api/[A-Za-z0-9_/.\-]+/)['"]\)""", src))


def frontend_literals():
    out = {}
    d = os.path.join(ROOT, 'static')
    for f in sorted(os.listdir(d)):
        if f.endswith(('.js', '.html')):
            for m in re.finditer(r"""['"`](/api/[A-Za-z0-9_/.\-]*)""", read_text(os.path.join(d, f))):
                out.setdefault(m.group(1), set()).add(f)
    return out


class Routes(unittest.TestCase):
    def test_manifest_matches_registered_routes(self):
        now = registered()
        if os.environ.get('UPDATE_MANIFEST'):
            with open(MANIFEST, 'w', encoding='utf-8') as f:
                json.dump(now, f, indent=0, ensure_ascii=False)
                f.write('\n')
        with open(MANIFEST, encoding='utf-8') as f:
            gold = json.load(f)
        self.assertEqual(now, gold, 'Rutele inregistrate difera de tests/routes_manifest.json. Daca schimbarea e voita: UPDATE_MANIFEST=1 python -m unittest tests.test_routes')

    def test_frontend_calls_only_existing_routes(self):
        reg = registered()
        exact = {p for m, p, pin, role, pre in reg if not pre} | server_literals()
        prefixes = [p for m, p, pin, role, pre in reg if pre] + sorted(server_prefixes())
        missing = []
        for lit, files in frontend_literals().items():
            if lit in exact or any(lit.startswith(p) for p in prefixes):
                continue
            if lit.endswith('/') and any(e.startswith(lit) for e in exact):      # prefix construit in JS: '/api/cmd/' + nume
                continue
            missing.append('%s (%s)' % (lit, ', '.join(sorted(files))))
        self.assertEqual(missing, [], 'Interfata apeleaza rute care nu exista in server')

    def test_every_module_starts_and_health_reports_them(self):
        """Niciun modul din features/ nu are voie sa cada la pornire pe tacute: cu STRICT_FEATURES=1 importul serverului esueaza daca unul nu porneste; /api/health il arata."""
        import subprocess
        env = dict(os.environ, DATA_DIR=tempfile.mkdtemp(prefix='tesla-ui-strict-'), DEMO_ONLY='1', STRICT_FEATURES='1')
        code = ("import sys; sys.path.insert(0, %r); import server as S; print(len(S.FEATURES), S.FEATURES_FAILED)" % ROOT)
        r = subprocess.run([sys.executable, '-I', '-c', code], env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-600:])
        import features
        self.assertEqual(r.stdout.strip().splitlines()[-1], '%d {}' % len(features.MODULES))
        env['STRICT_FEATURES'] = '1'
        env['DATA_DIR'] = '/proc/nu-exista'                                       # un modul care nu poate porni opreste pornirea in modul strict
        r = subprocess.run([sys.executable, '-I', '-c', code], env=env, capture_output=True, text=True, timeout=120)
        self.assertNotEqual(r.returncode, 0)

    def test_every_post_route_has_a_role(self):
        for m, p, pin, role, pre in registered():
            self.assertIn(role, ('any', 'user', 'family', 'admin'), p)


if __name__ == '__main__':
    unittest.main()
