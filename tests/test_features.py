"""Teste pentru modulele din features/ (depozit propriu, evenimente, backup TeslaMate)."""
import datetime as dt
import decimal
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='tesla-ui-feat-')
os.environ.setdefault('DATA_DIR', TMP)
os.environ.setdefault('DEMO_ONLY', '1')
sys.path.insert(0, ROOT)
import server as S  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from isolation import Isolated  # noqa: E402
REAL_NOTIFY = S.notify                                                 # alte teste il inlocuiesc; cele pentru receptori au nevoie de cel adevarat
from features.store import Store  # noqa: E402
from features import backup as BK  # noqa: E402


class StoreTests(Isolated):
    def test_migrate_is_incremental_and_kv(self):
        st = Store(os.path.join(tempfile.mkdtemp(), 'x.db'))
        st.migrate('m', ['create table a (id integer primary key, v text)'])
        st.migrate('m', ['create table a (id integer primary key, v text)', 'create table b (id integer primary key)'])
        st.migrate('m', ['create table a (id integer primary key, v text)', 'create table b (id integer primary key)'])    # a doua oara: nimic de facut
        self.assertEqual(st.one("select v from _schema where name='m'")['v'], 2)
        st.run('insert into a(v) values (?)', ('x',))
        self.assertEqual(st.rows('select v from a'), [{'v': 'x'}])
        st.kv_set('k', {'a': [1, 2]})
        self.assertEqual(st.kv_get('k'), {'a': [1, 2]})
        self.assertEqual(st.kv_get('lipsa', 7), 7)

    def test_tx_rolls_back(self):
        st = Store(os.path.join(tempfile.mkdtemp(), 'y.db'))
        st.run('create table t (v integer)')
        with self.assertRaises(ZeroDivisionError):
            with st.tx() as c:
                c.execute('insert into t values (1)')
                1 / 0
        self.assertEqual(st.rows('select * from t'), [])


class RegistryTests(Isolated):
    def test_route_lookup_exact_and_prefix(self):
        @S.route('GET', '/api/test-exact')
        def a(h, d):
            return 1

        @S.route('GET', '/api/test-pre/', prefix=True)
        def b(h, d):
            return 2
        self.assertIs(S.route_lookup('GET', '/api/test-exact')[0], a)
        self.assertIs(S.route_lookup('GET', '/api/test-pre/xyz')[0], b)
        self.assertIsNone(S.route_lookup('POST', '/api/test-exact'))

    def test_events_and_audit_hooks_write_to_the_own_db(self):
        self.assertIn('events', S.FEATURES)
        S.OWN.run('delete from events')
        for fn in S.MQTT_HOOKS:
            fn(1, 'sentry_mode', False, True, True)
            fn(1, 'latitude', 1.0, 2.0, True)               # nu e urmarit
            fn(1, 'plugged_in', None, True, False)          # prima valoare dupa repornire: se retine ca stare de baza (old=None)
        rows = S.OWN.rows('select key, old, new from events order by id')
        self.assertEqual(rows, [{'key': 'sentry_mode', 'old': 'False', 'new': 'True'}, {'key': 'plugged_in', 'old': None, 'new': 'True'}])
        S.audit('cmd', car=1, name='lock', actor='rule:test', ok=True, via='ble', note='x')
        self.assertEqual(S.OWN.rows('select name, actor, ok from cmd_log')[-1], {'name': 'lock', 'actor': 'rule:test', 'ok': 1})


class FakeSource:
    """Inlocuieste Postgres-ul: tabele in memorie (coloane + randuri)."""
    def __init__(self, tables):
        self.t = tables

    def columns(self, table):
        return self.t.get(table, {}).get('cols', [])

    def max_id(self, table):
        rows = self.t[table]['rows']
        return max([r[0] for r in rows], default=0)

    def rows(self, table, cols, after_id=None):
        allc = [c for c, _ in self.t[table]['cols']]
        idx = [allc.index(c) for c in cols]
        out = [tuple(r[i] for i in idx) for r in sorted(self.t[table]['rows']) if after_id is None or r[0] > after_id]
        for i in range(0, len(out), 2):
            yield out[i:i + 2]


class BackupTests(Isolated):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.B = BK.Backup(S, path=os.path.join(d, 'bk.db'), snapdir=os.path.join(d, 'snaps'))
        self.src = FakeSource({
            'drives': dict(cols=[('id', 'integer'), ('start_date', 'timestamp without time zone'), ('distance', 'double precision'), ('ok', 'boolean'), ('extra', 'jsonb')],
                           rows=[(1, dt.datetime(2026, 10, 1, 8, 0), 12.5, True, {'a': 1}), (2, dt.datetime(2026, 10, 2, 8, 0), decimal.Decimal('7.25'), False, None)]),
            'positions': dict(cols=[('id', 'integer'), ('latitude', 'double precision')], rows=[(1, 44.1), (2, 44.2), (3, 44.3)]),
        })

    def sync(self):
        orig = BK.TABLES
        BK.TABLES = ['drives', 'positions', 'nu_exista']
        try:
            return self.B.sync(src=self.src)
        finally:
            BK.TABLES = orig

    def test_first_sync_copies_with_conversions(self):
        r = self.sync()
        self.assertTrue(r['ok'])
        self.assertEqual(r['tables']['positions']['rows'], 3)
        self.assertNotIn('nu_exista', r['tables'])
        d = self.B.db.rows('select * from drives order by id')
        self.assertEqual(d[0]['start_date'], '2026-10-01T08:00:00')
        self.assertEqual((d[0]['ok'], d[1]['ok'], d[1]['distance']), (1, 0, 7.25))
        self.assertEqual(d[0]['extra'], '{"a": 1}')
        self.assertEqual(self.B.db.one("select pgtype from _meta where tbl='drives' and col='ok'")['pgtype'], 'boolean')

    def test_append_only_and_updates_and_no_deletes(self):
        self.sync()
        self.src.t['positions']['rows'].append((4, 44.4))
        self.src.t['drives']['rows'][0] = (1, dt.datetime(2026, 10, 1, 8, 0), 99.0, True, None)      # randul s-a schimbat (cursa terminata)
        self.src.t['drives']['rows'].pop(1)                                                           # randul a disparut din sursa
        r = self.sync()
        self.assertEqual(r['tables']['positions']['new'], 1)                                          # doar randul nou
        self.assertEqual(self.B.db.one('select distance from drives where id=1')['distance'], 99.0)   # actualizat
        self.assertEqual(self.B.db.one('select count(*) n from drives')['n'], 2)                      # cel disparut ramane in copie

    def test_new_source_column_is_added(self):
        self.sync()
        self.src.t['positions']['cols'].append(('speed', 'integer'))
        self.src.t['positions']['rows'] = [r + (50,) for r in self.src.t['positions']['rows']] + [(9, 1.0, 70)]
        self.sync()
        self.assertEqual(self.B.db.one('select speed from positions where id=9')['speed'], 70)

    def test_snapshot_and_retention(self):
        self.sync()
        name = self.B.snapshot()
        self.assertTrue(os.path.exists(name))
        con = sqlite3.connect(name)
        self.assertEqual(con.execute('select count(*) from positions').fetchone()[0], 3)
        con.close()
        for i in range(10):                                                                           # fisiere vechi: se pastreaza doar ultimele 7
            open(os.path.join(self.B.snapdir, 'teslamate-2026010%d.db' % i), 'w').close()
        os.remove(name)
        self.B.snapshot()
        left = [f for f in os.listdir(self.B.snapdir) if f.startswith('teslamate-')]
        self.assertEqual(len(left), BK.KEEP_SNAPSHOTS)

    def test_manual_charge_costs_are_part_of_the_daily_backup(self):
        d = tempfile.mkdtemp()
        meta = os.path.join(d, 'charge_meta.json')
        old_meta, old_dir = getattr(S, 'METAFILE', None), S.DATA_DIR
        S.METAFILE = meta
        try:
            self.assertIsNone(self.B.snapshot_app_files())                                    # fara fisier (nicio modificare manuala): nimic de copiat
            with open(meta, 'w') as f:
                f.write('{"5": {"cost": 12.5}}')
            self.sync()
            self.B.snapshot()
            copies = [f for f in os.listdir(self.B.snapdir) if f.startswith('charge_meta-')]
            self.assertEqual(len(copies), 1)
            self.assertEqual(open(os.path.join(self.B.snapdir, copies[0])).read(), '{"5": {"cost": 12.5}}')
            for i in range(10):                                                              # copii vechi: se pastreaza doar ultimele 7
                open(os.path.join(self.B.snapdir, 'charge_meta-2026010%d.json' % i), 'w').close()
            self.B.snapshot_app_files()
            self.assertEqual(len([f for f in os.listdir(self.B.snapdir) if f.startswith('charge_meta-')]), BK.KEEP_SNAPSHOTS)
            st = self.B.status()
            self.assertTrue(all(f.startswith('teslamate-') for f in st['snapshots']))         # lista de instantanee ramane doar cu bazele
            self.assertEqual(len(st['app_copies']), BK.KEEP_SNAPSHOTS)
        finally:
            S.METAFILE = old_meta if old_meta is not None else S.METAFILE
            S.DATA_DIR = old_dir

    def test_status_and_download_copy(self):
        self.sync()
        st = self.B.status()
        self.assertFalse(st['running'])
        self.assertEqual(st['last']['tables']['drives']['rows'], 2)
        tmp = self.B.copy_for_download()
        con = sqlite3.connect(tmp)
        self.assertEqual(con.execute('select count(*) from drives').fetchone()[0], 2)
        con.close()
        os.remove(tmp)

    def test_conv(self):
        self.assertEqual(BK.conv(True), 1)
        self.assertEqual(BK.conv(decimal.Decimal('1.5')), 1.5)
        self.assertEqual(BK.conv({'a': 1}), '{"a": 1}')
        self.assertEqual(BK.conv(b'\x01\xff'), '01ff')
        self.assertIsNone(BK.conv(None))


from features import alerts as AL  # noqa: E402
from features import sleepguard as SG  # noqa: E402


class AlertsTests(Isolated):
    def setUp(self):
        S.OWN.kv_set('alerts_cfg', {})
        S.OWN.run('delete from alerts_log')
        S.OWN.run('delete from cmd_log')
        self.sent = []
        S.notify = lambda kind, title, msg, data=None, log=True: self.sent.append((kind, title, msg))
        S.LIVE.clear()
        self.E = AL.Engine(S)

    def test_clean_validates(self):
        c = AL.clean({'tpms_low': {'bar': '9'}, 'quiet': {'start': 'abc'}, 'cabin_hot': {'temp': '5'}, 'unknown': {'x': 1}})
        self.assertEqual(c['tpms_low']['bar'], 3.5)
        self.assertEqual(c['quiet']['start'], '23:00')
        self.assertEqual(c['cabin_hot']['temp'], 20)
        self.assertNotIn('unknown', c)

    def test_quiet_hours_across_midnight(self):
        q = dict(on=True, start='23:00', end='07:00')
        self.assertTrue(AL.in_quiet(q, dt.datetime(2026, 1, 1, 23, 30)))
        self.assertTrue(AL.in_quiet(q, dt.datetime(2026, 1, 1, 6, 59)))
        self.assertFalse(AL.in_quiet(q, dt.datetime(2026, 1, 1, 12, 0)))
        self.assertFalse(AL.in_quiet(dict(q, on=False), dt.datetime(2026, 1, 1, 23, 30)))

    def test_charge_stopped_rules(self):
        S.LIVE[1] = dict(battery_level=40, charge_limit_soc=90)
        self.E.on_mqtt(1, 'charging_state', 'Charging', 'NoPower', True)
        self.E.on_mqtt(1, 'charging_state', 'Charging', 'NoPower', True)            # cooldown
        self.assertEqual(len(self.sent), 1)
        self.assertIn('curent', self.sent[0][2])
        S.LIVE[1] = dict(battery_level=90, charge_limit_soc=90)
        self.E.fired.clear()
        self.E.on_mqtt(1, 'charging_state', 'Charging', 'Stopped', True)            # a atins limita
        self.assertEqual(len(self.sent), 1)
        S.LIVE[1] = dict(battery_level=40, charge_limit_soc=90)
        S.OWN.run("insert into cmd_log(ts, car, name, actor, ok) values(?,?,?,?,?)", (time.time(), 1, 'charge_stop', 'user:admin', 1))
        self.E.on_mqtt(1, 'charging_state', 'Charging', 'Stopped', True)            # tu ai oprit-o
        self.assertEqual(len(self.sent), 1)

    def test_plugged_not_charging_waits_then_explains(self):
        S.LIVE[1] = dict(plugged_in=True, charging_state='NoPower', battery_level=30, charge_limit_soc=80)
        self.E.tick(now=1000)
        self.E.tick(now=1000 + 10 * 60)
        self.assertEqual(self.sent, [])
        self.E.tick(now=1000 + 25 * 60)
        self.assertEqual(len(self.sent), 1)
        self.assertIn('nu vine curent', self.sent[0][2])
        S.LIVE[1]['scheduled_charging_start_time'] = '2026-10-23T01:00:00'          # programata: nu alerta
        self.E.fired.clear()
        self.E.since.clear()
        self.E.tick(now=5000)
        self.E.tick(now=5000 + 3600)
        self.assertEqual(len(self.sent), 1)

    def test_not_plugged_at_night_only_at_home(self):
        S.LIVE[1] = dict(geofence='Acasă', plugged_in=False, battery_level=50, state='online')
        self.E.tick(now=1, now_dt=dt.datetime(2026, 10, 23, 21, 0))
        self.assertEqual(self.sent, [])
        self.E.tick(now=2, now_dt=dt.datetime(2026, 10, 23, 22, 3))
        self.assertEqual(len(self.sent), 1)
        self.E.tick(now=3, now_dt=dt.datetime(2026, 10, 23, 22, 4))                 # o singura data pe zi
        self.assertEqual(len(self.sent), 1)
        S.LIVE[1]['geofence'] = 'Birou'
        self.E.fired.clear()
        self.E.tick(now=10**6, now_dt=dt.datetime(2026, 10, 24, 22, 3))
        self.assertEqual(len(self.sent), 1)

    def test_tpms_and_cabin(self):
        S.LIVE[1] = dict(tpms_pressure_fl=2.1, tpms_pressure_fr=2.9, tpms_pressure_rl=0, tpms_soft_warning_rr=True, climate_keeper_mode='dog', inside_temp=41)
        self.E.tick(now=100)
        titles = [t for _, t, _ in self.sent]
        self.assertTrue(any('anvelope' in t for t in titles))
        self.assertTrue(any('fierbinte' in t for t in titles))
        tp = [m for _, t, m in self.sent if 'anvelope' in t][0]
        self.assertIn('2.10 bar', tp)
        self.assertNotIn('spate stânga', tp)                                       # 0 = senzor fara date

    def test_quiet_hours_log_but_do_not_notify_except_critical(self):
        S.OWN.kv_set('alerts_cfg', {'quiet': {'on': True, 'start': '00:00', 'end': '23:59'}})
        S.LIVE[1] = dict(tpms_pressure_fl=2.0, climate_keeper_mode='camp', inside_temp=50)
        self.E.tick(now=100, now_dt=dt.datetime(2026, 10, 23, 12, 0))
        self.assertEqual(len(self.sent), 1)
        self.assertIn('fierbinte', self.sent[0][1])                                 # doar cea critica a trecut
        self.assertEqual(len(S.OWN.rows('select * from alerts_log')), 2)            # ambele sunt in jurnal

    def test_quiet_hours_do_not_consume_the_cooldown(self):
        S.OWN.kv_set('alerts_cfg', {'quiet': {'on': True, 'start': '23:00', 'end': '07:00'}})
        S.LIVE[1] = dict(tpms_pressure_fl=2.0)
        self.E.tick(now=1000, now_dt=dt.datetime(2026, 10, 23, 23, 30))
        self.assertEqual(self.sent, [])                                             # retinuta de orele de liniste
        self.E.tick(now=1000 + 660, now_dt=dt.datetime(2026, 10, 23, 23, 41))
        self.assertEqual(self.sent, [])
        self.E.tick(now=1000 + 1320, now_dt=dt.datetime(2026, 10, 24, 7, 5))        # dupa liniste: trimisa, nu pierduta 24 h
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(len(S.OWN.rows('select * from alerts_log')), 1)            # jurnalizata o singura data
        self.E.tick(now=1000 + 1400, now_dt=dt.datetime(2026, 10, 24, 7, 6))
        self.assertEqual(len(self.sent), 1)                                         # acum cooldown-ul e activ

    def test_globally_disabled_alerts_send_and_log_nothing(self):
        S.OWN.kv_set('alerts_cfg', {'enabled': False})
        self.assertFalse(self.E.fire('tire_leak', 'T', 'm'))
        self.assertEqual((self.sent, S.OWN.rows('select * from alerts_log')), ([], []))
        self.assertTrue(self.E.fire('test', 'T', 'm'))                              # testul manual merge oricum

    def test_plugged_not_charging_ignores_a_stop_you_just_sent(self):
        S.LIVE[1] = dict(plugged_in=True, charging_state='Stopped', battery_level=30, charge_limit_soc=80)
        S.OWN.run("insert into cmd_log(ts, car, name, actor, ok) values(?,?,?,?,?)", (time.time() - 1800, 1, 'charge_stop', 'user:admin', 1))
        self.E.tick(now=time.time())
        self.E.tick(now=time.time() + 3600)
        self.assertEqual(self.sent, [])

    def test_rain_is_retried_after_quiet_hours(self):
        S.OWN.kv_set('alerts_cfg', {'quiet': {'on': True, 'start': '23:00', 'end': '07:00'}})
        S.LIVE[1] = dict(windows_open=True, latitude=45.0, longitude=25.0)
        orig = S._get_text
        S._get_text = lambda url, t=15: '{"current":{"precipitation":1.0},"hourly":{"precipitation":[1.0]}}'
        try:
            self.E.tick(now=1000, now_dt=dt.datetime(2026, 10, 23, 23, 30))
            self.assertEqual(self.sent, [])
            self.E.tick(now=1000 + 700, now_dt=dt.datetime(2026, 10, 24, 7, 10))
        finally:
            S._get_text = orig
        self.assertEqual(len(self.sent), 1)

    def test_rain_with_open_window(self):
        S.LIVE[1] = dict(windows_open=True, latitude=44.43, longitude=26.1)
        S._get_text = lambda url, timeout=20: '{"current": {"precipitation": 0.0}, "hourly": {"precipitation": [0.0, 0.8]}}'
        self.E.tick(now=1000)
        self.assertEqual(len(self.sent), 1)
        self.assertIn('urmează', self.sent[0][1])
        self.E.tick(now=3000)
        self.assertEqual(len(self.sent), 1)                                         # o singura alerta per episod
        self.E.on_mqtt(1, 'windows_open', True, False, True)
        self.assertNotIn(1, self.E.rain_alerted)


class SleepGuardTests(Isolated):
    H = 3600

    def test_interval_helpers(self):
        self.assertEqual(SG.merge([[5, 8], [1, 3], [2, 4]]), [[1, 4], [5, 8]])
        self.assertEqual(SG.subtract([[0, 10]], [[2, 3], [5, 7]]), [[0, 2], [3, 5], [7, 10]])
        self.assertTrue(SG.overlaps(1, 5, [[4, 9]]))
        self.assertFalse(SG.overlaps(1, 4, [[4, 9]]))

    def test_analyze_reasons_and_busy_gap(self):
        H = self.H
        base = 1_800_000_000 - (1_800_000_000 % 86400)                               # miezul noptii UTC
        online = [[base, base + 6 * H]]
        busy = [[base + H, base + H + 20 * 60]]                                      # cursa 01:00-01:20 (+-5 min taiate)
        sentry = [[base + 2 * H, base + 3 * H]]
        cmds = [(base + 4 * H, 'rule:x')]
        r = SG.analyze(online, busy, sentry, [], [], cmds)
        day = r[list(r)[0]]
        self.assertEqual(day['reasons']['sentry'], 60)
        self.assertEqual(day['reasons']['comanda'], 13)                              # 03:59-04:12
        self.assertEqual(day['total'], sum(day['reasons'].values()))
        self.assertTrue(day['unexplained'] > 0)                                      # 00:00-00:55 si 01:25-02:00 nu au motiv

    def test_short_intervals_ignored_and_day_split_in_local_time(self):
        H = self.H
        base = 1_800_000_000 - (1_800_000_000 % 86400)
        self.assertEqual(SG.analyze([[base + 5 * 60, base + 6 * 60]], [], [], [], [], []), {})           # 1 minut: ignorat
        eet = lambda t: 2 * H
        r = SG.analyze([[base + 21 * H, base + 27 * H]], [], [], [], [], [], tz_offset=eet)               # 23:00-05:00 local: trece in ziua urmatoare
        self.assertEqual(len(r), 2)
        self.assertEqual(sum(v['total'] for v in r.values()), 360)

    def test_intervals_from_events(self):
        rows = [(10, 'True'), (20, 'False'), (30, 'True')]
        self.assertEqual(SG.intervals_from_events(rows, 'True', 99), [[10, 20], [30, 99]])


from features import service as SV  # noqa: E402
from features import trips as TR  # noqa: E402
from features import software as SW  # noqa: E402


