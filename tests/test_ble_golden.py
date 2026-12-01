"""Cum se traduce fiecare comanda a masinii in apelul catre Home Assistant (ESP32 BLE): inghetat in tests/ble_plan_golden.json. Orice mutare de cod din jurul lui `ble_plan` trebuie sa lase tabelul neschimbat.
Regenerare constienta: UPDATE_MANIFEST=1 python -m unittest tests.test_ble_golden"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DATA_DIR', tempfile.mkdtemp(prefix='tesla-ui-ble-'))
os.environ.setdefault('DEMO_ONLY', '1')
sys.path.insert(0, ROOT)
import server as S  # noqa: E402

GOLD = os.path.join(ROOT, 'tests', 'ble_plan_golden.json')
CASES = [('lock', None), ('unlock', None), ('climate_on', None), ('climate_off', None), ('charge_start', None), ('charge_stop', None), ('sentry_on', None), ('sentry_off', None),
         ('flash', None), ('honk', None), ('wake', None), ('frunk', None), ('trunk', None), ('port_open', None), ('port_close', None),
         ('charge_limit', 80), ('charge_limit', 20), ('charge_limit', 150), ('charge_limit', '77'), ('charging_amps', {'amps': 16}), ('charging_amps', {'amps': 0}), ('charging_amps', {'amps': 99}),
         ('set_temps', {'driver': 22}), ('set_temps', {'driver': 5}), ('set_temps', {'driver': 40}), ('set_temps', {}),
         ('steering_heater', {'on': True}), ('steering_heater', {'on': False}), ('defrost', {'on': True}), ('defrost', {}),
         ('cop', {'on': True}), ('cop', {'on': False}), ('cop', {'on': True, 'fan': True}), ('cop_temp', {'level': 0}), ('cop_temp', {'level': 1}), ('cop_temp', {'level': 2}), ('cop_temp', {'level': 77}),
         ('seat_heater', {'seat': 0, 'level': 2}), ('seat_heater', {'seat': 1, 'level': 3}), ('seat_heater', {'seat': 1, 'level': 9}), ('seat_heater', {'seat': 2, 'level': 1}), ('nu_exista', None)]


def table():
    S.HA['prefix'] = 'tesla_ble'
    return {'%s %s' % (n, json.dumps(a, sort_keys=True)): S.ble_plan(n, a) for n, a in CASES}


class BleGolden(unittest.TestCase):
    def test_every_command_translates_as_before(self):
        now = json.loads(json.dumps(table()))
        if os.environ.get('UPDATE_MANIFEST'):
            with open(GOLD, 'w', encoding='utf-8') as f:
                json.dump(now, f, indent=0, ensure_ascii=False, sort_keys=True)
                f.write('\n')
        with open(GOLD, encoding='utf-8') as f:
            self.assertEqual(now, json.load(f))


if __name__ == '__main__':
    unittest.main()
