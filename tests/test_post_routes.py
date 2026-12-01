"""Rutele POST mutate din H.do_POST in features/legacy_api.py (Faza C3): comportamentul lor, trecut prin dispecerul real (PIN acceptat, rol pe rand)."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='tesla-ui-post-')
os.environ['DATA_DIR'] = TMP
os.environ['DEMO_ONLY'] = '1'
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server as S  # noqa: E402
from isolation import Isolated  # noqa: E402
from test_authz import Fake  # noqa: E402


def post(role, path, body, pin_ok=True):
    h = Fake(role, path, json.dumps(body).encode())
    h.pin_ok = pin_ok
    h.do_POST()
    return h.out


class PostRoutes(Isolated):
    def setUp(self):
        S.DEMO_ONLY = False
        S.FL['pin'] = '1234'
        S.RFILE = os.path.join(TMP, 'rules.json')
        S.NFILE = os.path.join(TMP, 'notify.json')

    def test_notify_settings_keep_only_known_keys(self):
        code, out = post('user', '/api/notify/settings', {'door': False, 'nu_exista': True})
        self.assertEqual(code, 200)
        self.assertIs(out['settings']['door'], False)
        self.assertNotIn('nu_exista', out['settings'])
        self.assertEqual(post('viewer', '/api/notify/settings', {'door': True})[0], 403)

    def test_charge_meta_missing_charge_is_404_and_bad_value_400(self):
        S.q = lambda sql, args=(): []
        self.assertEqual(post('admin', '/api/charge/meta', {'id': 5, 'cost': '9'}), (404, dict(ok=False, reason='Încărcare inexistentă')))
        self.assertEqual(post('admin', '/api/charge/meta', {'id': 'abc'})[0], 400)
        S.q = lambda sql, args=(): [{'?column?': 1}]
        code, out = post('admin', '/api/charge/meta', {'id': 5, 'cost': '12,5'})
        self.assertEqual((code, out['ok'], out['meta']['cost']), (200, True, 12.5))
        self.assertEqual(post('family', '/api/charge/meta', {'id': 5, 'cost': '1'})[0], 403)
        self.assertEqual(post('admin', '/api/charge/meta', {'id': 5}, pin_ok=False)[1], dict(ok=False, reason='pin'))

    def test_rules_add_toggle_delete(self):
        code, out = post('admin', '/api/rules', {'name': 'r1', 'type': 'plug_limit', 'limit': 70})
        self.assertEqual(code, 200)
        rs = out['rules']
        self.assertEqual(len(rs), 1)
        rid = rs[0]['id']
        self.assertTrue(post('admin', '/api/rules', {'toggle': rid})[1]['rules'][0]['enabled'] != rs[0].get('enabled'))
        self.assertEqual(post('admin', '/api/rules', {'delete': rid})[1]['rules'], [])
        self.assertEqual(post('user', '/api/rules', {'delete': rid})[0], 403)

    def test_cmd_family_may_only_use_the_family_list(self):
        calls = []
        S.run_command = lambda car, name, arg=None: calls.append((car, name, arg)) or dict(ok=True)
        self.assertEqual(post('family', '/api/cmd/lock', {'car': 2, 'arg': 1})[1], dict(ok=True))
        self.assertEqual(post('family', '/api/cmd/trunk', {})[0], 403)
        self.assertEqual(post('user', '/api/cmd/lock', {})[0], 403)
        self.assertEqual(post('admin', '/api/cmd/trunk', {})[1], dict(ok=True))
        self.assertEqual(calls, [(2, 'lock', 1), (1, 'trunk', None)])

    def test_config_needs_pin_when_set_and_local_network_when_not(self):
        self.assertEqual(post('admin', '/api/config/test', {'what': 'x'}, pin_ok=False)[1], dict(ok=False, reason='pin'))
        S.FL['pin'] = ''
        h = Fake('admin', '/api/config', b'{}')
        h.headers['Cf-Ray'] = 'x'                                                  # vine prin Cloudflare = din internet
        h.do_POST()
        self.assertEqual(h.out[0], 403)
        self.assertIn('PIN', h.out[1]['reason'])

    def test_unknown_post_path_is_403_for_non_admin_and_404_for_admin(self):
        self.assertEqual(post('admin', '/api/nu_exista', {})[0], 404)
        self.assertEqual(post('family', '/api/nu_exista', {})[0], 403)


if __name__ == '__main__':
    unittest.main()