class ServiceTests(Isolated):
    def test_add_months_clamps_end_of_month(self):
        self.assertEqual(SV.add_months(dt.date(2026, 1, 31), 1), dt.date(2026, 2, 28))
        self.assertEqual(SV.add_months(dt.date(2026, 11, 15), 3), dt.date(2027, 2, 15))

    def test_due_by_km_and_by_time(self):
        today = dt.date(2026, 10, 23)
        it = dict(interval_km=10000, interval_months=None, last_date=None, last_km=1000)
        self.assertEqual(SV.due(it, 5000, today)['status'], 'ok')
        self.assertEqual(SV.due(it, 10500, today)['status'], 'soon')              # mai putin de 10% ramas
        d = SV.due(it, 12000, today)
        self.assertEqual((d['status'], d['km_left']), ('overdue', -1000))
        t = dict(interval_km=None, interval_months=12, last_date='2025-10-01', last_km=None)
        self.assertEqual(SV.due(t, None, today)['status'], 'overdue')
        t2 = dict(t, last_date='2026-01-15')
        self.assertEqual(SV.due(t2, None, today)['status'], 'ok')
        self.assertEqual(SV.due(dict(interval_km=1000, interval_months=None, last_date=None, last_km=None), 5, today)['status'], 'unknown')

    def test_whichever_comes_first_wins(self):
        today = dt.date(2026, 10, 23)
        it = dict(interval_km=20000, interval_months=12, last_date='2025-11-20', last_km=0)       # timpul expira in 28 zile, km sunt departe
        d = SV.due(it, 3000, today)
        self.assertEqual(d['status'], 'soon')
        self.assertEqual(d['days_left'], 28)

    def test_slope_and_pressure_normalisation(self):
        self.assertAlmostEqual(SV.slope([(0, 3.0), (1, 2.9), (2, 2.8), (3, 2.7)]), -0.1)
        self.assertIsNone(SV.slope([(0, 1), (1, 2)]))
        warm = SV.norm_pressure(2.9, 30)
        cold = SV.norm_pressure(2.7, 10)
        self.assertAlmostEqual(SV.norm_pressure(2.9, 20), 2.9, places=3)
        self.assertLess(warm, 2.9)                                                # la 30 C masoara mai mult decat la 20 C
        self.assertGreater(cold, 2.7)

    def test_item_flow_through_the_routes(self):
        S.OWN.run('delete from maint_items')
        fn, o = S.route_lookup('POST', '/api/service/item')
        fn(None, dict(name='Filtru', interval_months=24, last_date='2025-01-01'))
        it = S.OWN.rows('select * from maint_items')[0]
        self.assertEqual((it['name'], it['interval_months']), ('Filtru', 24))
        done, _ = S.route_lookup('POST', '/api/service/done')
        done(None, dict(id=it['id'], date='2026-10-01', odometer='17000', cost='120,5'))
        it = S.OWN.rows('select * from maint_items')[0]
        self.assertEqual((it['last_date'], it['last_km']), ('2026-10-01', 17000.0))
        self.assertEqual(S.OWN.rows('select cost, odometer from service_log order by id desc')[0], {'cost': 120.5, 'odometer': 17000.0})
        with self.assertRaises(ValueError):
            fn(None, dict(name=''))


class TripsTests(Isolated):
    def drives(self):
        d = lambda i, a, b, km, n1, n2: dict(id=i, start_date=a, end_date=b, distance=km, duration_min=30, kwh=km * 0.15, start_name=n1, end_name=n2, speed_max=100 + i)
        return [d(1, '2026-10-01T08:00:00', '2026-10-01T09:00:00', 60, 'Acasa', 'Pitesti'), d(2, '2026-10-01T09:50:00', '2026-10-01T11:00:00', 80, 'Pitesti', 'Sibiu'),
                d(3, '2026-10-01T18:00:00', '2026-10-01T19:00:00', 50, 'Sibiu', 'Acasa'), dict(id=4, start_date='2026-10-02T08:00:00', end_date=None, distance=5)]

    def test_groups_by_gap_and_attaches_charges(self):
        charges = [dict(start_date='2026-10-01T09:10:00', end_date='2026-10-01T09:45:00', charge_energy_added=20.0, cost_eff=40.0),
                   dict(start_date='2026-10-05T10:00:00', end_date='2026-10-05T11:00:00', charge_energy_added=9.0, cost_eff=1.0)]
        t = TR.group(self.drives(), charges, dt.timedelta(hours=2))
        self.assertEqual(len(t), 2)                                                # (1+2) si (3); cursa 4 nu s-a terminat
        first = t[1]
        self.assertEqual((first['n_drives'], first['km'], first['n_charges'], first['charge_kwh'], first['charge_cost']), (2, 140.0, 1, 20.0, 40.0))
        self.assertEqual((first['start_name'], first['end_name'], first['stops']), ('Acasa', 'Sibiu', ['Pitesti']))
        self.assertEqual(first['id'], 1)
        self.assertEqual(len(TR.group(self.drives(), [], dt.timedelta(hours=12))), 1)           # pauza mare: totul intr-o calatorie
        self.assertEqual(t[0]['start'] > t[1]['start'], True)                      # cele mai noi primele


class SoftwareTests(Isolated):
    def test_wh_km_needs_enough_distance(self):
        self.assertIsNone(SW.wh_km([dict(distance=10, kwh=2.0)]))
        self.assertEqual(SW.wh_km([dict(distance=100, kwh=15.0), dict(distance=50, kwh=None)]), 150)


from features import pzu as PZ  # noqa: E402


class ReportsTests(Isolated):
    def test_periods(self):
        per = S.REPORTS['period']
        self.assertEqual(per('week', dt.date(2026, 10, 21)), (dt.date(2026, 10, 12), dt.date(2026, 10, 19)))          # luni..luni, saptamana trecuta
        self.assertEqual(per('week', dt.date(2026, 10, 19)), (dt.date(2026, 10, 12), dt.date(2026, 10, 19)))          # chiar luni: tot cea de dinainte
        self.assertEqual(per('month', dt.date(2026, 1, 15)), (dt.date(2025, 12, 1), dt.date(2026, 1, 1)))
        a, b = per('year', dt.date(2026, 3, 5))
        self.assertEqual((a, b), (dt.date(2026, 1, 1), dt.date(2026, 3, 6)))
        with self.assertRaises(ValueError):
            per('zi')

    def test_text_has_the_main_lines_and_comparison(self):
        r = dict(start='2026-10-12', end='2026-10-18', drives=5, km=210.4, kwh=31.2, wh_km=148, drive_min=200, speed_max=130, longest=dict(km=80.2, a='A', b='B'), best=dict(wh_km=120, km=30),
                 charges=2, charged=40.0, cost=32.0, price=0.8, dc=0, power_max=7.4, solar_pct=35, ice=None)
        prev = dict(r, km=105.2, kwh=31.2, cost=16.0)
        title, body = S.REPORTS['text']('week', r, prev, 1.5)
        self.assertIn('12 oct', title)
        for part in ('210 km', '5 curse', '148 Wh/km', '2 încărcări', '~35% din soare', 'Scurgere în repaus: 1,5 kWh', 'cea mai lungă cursă 80 km', 'km +100%'):
            self.assertIn(part, body)
        empty = dict(r, drives=0, km=0, kwh=0, wh_km=None, charges=0, longest=None, best=None, power_max=None, solar_pct=None)
        self.assertIn('Nicio cursă', S.REPORTS['text']('week', empty, None, None)[1])


class TelegramTests(Isolated):
    def setUp(self):
        self.calls = []
        self.orig, self.orig_notify = S.http, S.notify
        S.notify = REAL_NOTIFY
        S.http = lambda url, data=None, **k: (self.calls.append((url, data)) or (200, {'ok': True}))
        os.environ['TELEGRAM_TOKEN'] = '123456789:' + 'A' * 30
        os.environ['TELEGRAM_CHAT'] = '4242'
        S.OWN.kv_set('telegram_kinds', {})

    def tearDown(self):
        S.http, S.notify = self.orig, self.orig_notify
        os.environ.pop('TELEGRAM_TOKEN', None)
        os.environ.pop('TELEGRAM_CHAT', None)

    def fire(self, kind, title, msg):
        S.notify(kind, title, msg, {})
        time.sleep(0.3)                                                    # receptorii ruleaza pe fire separate

    def test_only_enabled_kinds_are_sent(self):
        self.fire('alert', 'T', 'mesaj')
        self.fire('door', 'T', 'nu')                                       # implicit oprit
        self.assertEqual(len(self.calls), 1)
        self.assertIn('/sendMessage', self.calls[0][0])
        self.assertEqual(self.calls[0][1]['chat_id'], '4242')
        fn, _ = S.route_lookup('POST', '/api/telegram/kinds')
        fn(None, dict(door=True))
        self.calls.clear()
        self.fire('door', 'T', 'da')
        self.fire('alert', 'T', 'nu')                                      # alert nu a mai fost bifat (kinds salvat inlocuieste tot)
        self.assertEqual([c[1]['text'] for c in self.calls], ['T\nda'])

    def test_not_configured_does_not_call_out(self):
        os.environ.pop('TELEGRAM_TOKEN')
        self.calls.clear()
        self.fire('alert', 'T', 'x')
        self.assertEqual(self.calls, [])
        self.assertFalse(S.TELEGRAM_SEND('x')['ok'])


class PzuTests(Isolated):
    def test_slot_energy_integrates_across_slot_edges(self):
        e = PZ.slot_energy([(t, 7.2) for t in range(0, 5400, 300)] + [(5400, 0), (99999, 0)])
        self.assertEqual(sorted(e), [0, 900, 1800, 2700, 3600, 4500])
        self.assertAlmostEqual(sum(e.values()), 7.2 * 5400 / 3600)          # 10.8 kWh; golul spre 99999 e ignorat
        self.assertAlmostEqual(e[0], 7.2 * 900 / 3600)

    def test_cost_with_addon_vat_and_coverage(self):
        price = {0: 0.10, 900: 0.20}.get
        c, cov = PZ.cost_of({0: 1.0, 900: 1.0, 1800: 1.0}, price)
        self.assertAlmostEqual(c, 0.30)
        self.assertAlmostEqual(cov, 2.0)                                    # slotul fara pret nu intra
        c2, _ = PZ.cost_of({0: 1.0}, price, addon=0.05, vat=20)
        self.assertAlmostEqual(c2, (0.10 + 0.05) * 1.2)

    def test_cheapest_slots_and_capacity(self):
        price = {0: 0.30, 900: 0.10, 1800: 0.20, 2700: 0.05}.get
        best = PZ.cheapest(3.0, [0, 900, 1800, 2700], price, 1.5)
        self.assertEqual(best, {2700: 1.5, 900: 1.5})
        self.assertIsNone(PZ.cheapest(10.0, [0, 900], price, 1.5))          # nu incape in fereastra


from features import push as PU  # noqa: E402


class PushTests(Isolated):
    UA = 'BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4'
    AUTH = 'BTBZMqHH6r4Tts7J_aSIgg'

    def test_encryption_matches_the_rfc8291_vector(self):
        from cryptography.hazmat.primitives.asymmetric import ec
        k = ec.derive_private_key(int.from_bytes(PU.b64d('yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw'), 'big'), ec.SECP256R1())
        out = PU.encrypt(b'When I grow up, I want to be a watermelon', self.UA, self.AUTH, as_priv=k, salt=PU.b64d('DGv6ra1nlYgDCS1FRnbzlw'))
        self.assertEqual(PU.b64u(out), 'DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN')

    def test_only_known_push_services_are_accepted(self):
        for ok in ('https://fcm.googleapis.com/fcm/send/abc', 'https://updates.push.services.mozilla.com/wpush/v2/x', 'https://web.push.apple.com/Q123', 'https://wns2-par02p.notify.windows.com/w/?token=1'):
            self.assertTrue(PU.valid_endpoint(ok), ok)
        for bad in ('http://fcm.googleapis.com/x', 'https://evil.example.com/x', 'https://fcm.googleapis.com.evil.com/x', 'https://user@fcm.googleapis.com/x', 'https://192.168.1.1/x', ''):
            self.assertFalse(PU.valid_endpoint(bad), bad)

    def handler(self):
        class H:
            role = 'admin'
            headers = {'User-Agent': 'test'}
        return H()

    def test_subscribe_validates_and_410_removes_the_device(self):
        S.OWN.run('delete from push_subs')
        sub, _ = S.route_lookup('POST', '/api/push/subscribe')
        with self.assertRaises(ValueError):
            sub(self.handler(), dict(endpoint='https://evil.example.com/x', keys=dict(p256dh=self.UA, auth=self.AUTH)))
        with self.assertRaises(ValueError):
            sub(self.handler(), dict(endpoint='https://fcm.googleapis.com/x', keys=dict(p256dh='AAAA', auth=self.AUTH)))
        sub(self.handler(), dict(endpoint='https://fcm.googleapis.com/ok', keys=dict(p256dh=self.UA, auth=self.AUTH)))
        sub(self.handler(), dict(endpoint='https://fcm.googleapis.com/gone', keys=dict(p256dh=self.UA, auth=self.AUTH)))
        self.assertEqual(S.OWN.one('select count(*) n from push_subs')['n'], 2)
        import urllib.error
        import urllib.request
        real = urllib.request.urlopen
        seen = []

        def fake(req, timeout=0):
            seen.append(req)
            if req.full_url.endswith('/gone'):
                raise urllib.error.HTTPError(req.full_url, 410, 'Gone', {}, None)

            class R:
                status = 201
                def __enter__(self): return self
                def __exit__(self, *a): return False
            return R()
        urllib.request.urlopen = fake
        try:
            r = S.PUSH_DELIVER(dict(title='t', body='b'))
        finally:
            urllib.request.urlopen = real
        self.assertEqual((r['sent'], r['gone']), (1, 1))
        self.assertEqual([x['endpoint'] for x in S.OWN.rows('select endpoint from push_subs')], ['https://fcm.googleapis.com/ok'])
        h = {k.lower(): v for k, v in seen[0].header_items()}
        self.assertEqual(h['content-encoding'], 'aes128gcm')
        self.assertTrue(h['authorization'].startswith('vapid t='))
        self.assertEqual(seen[0].data[20], 65)                                     # lungimea cheii publice din antet

    def test_app_update_push_goes_only_to_admin_devices(self):
        S.OWN.run('delete from push_subs')
        sub, _ = S.route_lookup('POST', '/api/push/subscribe')

        class H:
            headers = {'User-Agent': 't'}
        for role, ep in (('admin', 'https://fcm.googleapis.com/admin1'), ('family', 'https://fcm.googleapis.com/fam1')):
            h = H()
            h.role = role
            sub(h, dict(endpoint=ep, keys=dict(p256dh=self.UA, auth=self.AUTH)))
        import urllib.request
        real, seen = urllib.request.urlopen, []

        def fake(req, timeout=0):
            seen.append(req.full_url)

            class R:
                status = 201
                def __enter__(self): return self
                def __exit__(self, *a): return False
            return R()
        urllib.request.urlopen = fake
        try:
            for f in S.NOTIFY_SINKS:
                if f.__module__ == 'features.push':
                    f('app_update', 't', 'm', {})
                    self.assertEqual(seen, ['https://fcm.googleapis.com/admin1'])                                # familia nu primeste
                    seen.clear()
                    f('alert', 't', 'm', {})
                    self.assertEqual(sorted(seen), ['https://fcm.googleapis.com/admin1', 'https://fcm.googleapis.com/fam1'])     # alertele merg la toti
        finally:
            urllib.request.urlopen = real


class NotificationClearTests(Isolated):
    def setUp(self):
        self.calls = []
        self.orig = (S.http, S.NHOOK, S.notify, dict(S.LA))
        S.http = lambda url, data=None, **k: (self.calls.append(data) or (200, {}))
        S.NHOOK = 'http://hook.test/x'
        S.notify = REAL_NOTIFY
        S.LIVE.clear()

    def tearDown(self):
        if S.LA.get('timer'):                                                               # cronometrul Live Activity (4 s) pornit de acest test nu are voie sa traga in testul urmator
            S.LA['timer'].cancel()
        S.http, S.NHOOK, S.notify = self.orig[0], self.orig[1], self.orig[2]
        S.LA.clear()
        S.LA.update(self.orig[3])
        S.LIVE.clear()

    def clears(self):
        time.sleep(0.3)
        return sorted(c['tag'] for c in self.calls if c and c.get('clear'))

    def test_unplugging_clears_plug_and_charge_done_notifications(self):
        S.LIVE[1] = dict(plugged_in=False, battery_level=60)
        S.notify_check(1, 'plugged_in', True, False)
        self.assertEqual(self.clears(), ['tesla_charge_done', 'tesla_plugged'])

    def test_door_notification_is_cleared_only_when_everything_is_closed(self):
        S.LIVE[1] = dict(doors_open=False, trunk_open=True)
        S.notify_check(1, 'doors_open', True, False)
        self.assertEqual(self.clears(), [])                                                 # portbagajul e inca deschis
        S.LIVE[1] = dict(doors_open=False, trunk_open=False)
        S.notify_check(1, 'trunk_open', True, False)
        self.assertEqual(self.clears(), ['tesla_door'])

    def test_a_door_opened_on_a_locked_car_waits_for_the_car_to_unlock_itself(self):
        old, old_la = S.DOOR_LOCK_GRACE, S.la_poke
        S.DOOR_LOCK_GRACE, S.la_poke = 0.2, lambda car: None                                # fara fire de fundal ale Live Activity in testul asta
        try:
            st = S.nset_load()
            if not st.get('door'):
                self.skipTest('notificarile de usa sunt oprite')
            S.LAST_SENT.pop('door_locked:doors_open', None)
            S.LIVE[1] = dict(display_name='T', locked=True, doors_open=True, shift_state='P')
            S.notify_check(1, 'doors_open', False, True)
            S.LIVE[1]['locked'] = False                                                     # masina se descuie singura dupa cateva zeci de ms
            time.sleep(0.5)
            self.assertEqual([c for c in self.calls if c and c.get('kind') == 'door' and not c.get('clear')], [])      # fara alerta falsa
            S.LAST_SENT.pop('door_locked:doors_open', None)
            S.LIVE[1] = dict(display_name='T', locked=True, doors_open=True, shift_state='P')
            S.notify_check(1, 'doors_open', False, True)
            time.sleep(0.5)                                                                 # ramane incuiata: alerta adevarata, dar dupa pauza
            alerts = [c for c in self.calls if c and c.get('kind') == 'door' and not c.get('clear')]
            self.assertEqual(len(alerts), 1)
        finally:
            S.DOOR_LOCK_GRACE, S.la_poke = old, old_la

    def test_low_battery_is_tagged_ignores_zero_and_clears_on_recovery(self):
        S.LIVE[1] = dict(battery_level=0, plugged_in=False, shift_state='P')
        S.notify_check(1, 'battery_level', 25, 0)
        time.sleep(0.3)
        self.assertEqual([c for c in self.calls if c and c.get('kind') == 'low_batt'], [])  # 0% nu e o valoare reala
        old_s = S.LOW_BATT_CONFIRM_S
        S.LOW_BATT_CONFIRM_S = 0.2                                                          # in productie 90 s
        S.LAST_SENT.pop('low_batt:1', None)
        try:
            S.LIVE[1] = dict(battery_level=1, plugged_in=False, shift_state='P')
            S.notify_check(1, 'battery_level', 22, 1)
            S.LIVE[1] = dict(battery_level=35, plugged_in=False, shift_state='P')          # citire falsa: revine la loc inainte de confirmare
            time.sleep(0.6)
            self.assertEqual([c for c in self.calls if c and c.get('kind') == 'low_batt' and not c.get('clear')], [])
            S.LIVE[1] = dict(battery_level=18, plugged_in=False, shift_state='P')
            S.notify_check(1, 'battery_level', 22, 18)
            self.assertEqual([c for c in self.calls if c and c.get('kind') == 'low_batt' and not c.get('clear')], [])      # inca nu: asteapta confirmarea
            time.sleep(0.6)
        finally:
            S.LOW_BATT_CONFIRM_S = old_s
        low = [c for c in self.calls if c and c.get('kind') == 'low_batt' and not c.get('clear')]
        self.assertEqual((len(low), low[0]['data']['tag']), (1, 'tesla_low_batt'))
        self.calls.clear()
        S.LIVE[1] = dict(battery_level=30, plugged_in=True)
        S.notify_check(1, 'battery_level', 18, 30)
        self.assertEqual(self.clears(), ['tesla_low_batt'])

    def test_reconcile_clears_only_what_is_no_longer_true(self):
        S.LIVE[1] = dict(plugged_in=False, battery_level=60, doors_open=False, trunk_open=True, update_available=False)
        S.notify_reconcile(1)
        self.assertEqual(self.clears(), ['tesla_charge_done', 'tesla_low_batt', 'tesla_plugged', 'tesla_update'])      # portbagajul e deschis: usa ramane

    def test_stale_live_card_is_cleared_once_after_a_restart(self):
        S.LA.update(kind='unknown')
        S.LIVE[1] = dict(battery_level=55, shift_state='P', plugged_in=False)                # nimic de aratat
        S.la_sync(1)
        self.assertEqual(self.clears(), ['tesla_status'])
        self.calls.clear()
        S.la_sync(1)
        self.assertEqual(self.clears(), [])                                                 # a doua oara nu mai trimite nimic

    def test_new_live_card_from_nothing_is_preceded_by_a_clear_of_a_stale_one(self):
        S.LA_CLEAR_GAP = 0
        S.LA.update(kind=None, soc=None)
        S.LIVE[1] = dict(battery_level=80, shift_state='P', plugged_in=False, locked=True, frunk_open=True)
        S.la_sync(1)
        time.sleep(0.3)
        seq = [('clear' if c.get('clear') else c.get('data', {}).get('tag')) for c in self.calls if c and (c.get('clear') or c.get('kind') == 'live')]
        self.assertEqual(seq, ['clear', 'tesla_status'])                                    # intai inchide, apoi porneste
        self.calls.clear()
        S.LIVE[1]['battery_level'] = 70
        S.la_sync(1)
        time.sleep(0.3)
        self.assertEqual([c for c in self.calls if c and c.get('clear')], [])               # actualizarea unui card activ nu mai inchide nimic


class AlertResolveTests(Isolated):
    def setUp(self):
        S.OWN.kv_set('alerts_cfg', {})
        S.OWN.run('delete from alerts_log')
        S.OWN.run('delete from cmd_log')
        self.sent, self.cleared = [], []
        S.notify = lambda kind, title, msg, data=None, log=True: self.sent.append((kind, title, data))
        S.notify_clear = lambda tag, kind='clear': self.cleared.append(tag)
        S.LIVE.clear()
        self.E = AL.Engine(S)

    def test_alert_is_tagged_and_cleared_when_the_cause_is_gone(self):
        S.LIVE[1] = dict(battery_level=50, tpms_pressure_fl=1.9, tpms_pressure_fr=2.8, tpms_pressure_rl=2.8, tpms_pressure_rr=2.8)
        now = time.time()
        self.E.tick(now)
        self.assertEqual([s[2]['tag'] for s in self.sent if s[0] == 'alert'], ['tesla_alert_tpms_low'])
        self.cleared.clear()
        self.E.tick(now + 60)
        self.assertNotIn('tesla_alert_tpms_low', self.cleared)                              # inca scazuta: nu se sterge
        S.LIVE[1]['tpms_pressure_fl'] = 2.8
        self.E.tick(now + 120)
        self.assertIn('tesla_alert_tpms_low', self.cleared)
        self.cleared.clear()
        self.E.tick(now + 180)
        self.assertNotIn('tesla_alert_tpms_low', self.cleared)                              # o singura stergere

    def test_rain_and_charge_alerts_clear_on_events(self):
        S.LIVE[1] = dict(battery_level=50, charge_limit_soc=90)
        self.E.fired.clear()
        self.E.active.update({('rain_window', 1), ('charge_stopped', 1), ('plugged_not_charging', 1), ('not_plugged_night', 1)})
        self.E.swept.update(self.E.active)
        self.E.on_mqtt(1, 'windows_open', True, False, True)
        self.E.on_mqtt(1, 'charging_state', 'Stopped', 'Charging', True)
        self.E.on_mqtt(1, 'plugged_in', False, True, True)
        self.assertEqual(sorted(self.cleared), ['tesla_alert_charge_stopped', 'tesla_alert_not_plugged_night', 'tesla_alert_plugged_not_charging', 'tesla_alert_rain_window'])

    def test_stale_alert_from_before_a_restart_is_swept_once(self):
        S.LIVE[1] = dict(battery_level=50)
        self.E.tick(time.time())
        self.assertIn('tesla_alert_tpms_low', self.cleared)                                 # nimic activ in aceasta rulare, dar poate ramasese ceva pe telefon
        self.cleared.clear()
        self.E.tick(time.time() + 60)
        self.assertEqual(self.cleared, [])


