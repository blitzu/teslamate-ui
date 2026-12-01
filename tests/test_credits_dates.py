"""Creditele de incarcare sunt cronologice dupa data PRIMIRII, iar un pachet adaugat tarziu (cu data din trecut) reface calculele de la acea data incolo."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DATA_DIR', tempfile.mkdtemp(prefix='tesla-ui-crd-'))
os.environ.setdefault('DEMO_ONLY', '1')
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))
import server as S  # noqa: E402
from features import credits as CR  # noqa: E402
from isolation import Isolated  # noqa: E402


def pack(i, provider, since, kind='money', amount=100, paid=50, **kw):
    return dict(dict(id=i, provider=provider, kind=kind, paid=paid, amount=amount, since=since, expires='', fee=0, fee_in_credit=1, km_kwh=None, source=''), **kw)


class Chronology(unittest.TestCase):
    def test_a_pack_added_late_with_an_earlier_date_takes_the_charges_from_its_date(self):
        late = pack(2, 'iHunt', '2026-01-15')
        newer = pack(1, 'iHunt', '2026-03-01', paid=80)
        charge = '2026-02-10'
        self.assertIsNone(CR.pick([newer], 'iHunt', charge))                               # inainte: nimic nu se aplica pe 10 feb
        self.assertEqual(CR.pick([newer, late], 'iHunt', charge)['id'], 2)                 # dupa ce adaugi (tarziu) pachetul primit pe 15 ian
        self.assertEqual(CR.pick([newer, late], 'iHunt', '2026-03-05')['id'], 1)           # dupa 1 martie ramane cel mai recent
        self.assertEqual(CR.pick([newer, late], 'iHunt', '2026-01-10'), None)              # inainte de primire nu se aplica

    def test_vouchers_are_taken_off_the_charges_in_date_order(self):
        items = [dict(id=i, provider='iHunt', start=d, base=8.0) for i, d in ((1, '2026-01-20'), (2, '2026-02-20'), (3, '2026-03-20'))]
        v = pack(10, 'iHunt', '2026-02-01', kind='voucher', amount=10, paid=0)
        per, used = CR.allocate([v], items)
        self.assertEqual(per, {2: 8.0, 3: 2.0})
        w = pack(11, 'iHunt', '2026-01-01', kind='voucher', amount=5, paid=0)              # primit mai devreme, adaugat dupa
        per, used = CR.allocate([v, w], items)
        self.assertEqual(per, {1: 5.0, 2: 8.0, 3: 2.0})
        self.assertEqual((used[10]['used'], used[11]['used']), (10.0, 5.0))


class Listing(Isolated):
    def test_listing_is_chronological_and_saving_recomputes_the_costs(self):
        import features
        route = lambda m, p: S.ROUTES[(m, p)][0]
        h = type('H', (), dict(role='admin'))()
        save, listing = route('POST', '/api/credits/save'), route('GET', '/api/credits')
        for since in ('2026-03-01', '', '2026-01-15'):
            save(h, dict(provider='iHunt', kind='money', paid='50', amount='100', since=since))
        order = [p['since'] for p in listing(h, {})['packs']]
        self.assertEqual(order, ['', '2026-01-15', '2026-03-01'])
        class DC:
            cache = {'k': (0, 1)}
        S.DRIVECOST = DC
        S.PROV_CACHE['x'] = 1
        save(h, dict(provider='iHunt', kind='money', paid='50', amount='100', since='2026-02-01'))
        self.assertEqual((DC.cache, S.PROV_CACHE), ({}, {}))                               # costul curselor si furnizorii se refac de la zero
        S.OWN.run('delete from credit_packs')


if __name__ == '__main__':
    unittest.main()
