"""Home Assistant (stari, istorie, energie solara) si comenzile locale prin ESP32 BLE. Mutat din server.py (E1); numele din server se citesc prin S la fiecare apel."""
import datetime as dt
import os
import re
import time
import urllib.parse
from core.logutil import log

S = None


HA = dict(url=os.environ.get('HA_URL', '').rstrip('/'), token=os.environ.get('HA_TOKEN', ''), prefix=os.environ.get('HA_BLE_PREFIX', 'tesla_ble'),
          ble=os.environ.get('BLE_FIRST', '1') == '1', grid=os.environ.get('HA_GRID_IMPORT', ''), pv=os.environ.get('HA_PV_POWER', ''))


def ha_ok():
    return bool(S.HA['url'] and S.HA['token'])


def ha_req(method, path, data=None, timeout=12):
    return S.http(S.HA['url'] + path, data, headers={'Authorization': 'Bearer ' + S.HA['token']}, method=method, timeout=timeout)


def ha_state(eid):
    try:
        c, r = S.ha_req('GET', '/api/states/' + eid, timeout=6)
        return r if c == 200 else None
    except Exception:
        return None


def ble_plan(name, arg):
    """comanda -> (domeniu, serviciu, date) pentru entitatile esphome-tesla-ble din HA; None = nu exista cale BLE (se foloseste Fleet API)."""
    p, a = S.HA['prefix'], (arg if isinstance(arg, dict) else {})
    E = lambda d, x: {'entity_id': '%s.%s_%s' % (d, p, x)}
    if name == 'lock':
        return 'lock', 'lock', E('lock', 'doors')
    if name == 'unlock':
        return 'lock', 'unlock', E('lock', 'doors')
    if name in ('climate_on', 'climate_off'):
        return 'climate', 'set_hvac_mode', dict(E('climate', 'climate'), hvac_mode='heat_cool' if name == 'climate_on' else 'off')
    if name in ('charge_start', 'charge_stop'):
        return 'switch', 'turn_on' if name == 'charge_start' else 'turn_off', E('switch', 'charger')
    if name in ('sentry_on', 'sentry_off'):
        return 'switch', 'turn_on' if name == 'sentry_on' else 'turn_off', E('switch', 'sentry_mode')
    if name in ('flash', 'honk', 'wake'):
        return 'button', 'press', E('button', {'flash': 'flash_lights', 'honk': 'sound_horn', 'wake': 'wake_up'}[name])
    if name in ('frunk', 'trunk'):
        return 'cover', 'open_cover', E('cover', name)
    if name in ('port_open', 'port_close'):
        return 'cover', 'open_cover' if name == 'port_open' else 'close_cover', E('cover', 'charge_port_door')
    if name == 'charge_limit':
        return 'number', 'set_value', dict(E('number', 'charging_limit'), value=int(max(50, min(100, float(arg)))))
    if name == 'charging_amps':
        return 'number', 'set_value', dict(E('number', 'charging_amps'), value=int(max(1, min(48, float(a.get('amps', 0))))))
    if name == 'set_temps':
        return 'climate', 'set_temperature', dict(E('climate', 'climate'), temperature=S._num(a, 'driver', 15, 28, 21))
    if name == 'steering_heater':
        return 'switch', 'turn_on' if a.get('on') else 'turn_off', E('switch', 'heated_steering')
    if name == 'defrost':
        return 'climate', 'set_preset_mode', dict(E('climate', 'climate'), preset_mode='Defrost' if a.get('on') else 'Normal')
    if name == 'cop':
        return 'select', 'select_option', dict(E('select', 'cabin_overheat_protection'), option='Off' if not a.get('on') else ('Fan only' if a.get('fan_only') else 'On'))
    if name == 'cop_temp':
        return 'select', 'select_option', dict(E('select', 'cabin_overheat_temperature'), option=['Low', 'Medium', 'High'][int(S._num(a, 'level', 0, 2, 2))])
    if name == 'seat_heater' and int(a.get('seat', -1)) in (0, 1):
        return 'select', 'select_option', dict(E('select', 'front_left_seat_climate' if int(a['seat']) == 0 else 'front_right_seat_climate'),
                                                option=['Off', 'Low heat', 'Medium heat', 'High heat'][int(S._num(a, 'level', 0, 3, 0))])
    return None


TOGGLES = ('trunk', 'frunk')       # comenzi care inverseaza starea: la un timeout nu le repetam automat pe alta cale


def ble_run(name, arg):
    """Incearca comanda local prin ESP32 BLE (prin HA). None => foloseste Fleet API. Dict => rezultat (ok/eroare) pe calea BLE."""
    if not (S.ha_ok() and S.HA['ble']):
        return None
    plan = S.ble_plan(name, arg)
    if not plan:
        return None
    st = S.ha_state('binary_sensor.%s_status' % S.HA['prefix'])
    if not st or st.get('state') != 'on':
        if S._once('ble-off', 600):
            log('ble: ESP32 indisponibil sau Home Assistant nu raspunde -> comenzile merg pe Fleet API (pot trezi masina)', flush=True)
        return None
    last = lambda: (S.ha_state('sensor.%s_last_command' % S.HA['prefix']) or {}).get('state')
    before = last()
    try:
        c, r = S.ha_req('POST', '/api/services/%s/%s' % plan[:2], plan[2])
    except Exception as e:  # noqa
        log('ble: apelul catre HA a esuat (%s): %s' % (name, e), flush=True)
        if name in TOGGLES:
            return dict(ok=False, via='ble', code=0, reason='Home Assistant nu a răspuns la timp — comanda poate fi totuși executată. Verifică starea înainte s-o repeți.')
        return None
    if c >= 300:
        if S._once('ble-http', 300):
            log('ble: HA a raspuns %s la %s -> Fleet API' % (c, name), flush=True)
        return None
    for _ in range(9):
        time.sleep(.7)
        now = last()
        if now and now != before:
            if 'success' in now.lower():
                return dict(ok=True, via='ble', code=200, reason=now)
            return None                       # BLE a esuat -> incearca Fleet
    return dict(ok=True, via='ble', code=200, reason='trimis prin BLE (fără confirmare)')


