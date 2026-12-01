import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from features import metrics as M                 # noqa: E402
from features import software as SW               # noqa: E402
from features import trips as TR                  # noqa: E402
from features import usage as US                  # noqa: E402


def d(km, kwh, i=1):
    return dict(id=i, distance=km, kwh=kwh)


class WhKmRuleTests(unittest.TestCase):
    def test_a_valid_drive(self):
        self.assertAlmostEqual(M.drive_wh_km(10, 1.5), 150.0)
        self.assertAlmostEqual(M.drive_wh_km('10', '1.5'), 150.0)                       # valori din baza pot veni ca text / Decimal

    def test_invalid_drives_give_no_figure(self):
        for km, kwh in ((0.4, 0.2), (0.99, 0.1), (10, 0), (10, -1.0), (10, None), (None, 1), (10, 16.0), ('x', 1)):
            self.assertIsNone(M.drive_wh_km(km, kwh), (km, kwh))
        self.assertIsNotNone(M.drive_wh_km(1, 1.5))                                      # exact 1 km, 1500 Wh/km: inca valid
        self.assertIsNone(M.drive_wh_km(1, 1.6))

    def test_totals_use_only_the_valid_drives_and_count_the_skipped(self):
        t = M.totals([d(10, 1.5), d(20, 3.0), d(0.4, 0.2), d(15, None), d(12, -1.0)])
        self.assertEqual((t['n'], t['n_valid'], t['skipped']), (5, 2, 3))
        self.assertEqual((t['km'], t['kwh']), (30.0, 4.5))
        self.assertAlmostEqual(t['wh_km'], 150.0)

    def test_totals_with_nothing_valid(self):
        t = M.totals([d(0.5, 0.1)])
        self.assertIsNone(t['wh_km'])
        self.assertEqual(M.totals([])['n'], 0)


class OneRuleEverywhereTests(unittest.TestCase):
    """Acelasi set de curse da acelasi Wh/km in Statistici consum si in Software (regula comuna)."""
    ROWS = [d(10, 1.5, 1), d(20, 3.0, 2), d(30, 4.5, 3), d(0.4, 0.2, 4), d(15, None, 5), d(12, -1.0, 6), d(5, 9.0, 7)]       # ultimele 4: invalide

    def test_usage_and_software_agree(self):
        now = dt.datetime(2026, 11, 29, 12, 0, 0)
        rows = [dict(id=r['id'], start_date=(now - dt.timedelta(days=1)).isoformat(), distance=r['distance'], kwh=r['kwh'], duration_min=30, outside_temp_avg=10.0, start_name='A', end_name='B') for r in self.ROWS]
        usage = US.summarize(rows, 'days', 7, now, eff=0.15)
        self.assertEqual((usage['km'], usage['kwh'], usage['wh_km']), (60.0, 9.0, 150))
        self.assertEqual(SW.wh_km(self.ROWS), usage['wh_km'])                           # 60 km valizi > 20: acelasi 150 Wh/km

    def test_software_needs_enough_valid_km(self):
        self.assertIsNone(SW.wh_km([d(10, 1.5), d(5, 0.0)]))                            # doar 10 km valizi: prea putin pentru o medie


    def test_a_trip_takes_its_wh_km_from_the_valid_drives_only(self):
        def drv(i, hour, km, kwh):
            return dict(id=i, start_date='2026-11-20T%02d:00:00' % hour, end_date='2026-11-20T%02d:30:00' % hour, distance=km, kwh=kwh, duration_min=30)
        t = TR.group([drv(1, 8, 10, 1.5), drv(2, 9, 20, 3.0), drv(3, 10, 0.4, 0.9)], [], dt.timedelta(hours=3))
        self.assertEqual(len(t), 1)
        self.assertEqual(t[0]['wh_km'], 150)                       # cursa de 0,4 km cu 0,9 kWh (2250 Wh/km) nu mai strica media: 4,5 kWh / 30 km
        self.assertEqual((t[0]['km'], t[0]['n_drives']), (30.4, 3))  # distanta totala a calatoriei ramane cu toate cursele


if __name__ == '__main__':
    unittest.main()
