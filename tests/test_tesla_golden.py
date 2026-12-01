"""Comenzile Tesla (Faza E2): ce se trimite catre Fleet API pentru fiecare comanda, inghetat in tests/tesla_cmd_golden.json (build_cmd + apelul facut de run_command, fara retea).
Orice mutare de cod din jurul comenzilor trebuie sa lase tabelul neschimbat. Regenerare constienta: UPDATE_MANIFEST=1 python -m unittest tests.test_tesla_golden"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DATA_DIR', tempfile.mkdtemp(prefix='tesla-ui-tcmd-'))
os.environ.setdefault('DEMO_ONLY', '1')
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))
import server as S  # noqa: E402
from isolation import Isolated  # noqa: E402

GOLD = os.path.join(ROOT, 'tests', 'tesla_cmd_golden.json')
LV = dict(latitude=44.4, longitude=26.1, state='online')
SIMPLE = ['lock', 'unlock', 'climate_on', 'climate_off', 'charge_start', 'charge_stop', 'port_open', 'port_close', 'sentry_on', 'sentry_off', 'frunk', 'trunk', 'flash', 'honk',
          'vent', 'close_windows', 'valet_reset', 'guest_on', 'guest_off', 'homelink']
CASES = [(n, None) for n in SIMPLE] + [
    ('charge_limit', 80), ('charge_limit', 10), ('charge_limit', 101), ('charge_limit', 'x'), ('set_temps', {'driver': 21.5}), ('set_temps', {'driver': 21, 'passenger': 19}), ('set_temps', {'driver': 3}),
    ('set_temps', {}), ('seat_heater', {'seat': 0, 'level': 2}), ('seat_heater', {'seat': 4, 'level': 3}), ('seat_heater', {'seat': 3, 'level': 1}), ('seat_heater', {'seat': 1, 'level': 9}),
    ('steering_heater', {'on': True}), ('steering_heater', {}), ('defrost', {'on': True}), ('defrost', {}), ('cop', {'on': True, 'fan_only': True}), ('cop', {'on': False}),
    ('cop_temp', {'level': 1}), ('cop_temp', {'level': 5}), ('charging_amps', {'amps': 16}), ('charging_amps', {'amps': 0}), ('charging_amps', {'amps': 99}),
    ('sched_charging', {'enable': True, 'time': '23:30'}), ('sched_charging', {'enable': False, 'time': '00:00'}), ('sched_charging', {'enable': True, 'time': '25:00'}),
    ('sched_departure', {'enable': False}), ('sched_departure', {'enable': True, 'time': '07:30', 'precond': True, 'weekdays': True, 'offpeak': True, 'end_offpeak': '06:00'}),
    ('charge_schedule_add', {'days': 'ALL', 'start': '23:00', 'end': '06:00', 'end_on': True}), ('charge_schedule_add', {'days': 'WEEKDAYS', 'start': '01:00', 'id': 5, 'one_time': True}),
    ('charge_schedule_del', {'id': 7}), ('charge_schedule_del', {}), ('precond_add', {'days': 'WEEKEND', 'time': '07:45'}), ('precond_add', {'days': 'ALL', 'time': '07:00', 'id': 9}), ('precond_del', {'id': 3}),
    ('valet_on', {'pin': '1234'}), ('valet_off', {'pin': '1234'}), ('valet_on', {'pin': '12'}), ('speed_limit_set', {'mph': 65}), ('speed_limit_set', {'mph': 10}),
    ('speed_limit_on', {'pin': '4321'}), ('speed_limit_off', {'pin': '4321'}), ('speed_limit_clear', {'pin': '4321'}), ('speed_limit_on', {}), ('nu_exista', None)]


def build_table():
    out = {}
    for n, a in CASES:
        for lv_name, lv in (('cu_loc', LV), ('fara_loc', dict(state='online'))):
            key = '%s %s %s' % (n, json.dumps(a, sort_keys=True), lv_name)
            try:
                out[key] = list(S.build_cmd(n, a, lv))
            except Exception as e:  # noqa
                out[key] = 'EROARE %s' % type(e).__name__
    return out


def call_table():
    """Ce ajunge la vehicle_call (calea, payload-ul) cand run_command ruleaza comanda pe masina trezita, fara BLE."""
    S.ble_run = lambda name, arg=None: None
    S.vin_for = lambda car: 'VIN123'
    S.LIVE[1] = dict(LV)
    calls = []
    S.vehicle_call = lambda vin, path, data=None, method=None: calls.append((vin, path, data)) or (200, {'response': {'result': True}})
    out = {}
    for n, a in CASES:
        calls.clear()
        S.CMD_LAST.clear()
        try:
            r = S._run_command(1, n, a)
            out['%s %s' % (n, json.dumps(a, sort_keys=True))] = dict(result=r, calls=[list(c) for c in calls])
        except Exception as e:  # noqa
            out['%s %s' % (n, json.dumps(a, sort_keys=True))] = 'EROARE %s' % type(e).__name__
    return out


class TeslaGolden(Isolated):
    def test_payloads_unchanged(self):
        now = json.loads(json.dumps({'build_cmd': build_table(), 'vehicle_call': call_table()}))
        if os.environ.get('UPDATE_MANIFEST'):
            with open(GOLD, 'w', encoding='utf-8') as f:
                json.dump(now, f, indent=0, ensure_ascii=False, sort_keys=True)
                f.write('\n')
        with open(GOLD, encoding='utf-8') as f:
            gold = json.load(f)
        self.assertEqual(now['build_cmd'], gold['build_cmd'])
        self.assertEqual(now['vehicle_call'], gold['vehicle_call'])


if __name__ == '__main__':
    unittest.main()
