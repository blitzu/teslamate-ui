import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from features import costs as C                       # noqa: E402
from features import usage as US                      # noqa: E402

NOW = dt.datetime(2026, 11, 29, 12, 0, 0)


def ch(day, kwh, cost, provider='Acasă', used=None):
    return dict(start_date='2026-11-%02dT10:00:00' % day, charge_energy_added=kwh, charge_energy_used=used if used is not None else kwh * 1.1, cost_eff=cost, provider=provider)


def dr(i, day, km, kwh):
    return dict(id=i, start_date='2026-11-%02dT08:00:00' % day, distance=km, kwh=kwh)


CHARGES = [ch(2, 40, 48.0), ch(9, 30, 36.0), ch(15, 20, 6.0, 'Tesla Supercharger'), ch(20, 10, None, 'Necunoscut'), ch(25, 25, 30.0)]
DRIVES = [dr(1, 3, 100.0, 18.0), dr(2, 10, 200.0, 36.0), dr(3, 16, 50.0, 9.0), dr(4, 22, 150.0, 27.0)]
DCOST = {1: (21.6, 1.2, False), 2: (43.2, 1.2, False), 3: (9.0, 1.0, False), 4: (32.4, 1.2, False)}          # 106.2 lei pe 90 kWh
IDLE = dict(kwh=12.0, cost=12.0, hours=300.0, cats=[dict(key='climate', kwh=5.0, cost=5.0), dict(key='sleep', kwh=7.0, cost=7.0), dict(key='sentry', kwh=0.0, cost=0.0)])


class CostSummaryTests(unittest.TestCase):
    def s(self, **kw):
        a = dict(charges=CHARGES, drives=DRIVES, drive_costs=DCOST, idle=IDLE, now=NOW)
        a.update(kw)
        return C.summarize(a.pop('charges'), a.pop('drives'), a.pop('drive_costs'), a.pop('idle'), **a)

    def test_paid_is_the_sum_of_the_charge_costs_and_unpriced_ones_are_counted_not_valued(self):
        o = self.s()
        self.assertEqual(o['paid'], 120.0)                                                  # 48 + 36 + 6 + 30
        self.assertEqual((o['n'], o['n_priced'], o['n_unpriced']), (5, 4, 1))
        self.assertEqual(o['kwh_added'], 125.0)
        self.assertEqual(o['price_kwh'], round(120.0 / 115.0, 3))                           # pretul mediu doar pe kWh cu pret (fara cei 10 kWh necunoscuti)

    def test_only_charges_inside_the_period_count(self):
        o = self.s(lo=dt.datetime(2026, 11, 8), hi=dt.datetime(2026, 11, 21))              # 9, 15 si 20 noiembrie
        self.assertEqual((o['n'], o['paid']), (3, 42.0))
        self.assertEqual(o['drives'], 2)                                                    # cursele 2 (10) si 3 (16)
        self.assertEqual(o['km'], 250.0)
        self.assertEqual(o['days'], 13)

    def test_providers_add_up_to_the_total(self):
        o = self.s()
        self.assertEqual(round(sum(p['paid'] for p in o['providers']), 2), o['paid'])
        self.assertEqual(sum(p['n'] for p in o['providers']), o['n'])
        self.assertEqual(o['providers'][0]['name'], 'Acasă')                               # cel mai mare cheltuit primul
        self.assertEqual(o['providers'][0]['paid'], 114.0)                                 # 48 + 36 + 30
        sc = next(p for p in o['providers'] if p['name'] == 'Tesla Supercharger')
        self.assertEqual(sc['price'], 0.3)
        self.assertEqual(next(p for p in o['providers'] if p['name'] == 'Necunoscut')['unpriced'], 1)

    def test_consumed_is_driving_plus_parked_and_the_rest_is_shown(self):
        o = self.s()
        self.assertEqual(o['driving']['cost'], 106.2)
        self.assertEqual(o['parked']['cost'], 12.0)
        self.assertEqual(o['consumed'], 118.2)
        self.assertEqual(o['rest'], round(o['paid'] - o['consumed'], 2))                    # 120 - 118,2 = 1,8: energia ramasa in baterie + marja estimarii
        self.assertEqual([c['key'] for c in o['parked']['cats']], ['climate', 'sleep'])     # functia fara energie nu apare

    def test_per_100_km_uses_the_distance_of_the_same_period(self):
        o = self.s()
        self.assertEqual(o['km'], 500.0)
        self.assertEqual(o['per100']['paid'], 24.0)                                         # 120 / 500 * 100
        self.assertEqual(o['per100']['consumed'], round(118.2 / 500 * 100, 2))
        self.assertEqual(o['per_day'], round(120.0 / o['days'], 2))

    def test_nothing_priced_means_no_money_figures_but_energy_is_kept(self):
        o = self.s(charges=[ch(2, 40, None), ch(9, 30, None)], drive_costs={}, idle=dict(kwh=3.0, cost=None, cats=[]))
        self.assertIsNone(o['paid'])
        self.assertEqual((o['n'], o['n_priced'], o['n_unpriced'], o['kwh_added']), (2, 0, 2, 70.0))
        self.assertIsNone(o['consumed'])
        self.assertIsNone(o['per100']['paid'])
        self.assertIsNone(o['price_kwh'])

    def test_without_idle_data_the_estimate_is_left_out_not_guessed(self):
        o = self.s(idle=None)
        self.assertIsNone(o['parked'])
        self.assertIsNone(o['consumed'])
        self.assertIsNone(o['rest'])
        self.assertEqual(o['paid'], 120.0)                                                  # banii platiti nu depind de estimare

    def test_empty_period(self):
        o = self.s(lo=dt.datetime(2026, 1, 1), hi=dt.datetime(2026, 1, 31))
        self.assertEqual((o['n'], o['drives'], o['km']), (0, 0, 0.0))
        self.assertIsNone(o['paid'])
        self.assertEqual(o['providers'], [])

    def test_whole_history_period_has_a_day_count(self):
        o = self.s()
        self.assertEqual(o['days'], (NOW - dt.datetime(2026, 11, 2, 10, 0)).days + 1)       # de la prima incarcare / cursa