class AwayOnlyTests(Isolated):
    def setUp(self):
        self.calls = []
        S.NHOOK = 'http://hook.test/x'
        S.http = lambda url, data=None, **k: (self.calls.append(data) or (200, {}))
        S.nset_save(dict(S.NDEFAULT, away_only=True))
        S.LIVE.clear()

    def tearDown(self):
        S.nset_save(dict(S.NDEFAULT))

    def sent(self):
        time.sleep(0.3)
        return [c for c in self.calls if c and not c.get('clear')]

    def test_door_and_plugged_are_muted_at_home_but_not_away(self):
        S.LIVE[1] = dict(geofence='Acasa', battery_level=50)
        S.notify('door', 'Deschis', 'frunk')
        S.notify('plugged', 'Cablu', 'x')
        S.notify('alert', 'Alerta', 'x')
        self.assertEqual([c['kind'] for c in self.sent()], ['alert'])                       # alertele nu depind de locatie
        self.calls.clear()
        S.LIVE[1]['geofence'] = None
        S.notify('door', 'Deschis', 'frunk')
        self.assertEqual([c['kind'] for c in self.sent()], ['door'])

    def test_live_cards_open_and_plugged_are_not_built_at_home(self):
        S.LIVE[1] = dict(geofence='Acasa', battery_level=50, shift_state='P', locked=True, frunk_open=True)
        self.assertIsNone(S.la_payload(1))
        S.LIVE[1]['geofence'] = None
        self.assertEqual(S.la_payload(1)[0], 'open')


class BleStateTests(Isolated):
    def setUp(self):
        S.HA.update(url='http://ha.test', token='t', ble=True, prefix='tesla_ble')
        S.BLE_SEEN.clear()
        S.LIVE.clear()
        S.LIVE[1] = dict(frunk_open=False, trunk_open=False, locked=True, battery_level=80)
        self.ha = {'cover.tesla_ble_frunk': dict(state='closed', last_changed='t0'), 'cover.tesla_ble_trunk': dict(state='closed', last_changed='t0'),
                   'lock.tesla_ble_doors': dict(state='locked', last_changed='t0'), 'binary_sensor.tesla_ble_door_driver_front': dict(state='off', last_changed='t0')}
        S.ha_state = lambda eid: self.ha.get(eid)
        S.ha_req = lambda method, path, data=None, timeout=12: ((200, self.ha[path.rsplit('/', 1)[1]]) if path.rsplit('/', 1)[1] in self.ha else (404, {}))
        self.applied = []
        S.live_apply = lambda car, key, val: (self.applied.append((key, val)), S.LIVE[car].__setitem__(key, val))

    def test_frunk_opened_while_the_car_sleeps_reaches_the_live_state(self):
        self.assertEqual(S.ble_state_sync(), 0)                                             # prima citire: la fel ca MQTT -> nimic de aplicat
        self.ha['cover.tesla_ble_frunk'] = dict(state='open', last_changed='t1')
        self.assertEqual(S.ble_state_sync(), 1)
        self.assertEqual(self.applied, [('frunk_open', True)])
        self.assertEqual(S.ble_state_sync(), 0)                                             # nicio schimbare noua
        self.ha['cover.tesla_ble_frunk'] = dict(state='closed', last_changed='t2')
        S.ble_state_sync()
        self.assertEqual(self.applied[-1], ('frunk_open', False))

    def test_first_read_corrects_a_stale_retained_value_and_ignores_transitional_states(self):
        self.ha['lock.tesla_ble_doors'] = dict(state='unlocked', last_changed='t0')
        self.ha['cover.tesla_ble_trunk'] = dict(state='opening', last_changed='t0')
        self.ha['cover.tesla_ble_frunk'] = dict(state='unavailable', last_changed='t0')
        self.assertEqual(S.ble_state_sync(), 1)
        self.assertEqual(self.applied, [('locked', False)])

    def test_a_freshly_flashed_board_that_has_not_read_the_car_is_not_believed(self):
        self.ha['binary_sensor.tesla_ble_door_driver_front'] = dict(state='unknown', last_changed='t9')                 # dupa firmware nou: senzorii "unknown", cover-urile "open" implicit
        self.ha['cover.tesla_ble_frunk'] = dict(state='open', last_changed='t9')
        self.ha['cover.tesla_ble_trunk'] = dict(state='open', last_changed='t9')
        self.assertEqual(S.ble_state_sync(), 0)
        self.assertEqual((self.applied, S.LIVE[1]['frunk_open'], S.LIVE[1]['trunk_open']), ([], False, False))
        self.ha['binary_sensor.tesla_ble_door_driver_front'] = dict(state='off', last_changed='t10')                    # a citit masina: de acum valorile sunt cele reale
        self.ha['cover.tesla_ble_frunk'] = dict(state='closed', last_changed='t10')
        self.ha['cover.tesla_ble_trunk'] = dict(state='closed', last_changed='t10')
        S.ble_state_sync()
        self.assertEqual(S.LIVE[1]['frunk_open'], False)
        del self.ha['binary_sensor.tesla_ble_door_driver_front']                                                         # firmware fara senzorul de usi: nu blocam functia
        self.ha['cover.tesla_ble_frunk'] = dict(state='open', last_changed='t11')
        self.assertEqual(S.ble_state_sync(), 1)

    def test_a_failed_read_of_the_door_sensor_does_not_let_the_default_open_covers_through(self):
        self.ha['cover.tesla_ble_frunk'] = dict(state='open', last_changed='t9')
        self.ha['cover.tesla_ble_trunk'] = dict(state='open', last_changed='t9')

        def down(*a, **k):
            raise OSError('timeout')

        for req in (down, lambda *a, **k: (500, {}), lambda *a, **k: (200, {})):
            S.ha_req = req
            self.assertEqual(S.ble_state_sync(), 0)
        self.assertEqual(self.applied, [])

    def test_nothing_without_ble_or_without_a_known_car(self):
        S.HA['ble'] = False
        self.assertEqual(S.ble_state_sync(), 0)
        S.HA['ble'] = True
        S.LIVE.clear()
        self.assertEqual(S.ble_state_sync(), 0)


class TpmsDetectionTests(Isolated):
    """Un Model 3 RWD 2026 are TPMS indirect: nu raporteaza presiuni, iar aplicatia trebuie sa stie asta (nu sa arate patru liniute)."""
    def setUp(self):
        self.keep = {k: getattr(S, k) for k in ('has_cars', 'cars', 'q', 'live_for', 'sleep_info', 'car_image', 'compositor_url')}
        S.has_cars = lambda: True
        S.cars = lambda: [dict(id=1, name='Tesla')]
        S.sleep_info = lambda c: None
        S.car_image = lambda c: None
        S.compositor_url = lambda c: None
        S.TPMS_NONE.clear()
        self.queries = []
        self.rows = []

        def q(sql, args=()):
            self.queries.append(sql)
            return self.rows if 'tpms_pressure_fl is not null' in sql else []
        S.q = q

    def tearDown(self):
        for k, v in self.keep.items():
            setattr(S, k, v)

    def test_a_car_that_never_reported_pressure_is_marked_and_not_rescanned(self):
        S.live_for = lambda c: dict(battery_level=60, tpms_pressure_fl=None)
        self.assertEqual(S.api_state()['cars'][0]['tpms'], 'none')
        n = len(self.queries)
        self.assertEqual(S.api_state()['cars'][0]['tpms'], 'none')
        self.assertEqual(len(self.queries), n)                                    # a doua cerere nu mai scaneaza istoricul

    def test_pressures_in_live_data_or_history_mean_there_are_sensors(self):
        S.live_for = lambda c: dict(battery_level=60, tpms_pressure_fl=2.9, tpms_pressure_fr=2.9)
        self.assertEqual(S.api_state()['cars'][0]['tpms'], 'ok')
        S.live_for = lambda c: dict(battery_level=60, tpms_pressure_fl=None)
        self.rows = [dict(tpms_pressure_fl=2.8, tpms_pressure_fr=2.8, tpms_pressure_rl=2.8, tpms_pressure_rr=2.8, date='2026-11-01T10:00:00')]
        c = S.api_state()['cars'][0]
        self.assertEqual((c['tpms'], c['live']['tpms_pressure_fl']), ('ok', 2.8))              # adormita: ultima valoare cunoscuta

    def test_a_car_without_any_data_yet_is_not_judged(self):
        S.live_for = lambda c: dict(tpms_pressure_fl=None)                                      # nicio alta valoare: poate abia a pornit
        self.assertEqual(S.api_state()['cars'][0]['tpms'], 'ok')

    def test_pressure_appearing_later_clears_the_mark(self):
        S.TPMS_NONE[1] = time.time()
        S.live_for = lambda c: dict(battery_level=60, tpms_pressure_fl=2.9)
        self.assertEqual(S.api_state()['cars'][0]['tpms'], 'ok')
        self.assertNotIn(1, S.TPMS_NONE)


class CarImageTests(Isolated):
    def svg(self):
        with open(os.path.join(S.STATIC, 'car-default.svg'), 'rb') as f:
            return f.read()

    def test_default_drawing_takes_the_paint_of_the_car(self):
        import xml.dom.minidom as md
        svg = self.svg()
        self.assertEqual(S.car_default_svg(svg, 'PearlWhite'), svg)                         # alb / necunoscut: desenul neschimbat
        self.assertEqual(S.car_default_svg(svg, None), svg)
        self.assertEqual(S.car_default_svg(svg, 'CevaNou'), svg)
        grey, black = S.car_default_svg(svg, 'StealthGrey'), S.car_default_svg(svg, 'SolidBlack')
        for out in (grey, black):
            self.assertNotEqual(out, svg)
            md.parseString(out)                                                            # ramane XML valid
            self.assertEqual(out.count(b'stop-color'), svg.count(b'stop-color'))
        self.assertNotEqual(grey, black)
        self.assertIn(b'url(#b)', grey)                                                    # caroseria foloseste tot gradientul retintat
        self.assertEqual(grey.split(b'</linearGradient>', 1)[1], svg.split(b'</linearGradient>', 1)[1])        # restul desenului (roti, geamuri) nu se atinge

    def test_a_photo_in_the_data_folder_wins_and_flags_the_car(self):
        d = tempfile.mkdtemp()
        old = S.DATA_DIR
        S.DATA_DIR = d
        try:
            if os.path.isfile(os.path.join(S.STATIC, 'car.png')):
                self.skipTest('instanta cu fotografie proprie in static/')
            self.assertIsNone(S.car_photo())
            open(os.path.join(d, 'car.png'), 'wb').write(b'x')
            self.assertEqual(S.car_photo(), os.path.join(d, 'car.png'))
        finally:
            S.DATA_DIR = old

    def test_model_3_gets_the_project_photo_in_the_paint_of_the_car(self):
        pack = os.path.join(S.STATIC, 'car-m3')
        for color in list(S.CAR_TINT) + ['PearlWhite', None, 'CevaNou']:
            f = S.car_top('3', color)
            self.assertTrue(f and os.path.isfile(f), color)
            self.assertTrue(f.startswith(pack))
            with open(f, 'rb') as fh:
                self.assertEqual(fh.read(4), b'RIFF')                                       # WebP
        self.assertTrue(S.car_top('3', 'PearlWhite').endswith('white.webp'))
        self.assertTrue(S.car_top('3', 'SolidBlack').endswith('1c1f23.webp'))
        self.assertNotEqual(S.car_top('3', 'SolidBlack'), S.car_top('3', 'RedMulticoat'))
        self.assertEqual(S.car_top('3', 'RedMulticoat'), S.car_top('3', 'UltraRed'))          # aceeasi nuanta = acelasi fisier
        self.assertEqual(S.car_top('Y', 'SolidBlack'), S.car_top('3', 'SolidBlack'))          # Model Y: aceeasi poza
        self.assertIsNone(S.car_top('S', 'SolidBlack'))                                       # S / X: desenul generic
        self.assertIsNone(S.car_top(None, 'SolidBlack'))

    def test_state_flags_a_model_3_as_having_a_top_photo(self):
        self.assertTrue(os.path.isfile(S.car_top('3', 'StealthGrey')))
        for color in ('PearlWhite', 'StealthGrey', 'SolidBlack'):
            self.assertTrue(S.car_photo() or S.car_top('3', color))


class TelemetryLiveTests(Isolated):
    def setUp(self):
        S.LIVE.clear()
        S.LIVE[1] = dict(locked=True, doors_open=False, frunk_open=False, trunk_open=False, windows_open=False)
        S.TEL_VIN_CAR.clear()
        S.TEL_WINDOWS.clear()
        S.vin_for = lambda car: 'VIN123'
        self.applied = []
        S.live_apply = lambda car, key, val: (self.applied.append((key, val)), S.LIVE[car].__setitem__(key, val))
        S.BTEMP.clear()
        self.sent = []
        S.broadcast = self.sent.append

    def test_battery_temperature_is_kept_saved_and_sent_to_the_app(self):
        S.pf_ingest([dict(data=dict(Vin='VIN123', ModuleTempMin=dict(doubleValue=17.5), ModuleTempMax='21.04'))])
        t = S.BTEMP[1]
        self.assertEqual((t['min'], t['max']), (17.5, 21.0))
        self.assertGreater(t['at'], 0)
        self.assertEqual(self.sent[-1], dict(car=1, k='batt_temp', v=t))
        S.pf_ingest([dict(data=dict(Vin='VIN123', ModuleTempMax=22))])                     # masina trimite doar ce s-a schimbat: minimul ramane
        self.assertEqual((S.BTEMP[1]['min'], S.BTEMP[1]['max']), (17.5, 22.0))
        from core.files import jload
        self.assertEqual(jload(S.DATA_DIR + '/battery_temp.json', {})['1']['max'], 22.0)

    def test_invalid_battery_temperature_is_ignored(self):
        for bad in ('<invalid>', True, 900, float('nan'), dict(invalid=True)):
            S.pf_ingest([dict(data=dict(Vin='VIN123', ModuleTempMin=bad))])
        self.assertEqual(S.BTEMP, {})
        self.assertEqual(self.sent, [])

    def test_doors_frunk_trunk_and_lock_from_the_car(self):
        S.pf_ingest([dict(data=dict(Vin='VIN123', DoorState=dict(doorValue=dict(DriverFront=False, DriverRear=False, PassengerFront=False, PassengerRear=False, TrunkFront=True, TrunkRear=False)), Locked=dict(booleanValue=True)))])
        self.assertIn(('frunk_open', True), self.applied)
        self.assertIn(('doors_open', False), self.applied)
        self.assertIn(('trunk_open', False), self.applied)
        self.assertIn(('locked', True), self.applied)
        self.applied.clear()
        S.pf_ingest([dict(data=dict(Vin='VIN123', DoorState=dict(doorValue=dict(driverFront=True, trunkFront=False)), Locked=dict(booleanValue=False)))])
        self.assertEqual(sorted(self.applied), [('doors_open', True), ('frunk_open', False), ('locked', False)])

    def test_windows_need_all_four_and_any_open_means_open(self):
        S.pf_ingest([dict(data=dict(Vin='VIN123', FdWindow=dict(windowState='WindowStateClosed'), FpWindow=dict(windowState='WindowStateClosed')))])
        self.assertEqual(self.applied, [])                                                  # inca nu stim toate cele 4
        S.pf_ingest([dict(data=dict(Vin='VIN123', RdWindow='WindowStateClosed', RpWindow='WindowStatePartiallyOpen'))])
        self.assertEqual(self.applied[-1], ('windows_open', True))
        S.pf_ingest([dict(data=dict(Vin='VIN123', RpWindow='WindowStateClosed'))])
        self.assertEqual(self.applied[-1], ('windows_open', False))

    def test_unknown_car_or_vin_is_ignored(self):
        S.vin_for = lambda car: 'ALT'
        S.pf_ingest([dict(data=dict(Vin='VIN123', Locked=False))])
        self.assertEqual(self.applied, [])


from features import share as SHR  # noqa: E402


class ShareTests(Isolated):
    def sh(self, **k):
        return dict(dict(label='Andrei', expires=time.time() + 3600, hide_home=1, show_dest=1), **k)

    def test_view_exposes_only_allowed_fields(self):
        live = dict(latitude=44.123456, longitude=26.654321, speed=87.4, heading=90, shift_state='D', geofence=None, battery_level=55, odometer=1234, display_name='X',
                    active_route=dict(destination='Piata Unirii', minutes_to_arrival=23.4, miles_to_arrival=10, energy_at_arrival=40))
        v = SHR.view(self.sh(), live, now=1000)
        self.assertEqual((v['lat'], v['lon'], v['speed'], v['eta_min'], v['eta_ts'], v['dest']), (44.12346, 26.65432, 87, 23, 1000 + int(23.4 * 60), 'Piata Unirii'))
        self.assertTrue(not ({'battery_level', 'odometer', 'display_name', 'energy_at_arrival'} & set(v)))
        self.assertNotIn('dest', SHR.view(self.sh(show_dest=0), live, now=1000))

    def test_position_hidden_at_home_and_without_route_when_parked(self):
        live = dict(latitude=44.1, longitude=26.1, shift_state='D', geofence='Acasă', active_route=dict(destination='X', minutes_to_arrival=5))
        v = SHR.view(self.sh(), live)
        self.assertEqual(v['state'], 'home')
        self.assertTrue(not ({'lat', 'lon', 'eta_min', 'dest'} & set(v)))
        self.assertIn('lat', SHR.view(self.sh(hide_home=0), live))
        parked = SHR.view(self.sh(), dict(latitude=44.1, longitude=26.1, shift_state=None, geofence=None, active_route=dict(destination='X', minutes_to_arrival=5)))
        self.assertEqual(parked['state'], 'parked')
        self.assertNotIn('eta_min', parked)                                    # ruta veche nu se mai arata cand stai pe loc

    def test_public_flow_create_expire_revoke(self):
        S.OWN.run('delete from shares')
        os.environ['SHARE_BASE'] = 'https://pub.example.com'
        try:
            create, _ = S.route_lookup('POST', '/api/share/create')
            with self.assertRaises(ValueError):
                create(None, dict(hours=500))
            url = create(None, dict(hours=1, label='<b>x'))['url']
            tok = url.rsplit('/', 1)[1]
            self.assertEqual(len(tok), 43)
            self.assertEqual(S.OWN.one('select count(*) n from shares where h=?', (tok,))['n'], 0)       # in baza e doar amprenta
            class H:
                headers = {'CF-Connecting-IP': '9.9.9.9'}
                client_address = ('1.1.1.1', 1)
            self.assertEqual(S.PUBLIC_ROUTES[-1](H(), '/share/' + tok + '/data', {})[0], 200)
            self.assertEqual(S.PUBLIC_ROUTES[-1](H(), '/share/' + tok, {})[0], 200)
            self.assertEqual(S.PUBLIC_ROUTES[-1](H(), '/share/' + 'A' * 43 + '/data', {})[0], 404)
            self.assertEqual(S.OWN.one('select label, views from shares')['label'], 'bx')
            S.OWN.run('update shares set expires=?', (time.time() - 1,))
            self.assertEqual(S.PUBLIC_ROUTES[-1](H(), '/share/' + tok + '/data', {})[0], 410)
            S.OWN.run('update shares set expires=?, revoked=1', (time.time() + 99,))
            self.assertEqual(S.PUBLIC_ROUTES[-1](H(), '/share/' + tok + '/data', {})[0], 410)
            self.assertIsNone(S.PUBLIC_ROUTES[-1](H(), '/altceva', {}))
        finally:
            os.environ.pop('SHARE_BASE', None)

    def test_compact_trip_keeps_stops_in_place_and_has_no_place_names(self):
        import datetime as dt
        t0 = dt.datetime(2026, 1, 1, 10, 0)
        a = [[(t0 + dt.timedelta(minutes=i)).isoformat(), 45 + i * .009, 26, 60, 20, 80 - i * .5, 100] for i in range(11)]
        b = [[(t0 + dt.timedelta(minutes=30 + i)).isoformat(), 45.09 + i * .009, 26, 60, 20, 70 - i * .5, 100] for i in range(11)]
        data = dict(segments=[dict(drive=dict(start_name='Acasa', end_name='X'), points=a), dict(drive=dict(start_name='X', end_name='Y'), points=b)], stops=[dict(kind='charge', name='Ionity')])
        c = SHR.compact(data)
        self.assertEqual((c['dur'], round(c['km'])), (40 * 60, 20))
        self.assertNotIn('Acasa', json.dumps(c))
        self.assertNotIn('Ionity', json.dumps(c))
        mid = [p for p in c['pts'] if 600 < p[0] < 1800]
        self.assertEqual(len(mid), 2)                                                          # oprirea: un punct la inceput si unul la sfarsit, aceeasi pozitie, viteza 0
        self.assertTrue(all(p[3] == 0 and abs(p[1] - 45.09) < 1e-4 for p in mid))
        self.assertTrue(all(p[0] < q[0] for p, q in zip(c['pts'], c['pts'][1:])))              # timpul creste strict
        cut = SHR.compact(data, 0.6)
        self.assertGreater(cut['pts'][0][5], 0.5)                                              # capetele taiate: nu mai incepe exact acasa
        self.assertLess(cut['pts'][-1][5], c['km'] - 0.5)
        self.assertIsNone(SHR.compact(dict(segments=[]), 0))
        self.assertLessEqual(len(SHR.compact(data, 0, cap=20)['pts']), 22)

    def test_view_gives_elapsed_time_only_while_driving_and_away_from_home(self):
        live = dict(latitude=44.1, longitude=26.1, shift_state='D', geofence=None)
        self.assertEqual(SHR.view(self.sh(), live, now=1000, drive_start=400)['elapsed_s'], 600)
        self.assertNotIn('elapsed_s', SHR.view(self.sh(), dict(live, shift_state=None), now=1000, drive_start=400))
        self.assertNotIn('elapsed_s', SHR.view(self.sh(), dict(live, geofence='Acasă'), now=1000, drive_start=400))
        self.assertNotIn('elapsed_s', SHR.view(self.sh(), live, now=1000))

    def test_share_with_comparison_trips(self):
        S.OWN.run('delete from shares')
        os.environ['SHARE_BASE'] = 'https://pub.example.com'

        class H:
            headers = {'CF-Connecting-IP': '7.7.7.7'}
            client_address = ('1.1.1.1', 1)
        try:
            create, _ = S.route_lookup('POST', '/api/share/create')
            for bad in (['x'], [0], [2 ** 40]):
                with self.assertRaises(ValueError):
                    create(None, dict(hours=1, trips=bad))
            tid = S.DEMO['drives'][0]['id']
            tok = create(None, dict(hours=1, trips=[tid, tid, 99999]))['url'].rsplit('/', 1)[1]
            self.assertEqual(json.loads(S.OWN.one('select trips from shares')['trips']), [tid, tid])               # maxim doua
            pub = S.PUBLIC_ROUTES[-1]
            d = json.loads(pub(H(), '/share/' + tok + '/data', {})[1])
            self.assertEqual(d['ntrips'], 2)
            code, body, ct, _ = pub(H(), '/share/' + tok + '/trips', {})
            self.assertEqual((code, ct), (200, 'application/json'))
            j = json.loads(body)
            self.assertTrue(j['ok'] and 1 <= len(j['trips']) <= 2)
            self.assertTrue(all(len(p) == 6 for p in j['trips'][0]['pts']))
            self.assertTrue(not ({'start_name', 'end_name', 'name'} & set(j['trips'][0])))
            t2 = create(None, dict(hours=1))['url'].rsplit('/', 1)[1]
            self.assertNotIn('ntrips', json.loads(pub(H(), '/share/' + t2 + '/data', {})[1]))                     # fara comparatii: nimic nou in raspuns
            self.assertEqual(json.loads(pub(H(), '/share/' + t2 + '/trips', {})[1])['trips'], [])
            self.assertEqual(pub(H(), '/share/' + 'B' * 43 + '/trips', {})[0], 404)
            S.OWN.run('update shares set expires=?', (time.time() - 1,))
            self.assertEqual(pub(H(), '/share/' + tok + '/trips', {})[0], 410)
        finally:
            os.environ.pop('SHARE_BASE', None)

    def test_page_sends_a_referer_to_the_tile_server(self):
        html = open(os.path.join(S.STATIC, 'share.html'), encoding='utf-8').read()
        self.assertNotIn('no-referrer', html)                                  # OSM blocheaza cererile de dale fara Referer ("Access blocked" 403)
        self.assertIn('content="strict-origin"', html)                         # doar domeniul, nu si calea cu tokenul

    def test_brute_force_is_blocked(self):
        class H:
            headers = {'CF-Connecting-IP': '8.8.4.4'}
            client_address = ('1.1.1.1', 1)
        codes = [S.PUBLIC_ROUTES[-1](H(), '/share/' + ('%043d' % i) + '/data', {})[0] for i in range(25)]
        self.assertEqual(codes[:20], [404] * 20)
        self.assertEqual(set(codes[20:]), {429})


