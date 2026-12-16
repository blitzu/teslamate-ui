"""Costul automat la statiile publice (tariful statiei, apoi creditul furnizorului) si consumul pachetelor."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DATA_DIR', tempfile.mkdtemp(prefix='tesla-ui-cost-'))
os.environ.setdefault('DEMO_ONLY', '1')
sys.path.insert(0, ROOT)
import server as S  # noqa: E402,F401
from features import credits as CR, pricing as PR  # noqa: E402


def pack(i, kind='money', amount=100.0, paid=50.0, **kw):
    return dict(dict(id=i, provider='iHunt', kind=kind, paid=paid, amount=amount, since='2026-01-01', expires='', fee=0, fee_in_credit=1, km_kwh=None, source=''), **kw)


def item(i, base, **kw):
    return dict(dict(id=i, provider='iHunt', start='2026-02-%02d' % i, base=base, voucher=0.0, km=None, kwh=10.0, tesla=None), **kw)


def station(sel, auto, *tariffs):
    return dict(name='Statia A', provider='iHunt', sel=sel, auto=auto, tariffs=[dict(kind=k, price=p) for k, p in tariffs])


class StationTariff(unittest.TestCase):
    def test_the_tariff_you_picked_wins_over_the_matched_one(self):
        meta = {'5': dict(station=station(1, False, ('dc', 2.0), ('dc', 1.5)))}
        t = PR.station_tariff(9, station(0, True, ('dc', 2.0), ('dc', 1.5)), PR.chosen_tariffs(meta), True)
        self.assertEqual(t['price'], 1.5)

    def test_a_list_price_wins_over_a_price_you_typed(self):
        meta = {'4': dict(station=station(1, False, ('dc', 1.5), ('manual', 0.75))), '8': dict(station=station(0, False, ('dc', 1.5)))}
        self.assertEqual(PR.station_tariff(6, station(0, True, ('dc', 1.5)), PR.chosen_tariffs(meta), True)['price'], 1.5)

    def test_without_a_pick_the_matched_tariff_must_fit_ac_or_dc(self):
        st = station(0, True, ('dc', 2.0), ('ac', 1.0))
        self.assertEqual(PR.station_tariff(1, st, {}, True)['price'], 2.0)
        self.assertEqual(PR.station_tariff(1, st, {}, False)['price'], 1.0)
        self.assertIsNone(PR.station_tariff(1, station(-1, True, ('dc', 2.0), ('dc', 3.0)), {}, True))


class TeslaWins(unittest.TestCase):
    def test_a_session_in_the_tesla_history_is_never_priced_from_another_station(self):
        class Fake:
            def tesla_match(self, r):
                return dict(paid=True, due=0.0, credit_km=85.0, share=1.0)

            tesla_cost = adjust = info = lambda self, *a: None

        st = dict(name='Mall', provider='e-charge', sel=0, auto=True, tariffs=[dict(kind='dc', price=2.49)])
        saved = S.CREDITS, S.PLACES, S.meta_load
        S.CREDITS, S.PLACES, S.meta_load = Fake(), None, lambda: {'7': dict(station=st)}
        try:
            r = PR.decorate([dict(id=7, dc=True, charge_energy_added=17.4, start_date='2026-02-01T10:00:00', name='Mall', cost=None)])[0]
        finally:
            S.CREDITS, S.PLACES, S.meta_load = saved
        self.assertEqual((r['provider'], r['cost_eff'], r['cost_est'], r['station']), ('Tesla', 0.0, False, None))


class TypedVoucher(unittest.TestCase):
    def test_the_voucher_you_typed_is_taken_first_and_exactly(self):
        v = pack(10, 'voucher', amount=20.0, paid=0.0), pack(11, 'voucher', amount=25.0, paid=0.0)
        items = [dict(item(1, 30.0), fixed=None), dict(item(2, 60.0), fixed=20.0), dict(item(3, 7.0), fixed=7.0)]
        per, used = CR.allocate(list(v), items)
        self.assertEqual((per[2], per[3]), (20.0, 7.0))
        self.assertAlmostEqual(per[1], 45.0 - 27.0)                                   # restul ramane pentru incarcarea fara voucher scris
        self.assertAlmostEqual(used[10]['used'] + used[11]['used'], 45.0)

    def test_with_a_typed_voucher_the_typed_cost_is_the_full_price(self):
        r = dict(provider='iHunt', start_date='2026-02-03', cost_eff=50.0, charge_energy_added=18.0)
        c = CR.adjust_row([], r, dict(cost=50.0, voucher=20.0), 20.0)
        self.assertEqual(c['cost'], 30.0)
        self.assertIsNone(CR.adjust_row([], r, dict(cost=50.0, voucher=0.0), 0.0))     # voucher 0 = platit integral


class PackBalance(unittest.TestCase):
    def test_a_used_up_pack_stops_discounting(self):
        cover = CR.drain([pack(1)], [item(1, 60.0), item(2, 60.0), item(3, 10.0)])
        self.assertEqual(cover, {1: (1, 60.0), 2: (1, 40.0), 3: (None, 0.0)})
        self.assertEqual(CR.adjust(pack(1), 60.0, limit=40.0)[0], 40.0)          # 40 din credit (la jumatate) + 20 la pret intreg
        self.assertIsNone(CR.adjust_row([pack(1)], dict(provider='iHunt', start_date='2026-02-03', cost_eff=10.0), {}, cover=(None, 0.0)))

    def test_a_partly_credited_supercharger_session_costs_what_tesla_charged(self):
        p = pack(1, 'km', amount=1000.0, paid=1.0, provider='Tesla', km_kwh=5.0)
        t = dict(sid=1, start='2026-02-01T10:00:00', site='x', kwh=60.0, credit_km=30.0, share=1.0, due=80.0)
        cost, km = CR.adjust(p, None, None, 0.0, 60.0, t)
        self.assertEqual((cost, km), (80.03, 30.0))


if __name__ == '__main__':
    unittest.main()