class SeriesTests(unittest.TestCase):
    def test_the_buckets_add_up_to_the_totals(self):
        o = C.summarize(CHARGES, DRIVES, DCOST, IDLE, now=NOW)
        sr = o['series']
        self.assertEqual(sr['unit'], 'day')                                                # 28 de zile
        self.assertEqual(round(sum(b['home'] + b['other'] for b in sr['items']), 2), o['paid'])
        self.assertEqual(round(sum(b['km'] for b in sr['items']), 1), o['km'])
        self.assertEqual(round(sum(b['kwh'] for b in sr['items']), 1), o['kwh_added'])

    def test_home_is_separated_from_the_rest(self):
        sr = C.summarize(CHARGES, DRIVES, DCOST, IDLE, now=NOW)['series']['items']
        by = {b['k']: b for b in sr}
        self.assertEqual((by['2026-11-02']['home'], by['2026-11-02']['other']), (48.0, 0.0))        # Acasa
        self.assertEqual((by['2026-11-15']['home'], by['2026-11-15']['other']), (0.0, 6.0))         # Supercharger
        self.assertEqual(by['2026-11-20']['home'] + by['2026-11-20']['other'], 0.0)                  # fara pret: kWh numarati, banii nu

    def test_empty_days_are_kept_so_the_axis_is_right(self):
        sr = C.summarize(CHARGES, DRIVES, DCOST, IDLE, lo=dt.datetime(2026, 11, 1), hi=dt.datetime(2026, 11, 8), now=NOW)['series']['items']
        self.assertEqual([b['k'] for b in sr], ['2026-11-0%d' % d for d in range(1, 8)])

    def test_unit_follows_the_length_of_the_period(self):
        def unit(days):
            lo = NOW - dt.timedelta(days=days)
            return C.summarize([dict(start_date=lo.isoformat(), charge_energy_added=10, cost_eff=5.0, provider='Acasă')], [], {}, None, lo=lo, now=NOW)['series']['unit']
        self.assertEqual((unit(30), unit(100), unit(400)), ('day', 'week', 'month'))

    def test_weeks_start_on_monday_and_months_on_the_first(self):
        lo = dt.datetime(2026, 8, 1)
        w = C.summarize([dict(start_date='2026-09-02T10:00:00', charge_energy_added=10, cost_eff=7.0, provider='Acasă')], [], {}, None, lo=lo, now=NOW)['series']
        self.assertEqual(w['unit'], 'week')
        self.assertTrue(all(dt.date.fromisoformat(b['k']).weekday() == 0 for b in w['items']))
        self.assertEqual(next(b for b in w['items'] if b['home'] > 0)['k'], '2026-08-31')       # 2 septembrie = miercuri; saptamana incepe luni 31 august
        lo2 = dt.datetime(2025, 11, 1)
        m = C.summarize([dict(start_date='2026-03-15T10:00:00', charge_energy_added=10, cost_eff=7.0, provider='Acasă')], [], {}, None, lo=lo2, now=NOW)['series']
        self.assertEqual(m['unit'], 'month')
        self.assertTrue(all(b['k'].endswith('-01') for b in m['items']))

    def test_the_local_day_decides_the_bucket(self):
        import zoneinfo
        tz = zoneinfo.ZoneInfo('Europe/Bucharest')                                           # +2 in noiembrie: 23:30 UTC e deja a doua zi
        o = C.summarize([dict(start_date='2026-11-10T23:30:00', charge_energy_added=10, cost_eff=5.0, provider='Acasă')], [], {}, None, now=NOW, tz=tz)['series']['items']
        self.assertEqual([b['k'] for b in o if b['home'] > 0], ['2026-11-11'])

    def test_nothing_in_the_period(self):
        self.assertEqual(C.summarize([], [], {}, None, now=NOW)['series']['items'], [])