from features import handoff as HO  # noqa: E402


class HandoffTests(Isolated):
    def setUp(self):
        S.OWN.run('delete from handoffs')
        self.cmds, self.orig_run, self.orig_q, self.orig_notify = [], S.run_command, S.q, S.notify
        S.run_command = lambda car, name, arg=None: (self.cmds.append((name, dict(arg or {}))) or dict(ok=self.ok.get(name, True), reason='' if self.ok.get(name, True) else 'refuzat'))
        S.q = lambda *a, **k: [dict(id=1, start_date='2026-10-23T10:00:00', end_date='2026-10-23T10:20:00', distance=12.34, speed_max=71, start_name='Acasa', end_name='Piata')]
        S.notify = lambda *a, **k: None
        self.ok = {}

    def tearDown(self):
        S.run_command, S.q, S.notify = self.orig_run, self.orig_q, self.orig_notify

    def test_build_cmd_validates_pin_and_speed(self):
        self.assertEqual(S.build_cmd('valet_on', dict(pin='1234'), {}), ('set_valet_mode', dict(on=True, password='1234')))
        self.assertEqual(S.build_cmd('speed_limit_set', dict(mph=500), {}), ('speed_limit_set_limit', dict(limit_mph=90)))
        self.assertEqual(S.build_cmd('guest_off', {}, {}), ('guest_mode', dict(enable=False)))
        for bad in ('12', 'abcd', '12345', ''):
            with self.assertRaises(ValueError):
                S.build_cmd('valet_on', dict(pin=bad), {})

    def test_start_requires_pin_and_end_reports(self):
        start, _ = S.route_lookup('POST', '/api/handoff/start')
        end, _ = S.route_lookup('POST', '/api/handoff/end')
        with self.assertRaises(ValueError):
            start(None, dict(valet=True, minutes=60))                         # fara PIN
        with self.assertRaises(ValueError):
            start(None, dict(minutes=60))                                     # nimic ales
        r = start(None, dict(valet=True, mph=75, minutes=5, pin4='4321'))
        self.assertTrue(r['ok'])
        self.assertEqual([c[0] for c in self.cmds], ['valet_on', 'speed_limit_set', 'speed_limit_on'])
        row = S.OWN.one('select * from handoffs')
        self.assertEqual((row['modes'], row['limit_mph']), ('valet,limită', 75))
        self.assertEqual(row['ends'] - row['started'], 15 * 60)               # minim 15 minute
        self.assertNotIn('4321', json.dumps(S.OWN.rows('select * from handoffs')))     # PIN-ul nu e salvat
        with self.assertRaises(ValueError):
            start(None, dict(guest=True))                                     # exista deja una activa
        self.cmds.clear()
        e = end(None, dict(pin4='4321'))
        self.assertTrue(e['ok'] and not e['manual'])
        self.assertEqual([c[0] for c in self.cmds], ['speed_limit_off', 'valet_off'])
        self.assertEqual((e['report']['drives'], e['report']['km'], e['report']['speed_max'], e['report']['places']), (1, 12.3, 71, ['Acasa', 'Piata']))
        self.assertIsNone(S.OWN.one('select * from handoffs where ended is null'))

    def test_end_without_pin_flags_manual_steps(self):
        start, _ = S.route_lookup('POST', '/api/handoff/start')
        end, _ = S.route_lookup('POST', '/api/handoff/end')
        start(None, dict(valet=True, guest=True, minutes=30, pin4='1111'))
        self.cmds.clear()
        e = end(None, {})
        self.assertFalse(e['ok'])                                                # valet nu se poate opri fara PIN: predarea ramane deschisa
        self.assertTrue(e['can_force'])
        self.assertIsNotNone(S.OWN.one('select * from handoffs where ended is null'))
        self.cmds.clear()
        e = end(None, dict(force=True))
        self.assertTrue(e['ok'] and e['manual'])
        self.assertEqual([c[0] for c in self.cmds], ['guest_off'])
        self.assertIsNone(S.OWN.one('select * from handoffs where ended is null'))

    def test_failed_commands_do_not_open_a_session(self):
        start, _ = S.route_lookup('POST', '/api/handoff/start')
        self.ok = {'valet_on': False}
        r = start(None, dict(valet=True, minutes=30, pin4='1111'))
        self.assertFalse(r['ok'])
        self.assertIsNone(S.OWN.one('select * from handoffs'))

    def test_summarize(self):
        self.assertEqual(HO.summarize([])['drives'], 0)


from features import zones as ZN  # noqa: E402


class ZonesTests(Isolated):
    def test_in_window_wraps_midnight(self):
        self.assertTrue(ZN.in_window('23:30', '23:00-06:00'))
        self.assertTrue(ZN.in_window('02:00', '23:00-06:00'))
        self.assertFalse(ZN.in_window('12:00', '23:00-06:00'))
        self.assertTrue(ZN.in_window('10:00', '09:00-17:00'))
        self.assertFalse(ZN.in_window('17:00', '09:00-17:00'))
        self.assertFalse(ZN.in_window('10:00', 'prost'))

    def test_evaluate_rules(self):
        sp = dict(kind='speed', limit=130, pattern='', window='')
        self.assertIn('140', ZN.evaluate(sp, 'speed', 120, 140, True, {}, '12:00'))
        self.assertIsNone(ZN.evaluate(sp, 'speed', 135, 140, True, {}, '12:00'))                 # deja depasita: o singura alerta
        self.assertIsNone(ZN.evaluate(sp, 'speed', 100, 120, True, {}, '12:00'))
        en = dict(kind='enter', limit=None, pattern='Serviciu|Work', window='')
        self.assertIn('Serviciu', ZN.evaluate(en, 'geofence', None, 'Serviciu', True, {}, '12:00'))
        self.assertIsNone(ZN.evaluate(en, 'geofence', None, 'Serviciu', False, {}, '12:00'))     # valoare de baza la pornire: nu e o intrare
        lv = dict(en, kind='leave')
        self.assertIn('Serviciu', ZN.evaluate(lv, 'geofence', 'Serviciu', None, True, {}, '12:00'))
        self.assertIsNone(ZN.evaluate(lv, 'geofence', 'Acasa', None, True, {}, '12:00'))
        cf = dict(kind='curfew', limit=None, pattern='', window='23:00-06:00')
        self.assertIn('23:00-06:00', ZN.evaluate(cf, 'shift_state', 'P', 'D', True, {}, '01:00'))
        self.assertIsNone(ZN.evaluate(cf, 'shift_state', 'P', 'D', True, {}, '12:00'))
        self.assertIsNone(ZN.evaluate(cf, 'shift_state', 'D', 'R', True, {}, '01:00'))           # tot in miscare

    def test_clean_validates(self):
        self.assertEqual(ZN.clean(dict(kind='speed', limit='130.4'))['limit'], 130)
        for bad in (dict(kind='speed', limit='10'), dict(kind='speed'), dict(kind='enter', pattern=' '), dict(kind='curfew', window='25:00-06:00'), dict(kind='altceva')):
            with self.assertRaises(ValueError):
                ZN.clean(bad)
        self.assertEqual(ZN.clean(dict(kind='enter', pattern='Acas<a>|Work'))['pattern'], 'Acasa|Work')

    def test_hook_fires_once_per_cooldown_and_respects_handoff_scope(self):
        S.OWN.run('delete from zone_rules')
        S.OWN.run('delete from zone_log')
        S.OWN.run('delete from handoffs')
        sent = []
        orig = S.notify
        S.notify = lambda kind, title, msg, data=None, log=True: sent.append((kind, title, msg))
        try:
            save, _ = S.route_lookup('POST', '/api/zones/rule')
            save(None, dict(kind='speed', limit=100, name='Limita', cooldown=60))
            save(None, dict(kind='speed', limit=50, name='Doar predare', scope='handoff', cooldown=1))
            hook = S.MQTT_HOOKS[-1]
            hook(1, 'speed', 60, 120, True)
            hook(1, 'speed', 60, 130, True)                                    # in pauza
            self.assertEqual([m[1] for m in sent], ['📍 Limita'])              # regula de predare nu e activa
            S.OWN.run("insert into handoffs(car, started, ends, modes) values(1, ?, ?, 'valet')", (time.time(), time.time() + 600))
            hook(1, 'speed', 10, 70, True)
            self.assertEqual([m[1] for m in sent][-1], '📍 Doar predare')
            self.assertEqual(S.OWN.one('select count(*) n from zone_log')['n'], 2)
        finally:
            S.notify = orig
            S.OWN.run('delete from handoffs')


class BuildIdTests(Isolated):
    def test_build_id_is_stable_and_in_the_state(self):
        a = S.static_build()
        self.assertEqual(len(a), 10)
        self.assertEqual(a, S.static_build())
        self.assertEqual(S.app_brief()['build'], a)


import importer as IM  # noqa: E402


class ImporterGapTests(Isolated):
    def item(self, a, b):
        return dict(started_at=a, ended_at=b)

    def test_select_gaps_vs_older(self):
        items = [self.item(100, 200), self.item(1000, 1100), self.item(5000, 5100), self.item(6000, None), self.item(300, 250)]
        none = lambda x: False
        self.assertEqual([x['started_at'] for x in IM.select(items, none, 'gaps', 1000)], [100, 1000, 5000])      # tot ce se termina valid
        self.assertEqual([x['started_at'] for x in IM.select(items, none, 'older', 1000)], [100])
        dup = lambda x: x['started_at'] == 1000
        self.assertEqual([x['started_at'] for x in IM.select(items, dup, 'gaps', 1000)], [100, 5000])            # cele care exista deja in TeslaMate sunt sarite

    def test_where_buckets(self):
        items = [self.item(50, 60), self.item(150, 160), self.item(900, 910)]
        self.assertEqual(IM.where(items, 100, 500), dict(before=1, between=1, after=1))
        self.assertEqual(IM.where(items, None, None), dict(before=0, between=3, after=0))

    def test_overlap_tolerates_a_few_seconds(self):
        seen = []

        class Cur:
            def execute(self, sql, params):
                seen.append(params)

            def fetchone(self):
                return None
        a, b = IM.utc(1_000_000), IM.utc(1_000_600)
        IM.overlaps(Cur(), 1, a, b, 'drives')
        car, hi, lo = seen[0]
        self.assertEqual((hi - b).total_seconds(), -IM.TOL)                    # intervalul cautat e micsorat cu 30 s la fiecare capat
        self.assertEqual((lo - a).total_seconds(), IM.TOL)
        short = IM.shrink(IM.utc(0), IM.utc(8))
        self.assertEqual((short[1] - short[0]).total_seconds(), 4)             # cursa foarte scurta: doar un sfert din durata la fiecare capat

    def test_ledger_is_merged_on_a_second_run(self):
        import tempfile
        IM.LEDGER = os.path.join(tempfile.mkdtemp(), 'l.json')
        json_ = __import__('json')
        json_.dump(dict(drives=[1], positions=[10, 11], charging=[], addresses=[], tessie_drives=['a'], tessie_charges=[], at=1.0), open(IM.LEDGER, 'w'))

        class Cur:
            def __init__(self): self.q = None
            def execute(self, sql, params=None): self.q = sql
            def fetchone(self): return (50000.0,) if 'efficiency' in (self.q or '') else (None,)
            def fetchall(self): return []
            def close(self): pass

        class Conn:
            def cursor(self): return Cur()
            def commit(self): pass
            def rollback(self): pass
        orig_plan, orig_extras = IM.plan, IM.fetch_extras
        IM.plan = lambda cur, token, vin, car, mode, cutoff=None: (0, [], [], [], [])
        IM.fetch_extras = lambda token, vin, until=None: dict(idles=[], health=[], alerts=[])
        try:
            IM.run(Conn(), 't', 'v', 1, {}, mode='gaps')
        finally:
            IM.plan, IM.fetch_extras = orig_plan, orig_extras
        led = json_.load(open(IM.LEDGER))
        self.assertEqual((led['drives'], led['positions'], led['tessie_drives']), ([1], [10, 11], ['a']))


class ImporterParallelTests(Isolated):
    def setUp(self):
        self.old = (IM.CACHE, IM.tget)
        IM.CACHE = tempfile.mkdtemp()
        self.calls = []
        self.lock = __import__('threading').Lock()

        def fake(token, path, params=None, timeout=90):
            time.sleep(0.05)
            with self.lock:
                self.calls.append(params['from'])
            return dict(results=[dict(timestamp=params['from'] + 5 + i, latitude=44.0, longitude=26.0, battery_level=80, speed=10, odometer=100.0, junk='x' * 50) for i in range(3)])
        IM.tget = fake

    def tearDown(self):
        IM.CACHE, IM.tget = self.old

    def drives(self, n):
        return [dict(started_at=1000 + i * 100, ended_at=1050 + i * 100) for i in range(n)]

    def test_paths_come_in_order_and_in_parallel(self):
        ds = self.drives(20)
        t = time.time()
        out = list(IM.prefetch('t', 'VIN1', ds, workers=5))
        took = time.time() - t
        self.assertEqual([d['started_at'] for d, _ in out], [d['started_at'] for d in ds])        # ordinea curselor se pastreaza
        self.assertLess(took, 20 * 0.05 * 0.6)                                                      # 5 fire: mult sub timpul unui singur fir
        self.assertEqual(sorted(out[0][1][0]), sorted(IM.KEEP))                                    # doar campurile folosite

    def test_a_second_pass_uses_the_cache_and_a_real_import_clears_it(self):
        ds = self.drives(6)
        list(IM.prefetch('t', 'VIN1', ds, workers=3))
        self.assertEqual(len(self.calls), 6)
        again = list(IM.prefetch('t', 'VIN1', ds, workers=3))
        self.assertEqual(len(self.calls), 6)                                                        # "Import" dupa "Test": nicio cerere noua
        self.assertEqual(len(again[0][1]), 3)
        IM.clean_cache('VIN1')
        list(IM.prefetch('t', 'VIN1', ds[:1], workers=3))
        self.assertEqual(len(self.calls), 7)

    def test_old_cache_files_expire(self):
        list(IM.prefetch('t', 'VIN1', self.drives(2), workers=2))
        f = IM.cache_file('VIN1', 1000, 1050)
        os.utime(f, (time.time() - 5 * 86400,) * 2)
        IM.clean_cache(older_than=IM.CACHE_TTL)
        self.assertFalse(os.path.exists(f))
        self.assertTrue(os.path.exists(IM.cache_file('VIN1', 1100, 1150)))

    def test_an_error_stops_the_pass_and_is_raised_for_that_drive(self):
        def bad(token, path, params=None, timeout=90):
            if params['from'] > 1100:
                raise IM.TessieError('boom')
            return dict(results=[])
        IM.tget = bad
        got = []
        with self.assertRaises(IM.TessieError):
            for d, _ in IM.prefetch('t', 'VIN1', self.drives(8), workers=2):
                got.append(d['started_at'])
        self.assertEqual(got, [1000, 1100])


class FakePg:
    """Cursor fals pentru importer: tine minte ce se scrie si raspunde ca PostgreSQL la cele cateva interogari ale importului."""
    def __init__(self, eff=0.15):
        self.sql, self.n, self.last, self.eff = [], 100, '', eff

    def execute(self, sql, params=None):
        self.sql.append((' '.join(sql.split()), params))
        self.last = self.sql[-1][0]

    def fetchone(self):
        q = self.last
        if q.startswith('select efficiency'):
            return (self.eff,)
        if 'avg(ideal_battery_range_km' in q:
            return (480.0,)
        if 'insert into addresses' in q:
            return (7, True)
        if q.startswith('select id from addresses'):
            return None
        if 'returning id' in q:
            self.n += 1
            return (self.n,)
        return None

    def fetchall(self):
        return []

    def close(self):
        pass

    def inserts(self, table):
        return [p for q, p in self.sql if q.startswith('insert into ' + table + ' ')]


