"""Matricea drepturilor (Faza A a refactorizarii backend): cine primeste ce raspuns la fiecare ruta, pe fiecare rol (admin / family / user / viewer).
Rezultatul curent e inghetat in tests/authz_matrix.json; o schimbare (voita sau accidentala, de ex. la mutarea dispecerului HTTP) strica testul.
Actualizare constienta: UPDATE_MANIFEST=1 python -m unittest tests.test_authz

Handlerul e construit fara socket (autentificarea e trecuta, PIN-ul e inlocuit cu un raspuns fix `pin`), iar functiile rutelor cu un "ok": se masoara doar decizia de acces.
Rezultate: ok = ruta ar rula; role = 403 pentru rol; pin = ruta ar cere PIN (iar rolul se verifica abia dupa, daca e cazul); alt cod = ..."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='tesla-ui-authz-')
os.environ['DATA_DIR'] = TMP
os.environ['DEMO_ONLY'] = '1'
sys.path.insert(0, ROOT)
import server as S  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from isolation import Isolated  # noqa: E402

GOLD = os.path.join(ROOT, 'tests', 'authz_matrix.json')
ROLES = ('admin', 'family', 'user', 'viewer')
# POST-urile tratate inline in do_POST (fara ruta inregistrata); /api/config* nu se ruleaza pana la capat (ar schimba configuratia): doar rolurile care nu ajung acolo
LEGACY_POST = ['/api/notify/settings', '/api/notify/test', '/api/config', '/api/config/test', '/api/import/tessie', '/api/charge/meta', '/api/fuel/refresh', '/api/update/check',
               '/api/update/apply', '/api/profiler/start', '/api/profiler/stop', '/api/rules', '/api/fleet/register', '/api/cmd/wake', '/api/cmd/lock', '/api/cmd/trunk', '/api/cmd/nu_exista']
LEGACY_GET = ['/api/health', '/api/state', '/api/stream', '/api/version', '/api/changelog', '/api/config', '/api/fleet/status', '/api/fleet/login', '/api/drives', '/api/charges',
              '/api/overview', '/api/rules', '/api/profiler', '/api/profiler/stream', '/api/profiler/export.csv', '/api/fuel', '/api/usage', '/api/drive/1', '/api/charge/1']


class Fake(S.H):
    def __init__(self, role, path, body=b'{}'):
        self.role, self.path, self.out, self._body = role, path, None, body
        self.headers = {'Content-Type': 'application/json', 'Content-Length': str(len(body)), 'Host': 'x'}
        self.client_address = ('127.0.0.1', 1)

    def host_ok(self):
        return True

    def origin_ok(self):
        return True

    def authed(self):
        return True

    def read_body(self, limit=1 << 20):
        return self._body

    pin_ok = False

    def pin_check(self):
        return (True, '', 200) if self.pin_ok else (False, 'pin', 403)

    def send_json(self, obj, code=200):
        self.out = self._sent = (code, obj)

    def page(self, code, html, extra=None):
        self.out = (code, 'page')


def outcome(code, obj):
    if code == 403 and isinstance(obj, dict):
        r = obj.get('reason') or obj.get('error') or ''
        return 'pin' if r == 'pin' else ('demo' if 'demonstra' in r else 'role')
    if code == 200 and isinstance(obj, dict) and obj.get('marker') == 'stub':
        return 'ok'
    return str(code)


def compute():
    S.DEMO_ONLY = False
    S.FL['pin'] = ''
    S.notify = lambda *a, **k: 0
    import features
    features.load(S)
    stubs = {}
    for (m, p), (fn, o) in list(S.ROUTES.items()):
        S.ROUTES[(m, p)] = (lambda h, d: dict(marker='stub'), o)
    S.PREFIX_ROUTES[:] = [(m, p, (lambda h, d: dict(marker='stub')), o) for m, p, fn, o in S.PREFIX_ROUTES]
    res = {}
    keys = [('GET', p) for (m, p) in S.ROUTES if m == 'GET'] + [('POST', p) for (m, p) in S.ROUTES if m == 'POST']
    keys += [('GET', pre) for m, pre, fn, o in S.PREFIX_ROUTES if m == 'GET'] + [('POST', pre + 'x') for m, pre, fn, o in S.PREFIX_ROUTES if m == 'POST']
    keys += [('GET', p) for p in LEGACY_GET] + [('POST', p) for p in LEGACY_POST]
    for m, p in sorted(set(keys)):
        for with_pin in (False, True):
            if with_pin and m != 'POST':
                continue
            row = {}
            for role in ROLES:
                if m == 'GET' and p in ('/api/stream', '/api/profiler/stream', '/api/profiler/export.csv', '/api/health', '/api/state') and role != 'viewer':
                    continue                                                  # raspunsuri pe flux / cu date reale: doar poarta viewer-ului e verificata (restul nu depinde de rol)
                if m == 'GET' and p == '/api/stream' and role == 'viewer':
                    row[role] = 'ok(stream)' if S.viewer_may_get(p) else 'role'
                    continue
                legacy = p in LEGACY_POST
                if p in ('/api/config', '/api/config/test') and role == 'admin':
                    continue                                                  # ar schimba configuratia
                if with_pin and legacy and (role == 'admin' or (role == 'family' and p.startswith('/api/cmd/') and p.rsplit('/', 1)[1] in S.FAMILY_OK)):
                    continue                                                  # dupa PIN ar rula comanda reala
                h = Fake(role, p)
                h.pin_ok = with_pin
                (h.do_GET if m == 'GET' else h.do_POST)()
                row[role] = outcome(*h.out) if h.out else 'none'
            res['%s %s%s' % (m, p, ' +pin' if with_pin else '')] = row
    return res


def decisions():
    """Ce spune core.authz.decide pentru aceleasi chei ca matricea (proces curat, aceleasi rute)."""
    import features
    features.load(S)
    from core import authz
    out = {}
    for key in json.load(open(GOLD, encoding='utf-8')):
        m, p = key.split(' ')[:2]
        r = S.route_lookup(m, p)
        out[key] = {role: authz.decide(role, m, p, r[1] if r else None, S.VIEWER_GET_OK, S.FAMILY_OK) for role in ROLES}
    return out


def run_clean(fn):
    import subprocess
    code = ("import sys, json; sys.path.insert(0, %r); sys.path.insert(0, %r); import test_authz as T; print(json.dumps(T.%s()))" % (ROOT, os.path.join(ROOT, 'tests'), fn))
    env = dict(os.environ, DATA_DIR=tempfile.mkdtemp(prefix='tesla-ui-authz-run-'), DEMO_ONLY='1')
    out = subprocess.run([sys.executable, '-I', '-c', code], env=env, capture_output=True, text=True, timeout=120, check=True).stdout
    return json.loads(out.strip().splitlines()[-1])


def compute_clean():
    return run_clean('compute')


class Authz(Isolated):
    def test_matrix_is_unchanged(self):
        now = compute_clean()
        if os.environ.get('UPDATE_MANIFEST'):
            with open(GOLD, 'w', encoding='utf-8') as f:
                json.dump(now, f, indent=0, ensure_ascii=False, sort_keys=True)
                f.write('\n')
        with open(GOLD, encoding='utf-8') as f:
            gold = json.load(f)
        diff = {k: (gold.get(k), now.get(k)) for k in set(gold) | set(now) if gold.get(k) != now.get(k)}
        self.assertEqual(diff, {}, 'Drepturile difera de tests/authz_matrix.json')

    def test_pure_decision_agrees_with_the_frozen_matrix(self):
        """core.authz.decide (ce va decide dupa trecerea de la codul vechi) trebuie sa dea exact refuzurile din matricea inghetata."""
        with open(GOLD, encoding='utf-8') as f:
            gold = json.load(f)
        dec = run_clean('decisions')
        bad = []
        for key, row in gold.items():
            for role, outcome in row.items():
                want = dec[key][role]
                if outcome == 'role' and want is not False:
                    bad.append((key, role, 'matrice: refuzat, decide: %s' % want))
                elif outcome not in ('role', 'pin', 'demo') and want is False:
                    bad.append((key, role, 'matrice: permis (%s), decide: refuzat' % outcome))
        self.assertEqual(bad, [])

    def test_shadow_counts_a_mismatch_and_ignores_pin_and_auth_failures(self):
        from core import authz
        fam = S.FAMILY_OK
        authz.SHADOW.update(checked=0, skipped=0, mismatch=0, last=None)
        self.assertTrue(authz.compare('viewer', 'GET', '/api/drives', None, S.VIEWER_GET_OK, fam, 403, dict(error='forbidden')))
        self.assertTrue(authz.compare('admin', 'POST', '/api/rules', None, S.VIEWER_GET_OK, fam, 200, dict(ok=True)))
        self.assertIsNone(authz.compare('user', 'POST', '/api/rules', None, S.VIEWER_GET_OK, fam, 403, dict(ok=False, reason='PIN greșit.')))     # PIN: nu spune nimic despre rol
        self.assertIsNone(authz.compare('user', 'GET', '/api/drives', None, S.VIEWER_GET_OK, fam, 401, dict(error='auth')))
        self.assertFalse(authz.compare('viewer', 'GET', '/api/drives', None, S.VIEWER_GET_OK, fam, 200, []))                                   # viewer a primit date: neconcordanta
        self.assertEqual((authz.SHADOW['checked'], authz.SHADOW['mismatch'], authz.SHADOW['skipped']), (3, 1, 2))
        authz.SHADOW.update(checked=0, skipped=0, mismatch=0, last=None)

    def test_the_real_handler_feeds_the_shadow_counters(self):
        """do_GET / do_POST (cele reale) trec prin shadow_authz: o cerere obisnuita se numara si nu da neconcordante."""
        from core import authz
        S.DEMO_ONLY = False
        authz.SHADOW.update(checked=0, skipped=0, mismatch=0, last=None)
        S.notify = lambda *a, **k: 0
        for role, path, method in (('viewer', '/api/drives', 'GET'), ('viewer', '/api/version', 'GET'), ('user', '/api/notify', 'GET'), ('viewer', '/api/notify/settings', 'POST'),
                                   ('user', '/api/notify/settings', 'POST'), ('user', '/api/config', 'POST'), ('admin', '/api/fuel', 'GET')):
            h = Fake(role, path)
            (h.do_GET if method == 'GET' else h.do_POST)()
        self.assertEqual(authz.SHADOW['mismatch'], 0, authz.SHADOW['last'])
        self.assertGreaterEqual(authz.SHADOW['checked'], 6)
        authz.SHADOW.update(checked=0, skipped=0, mismatch=0, last=None)

    def test_viewer_never_runs_a_registered_route_beyond_what_its_role_allows(self):
        with open(GOLD, encoding='utf-8') as f:
            now = json.load(f)
        for k, row in now.items():
            if k.startswith('POST') and row.get('viewer') == 'ok':
                self.fail('viewer poate executa %s' % k)


if __name__ == '__main__':
    unittest.main()
