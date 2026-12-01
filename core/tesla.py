"""Tesla Fleet API: OAuth, token-uri, comenzi (CMDS/build_cmd/run_command), date vehicul. Mutat verbatim din server.py (E2); numele din server se citesc prin S la fiecare apel."""
import json
import os
import re
import secrets
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from core.files import FLOCK, jload, jsave
from core.logutil import log

S = None


FL = dict(cid=os.environ.get('FLEET_CLIENT_ID', ''), secret=os.environ.get('FLEET_CLIENT_SECRET', ''),
          domain=os.environ.get('FLEET_DOMAIN', ''), pin=os.environ.get('APP_PIN', ''),
          base=os.environ.get('FLEET_BASE', 'https://fleet-api.prd.eu.vn.cloud.tesla.com'),
          proxy=os.environ.get('FLEET_PROXY', 'https://proxy:4443'), cert=os.environ.get('FLEET_PROXY_CERT', '/fleet/tls-cert.pem'))
DATA_DIR = os.environ.get('DATA_DIR', '/data')          # ca in server.py (acolo e definit la fel, inaintea oricarui import)
TOKENS = DATA_DIR + '/tokens.json'
KEYPUB = '/fleet/public-key.pem'
SCOPES = 'openid offline_access vehicle_device_data vehicle_cmds vehicle_charging_cmds'
STATES = {}      # state -> expiry (OAuth CSRF)
TLOCK = threading.Lock()


def tok_load():
    return jload(TOKENS, {})