class ImporterV2Tests(Isolated):
    def setUp(self):
        import types
        self.pg = FakePg()
        self.rows = []
        ex = types.ModuleType('psycopg2.extras')
        ex.execute_values = lambda cur, sql, rows, page_size=100, fetch=False: (self.rows.extend(rows), [(1000 + i,) for i in range(len(rows))])[1]
        top = types.ModuleType('psycopg2')
        top.extras = ex
        self.saved = {k: sys.modules.get(k) for k in ('psycopg2', 'psycopg2.extras')}
        sys.modules['psycopg2'], sys.modules['psycopg2.extras'] = top, ex

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    def drive(self):
        return dict(id=77, started_at=1_000_000, ended_at=1_000_300, starting_latitude=44.4, starting_longitude=26.1, ending_latitude=44.5, ending_longitude=26.2, starting_battery=80, ending_battery=78,
                    starting_odometer=5000.0, ending_odometer=5004.0, odometer_distance=4.0, max_speed=62, average_speed=30, energy_used=0.6, rated_range_used=3.0, autopilot_distance=0.0, tag=None,
                    average_outside_temperature=9.5, average_inside_temperature=21.0, starting_location='Strada A', ending_location='Strada B', starting_saved_location='Acasa', ending_saved_location=None)

    def points(self, n=11):
        return [dict(timestamp=1_000_000 + i * 30, latitude=44.4 + i * .01, longitude=26.1 + i * .01, battery_level=80 - i // 5, usable_battery_level=80 - i // 5, battery_range=300 - i * 1.5, elevation=80 + (i % 4) * 5,
                     speed=40 + i, odometer=5000 + i * .4, inside_temp=21.5, outside_temp=9.0, is_climate_on=1, battery_heater_on=0, energy_remaining=50 - i * .08) for i in range(n)]

    def test_pure_helpers(self):
        self.assertEqual(IM.climb([100, 100, 100]), (0, 0))
        up, down = IM.climb([100, 110, 120, 130, 120, 110, 100, 90])
        self.assertGreater(up, 15)
        self.assertGreater(down, 25)
        self.assertEqual(IM.climb([None, 5]), (None, None))
        mx, mn, avg = IM.est_power(self.points())                                           # 0,08 kWh la 30 s = 9,6 kW
        self.assertAlmostEqual(mx, 9.6, 1)
        self.assertAlmostEqual(avg, 9.6, 1)
        self.assertEqual(IM.est_power([dict(timestamp=1, energy_remaining=5)]), (None, None, None))
        self.assertEqual(IM.est_power([dict(timestamp=i, latitude=1) for i in range(5)]), (None, None, None))      # fara energia ramasa nu inventam nimic
        regen = [dict(timestamp=i * 30, energy_remaining=40 + i * .1) for i in range(8)]
        self.assertLess(IM.est_power(regen)[1], 0)                                          # energia creste = recuperare = putere negativa
        self.assertEqual(IM.iso_ts('2025-09-22T15:16:23.000Z'), 1758554183.0)
        self.assertEqual(IM.iso_ts(12), 12.0)
        self.assertIsNone(IM.iso_ts('ieri'))

    def test_a_drive_keeps_elevation_temperatures_range_and_saved_place(self):
        ctx = IM.Ctx(self.pg, 1)
        n = IM.import_drive(ctx, 't', 'V', self.drive(), self.points())
        self.assertEqual(n, 11)
        drive = self.pg.inserts('drives')[0]
        self.assertEqual(drive[2], 9.5)                                                      # temperatura medie exterioara din lista Tessie
        self.assertEqual((drive[9], drive[10]), (5000.0, 5004.0))                           # odometrul exact din lista
        self.assertGreater(drive[18], 0)                                                     # urcare calculata din altitudine
        self.assertEqual(drive[5], 300.0)                                                    # autonomia de start = cea reala a primului punct
        r = self.rows[0]                                                                     # date, lat, lon, speed, odo, ideal, est, rated, soc, usable, elevation, t_out, t_in, climate, heater, car, drive
        self.assertEqual((r[5], r[6], r[7]), (300.0, 300.0, 300.0))
        self.assertEqual((r[10], r[11], r[12], r[13], r[14]), (80, 9.0, 21.5, True, False))
        self.assertTrue(all(isinstance(x[10], int) for x in self.rows))
        addr = [p for q, p in self.pg.sql if q.startswith('insert into addresses')]
        self.assertEqual(addr[0][3], 'Acasa')                                                # locul salvat in Tessie devine numele adresei
        self.assertEqual(addr[0][0], 'Strada A')                                             # textul adresei ramane cel din Tessie
        ex = ctx.extra['drives'][0]
        self.assertEqual((ex['tessie_id'], ex['avg_speed'], ex['start_saved']), (77, 30, 'Acasa'))
        self.assertIsNotNone(ex['est_power_max'])
        self.assertEqual(len(ctx.ledger['positions']), 11)

    def test_a_drive_without_extra_fields_still_imports_like_before(self):
        pts = [dict(timestamp=1_000_000 + i * 30, latitude=44.4 + i * .01, longitude=26.1, battery_level=80, speed=30, odometer=3100 + i * .25) for i in range(5)]     # ca la /path: mile, fara altitudine
        d = self.drive()
        d.update(starting_odometer=None, ending_odometer=None, odometer_distance=2.0)
        ctx = IM.Ctx(self.pg, 1)
        self.assertEqual(IM.import_drive(ctx, 't', 'V', d, pts), 5)
        r = self.rows[0]
        self.assertIsNone(r[10])
        self.assertEqual(r[5], r[6])
        drive = self.pg.inserts('drives')[0]
        self.assertIsNone(drive[18])
        self.assertAlmostEqual(drive[9], 3100 * IM.KM, 0)                                   # unitatea (mile) se deduce ca inainte

    def charge(self):
        return dict(id=5, started_at=2_000_000, ended_at=2_000_600, latitude=44.4, longitude=26.1, location='Acasa', saved_location='Acasa', is_supercharger=False, is_fast_charger=True, odometer=5000.0,
                    energy_added=10.0, energy_used=10.8, starting_battery=40, ending_battery=60, cost=12.5, max_range=440.0, capacity=60.5, since_last_charge=80.0)

    def curve(self):
        return [dict(timestamp=2_000_000 + i * 60, battery_level=40 + 2 * i, usable_battery_level=40 + 2 * i, battery_range=200 + 8 * i, charger_power=[0, 50, 100, 100, 100, 100, 90, 80, 60, 40, 0][i], charger_voltage=400 if i else 1,
                     charger_actual_current=[0, 120, 250, 250, 250, 250, 220, 200, 150, 100, 0][i], outside_temp=12.0, battery_heater_on=0, charging_state='Charging') for i in range(11)]

    def test_a_charge_gets_the_real_curve_scaled_to_the_total_energy(self):
        ctx = IM.Ctx(self.pg, 1)
        IM.import_charge(ctx, self.charge(), self.curve())
        rows = self.pg.inserts('charges')
        self.assertEqual(len(rows), 11)
        self.assertEqual(rows[0][3], 0.0)
        self.assertEqual(rows[-1][3], 10.0)                                                  # energia cumulata ajunge exact la totalul Tessie
        self.assertEqual([r[3] for r in rows], sorted(r[3] for r in rows))                   # si nu scade niciodata
        self.assertEqual(max(r[4] for r in rows), 100)                                       # putere reala (kW), nu media
        self.assertIsNone(rows[0][5])                                                        # tensiunea 1 V (necunoscuta) nu se scrie
        self.assertEqual(rows[3][5], 400)
        self.assertTrue(all(r[11] for r in rows))                                            # incarcare rapida (DC)
        cp = self.pg.inserts('charging_processes')[0]
        self.assertEqual(cp[-1], 12.0)                                                       # temperatura medie
        self.assertEqual((cp[4], cp[5]), (200.0, 280.0))                                     # autonomie reala la start / sfarsit
        self.assertEqual(ctx.extra['charges'][0]['curve_points'], 11)

    def test_a_charge_without_power_data_keeps_two_points(self):
        ctx = IM.Ctx(self.pg, 1)
        IM.import_charge(ctx, self.charge(), [dict(timestamp=2_000_000, battery_level=40, charger_power=None)])
        rows = self.pg.inserts('charges')
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows[0][3], rows[1][3]), (0.0, 10.0))
        self.assertEqual(ctx.extra['charges'][0]['curve_points'], 0)

    def test_states_replace_path_and_path_is_the_fallback(self):
        calls = []

        def fake(token, path, params=None, timeout=90):
            calls.append(path.rsplit('/', 1)[1])
            if path.endswith('/states'):
                return dict(results=[] if len(calls) == 1 else [dict(timestamp=5, latitude=1.0, longitude=2.0, power=None, elevation=33, junk=1)] * 3)
            return dict(results=[dict(timestamp=5, latitude=1.0, longitude=2.0, speed=20, odometer=100, heading=7)] * 2)
        old = (IM.tget, IM.CACHE)
        IM.tget, IM.CACHE = fake, tempfile.mkdtemp()
        try:
            pts = IM.cached_points('t', 'V', 10, 20)
            self.assertEqual(calls, ['states', 'path'])                                      # fara puncte in /states: cadem pe /path
            self.assertEqual(len(pts), 2)
            self.assertNotIn('heading', pts[0])
            again = IM.cached_points('t', 'V', 30, 40)
            self.assertEqual(calls[2:], ['states'])                                          # cu puncte in /states: o singura cerere
            self.assertEqual(again[0]['elevation'], 33)
            self.assertEqual(sorted(again[0]), sorted(IM.KEEP))
            IM.cached_points('t', 'V', 30, 40)
            self.assertEqual(len(calls), 3)                                                  # a doua oara vine din cache
        finally:
            IM.tget, IM.CACHE = old

    def test_run_hands_the_extras_to_the_sink_after_commit_and_never_on_a_test(self):
        ledger_dir = tempfile.mkdtemp()
        old = (IM.LEDGER, IM.CACHE, IM.plan, IM.fetch_extras, IM.tget)
        IM.LEDGER, IM.CACHE = os.path.join(ledger_dir, 'l.json'), os.path.join(ledger_dir, 'cache')
        pts_d, pts_c = self.points(), self.curve()
        IM.plan = lambda cur, token, vin, car, mode, cutoff=None: (0, [], [], [self.drive()], [self.charge()])
        IM.fetch_extras = lambda token, vin, until=None: dict(idles=[dict(id=1, started_at=1, ended_at=2)], health=[dict(ts=5.0)], alerts=[])
        IM.tget = lambda token, path, params=None, timeout=90: dict(results=pts_c if params['from'] > 1_500_000 else pts_d)
        events = []

        class Conn:
            def __init__(self, pg): self.pg = pg
            def cursor(self): return self.pg
            def commit(self): events.append('commit')
            def rollback(self): events.append('rollback')
        try:
            res = IM.run(Conn(FakePg()), 't', 'VIN', 1, {}, dry_run=True, sink=lambda d: events.append('sink'))
            self.assertEqual(events, ['rollback'])                                           # la "Test" nu se scrie nimic nicaieri
            self.assertEqual((res['drives'], res['charges'], res['positions'], res['idles'], res['health'], res['curve_charges']), (1, 1, 11, 1, 2, 1))
            self.assertTrue(os.path.isdir(os.path.join(IM.CACHE, 'VIN')))                    # dar traseele raman in cache pentru "Import"
            got = []
            events.clear()
            res = IM.run(Conn(FakePg()), 't', 'VIN', 1, {}, sink=lambda d: (events.append('sink'), got.append(d)))
            self.assertEqual(events, ['commit', 'sink'])                                    # datele proprii se scriu DUPA commit
            self.assertEqual((got[0]['car'], len(got[0]['idles']), len(got[0]['drives']), len(got[0]['charges'])), (1, 1, 1, 1))
            self.assertFalse(os.path.exists(os.path.join(IM.CACHE, 'VIN', '1000000-1000300.s.json.gz')))      # dupa importul real cache-ul se goleste
            events.clear()
            res = IM.run(Conn(FakePg()), 't', 'VIN', 1, {}, sink=lambda d: 1 / 0)
            self.assertIn('extras_error', res)                                               # o eroare la datele proprii nu strica importul TeslaMate (deja salvat)
        finally:
            IM.LEDGER, IM.CACHE, IM.plan, IM.fetch_extras, IM.tget = old

    def test_a_fresh_teslamate_gets_its_efficiency_from_the_tessie_drives(self):
        # TeslaMate nou (eficienta goala): fara ea aplicatia nu arata consumul. Importul o deduce din energie / autonomie consumata si o scrie, o singura data
        self.assertEqual(IM.derive_eff([dict(energy_used=6.0, rated_range_used=40.0, odometer_distance=30), dict(energy_used=3.0, rated_range_used=24.0, odometer_distance=18)]), 0.141)
        self.assertIsNone(IM.derive_eff([dict(energy_used=0.6, rated_range_used=3.0, odometer_distance=4)]))              # prea putine date
        self.assertIsNone(IM.derive_eff([dict(energy_used=40.0, rated_range_used=40.0, odometer_distance=30)]))           # nerealist (1 kWh/km)
        ledger_dir = tempfile.mkdtemp()
        old = (IM.LEDGER, IM.CACHE, IM.plan, IM.fetch_extras, IM.tget)
        IM.LEDGER, IM.CACHE = os.path.join(ledger_dir, 'l.json'), os.path.join(ledger_dir, 'cache')
        big = dict(self.drive(), energy_used=6.0, rated_range_used=40.0, odometer_distance=30.0)
        IM.plan = lambda cur, token, vin, car, mode, cutoff=None: (0, [], [], [big], [])
        IM.fetch_extras = lambda token, vin, until=None: dict(idles=[], health=[], alerts=[])
        IM.tget = lambda token, path, params=None, timeout=90: dict(results=self.points())

        class Conn:
            def __init__(self, pg): self.pg = pg
            def cursor(self): return self.pg
            def commit(self): pass
            def rollback(self): pass
        try:
            empty, filled = FakePg(eff=None), FakePg(eff=0.133)
            IM.run(Conn(empty), 't', 'VIN', 1, {})
            IM.run(Conn(filled), 't', 'VIN', 1, {})
            up = [p for q, p in empty.sql if q.startswith('update cars set efficiency')]
            self.assertEqual(up, [(0.15, 1)])                                                                            # 6 kWh / 40 km
            self.assertEqual([q for q, p in filled.sql if q.startswith('update cars set efficiency')], [])                # una deja setata nu se atinge
        finally:
            IM.LEDGER, IM.CACHE, IM.plan, IM.fetch_extras, IM.tget = old


class TessieDataTests(Isolated):
    def setUp(self):
        S.tessie_purge()

    def data(self):
        return dict(car=1, idles=[dict(id=1, started_at=100.0, ended_at=4000.0, location='Strada', saved_location='Acasa', latitude=44.4, longitude=26.1, starting_battery=70, ending_battery=69,
                                      rated_range_used=2.0, energy_used=0.4, charger_energy_used=0, climate_fraction=0.1, sentry_fraction=1)],
                    health=[dict(ts=50.0, odometer=182, max_range=457.9, capacity=64.2)],
                    alerts=[dict(timestamp=500, name='APP_w050_aeb_event', description='d', impact='i', condition='c', clear_condition='cc', recent_fleet_count='47', incidence_rate='0.25')],
                    drives=[dict(tessie_id=9, drive_id=3, started_at=1, ended_at=2, autopilot_km=1.5, avg_speed=40, energy_used=2.0, rated_range_used=10, tag='Serviciu', est_power_max=30.1, est_power_min=-12.0, est_power_avg=9.0)],
                    charges=[dict(tessie_id=4, charge_id=2, started_at=10, ended_at=900, max_range=440.0, capacity=60.5, since_last_charge=5.0, saved='Acasa', fast=False, curve_points=11, odometer=5000)])

    def test_save_is_idempotent_and_summary_counts(self):
        S.tessie_save(self.data())
        S.tessie_save(self.data())                                                          # a doua rulare nu dubleaza nimic
        sm = S.route_lookup('GET', '/api/tessie/summary')[0](None, dict(car='1'))
        self.assertEqual((sm['idles']['n'], sm['health']['n'], sm['alerts']['n'], sm['drives']['n'], sm['charges']['n']), (1, 2, 1, 1, 1))      # sanatatea: masuratoarea + capacitatea de la incarcare
        self.assertTrue(sm['any'])
        self.assertTrue(S.tessie_has_data())

    def test_pages_data_and_the_tag_of_the_drive(self):
        S.tessie_save(self.data())
        get = lambda path, **a: S.route_lookup('GET', '/api/tessie/' + path)[0](None, dict(car='1', **a))
        idl = get('idles')
        self.assertEqual((idl['rows'][0]['saved'], idl['total']['n'], idl['total']['sentry_kwh']), ('Acasa', 1, 0.4))
        self.assertEqual([p['capacity'] for p in get('health')['points']], [64.2, 60.5])
        al = get('alerts')
        self.assertEqual((al['kinds'][0]['name'], al['kinds'][0]['fleet']), ('APP_w050_aeb_event', 47))
        dr = get('drive', id='3')
        self.assertEqual((dr['found'], dr['est_power_max'], dr['autopilot_km']), (True, 30.1, 1.5))
        self.assertFalse(get('drive', id='99')['found'])
        self.assertIn(3, S.TAGS.ids('drive', 'Serviciu'))                                    # eticheta din Tessie devine eticheta din aplicatie

    def test_undo_removes_everything(self):
        S.tessie_save(self.data())
        S.tessie_purge()
        sm = S.route_lookup('GET', '/api/tessie/summary')[0](None, dict(car='1'))
        self.assertFalse(sm['any'])
        self.assertEqual(sm['idles']['n'], 0)


class DriveScoreTests(Isolated):
    def test_quantisation_noise_is_not_a_hard_event(self):
        pts = [(i * 0.25, 50 + (i % 2) * 3) for i in range(400)]            # 50/53 km/h alternand la 4 Hz: pe un pas ar parea 3,3 m/s2
        self.assertEqual(S.hard_events(pts), (0, 0))

    def test_real_braking_and_launch_count_once_each(self):
        pts = [(i * 0.25, 60) for i in range(8)]
        pts += [(2 + (j + 1) * 0.25, max(0, 60 - 5 * (j + 1))) for j in range(12)]       # 60 -> 0 km/h in 3 s = 5,6 m/s2
        pts += [(5 + (j + 1) * 0.25, min(50, 4 * (j + 1))) for j in range(16)]           # 0 -> 50 km/h in 3 s = 4,6 m/s2
        pts += [(9 + i * 0.25, 50) for i in range(8)]
        self.assertEqual(S.hard_events(pts), (1, 1))

    def test_gaps_in_data_are_not_guessed(self):
        self.assertEqual(S.hard_events([(0, 100), (10, 0), (20, 100), (30, 0)]), (0, 0))      # puncte la 10 s: nu estimam

    def test_score_is_scaled_for_long_drives(self):
        self.assertEqual(S.drive_score(0, 0, 5), 100)
        self.assertEqual(S.drive_score(2, 2, 10), 84)                          # 100 - (10 + 6)
        self.assertEqual(S.drive_score(2, 2, 60), 92)                          # penalizarea la jumatate
        self.assertEqual(S.drive_score(40, 40, 20), 0)
        self.assertEqual(S.drive_score(1, 1, None), 92)


from features import tags as TG  # noqa: E402


class TagsAndJourneyTests(Isolated):
    def drive(self, i, a, b, km=10, sl=(44.0, 26.0), el=(44.1, 26.1)):
        return dict(id=i, start_date=a, end_date=b, distance=km, kwh=km * 0.15, duration_min=30, start_name='A', end_name='B' + str(i), start_lat=sl[0], start_lon=sl[1], end_lat=el[0], end_lon=el[1])

    def test_build_breaks_and_charges(self):
        ds = [self.drive(1, '2026-10-01T08:00:00', '2026-10-01T09:00:00'), self.drive(2, '2026-10-01T09:20:00', '2026-10-01T10:00:00'),
              self.drive(3, '2026-10-01T10:02:00', '2026-10-01T11:00:00'), self.drive(4, '2026-10-01T13:00:00', '2026-10-01T14:00:00'), self.drive(5, '2026-10-01T15:30:00', '2026-10-01T16:00:00')]
        chs = [dict(id=7, start_date='2026-10-01T09:05:00', end_date='2026-10-01T09:18:00', charge_energy_added=15.0, cost_eff=30.0),
               dict(id=8, start_date='2026-10-01T11:30:00', end_date='2026-10-01T12:30:00', charge_energy_added=20.0, cost_eff=None),
               dict(id=9, start_date='2026-10-05T11:30:00', end_date='2026-10-05T12:30:00', charge_energy_added=9.0, cost_eff=1.0)]
        keep, stops, summ = TG.build(ds, chs)
        self.assertEqual([c['id'] for c in keep], [7, 8])                      # incarcarea din alta zi nu intra
        # 1->2 are o incarcare, 2->3 e prea scurta (2 min), 3->4 are o incarcare: doar pauza 4->5 e o oprire
        self.assertEqual([(s['min'], s['name']) for s in stops], [(90, 'B4')])
        self.assertEqual((summ['drives'], summ['km'], summ['charges'], summ['charged_kwh'], summ['cost']), (5, 50, 2, 35.0, 30.0))
        k2, _, s2 = TG.build(ds, chs, tagged_charge_ids={9})
        self.assertEqual([c['id'] for c in k2], [7, 8, 9])

    def test_tags_set_filter_and_cleanup(self):
        S.OWN.run('delete from tag_links')
        S.OWN.run('delete from tags')
        fn, _ = S.route_lookup('POST', '/api/tags/set')
        fn(None, dict(kind='drive', ids=[1, 2, 3], add=['Vacanta <b>Grecia', 'x']))
        self.assertEqual(sorted(S.TAGS.ids('drive', 'vacanta bgrecia')), [1, 2, 3])        # fara semne speciale si fara deosebire intre litere mari/mici
        rows = S.TAGS.attach('drive', [dict(id=1), dict(id=9)])
        self.assertEqual(rows[0]['tags'], ['Vacanta bGrecia', 'x'])
        self.assertEqual(rows[1]['tags'], [])
        fn(None, dict(kind='drive', ids=[1, 2, 3], remove=['x']))
        self.assertEqual([t['name'] for t in S.route_lookup('GET', '/api/tags')[0](None, {})['tags']], ['Vacanta bGrecia'])      # "x" nu mai e folosit: dispare
        with self.assertRaises(ValueError):
            fn(None, dict(kind='altceva', ids=[1]))
        with self.assertRaises(ValueError):
            fn(None, dict(kind='drive', ids=[]))

    def test_thin_keeps_last_point(self):
        pts = list(range(1000))
        out = TG.thin(pts, 100)
        self.assertLessEqual(len(out), 101)
        self.assertEqual(out[-1], 999)


from features import places as PL  # noqa: E402


class PlacesTests(Isolated):
    def test_nearest_respects_radius(self):
        ps = [dict(name='A', lat=44.0, lon=26.0, radius=150, price=2.0), dict(name='B', lat=44.0005, lon=26.0, radius=500, price=3.0)]
        self.assertEqual(PL.nearest(ps, 44.0001, 26.0)['name'], 'A')                 # ambele contin punctul: cel mai apropiat
        self.assertEqual(PL.nearest(ps, 44.0004, 26.0)['name'], 'B')
        self.assertIsNone(PL.nearest(ps, 45.0, 26.0))

    def test_clean_validates(self):
        self.assertEqual(PL.clean(dict(name=' Ionity <b>', lat='44.1', lon='26,1'.replace(',', '.'), price='2,3', radius='10'))['radius'], 30)   # raza minima 30 m
        for bad in (dict(name='', lat=1, lon=1, price=1), dict(name='x', lat=99, lon=1, price=1), dict(name='x', lat=1, lon=1, price=99), dict(name='x', lat='a', lon=1, price=1)):
            with self.assertRaises(ValueError):
                PL.clean(bad)

    def test_place_price_priority_in_cost_eff(self):
        S.OWN.run('delete from places')
        fn, _ = S.route_lookup('POST', '/api/places/save')
        fn(None, dict(name='Ionity Test', lat=44.0, lon=26.0, price='2,5', radius=200))
        row = lambda **k: dict(dict(id=987654, lat=44.0001, lon=26.0, charge_energy_added=10.0, charge_energy_used=12.0, cost=5.0, cost_real=None), **k)
        r = S.decorate([row()])[0]
        self.assertEqual((r['cost_place'], r['cost_eff'], r['place_name']), (30.0, 30.0, 'Ionity Test'))      # 12 kWh x 2,5; bate costul TeslaMate
        self.assertEqual(S.decorate([row(cost_real=4.0)])[0]['cost_eff'], 4.0)                                # costul real are prioritate
        self.assertEqual(S.decorate([row(lat=46.0)])[0]['cost_eff'], 5.0)                                     # in afara razei: costul TeslaMate
        self.assertEqual(S.decorate([row(charge_energy_used=None)])[0]['cost_eff'], 25.0)                     # fara kWh consumati: cei adaugati