def ha_history(eid, t0, t1):
    """Serie (timp UNIX, valoare) pentru un senzor numeric, din istoricul HA."""
    q_ = urllib.parse.urlencode(dict(filter_entity_id=eid, end_time=t1.isoformat() + '+00:00', minimal_response='1', no_attributes='1'))
    c, r = S.ha_req('GET', '/api/history/period/%s+00:00?%s' % (t0.isoformat(), q_), timeout=25)
    out = []
    if c == 200 and r and isinstance(r, list) and r[0]:
        for x in r[0]:
            try:
                out.append((dt.datetime.fromisoformat(x['last_changed'].replace('Z', '+00:00')).timestamp(), float(x['state'])))
            except (ValueError, KeyError, TypeError):
                pass
    return out


def _integral(series, t0, t1):
    """kWh dintr-o serie de puteri (W), functie constanta pe portiuni."""
    if not series:
        return 0.0
    pts = [(max(t, t0), max(v, 0.0)) for t, v in series]           # valorile negative (export) nu scad costul
    pts.append((t1, pts[-1][1]))
    e = 0.0
    for (ta, v), (tb, _) in zip(pts, pts[1:]):
        if tb > ta:
            e += v * (min(tb, t1) - ta) / 3600 / 1000
    return e


def charge_solar(cid):
    """Estimare: cat din energia unei incarcari a venit din retea (import invertor) vs. restul (solar/baterie casa)."""
    if not (S.ha_ok() and S.HA['grid']):
        return dict(available=False)
    cp = S.q(f"""select cp.start_date, cp.end_date, cp.charge_energy_used, cp.charge_energy_added, cp.cost, g.cost_per_unit as tariff, {S.NAME_A} as name,
        coalesce((select bool_or(fast_charger_present) from charges ch where ch.charging_process_id=cp.id), false) as dc,
        coalesce((select max(charger_power) from charges ch where ch.charging_process_id=cp.id), 0) as pmax
        from charging_processes cp left join geofences g on g.id=cp.geofence_id left join addresses a on a.id=cp.address_id where cp.id=%s""", (cid,))
    if not cp or not cp[0]['end_date']:
        return dict(available=False)
    cp = cp[0]
    if cp['dc'] or (cp['pmax'] or 0) > 25 or not re.search(r'acas|home', cp['name'] or '', re.I):
        return dict(available=False, reason='Estimarea se face doar pentru încărcări AC acasă.')
    t0, t1 = S._dtp(cp['start_date']), S._dtp(cp['end_date'])
    car_kwh = cp['charge_energy_used'] or cp['charge_energy_added'] or 0
    try:
        price = float(S.cget('price_grid', 'PRICE_GRID', '') or 0) or float(cp.get('tariff') or 0)
    except (TypeError, ValueError):
        price = float(cp.get('tariff') or 0)
    es = S.ENERGYSRC.for_charge(cid, t0.replace(tzinfo=dt.timezone.utc).timestamp(), t1.replace(tzinfo=dt.timezone.utc).timestamp()) if (S.ENERGYSRC and car_kwh) else None
    if es:
        grid = es['phi'] * car_kwh
        return dict(available=True, method='ledger', cost_tm=cp.get('cost'), price=price or None, cost_real=round(grid * price, 2) if price else None, car_kwh=round(car_kwh, 2),
                    grid_kwh=round(grid, 2), via_battery_kwh=round(es['phi_batt'] * car_kwh, 2), solar_share=round((1 - es['phi']) * 100), battery_grid_pct=round((es.get('g_end') or 0) * 100))
    gh = S.ha_history(S.HA['grid'], t0 - dt.timedelta(minutes=1), t1)
    if not gh:
        return dict(available=False, reason='Istoricul din Home Assistant nu e disponibil acum.')
    grid = S._integral(gh, t0.replace(tzinfo=dt.timezone.utc).timestamp(), t1.replace(tzinfo=dt.timezone.utc).timestamp())
    if car_kwh:
        grid = min(grid, car_kwh)                     # ca in real_cost: importul casei nu poate depasi energia luata de masina
    pv = S._integral(S.ha_history(S.HA['pv'], t0 - dt.timedelta(minutes=1), t1), t0.replace(tzinfo=dt.timezone.utc).timestamp(), t1.replace(tzinfo=dt.timezone.utc).timestamp()) if S.HA['pv'] else None
    share = max(0.0, min(1.0, 1 - grid / car_kwh)) if car_kwh else None
    try:
        price = float(S.cget('price_grid', 'PRICE_GRID', '') or 0) or float(cp.get('tariff') or 0)
    except (TypeError, ValueError):
        price = float(cp.get('tariff') or 0)
    return dict(available=True, cost_tm=cp.get('cost'), price=price or None, cost_real=round(grid * price, 2) if price else None, car_kwh=round(car_kwh, 2), grid_kwh=round(grid, 2), pv_kwh=round(pv, 2) if pv is not None else None, solar_share=round(share * 100) if share is not None else None)