def tok_save(d):
    jsave(TOKENS, d)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Un redirect nu se urmeaza: antetul Authorization (token HA, updater) nu trebuie sa ajunga pe alt host."""
    def redirect_request(self, *a, **k):
        return None


def _OPENER(ctx=None):
    hs = [_NoRedirect()]
    if ctx is not None:
        hs.append(urllib.request.HTTPSHandler(context=ctx))
    return urllib.request.build_opener(*hs)


def http(url, data=None, headers=None, form=False, ctx=None, timeout=25, method=None):
    h = dict(headers or {})
    body = None
    if data is not None:
        if form:
            body = urllib.parse.urlencode(data).encode()
            h['Content-Type'] = 'application/x-www-form-urlencoded'
        else:
            body = json.dumps(data).encode()
            h['Content-Type'] = 'application/json'
    req = urllib.request.Request(url, data=body, headers=h, method=method or ('POST' if body is not None else 'GET'))
    try:
        with _OPENER(ctx).open(req, timeout=timeout) as r:
            raw = r.read()
            code = r.status
    except urllib.error.HTTPError as e:
        raw, code = e.read(), e.code
    try:
        return code, json.loads(raw or b'{}')
    except ValueError:
        return code, {'raw': raw[:300].decode('utf-8', 'replace')}


def proxy_ctx():
    c = ssl.create_default_context()
    try:
        c.load_verify_locations(S.FL['cert'])
    except Exception as e:  # noqa
        raise RuntimeError('Nu pot încărca certificatul proxy-ului de comenzi (%s): %s' % (S.FL['cert'], e))   # nu mai trimitem tokenul fara verificarea TLS
    return c


def fleet_status():
    t = tok_load()
    return dict(ble=bool(S.ha_ok() and S.HA['ble']), configured=bool(S.FL['cid'] and S.FL['secret'] and S.FL['domain']), key=os.path.isfile(S.KEYPUB), authorized=bool(t.get('refresh_token')),
                registered=bool(t.get('registered')), pin=bool(S.FL['pin']), domain=S.FL['domain'],
                ready=bool(S.FL['cid'] and S.FL['secret'] and S.FL['domain'] and t.get('refresh_token') and S.FL['pin']))


def access_token():
    with TLOCK:
        t = tok_load()
        if t.get('access_token') and t.get('exp', 0) > time.time() + 120:
            return t['access_token']
        if not t.get('refresh_token'):
            raise RuntimeError('Contul Tesla nu e autorizat (apasă "Conectează contul Tesla").')
        code, r = S.http('https://auth.tesla.com/oauth2/v3/token', dict(grant_type='refresh_token', client_id=S.FL['cid'], refresh_token=t['refresh_token']), form=True)
        if code != 200 or 'access_token' not in r:
            raise RuntimeError('Reînnoirea token-ului a eșuat (%s). Reautorizează contul.' % code)
        t.update(access_token=r['access_token'], exp=time.time() + int(r.get('expires_in', 28800)))
        if r.get('refresh_token'):
            t['refresh_token'] = r['refresh_token']
        tok_save(t)
        return t['access_token']


def login_url():
    st = secrets.token_urlsafe(18)
    now = time.time()
    for k in [k for k, v in STATES.items() if v < now]:
        STATES.pop(k, None)
    STATES[st] = now + 600
    q = dict(client_id=S.FL['cid'], locale='ro-RO', prompt='login', redirect_uri='https://%s/auth/callback' % S.FL['domain'], response_type='code', scope=SCOPES, state=st)
    return 'https://auth.tesla.com/oauth2/v3/authorize?' + urllib.parse.urlencode(q, quote_via=urllib.parse.quote)


def oauth_callback(code, state):
    if STATES.pop(state, 0) < time.time():
        return False, 'Sesiune de autorizare expirată sau invalidă. Reia de la "Conectează contul Tesla".'
    c, r = S.http('https://auth.tesla.com/oauth2/v3/token', dict(grant_type='authorization_code', client_id=S.FL['cid'], client_secret=S.FL['secret'], code=code,
                                                               audience=S.FL['base'], redirect_uri='https://%s/auth/callback' % S.FL['domain']), form=True)
    if c != 200 or 'refresh_token' not in r:
        return False, 'Tesla a refuzat schimbul de cod (%s).' % c
    with TLOCK:
        t = tok_load()
        t.update(access_token=r['access_token'], refresh_token=r['refresh_token'], exp=time.time() + int(r.get('expires_in', 28800)))
        tok_save(t)
    return True, 'Contul Tesla este conectat.'


def partner_register():
    c, r = S.http('https://auth.tesla.com/oauth2/v3/token', dict(grant_type='client_credentials', client_id=S.FL['cid'], client_secret=S.FL['secret'],
                                                               scope=SCOPES, audience=S.FL['base']), form=True)
    if c != 200 or 'access_token' not in r:
        return dict(ok=False, step='token', code=c, detail=r)
    c, r = S.http(S.FL['base'] + '/api/1/partner_accounts', dict(domain=S.FL['domain']), headers={'Authorization': 'Bearer ' + r['access_token']})
    if c in (200, 201):
        with TLOCK:
            t = tok_load()
            t['registered'] = True
            tok_save(t)
    return dict(ok=c in (200, 201), step='register', code=c, detail=r)


def vin_for(car):
    r = S.q('select vin from cars where id=%s', (car,))
    return r[0]['vin'] if r and r[0].get('vin') else None


CMDS = {  # nume -> (endpoint, payload)
    'lock': ('door_lock', {}), 'unlock': ('door_unlock', {}),
    'climate_on': ('auto_conditioning_start', {}), 'climate_off': ('auto_conditioning_stop', {}),
    'charge_start': ('charge_start', {}), 'charge_stop': ('charge_stop', {}),
    'port_open': ('charge_port_door_open', {}), 'port_close': ('charge_port_door_close', {}),
    'sentry_on': ('set_sentry_mode', {'on': True}), 'sentry_off': ('set_sentry_mode', {'on': False}),
    'frunk': ('actuate_trunk', {'which_trunk': 'front'}), 'trunk': ('actuate_trunk', {'which_trunk': 'rear'}),
    'flash': ('flash_lights', {}), 'honk': ('honk_horn', {}),
    'vent': ('window_control', {'command': 'vent'}), 'close_windows': ('window_control', {'command': 'close'}),
}


def vehicle_call(vin, path, data=None, method=None):
    for attempt in (0, 1):
        tk = S.access_token()
        c, r = S.http('%s/api/1/vehicles/%s/%s' % (S.FL['proxy'], vin, path), data, headers={'Authorization': 'Bearer ' + tk}, ctx=S.proxy_ctx(), timeout=40, method=method)
        if c == 401 and attempt == 0:                   # token revocat/invalid inainte de expirare: il reinnoim o data si reincercam
            with TLOCK:
                t = tok_load()
                t['exp'] = 0
                tok_save(t)
            continue
        return c, r


def _num(a, k, lo, hi, default=None):
    try:
        v = float(a[k] if k in a else default)
    except (TypeError, ValueError, KeyError):
        raise ValueError('valoare invalidă: %s' % k)
    return max(lo, min(hi, v))


def _min(a, k):
    return int(_num(a, k, 0, 1439, 0))


def _days(a):
    d = str(a.get('days') or 'ALL').upper()
    return d if d in ('ALL', 'WEEKDAYS') else ','.join(x for x in d.split(',') if x in ('SUN', 'MON', 'TUES', 'WED', 'THURS', 'FRI', 'SAT')) or 'ALL'


def _pin4(a):
    p = str(a.get('pin', ''))
    if not re.fullmatch(r'\d{4}', p):
        raise ValueError('PIN-ul mașinii: exact 4 cifre')
    return p


def build_cmd(name, arg, lv):
    """nume intern -> (endpoint Fleet, payload). Valideaza si limiteaza toate valorile primite de la client."""
    a = arg if isinstance(arg, dict) else {}
    loc = dict(lat=lv.get('latitude') or 0, lon=lv.get('longitude') or 0)
    if name in CMDS:
        ep, pl = CMDS[name]
        pl = dict(pl)
        if name in ('vent', 'close_windows'):
            pl.update(loc)
        return ep, pl
    if name == 'charge_limit':
        return 'set_charge_limit', {'percent': int(_num({'v': arg}, 'v', 50, 100))}
    if name == 'set_temps':
        t = _num(a, 'driver', 15, 28)
        return 'set_temps', {'driver_temp': t, 'passenger_temp': _num(a, 'passenger', 15, 28, t)}
    if name == 'seat_heater':
        seat = int(_num(a, 'seat', 0, 6))
        if seat not in (0, 1, 2, 4, 5):
            raise ValueError('scaun invalid')
        return 'remote_seat_heater_request', {'seat_position': seat, 'level': int(_num(a, 'level', 0, 3))}
    if name == 'steering_heater':
        return 'remote_steering_wheel_heater_request', {'on': bool(a.get('on'))}
    if name == 'defrost':
        return 'set_preconditioning_max', {'on': bool(a.get('on')), 'manual_override': True}
    if name == 'cop':
        return 'set_cabin_overheat_protection', {'on': bool(a.get('on')), 'fan_only': bool(a.get('fan_only'))}
    if name == 'cop_temp':
        return 'set_cop_temp', {'cop_temp': int(_num(a, 'level', 0, 2))}
    if name == 'charging_amps':
        return 'set_charging_amps', {'charging_amps': int(_num(a, 'amps', 1, 48))}
    if name == 'sched_charging':
        return 'set_scheduled_charging', {'enable': bool(a.get('enable')), 'time': _min(a, 'time')}
    if name == 'sched_departure':
        if not a.get('enable'):
            return 'set_scheduled_departure', {'enable': False}
        return 'set_scheduled_departure', {'enable': True, 'departure_time': _min(a, 'time'), 'preconditioning_enabled': bool(a.get('precond')),
                                           'preconditioning_weekdays_only': bool(a.get('weekdays')), 'off_peak_charging_enabled': bool(a.get('offpeak')),
                                           'off_peak_charging_weekdays_only': bool(a.get('weekdays')), 'end_off_peak_time': _min(a, 'end_offpeak')}
    if name in ('charge_schedule_add', 'precond_add') and (lv.get('latitude') is None or lv.get('longitude') is None):
        raise RuntimeError('Nu cunosc poziția mașinii (programările au nevoie de locație).')
    if name == 'charge_schedule_add':
        pl = dict(loc, days_of_week=_days(a), start_enabled=bool(a.get('start_on', True)), start_time=_min(a, 'start'),
                  end_enabled=bool(a.get('end_on')), end_time=_min(a, 'end'), enabled=True, one_time=bool(a.get('one_time')))
        if a.get('id'):
            pl['id'] = int(_num(a, 'id', 1, 2 ** 53))
        return 'add_charge_schedule', pl
    if name == 'charge_schedule_del':
        return 'remove_charge_schedule', {'id': int(_num(a, 'id', 1, 2 ** 53))}
    if name == 'precond_add':
        pl = dict(loc, days_of_week=_days(a), precondition_time=_min(a, 'time'), enabled=True, one_time=bool(a.get('one_time')))
        if a.get('id'):
            pl['id'] = int(_num(a, 'id', 1, 2 ** 53))
        return 'add_precondition_schedule', pl
    if name == 'precond_del':
        return 'remove_precondition_schedule', {'id': int(_num(a, 'id', 1, 2 ** 53))}
    if name == 'homelink':
        if lv.get('latitude') is None or lv.get('longitude') is None:
            raise RuntimeError('Nu cunosc poziția mașinii (HomeLink are nevoie de ea).')
        return 'trigger_homelink', loc
    if name in ('valet_on', 'valet_off'):
        return 'set_valet_mode', {'on': name == 'valet_on', 'password': _pin4(a)}        # PIN-ul trece doar prin memorie: nu se salveaza si nu intra in jurnal
    if name == 'valet_reset':
        return 'reset_valet_pin', {}
    if name in ('guest_on', 'guest_off'):
        return 'guest_mode', {'enable': name == 'guest_on'}
    if name == 'speed_limit_set':
        return 'speed_limit_set_limit', {'limit_mph': int(_num(a, 'mph', 50, 90))}
    if name in ('speed_limit_on', 'speed_limit_off', 'speed_limit_clear'):
        return {'speed_limit_on': 'speed_limit_activate', 'speed_limit_off': 'speed_limit_deactivate', 'speed_limit_clear': 'speed_limit_clear_pin'}[name], {'pin': _pin4(a)}
    raise ValueError('comandă necunoscută')


def ensure_awake(vin, lv):
    if lv.get('state') in ('asleep', 'offline', None):
        S.vehicle_call(vin, 'wake_up', {})
        for _ in range(12):
            c, r = S.vehicle_call(vin, '', method='GET')
            if (r.get('response') or {}).get('state') == 'online':
                break
            time.sleep(2.5)


NOREPEAT = {'homelink': 8, 'trunk': 6, 'frunk': 6, 'charge_start': 5, 'charge_stop': 5, 'lock': 3, 'unlock': 3, 'flash': 3, 'honk': 3, 'port_open': 5, 'port_close': 5}
CMD_LAST = {}
CMD_LOCK = threading.Lock()


def run_command(car, name, arg=None):
    """Ocolire dublu-tap / retry: aceeasi comanda (cu aceiasi parametri) nu se retrimite in fereastra NOREPEAT (poarta/portbagajul sunt toggle)."""
    gap = NOREPEAT.get(name)
    key = (car, name, json.dumps(arg, sort_keys=True, default=str))
    if gap:
        with CMD_LOCK:
            now = time.time()
            for k in [k for k, v in S.CMD_LAST.items() if now - v > 60]:
                del S.CMD_LAST[k]
            if now - S.CMD_LAST.get(key, 0) < gap:
                return dict(ok=False, code=429, reason='Comanda a fost trimisă acum câteva secunde — n-o repet ca să nu inverseze efectul. Așteaptă %d s.' % gap)
            S.CMD_LAST[key] = now
    actor = getattr(S.CTX, 'actor', 'system')
    try:
        res = S._run_command(car, name, arg)
    except Exception as e:
        if gap:
            S.CMD_LAST.pop(key, None)
        S.audit('cmd', car=car, name=name, actor=actor, ok=False, via='', note=str(e))
        raise
    S.audit('cmd', car=car, name=name, actor=actor, ok=bool((res or {}).get('ok')), via=(res or {}).get('via', 'fleet'), note=(res or {}).get('reason', ''))
    if gap and not (res or {}).get('ok'):
        S.CMD_LAST.pop(key, None)                       # a esuat: reincercarea e permisa imediat
    return res


def _run_command(car, name, arg=None):
    lv = S.LIVE.get(car, {})
    ep, pl = ('wake_up', {}) if name == 'wake' else S.build_cmd(name, arg, lv)       # valideaza inainte sa trezeasca masina
    ble = S.ble_run(name, arg)
    if ble:
        VD.pop(car, None)
        return ble
    vin = S.vin_for(car)
    if not vin:
        raise RuntimeError('Nu există VIN în TeslaMate (conectează mașina în TeslaMate).')
    ensure_awake(vin, lv)
    if name == 'wake':
        return dict(ok=True, code=200, reason='')
    c, r = S.vehicle_call(vin, 'command/' + ep, pl)
    resp = r.get('response') or {}
    ok = c == 200 and resp.get('result', True) is not False
    VD.pop(car, None)                       # starea citita din masina nu mai e valabila
    return dict(ok=ok, code=c, reason=resp.get('reason') or r.get('error') or r.get('raw') or '')


CAPFILE = DATA_DIR + '/caps.json'


def caps_load(car):
    return (jload(CAPFILE, {}) or {}).get(str(car)) or {}


def caps_save(car, d):
    try:
        with FLOCK:
            allc = jload(CAPFILE, {}) or {}
            allc[str(car)] = dict(allc.get(str(car)) or {}, **d)
            jsave(CAPFILE, allc)
    except Exception as e:  # noqa
        log('caps:', e, flush=True)


def caps_infer(car):
    """Dotari: din ce a raportat masina cand a fost online (persistat) sau, cat doarme, din entitatile ESP32 BLE din HA (necunoscut = lipseste)."""
    caps = caps_load(car)
    if caps.get('source') == 'car' or not S.ha_ok() or ('rear_seats' in caps and 'wheel_heater' in caps):
        return caps
    try:
        bad = ('unknown', 'unavailable', None)
        st = lambda e: (S.ha_state(e % S.HA['prefix']) or {}).get('state')
        if st('select.%s_front_left_seat_climate') not in bad:                 # ESP32 vede masina: ce lipseste din entitati = nu exista pe masina
            upd = dict(source='ha')
            if 'rear_seats' not in caps and st('select.%s_rear_left_seat_heat') in bad and st('select.%s_rear_right_seat_heat') in bad:
                upd['rear_seats'] = False
            if 'wheel_heater' not in caps and st('switch.%s_heated_steering') in bad and st('sensor.%s_steering_heat_mode') in bad:
                upd['wheel_heater'] = False
            if len(upd) > 1:
                caps_save(car, upd)
                caps = caps_load(car)
    except Exception:
        pass
    return caps


def vehicle_data(car, force=False):
    d = _vehicle_data(car, force)
    caps = S.caps_infer(car)
    d['caps'] = caps
    return d


VD = {}   # car -> (ts, data): ultima stare citita direct din masina (clima/incarcare/programari)
VD_KEYS = {
    'climate_state': ('driver_temp_setting', 'passenger_temp_setting', 'inside_temp', 'outside_temp', 'is_climate_on', 'seat_heater_left', 'seat_heater_right',
                      'seat_heater_rear_left', 'seat_heater_rear_center', 'seat_heater_rear_right', 'steering_wheel_heater', 'is_front_defroster_on',
                      'is_rear_defroster_on', 'defrost_mode', 'cabin_overheat_protection', 'cop_activation_temperature', 'climate_keeper_mode'),
    'charge_state': ('charge_current_request', 'charge_current_request_max', 'charge_limit_soc', 'charging_state', 'scheduled_charging_mode',
                     'scheduled_charging_pending', 'scheduled_charging_start_time_minutes', 'scheduled_departure_time_minutes', 'preconditioning_enabled',
                     'preconditioning_times', 'off_peak_charging_enabled', 'off_peak_charging_times', 'off_peak_hours_end_time', 'charger_actual_current',
                     'charger_voltage', 'charger_phases', 'charger_pilot_current'),
}


def _vehicle_data(car, force=False):
    """Citeste starea direct din masina. NU trezeste masina (ca sa nu strice somnul) - doar daca TeslaMate o vede online."""
    c = VD.get(car)
    if c and time.time() - c[0] < 45 and not force:
        return dict(c[1], cached=True)
    lv = S.LIVE.get(car, {})
    if lv.get('state') in ('asleep', 'offline', 'suspended', None):          # si "suspended": interogarea ar tine masina trează
        return dict(c[1], stale=True, asleep=True) if c else dict(asleep=True)
    vin = S.vin_for(car)
    if not vin:
        raise RuntimeError('Nu există VIN în TeslaMate.')
    ep = urllib.parse.quote('charge_state;climate_state;charge_schedule_data;preconditioning_schedule_data;vehicle_config;vehicle_state', safe='')
    code, r = S.vehicle_call(vin, 'vehicle_data?endpoints=' + ep, method='GET')
    resp = r.get('response') or {}
    if code != 200 or not resp:
        return dict(c[1], stale=True, error=r.get('error') or code) if c else dict(error=r.get('error') or code, asleep=code == 408)
    out = {k: {x: (resp.get(k) or {}).get(x) for x in keys} for k, keys in VD_KEYS.items()}
    vc = resp.get('vehicle_config') or {}
    if vc:
        out['config'] = {k: vc.get(k) for k in ('rear_seat_heaters', 'has_seat_cooling', 'seat_type', 'steering_wheel_type', 'plg', 'sun_roof_installed', 'third_row_seats', 'car_type', 'trim_badging', 'wheel_type', 'can_actuate_trunks', 'motorized_charge_port')}
        caps = dict(rear_seats=bool(vc.get('rear_seat_heaters')), seat_cooling=bool(vc.get('has_seat_cooling')), source='car', updated=time.time())
        hl = (resp.get('vehicle_state') or {}).get('homelink_device_count')
        if hl is not None:
            caps['homelink'] = hl > 0
        caps_save(car, caps)
    vs = resp.get('vehicle_state') or {}
    out['openings'] = {k: vs.get(k) for k in ('df', 'dr', 'pf', 'pr', 'ft', 'rt', 'fd_window', 'fp_window', 'rd_window', 'rp_window')}
    out['charge_schedules'] = (resp.get('charge_schedule_data') or {}).get('charge_schedules') or []
    out['precondition_schedules'] = (resp.get('preconditioning_schedule_data') or {}).get('precondition_schedules') or []
    VD[car] = (time.time(), out)
    return dict(out)