class UpdaterConnTests(Isolated):
    def test_builtin_updater_is_found_through_its_token_file_and_user_config_wins(self):
        import tempfile
        old = (S.UPD_TOKEN_FILE, dict(S.CFG))
        try:
            S.CFG.pop('update_webhook', None)
            S.CFG.pop('update_token', None)
            os.environ.pop('UPDATE_WEBHOOK', None)
            os.environ.pop('UPDATE_TOKEN', None)
            S.UPD_TOKEN_FILE = os.path.join(tempfile.mkdtemp(), 'missing.token')
            self.assertEqual(S.updater_conn(), ('', ''))                                                # fara updater
            S.UPD_TOKEN_FILE = os.path.join(tempfile.mkdtemp(), 'updater.token')
            open(S.UPD_TOKEN_FILE, 'w').write('tok-from-file-1234' + chr(10))
            self.assertEqual(S.updater_conn(), (S.UPD_DEFAULT_URL, 'tok-from-file-1234'))             # gasit singur, fara setari
            S.CFG.update(update_webhook='http://watchtower:8080/v1/update', update_token='mine')
            self.assertEqual(S.updater_conn(), ('http://watchtower:8080/v1/update', 'mine'))           # ce a setat utilizatorul are prioritate
        finally:
            S.UPD_TOKEN_FILE = old[0]
            S.CFG.clear()
            S.CFG.update(old[1])


from features import chstats as CS  # noqa: E402


class ChargingStatsTests(Isolated):
    def test_summarize_splits_ac_dc_and_buckets(self):
        rows = [dict(dc=False, charge_energy_added=10.0, charge_energy_used=11.0, duration_min=120, power_max=7, start_soc=20, end_soc=45, start_date='2026-09-10T10:00:00'),
                dict(dc=True, charge_energy_added=30.0, charge_energy_used=33.0, duration_min=30, power_max=170, start_soc=8, end_soc=80, start_date='2026-10-01T10:00:00'),
                dict(dc=True, charge_energy_added=20.0, charge_energy_used=None, duration_min=30, power_max=150, start_soc=10, end_soc=100, start_date='2026-10-02T10:00:00')]
        r = CS.summarize(rows)
        ac, dc = r['kinds']['ac'], r['kinds']['dc']
        self.assertEqual((ac['n'], ac['kwh'], dc['n'], dc['kwh']), (1, 10.0, 2, 50.0))
        self.assertEqual((dc['avg_kwh'], dc['avg_kw'], dc['power_max'], dc['avg_peak']), (25.0, 50.0, 170, 160))       # 50 kWh in 1 h = 50 kW
        self.assertEqual(dc['used'], 53.0)                                                                           # fara kWh consumati: se iau cei adaugati
        self.assertEqual(r['dc_share'], 83)
        self.assertEqual([x['n'] for x in r['start_hist']['dc']][:2], [1, 1])                                        # 8% -> 0-10, 10% -> 10-20
        self.assertEqual(r['end_hist']['dc'][8]['n'], 1)                                                             # 80% -> 80-90 (la fel ca la start)
        self.assertEqual(dc['efficiency'], 91)                                                                       # 30/33: sesiunea fara kWh consumati nu umfla eficienta
        self.assertEqual(r['end_hist']['dc'][9]['n'], 1)                                                             # 100% intra in 90-100
        self.assertEqual([m['month'] for m in r['months']], ['2026-09', '2026-10'])
        self.assertEqual(r['months'][1]['dc'], 50.0)

    def test_empty(self):
        r = CS.summarize([])
        self.assertEqual((r['kinds']['dc']['n'], r['dc_share'], r['kinds']['ac']['avg_kw']), (0, None, None))


class AuditFixesTests(Isolated):
    def test_short_interval_is_not_soon_right_after_service(self):
        today = dt.date(2026, 3, 1)
        it = dict(interval_km=None, interval_months=1, last_date='2026-02-28', last_km=None)
        self.assertEqual(SV.due(it, None, today)['status'], 'ok')                                  # a trecut 1 zi dintr-o luna
        it2 = dict(interval_km=None, interval_months=12, last_date='2025-03-20', last_km=None)
        self.assertEqual(SV.due(it2, None, today)['status'], 'soon')                               # 19 zile din 365

    def test_ice_has_no_negative_saving_without_a_fuel_price(self):
        r = S.ice_calc([dict(day='2026-10-01', km=100)], 15, 10, 15, l100=7.0, book=[], manual=0)
        self.assertIsNone(r['saving'])

    def test_share_keeps_home_hidden_when_the_geofence_blinks_out(self):
        sh = dict(id=77, label='', expires=time.time() + 3600, hide_home=1, show_dest=0)
        at = dict(latitude=44.1, longitude=26.1, geofence='Acasă', shift_state=None)
        SHR.view(sh, at, now=1000)
        gone = dict(at, geofence=None)                                                   # MQTT "nil" cateva secunde
        self.assertNotIn('lat', SHR.view(sh, gone, now=1060))
        self.assertIn('lat', SHR.view(sh, gone, now=1000 + 400))                         # dupa cateva minute chiar a plecat

    def test_journey_for_a_tag_that_has_only_charges(self):
        ch = [dict(id=5, start_date='2026-10-01T10:00:00', end_date='2026-10-01T11:00:00', charge_energy_added=12.0, cost_eff=7.5),
              dict(id=6, start_date='2026-10-02T10:00:00', end_date='2026-10-02T11:00:00', charge_energy_added=9.0, cost_eff=1.0)]
        keep, stops, summ = TG.build([], ch, {5})
        self.assertEqual(([c['id'] for c in keep], stops, summ['charges'], summ['charged_kwh'], summ['cost']), ([5], [], 1, 12.0, 7.5))

    def test_zone_pattern_drops_empty_alternatives(self):
        r = ZN.clean(dict(name='x', kind='enter', pattern='Acasă| |'))
        self.assertEqual(r['pattern'], 'Acasă')

    def test_rule_clean_rejects_impossible_times(self):
        with self.assertRaises(ValueError):
            S.rule_clean(dict(type='depart_climate', time='25:70'))
        self.assertEqual(S.rule_clean(dict(type='depart_climate', time='07:30'))['time'], '07:30')


class TyreDatesTests(Isolated):
    def setUp(self):
        S.OWN.run('delete from tire_checks')
        S.OWN.run('delete from tire_sets')
        self.orig_q = S.q
        recs = [(dt.datetime(2025, 1, 1), 1000.0), (dt.datetime(2025, 6, 1), 5000.0), (dt.datetime(2025, 10, 1), 9000.0)]

        def fake(sql, params=()):
            if 'max(odometer)' in sql:
                return [dict(o=12000.0)]
            before = [o for d, o in recs if d < params[1]]
            return [dict(odometer=before[-1])] if before else []
        S.q = fake
        self.set = S.route_lookup('POST', '/api/tires/set')[0]
        self.tires = S.route_lookup('GET', '/api/tires')[0]

    def tearDown(self):
        S.q = self.orig_q

    def rows(self):
        return {r['name']: r for r in S.OWN.rows('select * from tire_sets')}

    def test_past_set_gets_its_km_from_the_odometer(self):
        self.set(None, dict(action='add', name='Vara 2025', mounted_date='2025-06-02', removed_date='2025-10-02'))
        a = self.rows()['Vara 2025']
        self.assertEqual((a['mounted_km'], a['removed_km']), (5000.0, 9000.0))                        # odometrul de dimineata in acele zile
        self.assertEqual([x['km'] for x in self.tires(None, {})['sets']], [4000])

    def test_new_active_set_unmounts_the_previous_one_at_the_same_date(self):
        self.set(None, dict(action='add', name='Iarna', mounted_date='2025-06-02'))
        self.set(None, dict(action='add', name='Vara', mounted_date='2025-10-02'))
        r = self.rows()
        self.assertEqual((r['Iarna']['removed_date'], r['Iarna']['removed_km'], r['Vara']['removed_date']), ('2025-10-02', 9000.0, None))
        km = {s['name']: s['km'] for s in self.tires(None, {})['sets']}
        self.assertEqual((km['Iarna'], km['Vara']), (4000, 3000))                                      # Vara: 12000 acum - 9000

    def test_retroactive_set_closes_an_earlier_open_set_even_when_a_later_one_exists(self):
        self.set(None, dict(action='add', name='A', mounted_date='2025-01-02'))                        # ramane deschis
        self.set(None, dict(action='add', name='C', mounted_date='2025-10-02'))                        # inchide A la 2 oct
        S.OWN.run("update tire_sets set removed_date=null, removed_km=null where name='A'")            # simulam A deschis, apoi adaugam B in trecut
        self.set(None, dict(action='add', name='B', mounted_date='2025-06-02'))
        r = self.rows()
        self.assertEqual((r['A']['removed_date'], r['B']['removed_date']), ('2025-06-02', '2025-10-02'))

    def test_a_set_mounted_in_the_past_ends_where_the_next_one_starts(self):
        self.set(None, dict(action='add', name='Nou', mounted_date='2025-10-02'))
        self.set(None, dict(action='add', name='Vechi', mounted_date='2025-06-02'))                    # fara demontare, dar "Nou" a inceput la 2 oct
        r = self.rows()
        self.assertEqual((r['Vechi']['removed_date'], r['Vechi']['removed_km'], r['Nou']['removed_date']), ('2025-10-02', 9000.0, None))
        self.assertEqual(sum(1 for x in self.tires(None, {})['sets'] if x['active']), 1)               # un singur set activ

    def test_edit_dates_and_manual_override_and_validation(self):
        self.set(None, dict(action='add', name='X'))
        sid = self.rows()['X']['id']
        with self.assertRaises(ValueError):
            self.set(None, dict(action='dates', id=sid, mounted_date='2024-01-01'))                  # TeslaMate nu are date atunci: cere km manual
        self.set(None, dict(action='dates', id=sid, mounted_date='2024-01-01', km_start='300', removed_date='2025-06-02'))
        x = self.rows()['X']
        self.assertEqual((x['mounted_km'], x['removed_km']), (300.0, 5000.0))
        for bad in (dict(mounted_date='2025-06-02', removed_date='2025-01-02'), dict(removed_date='2025-06-02'), dict(mounted_date='2099-01-01')):
            with self.assertRaises(ValueError):
                self.set(None, dict(action='dates', id=sid, **bad))
        self.set(None, dict(action='dates', id=sid))                                                  # fara date: setul revine in depozit
        self.assertIsNone(self.rows()['X']['mounted_date'])

    def test_failed_add_creates_nothing(self):
        with self.assertRaises(ValueError):
            self.set(None, dict(action='add', name='Prea vechi', mounted_date='2020-01-01'))
        self.assertEqual(self.rows(), {})


class ProviderListTests(Isolated):
    def test_lists_every_provider_used_so_far_sorted_once(self):
        S.METAFILE = os.path.join(tempfile.mkdtemp(), 'meta.json')
        S.PROV_CACHE.clear()
        base = dict(start_date='2026-10-01T10:00:00', end_date='2026-10-01T11:00:00', charge_energy_added=10, charge_energy_used=11, cost=None, tariff=None, lat=None, lon=None)
        S._charges_rows = lambda car, lim, off, *a, **k: [dict(base, id=1, name='Supercharger Pitesti'), dict(base, id=2, name='Acasa'), dict(base, id=3, name='Supercharger Sibiu'),
                                                        dict(base, id=4, name='Parcare Mall X'), dict(base, id=5, name='Acasa')]
        S.meta_update(4, dict(provider='Ionity'))
        self.assertEqual(S.provider_list(1), ['Acasă', 'Ionity', 'Tesla Supercharger'])


class ChargeCostPromptTests(Isolated):
    def setUp(self):
        self.sent = []
        S.notify = lambda kind, title, msg, data=None, log=True: self.sent.append((kind, title, msg, data))
        S.METAFILE = os.path.join(tempfile.mkdtemp(), 'meta.json')
        S.OWN.kv_set(S.COST_ASKED, [])
        S.nset_save(dict(S.NDEFAULT))
        S.LIVE[1] = dict(display_name='Tesla')
        self.row = dict(id=77, start_date='2026-10-28T08:00:00', end_date=dt.datetime.utcnow().replace(microsecond=0).isoformat(), charge_energy_added=21.4, charge_energy_used=22.5,
                        cost=None, tariff=None, start_soc=35, end_soc=80, name='Supercharger Pitesti', lat=None, lon=None, dc=True, power_max=150, duration_min=30)
        S._charges_rows = lambda car, lim, off, *a, **k: [dict(self.row)]

    def test_asks_for_the_cost_when_the_price_is_unknown(self):
        self.assertTrue(S.charge_cost_check(1))
        self.assertEqual(len(self.sent), 1)
        kind, title, msg, data = self.sent[0]
        self.assertEqual(kind, 'charge_cost')
        self.assertIn('21.4 kWh', msg)
        self.assertEqual(data['path'], '#/charge/77')

    def test_only_once_per_charge(self):
        S.charge_cost_check(1)
        S.charge_cost_check(1)
        self.assertEqual(len(self.sent), 1)

    def test_known_price_or_manual_cost_needs_no_question(self):
        self.row['cost'] = 12.5
        self.assertTrue(S.charge_cost_check(1))
        self.assertEqual(self.sent, [])
        self.row.update(id=78, cost=None)
        S.meta_update(78, dict(cost=9.0))
        self.assertTrue(S.charge_cost_check(1))
        self.assertEqual(self.sent, [])

    def test_waits_while_the_charge_is_not_closed_and_respects_the_switch(self):
        self.row['end_date'] = (dt.datetime.utcnow() - dt.timedelta(hours=3)).isoformat()        # ultima incarcare inchisa e veche: a noastra inca nu apare
        self.assertFalse(S.charge_cost_check(1))
        self.row['end_date'] = dt.datetime.utcnow().isoformat()
        S.nset_save(dict(S.NDEFAULT, charge_cost=False))
        self.assertTrue(S.charge_cost_check(1))
        self.assertEqual(self.sent, [])

    def test_prompt_starts_only_when_a_charge_really_ends(self):
        starts = []
        S.charge_cost_prompt = lambda car: starts.append(car)
        S.notify_check(1, 'charging_state', 'Charging', 'Complete')
        S.notify_check(1, 'charging_state', 'Starting', 'Charging')
        S.notify_check(1, 'charging_state', 'Charging', 'Stopped')
        self.assertEqual(starts, [1, 1])


class CreditsTests(Isolated):
    def setUp(self):
        super().setUp()
        S.OWN.run('delete from credit_packs')
        self.save = S.route_lookup('POST', '/api/credits/save')[0]
        S.meta_update(987655, dict(cost=None, station=''))

    def tearDown(self):
        S.OWN.run('delete from credit_packs')
        S.route_lookup('POST', '/api/credits/delete')[0](None, dict(id=0))                  # goleste si memoria ledgerului de vouchere
        S.meta_update(987655, dict(cost=None, station=''))
        super().tearDown()

    def row(self, **k):
        return dict(dict(id=987655, name='Ionity Brasov', start_date='2026-11-02T10:00:00', charge_energy_added=40.0, charge_energy_used=44.0, cost=90.0, cost_real=None, lat=None, lon=None,
                         start_rated_range_km=100.0, end_rated_range_km=250.0), **k)

    def test_parse_validates_and_computes_rates(self):
        from features import credits as CR
        p = CR.parse(dict(provider=' iHunt <b>', kind='money', paid='1000', amount='2000', since='2026-10-01'))
        self.assertEqual((p['provider'], p['kind'], CR.rate(dict(p))), ('iHunt b', 'money', 0.5))
        self.assertEqual(CR.rate(CR.parse(dict(provider='Tesla Supercharger', kind='km', paid='100', amount='1000'))), 0.1)
        for bad in (dict(provider='', paid=1, amount=1), dict(provider='x', paid=0, amount=1), dict(provider='x', paid=1, amount='a'), dict(provider='x', paid=1, amount=1, since='ieri')):
            with self.assertRaises(ValueError):
                CR.parse(bad)

    def test_the_latest_pack_valid_on_the_charge_date_wins(self):
        from features import credits as CR
        packs = [dict(id=1, provider='iHunt', kind='money', paid=1000, amount=2000, since=''), dict(id=2, provider='iHunt', kind='money', paid=900, amount=1000, since='2026-11-01'),
                 dict(id=3, provider='Altul', kind='money', paid=1, amount=1, since='')]
        self.assertEqual(CR.pick(packs, 'ihunt', '2026-10-20')['id'], 1)
        self.assertEqual(CR.pick(packs, 'iHunt', '2026-11-02T10:00:00')['id'], 2)
        self.assertIsNone(CR.pick(packs, 'Nimeni', '2026-11-02'))

    def test_money_credit_turns_the_list_cost_into_the_real_cost(self):
        self.save(None, dict(provider='Ionity', kind='money', paid='1000', amount='2000'))
        r = S.decorate([self.row()])[0]                                       # 90 lei la tariful TeslaMate, jumatate dupa credit
        self.assertEqual((r['cost_list'], r['cost_eff'], r['credit']['kind']), (90.0, 45.0, 'money'))
        self.assertEqual(S.decorate([self.row(name='Alta statie')])[0]['cost_eff'], 90.0)          # alt furnizor: neatins

    def test_km_credit_uses_the_range_added(self):
        self.save(None, dict(provider='Tesla Supercharger', kind='km', paid='100', amount='1000'))
        r = S.decorate([self.row(name='Supercharger Sibiu')])[0]              # 150 km de autonomie x 0,10 lei
        self.assertEqual((r['cost_eff'], r['credit']['km']), (15.0, 150.0))
        r = S.decorate([self.row(name='Supercharger Sibiu', start_rated_range_km=None)])[0]       # fara autonomie nu se poate calcula: ramane costul de pana atunci
        self.assertEqual((r['cost_eff'], r['credit']), (90.0, None))

    def test_a_cost_you_typed_stays_but_a_tariff_cost_gets_the_credit(self):
        self.save(None, dict(provider='Ionity', kind='money', paid='1000', amount='2000'))
        S.meta_update(987655, dict(cost='60'))
        r = S.decorate([self.row()])[0]
        self.assertEqual((r['cost_eff'], r['credit']), (60.0, None))          # suma scrisa de mana e suma reala
        st = dict(name='Ionity', provider='Ionity', tariffs=[dict(kind='dc', price=2.0)], sel=0)
        S.meta_update(987655, dict(cost='88', station=st))                    # 44 kWh x 2,0 = 88: costul vine din tarif
        r = S.decorate([self.row()])[0]
        self.assertEqual((r['cost_list'], r['cost_eff']), (88.0, 44.0))
        S.meta_update(987655, dict(cost='70', station=st))                    # alta suma decat tariful: scrisa de tine
        self.assertEqual(S.decorate([self.row()])[0]['cost_eff'], 70.0)

    def test_connection_fee_is_added_per_session(self):
        self.save(None, dict(provider='Ionity', kind='money', paid='1000', amount='2000', fee='2'))          # taxa din credit: (90 + 2) x 0,5
        r = S.decorate([self.row()])[0]
        self.assertEqual((r['cost_eff'], r['credit']['list'], r['credit']['fee']), (46.0, 92.0, 2.0))
        S.OWN.run('delete from credit_packs')
        self.save(None, dict(provider='Ionity', kind='money', paid='1000', amount='2000', fee='2', fee_in_credit='0'))   # taxa separat: 90 x 0,5 + 2
        self.assertEqual(S.decorate([self.row()])[0]['cost_eff'], 47.0)
        S.OWN.run('delete from credit_packs')
        self.save(None, dict(provider='Tesla Supercharger', kind='km', paid='100', amount='1000', fee='2'))   # km: 150 x 0,1 + 2
        self.assertEqual(S.decorate([self.row(name='Supercharger Sibiu')])[0]['cost_eff'], 17.0)
        S.OWN.run('delete from credit_packs')
        self.save(None, dict(provider='Ionity', kind='money', paid='1000', amount='1000', fee='2'))           # fara reducere, doar taxa: 90 + 2
        self.assertEqual(S.decorate([self.row()])[0]['cost_eff'], 92.0)
        with self.assertRaises(ValueError):
            self.save(None, dict(provider='Ionity', kind='money', paid='1', amount='1', fee='-3'))

    def test_a_voucher_is_free_money_taken_off_first(self):
        from features import credits as CR
        packs = [dict(id=1, provider='Ionity', kind='money', paid=1000, amount=2000, since='', fee=0, fee_in_credit=1),
                 dict(id=2, provider='Ionity', kind='voucher', paid=0, amount=10, since='2026-11-01', fee=0, fee_in_credit=1)]
        items = [dict(id=11, provider='Ionity', start='2026-10-30T10:00:00', base=50.0),      # inainte de voucher: nu primeste
                 dict(id=12, provider='Ionity', start='2026-11-02T10:00:00', base=4.0),
                 dict(id=13, provider='Ionity', start='2026-11-03T10:00:00', base=30.0),
                 dict(id=14, provider='Ionity', start='2026-11-04T10:00:00', base=30.0)]       # voucherul s-a terminat
        per, per_v = CR.allocate(packs, items)
        self.assertEqual({k: round(v, 2) for k, v in per.items()}, {12: 4.0, 13: 6.0})
        self.assertEqual((round(per_v[2]['used'], 2), per_v[2]['n']), (10.0, 2))

    def test_voucher_lowers_the_real_cost_through_decorate(self):
        self.save(None, dict(provider='Ionity', kind='money', paid='1000', amount='2000'))
        self.save(None, dict(provider='Ionity', kind='voucher', amount='10', since='2026-11-01'))
        ra = self.row(id=987661, start_date='2026-11-02T10:00:00', cost=4.0)
        rb = self.row(id=987662, start_date='2026-11-03T10:00:00', cost=30.0)
        cls = type(S.CREDITS)
        old = cls.__dict__['source']
        cls.source = staticmethod(lambda: [dict(ra, cost_eff=4.0, provider='Ionity'), dict(rb, cost_eff=30.0, provider='Ionity')])       # incarcarile dinainte de credit, ca in calculul real
        try:
            a, b = S.decorate([dict(ra)])[0], S.decorate([dict(rb)])[0]
        finally:
            cls.source = old
        self.assertEqual((a['cost_eff'], a['credit']['voucher']), (0.0, 4.0))                  # voucherul acopera tot
        self.assertEqual((b['cost_eff'], b['credit']['voucher']), (12.0, 6.0))                 # (30 - 6) x 0,5

    def test_voucher_page_listing_and_rules(self):
        from features import credits as CR
        p = CR.parse(dict(provider='iHunt', kind='voucher', amount='10'))
        self.assertEqual((p['kind'], p['paid'], bool(p['since'])), ('voucher', 0.0, True))      # data primirii implicit azi
        self.assertIsNone(CR.pick([dict(id=1, provider='iHunt', kind='voucher', paid=0, amount=10, since='')], 'iHunt', '2026-11-02'))   # voucherul nu e pachet cumparat
        self.assertEqual(CR.adjust(dict(kind='money', paid=1.0, amount=1.0, fee=0, fee_in_credit=1), 4.0, None, 4.0)[0], 0.0)       # voucher acopera tot
        self.assertEqual(CR.adjust(dict(kind='money', paid=1000, amount=2000, fee=2, fee_in_credit=1), 30.0, None, 6.0)[0], 13.0)   # (30 + 2 - 6) x 0,5

    def test_km_pack_counts_charges_with_a_typed_cost_but_keeps_their_cost(self):
        from features import credits as CR
        rows = [dict(id=1, charge_energy_added=40.0, start_rated_range_km=100.0, end_rated_range_km=400.0, credit=None, credit_rate=dict(pack=3, kind='km', rate=0.1, km_kwh=None)),   # cost scris de mana: neatins, dar consuma km
                dict(id=2, charge_energy_added=10.0, start_rated_range_km=100.0, end_rated_range_km=200.0, credit=dict(pack=3, kind='km', cost=10.0, base=0, fee=0, voucher=0, list=None, km=100.0), credit_rate=None),
                dict(id=3, charge_energy_added=5.0, start_rated_range_km=100.0, end_rated_range_km=150.0, credit=None, credit_rate=dict(pack=4, kind='money', rate=0.5))]   # pachet in bani: nu se numara
        u = CR.tally(rows)
        self.assertEqual((u[3]['used'], u[3]['n'], u[3]['typed'], u[3]['real']), (400.0, 2, 1, 10.0))
        self.assertNotIn(4, u)
        rows[0]['credit_rate']['km_kwh'] = 5.0                                  # cu factorul pachetului: kWh x 5 in loc de autonomia nominala
        self.assertEqual(CR.tally(rows)[3]['used'], 40.0 * 5.0 + 100.0)

    def test_km_credit_follows_the_energy_taken_from_the_charger(self):
        from features import credits as CR
        # cifrele din aplicatia Tesla pentru 4 sesiuni vs energia luata de la incarcator (charge_energy_used): ~4,95 km pe kWh la toate
        sess = [(185, 37.35), (200, 39.91), (215, 43.39), (175, 35.77)]
        k = CR.calibrate(sum(u for _, u in sess), 1150, 375)                  # 775 consumati din 1150
        self.assertEqual(k, round(775 / 156.42, 4))
        for credit, used in sess:
            self.assertLess(abs(used * k - credit) / credit, 0.02)            # fiecare sesiune iese la sub 2% de ce arata Tesla
        with self.assertRaises(ValueError):
            CR.calibrate(156.42, 1150, 2000)                                  # mai mult decat creditul
        with self.assertRaises(ValueError):
            CR.calibrate(0, 1150, 375)                                        # nicio incarcare de potrivit
        self.assertEqual(CR.parse(dict(provider='Tesla', kind='km', paid='1', amount='1150', km_kwh='4,95'))['km_kwh'], 4.95)
        self.assertIsNone(CR.parse(dict(provider='Tesla', kind='money', paid='1', amount='5', km_kwh='4.95'))['km_kwh'])      # factorul conteaza doar la km
        p = dict(id=1, provider='Tesla', kind='km', paid=100, amount=1000, since='', fee=0, fee_in_credit=1, km_kwh=4.95)
        cost, via = CR.adjust(p, None, 999.0, 0.0, 40.0)                      # 40 kWh x 4,95 = 198 km de credit (autonomia nominala nu mai conteaza)
        self.assertEqual((cost, round(via, 1)), (19.8, 198.0))

    def test_save_with_left_now_sets_km_per_kwh(self):
        cls = type(S.CREDITS)
        old = cls.__dict__['source']
        base = dict(provider='Tesla Supercharger', cost_eff=None, start_date='2026-10-20T10:00:00')
        rows = [dict(base, id=987671, charge_energy_used=40.0, charge_energy_added=38.0, start_rated_range_km=100.0, end_rated_range_km=400.0),
                dict(base, id=987672, charge_energy_used=60.0, charge_energy_added=58.0, start_rated_range_km=100.0, end_rated_range_km=600.0)]
        cls.source = staticmethod(lambda: [dict(r, credit=S.CREDITS.adjust(r, {}), credit_rate=S.CREDITS.info(r)) for r in rows])
        try:
            self.save(None, dict(provider='Tesla Supercharger', kind='km', paid='10', amount='1000', left_now='500'))        # Tesla arata 500 ramasi => 500 consumati din 100 kWh
        finally:
            cls.source = old
        self.assertEqual(S.OWN.rows('select km_kwh from credit_packs')[0]['km_kwh'], 5.0)

    def test_an_expired_pack_or_voucher_no_longer_applies(self):
        from features import credits as CR
        packs = [dict(id=1, provider='Tesla', kind='money', paid=100, amount=1000, since='', expires='2026-11-30', fee=0, fee_in_credit=1, km_kwh=None),
                 dict(id=2, provider='Tesla', kind='voucher', paid=0, amount=10, since='2026-10-01', expires='2026-11-10', fee=0, fee_in_credit=1)]
        self.assertEqual(CR.pick(packs, 'Tesla', '2026-11-30T23:00:00')['id'], 1)          # ultima zi inca se aplica
        self.assertIsNone(CR.pick(packs, 'Tesla', '2026-12-01T08:00:00'))                  # dupa expirare, nu
        items = [dict(id=11, provider='Tesla', start='2026-11-09T10:00:00', base=4.0), dict(id=12, provider='Tesla', start='2026-11-11T10:00:00', base=4.0)]
        per, per_v = CR.allocate(packs, items)
        self.assertEqual(sorted(per), [11])                                                 # voucherul expirat nu mai acopera incarcarea din 11 nov
        self.assertEqual(CR.parse(dict(provider='Tesla', kind='km', paid='1', amount='1000', expires='2027-04-16'))['expires'], '2027-04-16')
        for bad in (dict(expires='curand'), dict(expires='2026-01-01', since='2026-02-01')):
            with self.assertRaises(ValueError):
                CR.parse(dict(provider='Tesla', kind='km', paid='1', amount='1000', **bad))

    def test_the_listing_shows_what_is_left_of_each_pack(self):
        self.save(None, dict(provider='Ionity', kind='money', paid='1000', amount='2000'))
        fn = S.route_lookup('GET', '/api/credits')[0]
        j = fn(None, dict(car=1))
        self.assertEqual((len(j['packs']), j['packs'][0]['rate']), (1, 0.5))
        self.assertIn('usage', j['packs'][0])