class UsageRangeTests(unittest.TestCase):
    """Statistici consum pe perioada comuna: [lo, hi) si o fereastra de comparatie de aceeasi lungime inainte."""
    def rows(self):
        def r(i, day, km, kwh):
            return dict(id=i, start_date='2026-11-%02dT08:00:00' % day, distance=km, kwh=kwh, duration_min=30, outside_temp_avg=10.0, start_name='A', end_name='B')
        return [r(1, 3, 10.0, 1.5), r(2, 10, 20.0, 3.0), r(3, 16, 15.0, 3.0), r(4, 22, 12.0, 1.8), r(5, 28, 10.0, 2.0)]

    def test_range_window_and_its_comparison(self):
        o = US.summarize(self.rows(), 'range', 10, NOW, eff=0.15, lo=dt.datetime(2026, 11, 15), hi=dt.datetime(2026, 11, 25))
        self.assertEqual((o['drives'], o['km'], o['kwh']), (2, 27.0, 4.8))                  # cursele 16 si 22 noiembrie
        self.assertEqual(o['prev']['km'], 20.0)                                              # 5-15 noiembrie: cursa din 10
        self.assertEqual(o['prev']['wh_km'], 150)

    def test_range_open_at_the_end_means_until_now_and_open_start_means_everything(self):
        o = US.summarize(self.rows(), 'range', 15, NOW, lo=dt.datetime(2026, 11, 15))
        self.assertEqual(o['drives'], 3)                                                     # 16, 22, 28
        every = US.summarize(self.rows(), 'range', 1, NOW)
        self.assertEqual(every['drives'], 5)
        self.assertEqual(every['prev']['km'], 0.0)                                           # tot istoricul: nu exista perioada de comparatie


if __name__ == '__main__':
    unittest.main()
