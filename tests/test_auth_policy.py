"""Politica de autentificare (Faza E3): cine e acceptat, cu ce rol, de unde. Scenariile trec prin H.authed / pin_check / host_ok / origin_ok reale (fara socket); rezultatele asteptate
sunt cele ale codului dinaintea mutarii in core/auth.py (testul a fost rulat si pe codul vechi)."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DATA_DIR', tempfile.mkdtemp(prefix='tesla-ui-authp-'))
os.environ.setdefault('DEMO_ONLY', '1')
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))
import server as S  # noqa: E402
from isolation import Isolated  # noqa: E402


class Req(S.H):
    def __init__(self, ip='192.168.1.50', **headers):
        self.client_address = (ip, 1)
        self.headers = headers


class AuthPolicy(Isolated):
    def setUp(self):
        S.DEMO_ONLY = False
        S.AUTH['pw'] = ''
        S.ACCESS.update(team='', aud='', email='')
        S.ROLES.clear()
        S.PINF.clear()
        S.FL['pin'] = '4321'

    def role_of(self, r):
        r.role = 'admin'                                   # implicit
        return (r.authed(), r.role)

    def test_demo_is_open(self):
        S.DEMO_ONLY = True
        self.assertEqual(self.role_of(Req('8.8.8.8')), (True, 'admin'))

    def test_lan_without_password_only_private_addresses(self):
        self.assertEqual(self.role_of(Req('192.168.1.50')), (True, 'admin'))
        self.assertEqual(self.role_of(Req('127.0.0.1')), (True, 'admin'))
        self.assertEqual(self.role_of(Req('::ffff:10.0.0.7')), (True, 'admin'))
        self.assertEqual(self.role_of(Req('8.8.8.8')), (False, 'admin'))

    def test_internet_without_access_or_password_is_closed(self):
        self.assertEqual(self.role_of(Req('10.0.0.1', **{'Cf-Ray': 'x'})), (False, 'admin'))

    def test_password_and_cookie(self):
        S.AUTH['pw'] = 'parola-lunga-123'
        good = S.sess_make()
        self.assertEqual(self.role_of(Req('192.168.1.50')), (False, 'admin'))
        self.assertEqual(self.role_of(Req('192.168.1.50', Cookie='a=1; sess=' + good)), (True, 'admin'))
        self.assertEqual(self.role_of(Req('192.168.1.50', Cookie='sess=' + good[:-3] + 'abc')), (False, 'admin'))
        self.assertEqual(self.role_of(Req('1.2.3.4', **{'Cf-Ray': 'x', 'Cookie': 'sess=' + good})), (True, 'admin'))

    def test_cloudflare_access_sets_the_role(self):
        S.access_ok = lambda tok: tok.lower() if tok else False
        S.ACCESS.update(team='t', aud='a', email='Boss@x.ro')
        S.ROLES.update({'wife@x.ro': 'family', 'kid@x.ro': 'viewer'})
        mk = lambda em: Req('1.2.3.4', **{'Cf-Ray': 'x', 'Cf-Access-Jwt-Assertion': em})
        self.assertEqual(self.role_of(mk('boss@x.ro')), (True, 'admin'))
        self.assertEqual(self.role_of(mk('wife@x.ro')), (True, 'family'))
        self.assertEqual(self.role_of(mk('kid@x.ro')), (True, 'viewer'))
        self.assertEqual(self.role_of(mk('stranger@x.ro')), (True, 'viewer'))
        r = Req('1.2.3.4', **{'Cf-Ray': 'x'})                                  # fara JWT valid
        self.assertEqual(self.role_of(r), (False, 'admin'))

    def test_pin_limit_and_constant_comparison(self):
        ok = lambda pin: Req('192.168.1.50', **{'X-Pin': pin}).pin_check()
        self.assertEqual(ok('4321'), (True, '', 200))
        for _ in range(5):
            self.assertEqual(ok('0000')[1:], ('PIN greșit.', 403))
        self.assertEqual(ok('4321')[2], 429)                                   # dupa 5 greseli de la acelasi IP, chiar si PIN-ul corect e refuzat
        self.assertEqual(Req('192.168.1.99', **{'X-Pin': '4321'}).pin_check(), (True, '', 200))      # alt IP
        S.FL['pin'] = ''
        self.assertEqual(Req('192.168.1.60', **{'X-Pin': ''}).pin_check()[1:], ('PIN greșit sau neconfigurat.', 403))

    def test_host_and_origin_checks(self):
        S.allowed_hosts = lambda: {'tesla.exemplu.ro'}
        self.assertTrue(Req(Host='192.168.0.5:4100').host_ok())
        self.assertTrue(Req(Host='masina.lan').host_ok())
        self.assertTrue(Req(Host='tesla.exemplu.ro').host_ok())
        self.assertFalse(Req(Host='evil.example.com').host_ok())
        self.assertTrue(Req(Host='evil.example.com', **{'Cf-Ray': 'x'}).host_ok())      # prin Cloudflare nu se verifica Host
        self.assertIn('evil.example.com', Req(Host='evil.example.com').host_msg())
        self.assertTrue(Req(Host='192.168.0.5:4100', Origin='http://192.168.0.5:4100').origin_ok())
        self.assertFalse(Req(Host='192.168.0.5:4100', Origin='http://evil.com').origin_ok())
        self.assertTrue(Req(Host='x', Origin='http://evil.com', **{'Cf-Ray': 'x'}).origin_ok())
        self.assertEqual(Req('10.0.0.1', **{'Cf-Connecting-Ip': '5.5.5.5'}).client_ip(), '5.5.5.5')
        self.assertEqual(Req('10.0.0.1', **{'X-Forwarded-For': '5.5.5.5'}).client_ip(), '10.0.0.1')


if __name__ == '__main__':
    unittest.main()