class SimilarTripsTests(Isolated):
    def trip(self, tid, start, a, b, km, **k):
        return dict(dict(id=tid, start=start, end=start, start_name='A', end_name='B', km=km, kwh=km * 0.15, wh_km=150, total_min=60, n_drives=1, n_charges=0, temp=10.0,
                         a_lat=a[0], a_lon=a[1], b_lat=b[0], b_lon=b[1]), **k)

    def test_candidates_match_endpoints_distance_and_direction_and_rank_by_season(self):
        from features import similar as SM
        A, B = (44.40, 26.10), (45.65, 25.60)
        main = self.trip(1, '2026-11-02T08:00:00', A, B, 200.0)
        near = lambda p: (p[0] + 0.002, p[1] + 0.002)                     # ~250 m
        trips = [main,
                 self.trip(2, '2026-10-20T08:00:00', near(A), near(B), 205.0),                 # aceeasi perioada, plecare+sosire apropiate
                 self.trip(3, '2025-05-10T08:00:00', near(A), near(B), 205.0),                 # la fel, dar alta perioada a anului
                 self.trip(4, '2026-09-01T08:00:00', near(B), near(A), 198.0),                 # sens invers
                 self.trip(5, '2026-09-02T08:00:00', (44.60, 26.10), B, 200.0),                # plecarea la ~22 km: nu
                 self.trip(6, '2026-09-03T08:00:00', near(A), near(B), 300.0)]                  # distanta prea diferita: nu
        out = SM.candidates(main, trips)
        self.assertEqual([c['id'] for c in out], [2, 4, 3])                  # (4 are sezon mai departe decat 2, dar mai aproape decat 3)
        self.assertTrue(out[1]['reverse'] and not out[0]['reverse'])
        self.assertEqual(out[0]['dtemp'], 0.0)
        self.assertEqual(SM.candidates(self.trip(9, '2026-11-02T08:00:00', (None, None), B, 200.0), trips), [])

    def test_a_loop_is_not_marked_reverse(self):
        from features import similar as SM
        H = (44.40, 26.10)
        main = self.trip(1, '2026-11-02T08:00:00', H, (H[0] + 0.0004, H[1]), 3.7)          # acasa -> acasa (sosirea la 45 m de plecare)
        t = self.trip(2, '2026-11-01T08:00:00', (H[0] + 0.0002, H[1]), (H[0] + 0.0001, H[1]), 3.8)
        out = SM.candidates(main, [main, t])
        self.assertEqual([c['id'] for c in out], [2])
        self.assertFalse(out[0]['reverse'])

    def test_season_distance_wraps_around_new_year(self):
        from features import similar as SM
        self.assertEqual(SM.doy_gap(dt.datetime(2026, 12, 28), dt.datetime(2027, 1, 3)), 6)
        self.assertEqual(SM.doy_gap(dt.datetime(2026, 1, 1), dt.datetime(2026, 7, 2)), 182)

    def test_overlap_tells_the_same_road_from_another_one(self):
        from features import similar as SM
        road1 = [(44.40 + i * 0.012, 26.10 - i * 0.005) for i in range(100)]
        same = [(la + 0.0005, lo + 0.0005) for la, lo in road1[::3]]          # acelasi drum, alte esantioane
        other = [(la, lo + 0.06) for la, lo in road1]                           # drum paralel la ~5 km
        self.assertGreaterEqual(SM.overlap(SM.thin(road1), SM.thin(same)), 0.95)
        self.assertLessEqual(SM.overlap(SM.thin(road1), SM.thin(other)), 0.1)


SESSION = {"sessionId": 1001, "vin": "X", "siteLocationName": "Pitesti, Romania", "chargeStartDateTime": "2026-10-17T15:09:51+03:00", "chargeStopDateTime": "2026-10-17T15:42:57+03:00",
           "unlatchDateTime": "2026-10-17T15:42:58+03:00", "countryCode": "RO", "credit": {"energyApplied": 37, "distance": 185, "distanceUnit": "km"},
           "fees": [{"feeType": "CHARGING", "currencyCode": "RON", "pricingType": "CREDIT", "rateBase": 2.45, "usageBase": 37.365, "totalDue": 0, "netDue": 0, "uom": "kwh", "isPaid": True, "status": "PAID"},
                    {"feeType": "CONGESTION", "currencyCode": "RON", "pricingType": "NO_CHARGE", "rateBase": 2.5, "usageBase": 0, "totalDue": 0, "netDue": 0, "uom": "min", "isPaid": True, "status": "PAID"}],
           "billingType": "IMMEDIATE", "vehicleMakeType": "TESLA"}


class TeslaCreditTests(Isolated):
    def setUp(self):
        super().setUp()
        self.cur = S.CURRENCY
        S.CURRENCY = 'RON'                                                  # fara conversie de moneda (ar cere un curs de schimb)
        S.OWN.run('delete from tesla_sessions')
        S.OWN.run('delete from credit_packs')
        S.TESLA.reset()
        S.route_lookup('POST', '/api/credits/delete')[0](None, dict(id=0))

    def tearDown(self):
        S.CURRENCY = self.cur
        S.OWN.run('delete from tesla_sessions')
        S.OWN.run('delete from credit_packs')
        S.TESLA.reset()
        S.route_lookup('POST', '/api/credits/delete')[0](None, dict(id=0))
        super().tearDown()

    def put(self, **k):
        from features import teslacredit as TC
        s = dict(TC.parse_session(SESSION), **k)
        S.OWN.run('insert or replace into tesla_sessions(sid, car, start, stop, site, country, credit_km, kwh, rate, cur, net_due, total_due, paid, ts) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                  (s['sid'], 1, s['start'], s['stop'], s['site'], s['country'], s['credit_km'], s['kwh'], s['rate'], s['cur'], s['net_due'], s['total_due'], s['paid'], 0))
        S.TESLA.reset()

    def row(self, **k):
        return dict(dict(id=987700, name='Pitesti Supercharger', start_date='2026-10-17T12:09:30', charge_energy_added=38.68, charge_energy_used=37.35, cost=None, cost_real=None, lat=None, lon=None,
                         start_rated_range_km=180.0, end_rated_range_km=491.0), **k)

    def test_a_tesla_session_is_parsed_with_utc_times_credit_energy_and_price(self):
        from features import teslacredit as TC
        s = TC.parse_session(SESSION)
        self.assertEqual((s['start'], s['stop']), ('2026-10-17T12:09:51', '2026-10-17T12:42:57'))        # +03:00 -> UTC, ca in TeslaMate
        self.assertEqual((s['credit_km'], s['kwh'], s['rate'], s['cur'], s['net_due'], s['paid']), (185.0, 37.365, 2.45, 'RON', 0.0, 1))
        mi = dict(SESSION, credit=dict(distance=100, distanceUnit='mi'))
        self.assertAlmostEqual(TC.parse_session(mi)['credit_km'], 160.9, 1)
        self.assertIsNone(TC.parse_session(dict(SESSION, sessionId=None)))

    def test_history_is_read_page_by_page_and_errors_are_reported(self):
        from features import teslacredit as TC
        pages = {1: dict(data=[dict(SESSION, sessionId=1)] * 2, totalResults=3), 2: dict(data=[dict(SESSION, sessionId=3)], totalResults=3)}
        calls = []
        def http(url, headers=None):
            calls.append(url)
            n = int(url.split('pageNo=')[1].split('&')[0])
            return 200, pages.get(n, dict(data=[], totalResults=3))
        out, err = TC.fetch_all(http, 'https://x', 'T', 'V')
        self.assertEqual((len(out), err, len(calls)), (3, None, 2))
        self.assertTrue(all('/dx/charging/history?vin=V' in c for c in calls))
        self.assertEqual(TC.fetch_all(lambda u, headers=None: (403, {}), 'https://x', 'T', 'V'), ([], 'Tesla a răspuns cu 403.'))

    def test_a_charge_is_matched_to_its_session_and_split_charges_share_it(self):
        from features import teslacredit as TC
        s = TC.parse_session(SESSION)
        t = lambda x: dt.datetime.fromisoformat(x)
        self.assertEqual(TC.match([s], t('2026-10-17T12:09:30'), 37.35)[1], 37.35 / 37.365)
        self.assertEqual(TC.match([s], t('2026-10-17T12:35:00'), 1.0)[0]['sid'], 1001)               # o a doua incarcare din aceeasi sesiune
        self.assertEqual(TC.match([s], t('2026-10-17T14:00:00'), 10.0), (None, None))                # alta ora: nu e a ei

    def test_a_km_pack_marked_tesla_takes_the_exact_credit_km_from_the_session(self):
        self.put()
        S.route_lookup('POST', '/api/credits/save')[0](None, dict(provider='Tesla Supercharger', kind='km', paid='115', amount='1150', source='tesla', km_kwh='9'))     # factorul din formular nu conteaza cu Tesla
        r = S.decorate([self.row()])[0]
        self.assertEqual((r['credit']['km'], r['credit']['tesla']['sid']), (round(185 * 37.35 / 37.365, 1), 1001))
        self.assertAlmostEqual(r['cost_eff'], round(185 * 37.35 / 37.365 * 0.1, 2), 1)               # 0,10 lei pe km de credit
        lst = S.route_lookup('GET', '/api/credits')[0](None, dict(car=1))
        pk = lst['packs'][0]
        self.assertEqual((pk['usage']['used'], pk['usage']['tesla'], pk['source']), (185.0, True, 'tesla'))      # folosit exact dupa Tesla

    def test_a_supercharger_paid_in_money_gets_the_real_cost_from_tesla(self):
        self.put(credit_km=0.0, net_due=53.31, total_due=64.5)                                    # platesti suma cu TVA, nu cea neta
        self.assertEqual(S.decorate([self.row()])[0]['cost_eff'], 64.5)                          # suma de pe factura, nu micsorata dupa kWh din TeslaMate
        S.meta_update(987700, dict(cost='70'))                                                       # suma scrisa de tine bate Tesla
        try:
            self.assertEqual(S.decorate([self.row()])[0]['cost_eff'], 70.0)
        finally:
            S.meta_update(987700, dict(cost=None))
        self.put(credit_km=185.0, net_due=0.0)                                                       # acoperita de credit: nu se ia suma de la Tesla
        self.assertIsNone(S.decorate([self.row()])[0]['cost_tesla'])


class LiveDriveTests(Isolated):
    def lv(self, **k):
        return dict(dict(state='driving', shift_state='D', latitude=44.40, longitude=26.10, heading=135, speed=45, battery_level=60, odometer=5012.0, ideal_battery_range_km=290.0, power=18), **k)

    def test_only_a_moving_car_counts_as_a_drive_in_progress(self):
        from features import livedrive as LD
        self.assertTrue(LD.driving(dict(state='driving')))
        self.assertTrue(LD.driving(dict(state='online', shift_state='R')))
        self.assertFalse(LD.driving(dict(state='online', shift_state='P')))
        self.assertFalse(LD.driving({}))

    def test_the_navigation_destination_gives_name_distance_arrival_and_charge(self):
        from features import livedrive as LD
        r = LD.route_info(self.lv(active_route=dict(destination='Home', energy_at_arrival=52, miles_to_arrival=1.0, minutes_to_arrival=3.2, traffic_minutes_delay=2,
                                                    location=dict(latitude=44.41, longitude=26.11), error=None)), 1000)
        self.assertEqual((r['name'], r['lat'], r['lon'], r['min'], r['eta'], r['soc_arrival'], r['delay']), ('Home', 44.41, 26.11, 3.2, 1192, 52, 2))
        self.assertEqual(r['km'], 1.6)                                                     # TeslaMate publica mile
        self.assertIsNone(LD.route_info(self.lv(active_route=dict(error='no route')), 1000))   # fara navigatie activa
        self.assertIsNone(LD.route_info(self.lv(), 1000))
        far = LD.route_info(self.lv(active_route=dict(destination='X', location=dict(latitude=44.50, longitude=26.10))), 1000)   # fara distanta de la masina: in linie dreapta
        self.assertAlmostEqual(far['km'], 11.1, delta=0.2)
        self.assertIsNone(far['eta'])

    def test_distance_duration_energy_and_cost_so_far(self):
        from features import livedrive as LD
        drv = dict(id=9, start_date='2026-11-04T17:00:00', start_km=5000.0, start_ideal_range_km=300.0)
        now = LD.started_ts('2026-11-04T17:44:00')
        out = LD.build(self.lv(), drv, [[1, 44.4, 26.1, 40, 10, 60, 80]], now, 0.14, 1.2)
        self.assertEqual((out['active'], out['min'], out['km'], out['kwh'], out['wh_km'], out['cost'], out['drive_id']), (True, 44, 12.0, 1.4, 117, 1.68, 9))
        out = LD.build(self.lv(), None, [], now, 0.14, None)                                # cursa abia a inceput: inca nu e in baza
        self.assertEqual((out['active'], out['drive_id'], out['lat'], 'km' in out), (True, None, 44.40, False))
        out = LD.build(self.lv(ideal_battery_range_km=305.0), drv, [], now, 0.14, 1.2)       # autonomia a crescut (recuperare): niciodata energie negativa
        self.assertEqual(out['kwh'], 0.0)


class RealCostWarmTests(Isolated):
    def test_warm_computes_the_real_cost_of_every_home_charge_once_and_only_with_home_assistant(self):
        from features import drivecost as DC
        calls = []
        keep = (S.ha_ok, S.q, S._charges_rows, S.real_cost)
        try:
            S.ha_ok = lambda: True
            S.HA['grid'] = 'sensor.grid'
            S.q = lambda sql, args=(): [{'id': 1}, {'id': 2}]
            S._charges_rows = lambda car, n, off: [dict(id=car * 10 + i) for i in range(2)]
            S.real_cost = lambda row, allow_fetch=True: (calls.append((row['id'], allow_fetch)) or ((None, False) if row['id'] == 11 else (1.0, True)))
            self.assertEqual(DC.warm(S, pause=0), 3)                                          # 4 incarcari, una deja in memorie / necalculabila
            self.assertTrue(all(f for _, f in calls))                                          # cu interogare reala in HA
            S.HA['grid'] = ''
            calls.clear()
            self.assertEqual(DC.warm(S, pause=0), 0)                                          # fara senzor de retea: nimic
            self.assertEqual(calls, [])
        finally:
            S.ha_ok, S.q, S._charges_rows, S.real_cost = keep


class EnergySourceTests(Isolated):
    def minute(self, t, pv=0.0, grid=0.0, batt=0.0, soc=None):
        return (t, pv, grid, batt, soc)

    def test_the_grid_share_follows_the_sources_that_feed_the_house(self):
        from features import energysrc as ES
        t = 1_800_000_000
        out, g, _ = ES.advance(0.0, 50.0, 30.0, [self.minute(t, pv=0, grid=3000, batt=0),                      # noapte, doar retea
                                                  self.minute(t + 60, pv=5000, grid=0, batt=-2000),               # zi, doar soare, bateria se incarca
                                                  self.minute(t + 120, pv=1000, grid=1000, batt=0),                # jumatate-jumatate
                                                  self.minute(t + 180, pv=0, grid=0, batt=0)])                    # nimic: minut necalculat
        self.assertEqual([round(x[1], 2) if x[1] is not None else None for x in out], [1.0, 0.0, 0.5, None])
        self.assertEqual(g, 0.0)                                                                                 # bateria s-a incarcat doar din soare

    def test_a_battery_charged_from_the_grid_carries_that_origin_into_later_use(self):
        from features import energysrc as ES
        t, rows, soc = 1_800_000_000, [], 20.0
        for i in range(120):                                                                                      # 2 h incarcare din retea, 3 kW in baterie (cap 30 kWh)
            soc += 3.0 / 60 / 30 * 100
            rows.append(self.minute(t + i * 60, pv=0, grid=3500, batt=-3000, soc=soc))
        out, g, soc = ES.advance(0.0, 20.0, 30.0, rows)
        self.assertTrue(all(abs(x[1] - 1.0) < 1e-9 for x in out))
        self.assertGreater(g, 0.45)
        self.assertLess(g, 0.65)                                                                                  # 6 kWh din retea in 12 kWh = ~50%
        night = [self.minute(t + 7200 + i * 60, pv=0, grid=0, batt=2000, soc=soc) for i in range(3)]             # noaptea, doar bateria alimenteaza casa
        out2, g2, _ = ES.advance(g, soc, 30.0, night)
        self.assertAlmostEqual(out2[0][1], g, places=6)                                                           # curentul din baterie costa cat e g din retea
        self.assertAlmostEqual(out2[0][2], g, places=6)
        self.assertEqual(g2, g)                                                                                    # descarcarea nu schimba g
        day = [self.minute(t + 14400 + i * 60, pv=6000, grid=0, batt=-3000, soc=soc + i) for i in range(120)]      # a doua zi bateria se incarca din soare: g scade
        _, g3, _ = ES.advance(g2, soc, 30.0, day)
        self.assertLess(g3, g2 * 0.8)

    def test_a_sign_flipped_battery_sensor_is_handled(self):
        from features import energysrc as ES
        out, g, _ = ES.advance(0.0, 50.0, 30.0, [self.minute(1_800_000_000, pv=0, grid=3500, batt=3000, soc=50)], charge_sign=1)
        self.assertGreater(g, 0.0)

    def test_resample_averages_each_minute_by_time_held(self):
        from features import energysrc as ES
        t0 = 1_800_000_000
        r = ES.resample([(t0 - 30, 100.0), (t0 + 30, 300.0), (t0 + 150, 50.0)], t0, 3)
        self.assertEqual([round(x) for x in r], [200, 300, 175])                                                   # 30 s la 100 + 30 s la 300; 300; 30 s la 300 + 30 s la 50
        self.assertEqual(ES.resample([], t0, 2), [None, None])
        self.assertEqual(ES.resample([(t0 + 90, 5.0)], t0, 2), [None, 5.0])                                         # inainte de primul punct nu stim nimic

    def test_a_charge_share_is_weighted_by_the_charger_power_and_needs_enough_minutes(self):
        from features import energysrc as ES
        t = 1_800_000_000
        rows = [(t + i * 60, 1.0 if i < 5 else 0.0, 0.0) for i in range(10)]                                       # primele 5 min din retea, urmatoarele din soare
        sh = ES.weighted_share(rows, [(t - 5, 4.0), (t + 300, 1.0)], 10)                                           # 4 kW prima jumatate, 1 kW a doua
        self.assertAlmostEqual(sh['phi'], 0.8, places=3)
        self.assertAlmostEqual(ES.weighted_share(rows, None, 10)['phi'], 0.5, places=3)
        self.assertIsNone(ES.weighted_share(rows[:6], None, 10))                                                  # doar 60% din minute
        self.assertIsNone(ES.weighted_share([], None, 1))

    def test_real_cost_prefers_the_ledger_and_falls_back_to_the_grid_import(self):
        keep = (S.ENERGYSRC, S.ha_history)
        S.RC_CACHE.clear()
        S.CFG['price_grid'] = '1.0'
        S.HA['grid'] = 'sensor.x_grid_import_power'
        row = dict(id=77, name='Acasa', dc=False, power_max=7, tariff=1.1, start_date='2026-11-08T04:00:00', end_date='2026-11-08T08:00:00', charge_energy_used=10.0)
        try:
            S.ENERGYSRC = type('E', (), {'for_charge': lambda self, cid, a, b: dict(phi=0.4, phi_batt=0.1)})()
            S.ha_history = lambda *a, **k: self.fail('nu trebuie sa intrebe HA cand registrul are minutele')
            self.assertEqual(S.real_cost(row, True), (4.0, True))                                                 # 40% din 10 kWh x 1,0
            self.assertEqual(S.real_cost(row, False), (4.0, False))                                               # apoi din memorie
            S.RC_CACHE.clear()
            S.ENERGYSRC = type('E', (), {'for_charge': lambda self, cid, a, b: None})()                           # fara minute: calculul vechi
            S.ha_history = lambda eid, a, b: [(a.replace(tzinfo=S.dt.timezone.utc).timestamp(), 2000.0)]            # 2 kW constant
            c, fetched = S.real_cost(row, True)
            self.assertTrue(fetched)
            self.assertAlmostEqual(c, 8.0, places=1)                                                               # 4 h x 2 kW = 8 kWh x 1,0
        finally:
            S.ENERGYSRC, S.ha_history = keep
            S.RC_CACHE.clear()


class IdleUseTests(Isolated):
    EFF = 0.125                                                    # kWh pe km de autonomie ideala (8 km = 1 kWh)

    def run_an(self, samples, busy=(), sentry=(), **k):
        from features import idleuse as IU
        return IU.analyze(samples, list(busy), list(sentry), self.EFF, **k)

    def test_a_long_gap_is_sleep_and_a_climate_run_is_split_from_the_awake_baseline(self):
        t = 1_800_000_000.0
        drive = (t - 600, t, 300.0, 296.0)                                              # cursa se termina la t, autonomia 296
        # 8 min cu clima pornita (0,5 km pe 5 min = 0,0625 kWh), apoi 4 puncte treaza fara clima (0,1 km pe 5 min), apoi somn de 6 h (-4 km)
        s, r, ts = [], 296.0, t + 300
        for i in range(2):
            r -= 0.5
            s.append((ts, r, True, False))
            ts += 300
        for i in range(4):
            r -= 0.1
            s.append((ts, r, False, False))
            ts += 300
        t_next = ts - 300 + 6 * 3600                                                       # ultimul punct e la ts - 300: de acolo, exact 6 h de somn
        out = self.run_an(s, [drive, (t_next, t_next + 600, r - 4.0, r - 8.0)])
        c = out['cats']
        self.assertAlmostEqual(c['sleep']['kwh'], 4.0 * self.EFF, places=2)
        self.assertAlmostEqual(c['sleep']['hours'], 6.0, places=1)
        self.assertGreater(c['climate']['kwh'], 0.08)                                    # primul segment (drive end -> clima) + al doilea
        self.assertAlmostEqual(c['awake']['kwh'] + c['climate']['kwh'] + c['sleep']['kwh'], out['kwh'], places=6)
        self.assertEqual((c['heater']['kwh'], c['sentry']['kwh']), (0.0, 0.0))

    def test_sentry_takes_the_awake_time_it_covers(self):
        t = 1_800_000_000.0
        s = [(t + i * 300, 300.0 - i * 0.4, False, False) for i in range(7)]            # 30 min treaza, 0,4 km pe 5 min
        out = self.run_an(s, [], [[t, t + 900]])                                         # Sentry pe primele 15 min
        c = out['cats']
        self.assertAlmostEqual(c['sentry']['hours'], 0.25, places=2)
        self.assertAlmostEqual(c['awake']['hours'], 0.25, places=2)
        self.assertAlmostEqual(c['sentry']['kwh'], c['awake']['kwh'], places=3)

    def test_a_half_climate_segment_splits_in_two_and_both_flags_share_the_energy(self):
        t = 1_800_000_000.0
        out = self.run_an([(t, 300.0, True, False), (t + 300, 299.0, False, False)])       # clima pe jumatate din segment
        c = out['cats']
        self.assertAlmostEqual(c['climate']['kwh'], 0.5 * 0.125, places=4)
        self.assertAlmostEqual(c['awake']['kwh'], 0.5 * 0.125, places=4)
        out = self.run_an([(t, 300.0, True, True), (t + 300, 299.0, True, True)])           # climă și baterie împreună: egal
        self.assertAlmostEqual(out['cats']['both']['kwh'], 0.125, places=6)                  # nu se imparte intre ele
        self.assertEqual((out['cats']['climate']['kwh'], out['cats']['heater']['kwh']), (0.0, 0.0))
        out = self.run_an([(t, 300.0, True, True), (t + 300, 299.0, True, False)])           # jumatate din segment ambele, jumatate doar clima
        self.assertAlmostEqual(out['cats']['both']['kwh'], 0.0625, places=4)
        self.assertAlmostEqual(out['cats']['climate']['kwh'], 0.0625, places=4)

    def test_charging_positions_are_ignored_even_for_an_open_charge(self):
        t = 1_800_000_000.0
        charge = (t, t + 3600, 200.0, 260.0)
        s = [(t + 600 + i * 300, 210.0 + i, False, False) for i in range(5)]               # autonomia creste: sunt pozitii din timpul incarcarii
        out = self.run_an(s, [charge, (t + 7200, None, 260.0, None)])
        self.assertEqual(out['kwh'], 0.0)                                                    # nicio energie negativa si nimic din interiorul incarcarii
        open_ = self.run_an([(t + 7200 + i * 300, 261.0 + i, False, False) for i in range(3)], [(t + 7000, None, 260.0, None)])
        self.assertEqual(open_['kwh'], 0.0)                                                  # incarcare in curs: pozitiile ei nu intra

    def test_a_stale_open_charge_stops_at_the_next_activity_and_a_sample_at_its_very_start_is_not_parked(self):
        t = 1_800_000_000.0
        stale = (t + 100, None, 265.0, None)                                                # TeslaMate nu a inchis-o niciodata
        nxt = (t + 3 * 3600, t + 4 * 3600, 330.0, 390.0)                                    # urmatoarea incarcare, reala
        s = [(t, 265.9, False, False), (t + 99.2, 265.9, False, False)]                     # al doilea e scris in aceeasi secunda cu startul incarcarii
        out = self.run_an(s + [(t + 4 * 3600 + 300, 390.0, False, False), (t + 4 * 3600 + 600, 389.9, False, False)], [stale, nxt])
        self.assertEqual(out['skipped_n'], 0)
        self.assertGreaterEqual(out['kwh'], 0.0)
        self.assertAlmostEqual(out['kwh'], (0.9 + 0.1) * 0.125, places=4)                   # dinaintea incarcarii (0,9 km) + de dupa cea reala (0,1 km); peste cea neinchisa nu se numara
        late = [(t + 100 + 25 * 3600, 330.0, False, False), (t + 100 + 25 * 3600 + 300, 329.5, False, False)]
        self.assertAlmostEqual(self.run_an(late, [(t + 100, None, 265.0, None)])['kwh'], 0.5 * self.EFF, places=4)      # o incarcare nu tine peste 24 h
        self.assertEqual(self.run_an([(t + 3600, 330.0, False, False), (t + 3900, 329.5, False, False)], [(t + 100, None, 265.0, None)])['kwh'], 0.0)    # in primele 24 h pozitiile ei nu intra

    def test_preheating_at_the_charger_is_counted_with_the_grid_energy(self):
        t = 1_800_000_000.0
        # TeslaMate: "incarcare" de 16 min fara energie adaugata; bateria a scazut cu 10,8 km (1,35 kWh), din retea au venit 0,87 kWh, clima era pornita
        plug = [(t, t + 940, 390.85, 380.05, 0.87)]
        s = [(t, 390.85, True, False), (t + 940, 380.05, True, False)]
        out = self.run_an(s, [], plug=plug)
        self.assertAlmostEqual(out['cats']['climate']['kwh'], 10.8 * 0.125 + 0.87, places=3)
        self.assertEqual(out['skipped_n'], 0)
        out = self.run_an([], [], plug=plug)                                                 # fara pozitii: capetele vin din proces, energia ramane
        self.assertAlmostEqual(out['kwh'], 10.8 * 0.125 + 0.87, places=3)
        self.assertAlmostEqual(out['cats']['awake']['kwh'], out['kwh'], places=6)           # steagurile clima nu se stiu: treaza

    def test_the_wall_energy_of_a_preheat_is_priced_by_its_source_and_the_battery_part_by_the_battery_price(self):
        from features import idleuse as IU
        t = 1_800_000_000.0
        plug = [(t, t + 940, 390.85, 380.05, 0.87)]                                          # 1,35 kWh din baterie + 0,87 kWh din priza
        s = [(t, 390.85, True, False), (t + 940, 380.05, True, False)]
        res = IU.analyze(s, [], [], self.EFF, plug=plug, phi=lambda a, b: 0.5)                # jumatate din priza = retea, jumatate solar / bateria casei
        sm = IU.summarize(res, price=1.0, grid_price=2.0)
        c = {x['key']: x for x in sm['cats']}['climate']
        self.assertAlmostEqual(c['kwh'], 10.8 * 0.125 + 0.87, places=3)
        self.assertEqual(c['wall_kwh'], 0.87)
        self.assertEqual(c['wall_grid_kwh'], 0.43)
        self.assertAlmostEqual(c['cost'], 10.8 * 0.125 * 1.0 + 0.435 * 2.0, places=2)         # 1,35 x 1,0 + 0,435 x 2,0
        self.assertAlmostEqual(sm['cost'], c['cost'], places=2)
        self.assertEqual(sm['grid_price'], 2.0)
        res = IU.analyze(s, [], [], self.EFF, plug=plug)                                      # fara registru: totul la pretul energiei din baterie, ca inainte
        c = {x['key']: x for x in IU.summarize(res, price=1.0, grid_price=2.0)['cats']}['climate']
        self.assertEqual((c['wall_kwh'], c['cost']), (None, round(c['kwh'], 2)))
        res = IU.analyze(s, [], [], self.EFF, plug=plug, phi=lambda a, b: 0.5)
        self.assertEqual({x['key']: x for x in IU.summarize(res, price=1.0)['cats']}['climate']['wall_kwh'], None)     # fara pret al retelei nu se rafineaza

    def test_an_impossible_jump_is_skipped_and_counted(self):
        t = 1_800_000_000.0
        out = self.run_an([(t, 300.0, False, False), (t + 300, 250.0, False, False), (t + 600, 249.9, False, False)])     # 50 km pe 5 min = 75 kW
        self.assertEqual(out['skipped_n'], 1)
        self.assertAlmostEqual(out['skipped_kwh'], 50 * 0.125, places=3)
        self.assertAlmostEqual(out['kwh'], 0.1 * 0.125, places=4)

    def test_a_segment_is_cut_at_local_midnight_and_only_segments_in_range_are_counted(self):
        day = 1_800_000_000 // 86400 * 86400
        a, b = day + 23 * 3600, day + 23 * 3600 + 3 * 3600                                  # 23:00 -> 02:00 (o noapte), 3 km
        out = self.run_an([(a, 300.0, False, False), (b, 297.0, False, False)])
        days = sorted(out['by_day'])
        self.assertEqual(len(days), 2)
        self.assertAlmostEqual(out['by_day'][days[0]]['sleep'], 3 * 0.125 / 3, places=4)    # o ora din trei
        self.assertAlmostEqual(out['by_day'][days[1]]['sleep'], 3 * 0.125 * 2 / 3, places=4)
        self.assertEqual(self.run_an([(a, 300.0, False, False), (b, 297.0, False, False)], lo=a + 1)['kwh'], 0.0)       # segmentul incepe inainte de perioada

    def test_summary_gives_cost_extra_over_sleep_and_a_monthly_projection(self):
        from features import idleuse as IU
        t = 1_800_000_000.0
        s, r = [], 300.0
        for i in range(0, 12 * 12):                                                          # 12 h treaza cu 0,2 kW (0,4 km pe 5 min nu: 0,2 kW = 0,0167 kWh = 0,133 km)
            s.append((t + i * 300, r, False, False))
            r -= 0.1333
        out = IU.analyze(s + [(t + 144 * 300 + 48 * 3600, r - 2.0, False, False)], [], [[t, t + 12 * 3600]], self.EFF)
        sm = IU.summarize(out, price=1.0, driving_kwh=40.0)
        by = {c['key']: c for c in sm['cats']}
        self.assertGreater(by['sentry']['kwh'], 1.5)
        self.assertAlmostEqual(by['sentry']['cost'], by['sentry']['kwh'], places=2)         # pret 1,0
        self.assertGreater(by['sleep']['hours'], 40)
        self.assertLess(by['sentry']['extra_kwh'], by['sentry']['kwh'])                      # peste somn = mai putin decat tot
        self.assertIsNone(by['sleep']['extra_kwh'])
        self.assertEqual(sm['idle_share'], round(sm['kwh'] / (sm['kwh'] + 40.0) * 100))
        self.assertGreater(by['sentry']['per30_kwh'], by['sentry']['kwh'])                   # perioada < 30 zile


if __name__ == '__main__':
    unittest.main()


class UsageStatsTests(Isolated):
    NOW = dt.datetime(2026, 11, 13, 12, 0, 0)

    def rows(self):
        def r(i, days_ago, km, kwh, temp=10.0, minutes=30):
            when = self.NOW - dt.timedelta(days=days_ago)
            return dict(id=i, start_date=when.isoformat(), distance=km, kwh=kwh, duration_min=minutes, outside_temp_avg=temp, start_name='A', end_name='B')
        return [r(1, 1, 10.0, 1.5, 12), r(2, 3, 20.0, 3.0, 2), r(3, 10, 50.0, 8.0, 25, 40), r(4, 20, 10.0, 2.0, 5),
                r(5, 2, 0.4, 0.2), r(6, 4, 15.0, None), r(7, 5, 12.0, -1.0)]            # 5 prea scurta, 6 fara energie, 7 energie negativa

    def test_days_window_and_invalid_drives_are_left_out(self):
        from features import usage as US
        o = US.summarize(self.rows(), 'days', 7, self.NOW, eff=0.15)
        self.assertEqual((o['drives'], o['used_drives'], o['skipped']), (5, 2, 3))           # in 7 zile: cursele 1,2,5,6,7; doar 1 si 2 sunt valide
        self.assertEqual((o['km'], o['kwh'], o['wh_km']), (30.0, 4.5, 150))                  # 4,5 kWh / 30 km
        self.assertEqual((o['kwh_100'], o['rated_wh_km'], o['vs_rated_pct']), (15.0, 150, 0))
        self.assertEqual(o['prev']['km'], 50.0)                                              # 7-14 zile in urma: cursa 3 (160 Wh/km)
        self.assertEqual((o['prev']['wh_km'], o['prev']['delta_pct']), (160, -6))

    def test_km_window_takes_whole_drives_from_the_newest(self):
        from features import usage as US
        o = US.summarize(self.rows(), 'km', 25, self.NOW, eff=None)
        # cele mai noi curse (inclusiv cele invalide, care au distanta): 1 (10), 5 (0,4), 2 (20) -> trece de 25 km; apoi 6 (15), 7 (12)
        self.assertEqual(o['drives'], 3)
        self.assertEqual(o['km'], 30.0)
        self.assertIsNone(o['rated_wh_km'])

    def test_groups_by_temperature_and_speed(self):
        from features import usage as US
        o = US.summarize(self.rows(), 'days', 30, self.NOW, eff=0.15)
        t = {(b['lo'], b['hi']): b for b in o['by_temp']}
        self.assertEqual((t[(0, 10)]['n'], t[(0, 10)]['wh_km'], t[(10, 20)]['n'], t[(20, 30)]['wh_km']), (2, 167, 1, 160))      # 2 C si 5 C intra in 0-10 (curse 2 si 4): 5 kWh / 30 km
        s = {(b['lo'], b['hi']): b for b in o['by_speed']}
        self.assertEqual((s[(0, 30)]['n'], s[(30, 50)]['n'], s[(50, 80)]['n']), (2, 1, 1))     # 20 km/h (cursele 1 si 4), 40 km/h (cursa 2), 75 km/h (cursa 3)
        self.assertTrue(o['best'] and o['best'][0]['wh_km'] <= o['best'][-1]['wh_km'])

    def test_trend_by_day_then_by_week_and_costs(self):
        from features import usage as US
        short = US.summarize(self.rows(), 'days', 10, self.NOW, eff=0.15, costs={1: (3.0,), 2: (6.0,)})
        self.assertEqual([t['day'] for t in short['trend']], ['2026-11-03', '2026-11-10', '2026-11-12'][-len(short['trend']):])
        self.assertEqual((short['cost'], short['cost_100'], short['price_kwh']), (9.0, 30.0, 2.0))     # 9 lei / 4,5 kWh = 2 lei/kWh; 9 lei / 30 km
        long = US.summarize(self.rows(), 'days', 90, self.NOW, eff=0.15)
        self.assertTrue(all(dt.date.fromisoformat(t['day']).weekday() == 0 for t in long['trend']) or long['span_days'] <= 45)

    def test_empty_window(self):
        from features import usage as US
        o = US.summarize([], 'days', 7, self.NOW)
        self.assertTrue(o['empty_window'])
        self.assertEqual(o['used_drives'], 0)

    def test_parked_consumption_is_added_to_the_totals_and_the_cost(self):
        from features import usage as US
        o = US.summarize(self.rows(), 'days', 7, self.NOW, eff=0.15, costs={1: (3.0,), 2: (6.0,)})          # 30 km, 4,5 kWh, 9 lei
        idle = dict(kwh=1.5, cost=3.0, hours=40.0, price=2.0, skipped_kwh=0.0,
                    cats=[dict(key='climate', kwh=1.0, cost=2.0, hours=2.0, pct=67), dict(key='sleep', kwh=0.5, cost=1.0, hours=38.0, pct=33), dict(key='sentry', kwh=0.0, cost=0.0, hours=0.0, pct=0)])
        US.add_idle(o, idle)
        self.assertEqual((o['all_kwh'], o['all_wh_km'], o['idle_pct']), (6.0, 200, 25))               # 6 kWh / 30 km; 1,5 din 6 = 25 %
        self.assertEqual((o['all_cost'], o['all_cost_100']), (12.0, 40.0))                           # 9 + 3 lei; 12 lei / 30 km
        self.assertEqual([c['key'] for c in o['idle']['cats']], ['climate', 'sleep'])                # categoria fara energie nu apare
        self.assertEqual((o['wh_km'], o['cost']), (150, 9.0))                                        # cifrele de condus raman neschimbate

    def test_parked_consumption_without_prices_gives_energy_but_no_money(self):
        from features import usage as US
        o = US.summarize(self.rows(), 'days', 7, self.NOW, eff=0.15)                                 # nicio incarcare cu pret
        US.add_idle(o, dict(kwh=3.0, cost=None, hours=10.0, price=None, cats=[dict(key='awake', kwh=3.0, cost=None, hours=10.0, pct=100)]))
        self.assertEqual((o['all_kwh'], o['all_wh_km'], o['idle_pct']), (7.5, 250, 40))
        self.assertNotIn('all_cost', o)
        self.assertIsNone(o['idle']['cost'])

    def test_no_idle_data_leaves_the_stats_untouched(self):
        from features import usage as US
        o = US.summarize(self.rows(), 'days', 7, self.NOW, eff=0.15)
        before = dict(o)
        US.add_idle(o, None)
        self.assertEqual(o, before)
        US.add_idle(dict(km=0), dict(kwh=1.0, cats=[]))                                              # fara kilometri nu se imparte la zero
