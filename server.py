#!/usr/bin/env python3
"""TeslaMate UI (stil Tessie): backend. MQTT (live) + Postgres TeslaMate (istoric) -> JSON/SSE. Fara date demo cat timp TeslaMate nu are masini => mod DEMO."""
import sys, json, math, os, re, queue, random, secrets, socket, ssl, threading, time, datetime as dt
import urllib.request, urllib.error, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from core import authz                              # noqa: E402
from core.logutil import log                      # noqa: E402,F401  (re-exportat: S.log)


DATA_DIR = os.environ.get('DATA_DIR', '/data')


def drop_privileges():
    """Pornit ca root (implicit in Docker): da /data utilizatorului aplicatiei si renunta la root INAINTE de orice altceva (fisierele create dupa aceea sunt ale lui)."""
    if os.name != 'posix' or os.getuid() != 0:
        return
    uid = int(os.environ.get('APP_UID', '10001'))
    gid = int(os.environ.get('APP_GID', str(uid)))
    if uid == 0:
        return
    try:
        if os.path.isdir(DATA_DIR):
            os.lchown(DATA_DIR, uid, gid)
            for root, dirs, files in os.walk(DATA_DIR):
                for n in dirs + files:
                    os.lchown(os.path.join(root, n), uid, gid)
    except OSError as e:
        log('chown %s: %s' % (DATA_DIR, e))
    os.setgroups([])
    os.setgid(gid)
    os.setuid(uid)
    os.environ.setdefault('HOME', '/tmp')
    log('rulez ca uid %d (nu root)' % uid)


drop_privileges()

PORT = int(os.environ.get('PORT', '4100'))
DEMO_ONLY = os.environ.get('DEMO_ONLY') == '1'   # instanta publica: doar date fictive, fara DB/MQTT/comenzi
STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static')
MQ_STATE = dict(up=False)
MQ = dict(host=os.environ.get('MQTT_HOST', ''), port=int(os.environ.get('MQTT_PORT', '1883')),
          user=os.environ.get('MQTT_USERNAME', ''), pw=os.environ.get('MQTT_PASSWORD', ''), ns=os.environ.get('MQTT_NAMESPACE', ''))
LINKS = dict(teslamate=os.environ.get('TESLAMATE_URL', ''), grafana=os.environ.get('GRAFANA_URL', ''))
CURRENCY = os.environ.get('CURRENCY', '€')   # simbolul afisat langa costul incarcarilor (costul vine din TeslaMate)

# ---------------------------------------------------------------- live (MQTT)
LIVE = {}            # car_id -> {key: value}
LIVE_TS = {}         # car_id -> last message ts
CLIENTS = set()
CLOCK = threading.Lock()


def broadcast(msg):
    with CLOCK:
        for q in list(CLIENTS):
            try:
                q.put_nowait(msg)
            except queue.Full:
                pass


def conv(v):
    if v in ('true', 'false'):
        return v == 'true'
    if v in ('', 'nil', 'null'):
        return None
    try:
        return float(v) if ('.' in v or 'e' in v.lower()) else int(v)
    except ValueError:
        pass
    if v[:1] in '{[':
        try:
            return json.loads(v)
        except ValueError:
            pass
    return v


def live_apply(car, key, val):
    """O valoare noua pentru starea live (din MQTT sau din BLE): actualizeaza, transmite in aplicatie si declanseaza notificari, reguli si module."""
    d = LIVE.setdefault(car, {})
    known = key in d
    if not known and val is None:
        d[key] = None                         # "gol" cunoscut (ex. in afara oricarui geofence): intrarea ulterioara intr-un geofence conteaza ca sosire
        return
    if d.get(key) != val:
        prev = d.get(key)
        d[key] = val
        LIVE_TS[car] = time.time()
        broadcast({'car': car, 'k': key, 'v': val})
        try:
            notify_check(car, key, prev, val)
            rules_check(car, key, prev, val, known)
            for fn in MQTT_HOOKS:
                try:
                    fn(car, key, prev, val, known)
                except Exception as e:  # noqa
                    log('mqtt hook: %s' % e)
        except Exception as e:  # noqa
            log('notify:', e, flush=True)


def mqtt_thread():
    if not MQ['host']:
        return
    import paho.mqtt.client as mqtt
    prefix = (MQ['ns'] + '/' if MQ['ns'] else '') + 'teslamate/cars/'

    def on_connect(c, *a):
        MQ_STATE['up'] = True
        c.subscribe(prefix + '#')

    def on_disconnect(c, *a):
        MQ_STATE['up'] = False

    def on_message(c, u, m):
        parts = m.topic[len(prefix):].split('/')
        if len(parts) != 2 or not parts[0].isdigit():
            return
        live_apply(int(parts[0]), parts[1], conv(m.payload.decode('utf-8', 'replace')))

    try:
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)
    except Exception:
        c = mqtt.Client()
    if MQ['user']:
        c.username_pw_set(MQ['user'], MQ['pw'])
    c.on_connect, c.on_message, c.on_disconnect = on_connect, on_message, on_disconnect
    c.reconnect_delay_set(2, 30)
    while True:
        try:
            c.connect(MQ['host'], MQ['port'], 60)
            c.loop_forever(retry_first_connection=True)
        except Exception as e:
            log('mqtt:', e, flush=True)
            time.sleep(5)


# ---------------------------------------------------------------- DB
from core.pg import DB, DB_SEM, DBDown, q          # noqa: E402,F401  (mutate in core/pg.py; re-exportate: S.q, S.DB, S.DBDown)
# (Istoric din TeslaMate: masini, curse, incarcari: mutat in features/history.py)



from core.files import FLOCK, jload, jsave          # noqa: E402,F401  (mutate in core/files.py; re-exportate: S.FLOCK, S.jload, S.jsave)
# Costul incarcarilor, furnizori, cursuri valutare, combustibil, ice_calc: mutate in features/pricing.py (se exporta pe S la init)


def _get_text(url, timeout=20):
    req = urllib.request.Request(url, headers={'User-Agent': 'teslamate-ui/%s' % APP_VERSION, 'Accept': 'text/plain,application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(400_000).decode('utf-8', 'replace')


# ---------------------------------------------------------------- versiune si actualizari (GitHub Releases)
# (Versiune si actualizari: mutat in features/updates.py)


_BUILD = [0.0, '']


GZ_CACHE = {}                       # amprenta continutului -> bytes comprimati (un fisier static se comprima o singura data)
GZ_TYPES = ('text/html', 'text/javascript', 'text/css', 'image/svg+xml', 'application/json', 'application/manifest+json')


def static_encode(b, ct, accept_encoding):
    """(corp, Content-Encoding sau None, ETag) pentru un fisier static: gzip daca browserul il accepta si tipul se comprima bine; ETag din continut (diferit pentru varianta comprimata)."""
    h = hashlib.sha1(b).hexdigest()[:20]
    if len(b) > 1024 and ct.split(';')[0] in GZ_TYPES and 'gzip' in (accept_encoding or '').lower():
        z = GZ_CACHE.get(h)
        if z is None:
            import gzip
            z = gzip.compress(b, 6, mtime=0)
            if len(GZ_CACHE) > 300:
                GZ_CACHE.clear()
            GZ_CACHE[h] = z
        return z, 'gzip', '"%s-gz"' % h
    return b, None, '"%s"' % h


def static_build():
    """Amprenta fisierelor aplicatiei (cale, marime, data) + versiunea: se schimba la orice deploy. Clientul o compara si se reincarca singur."""
    if time.time() - _BUILD[0] < 10 and _BUILD[1]:
        return _BUILD[1]
    h = hashlib.sha1(APP_VERSION.encode())
    try:
        for root, _, files in sorted(os.walk(STATIC)):
            for f in sorted(files):
                p = os.path.join(root, f)
                st = os.stat(p)
                h.update(('%s|%d|%d;' % (os.path.relpath(p, STATIC), st.st_size, int(st.st_mtime))).encode())
    except OSError:
        pass
    _BUILD[0], _BUILD[1] = time.time(), h.hexdigest()[:10]
    return _BUILD[1]


def app_brief():
    return dict(version=APP_VERSION, commit=BUILD_COMMIT, build=static_build(), latest=UPD['latest'] if (update_enabled() and update_newer()) else '')


def parse_llms(txt):
    """(Euro 95 EUR/l, Diesel EUR/l, data sursei) din pagina llms.txt a fuel-prices.eu."""
    e95 = re.search(r'^Euro 95\s+€\s*([0-9]+\.[0-9]+)', txt, re.M)
    dsl = re.search(r'^Diesel\s+€\s*([0-9]+\.[0-9]+)', txt, re.M)
    upd = re.search(r'^Last updated:\s*(\d{4}-\d{2}-\d{2})', txt, re.M)
    if not (e95 and dsl):
        raise ValueError('format necunoscut')
    return float(e95.group(1)), float(dsl.group(1)), (upd.group(1) if upd else '')






# ---------------------------------------------------------------- demo
def demo_data():
    r = random.Random(7)
    now = dt.datetime.utcnow().replace(microsecond=0)
    places = ['Acasă', 'Birou', 'Mega Mall', 'Kaufland', 'Părinți', 'Aeroport', 'Benzinărie Petrom', 'Supercharger Pitești', 'Piața Centrală', 'Sala de sport']
    ds, base_km = [], 18432.0
    t = now - dt.timedelta(days=30)
    i = 1
    cur = 'Acasă'
    while t < now - dt.timedelta(hours=3):
        t += dt.timedelta(hours=r.choice([5, 9, 14, 26]), minutes=r.randint(0, 50))
        dist = round(r.choice([3, 6, 9, 12, 18, 24, 35, 60, 120, 210]) * r.uniform(.8, 1.2), 1)
        dur = max(6, round(dist / r.uniform(28, 75) * 60))
        eff = r.uniform(125, 165)
        dst = r.choice([p for p in places if p != cur])
        ds.append(dict(id=i, start_date=t.isoformat(), end_date=(t + dt.timedelta(minutes=dur)).isoformat(), distance=dist, duration_min=dur,
                       speed_max=round(dist / dur * 60 * r.uniform(1.4, 2.1)), power_max=r.randint(60, 190), kwh=round(dist * eff / 1000, 1),
                       start_name=cur, end_name=dst, start_soc=0, end_soc=0, outside_temp_avg=round(r.uniform(2, 17), 1), ascent=r.randint(5, 220), descent=r.randint(5, 220)))
        cur = dst
        i += 1
    soc = 82
    for d in ds:
        d['start_soc'] = soc
        soc = max(12, soc - round(d['kwh'] / 0.6))
        d['end_soc'] = soc
        if soc < 30:
            soc = r.randint(78, 92)
    cs = []
    for n, d in enumerate(ds[::5]):
        kwh = round(r.uniform(9, 46), 1)
        dc = r.random() < .25
        pw = r.randint(95, 165) if dc else 11
        cs.append(dict(id=n + 1, start_date=d['end_date'], end_date=(dt.datetime.fromisoformat(d['end_date']) + dt.timedelta(minutes=round(kwh / pw * 60 * 1.1))).isoformat(),
                       charge_energy_added=kwh, charge_energy_used=round(kwh * 1.07, 1), duration_min=round(kwh / pw * 60 * 1.1), cost=round(kwh * (2.4 if dc else 1.15), 2),
                       start_soc=r.randint(14, 42), end_soc=r.randint(70, 95), outside_temp_avg=round(r.uniform(2, 15), 1), power_max=pw, dc=dc,
                       name='Supercharger Pitești' if dc else 'Acasă'))
    ds.reverse()
    cs.reverse()
    return dict(drives=ds, charges=cs)


DEMO = demo_data()
DEMO_CAR = dict(id=1, name='Tesla Model 3', model='3', trim='Long Range RWD', marketing_name='Model 3 Highland', color='PearlWhite', efficiency=0.143)
DEMO_LIVE = dict(display_name='Tesla Model 3', state='online', healthy=True, version='2026.14.3', update_available=False, geofence='Acasă',
                 battery_level=78, usable_battery_level=78, ideal_battery_range_km=421.0, est_battery_range_km=396.0, rated_battery_range_km=421.0, charge_limit_soc=90,
                 plugged_in=False, charging_state=None, charger_power=0, time_to_full_charge=0, locked=True, sentry_mode=True, doors_open=False, windows_open=False,
                 trunk_open=False, frunk_open=False, is_climate_on=False, is_preconditioning=False, inside_temp=19.0, outside_temp=11.0, odometer=18432.4, speed=None,
                 shift_state=None, power=0, latitude=44.4268, longitude=26.1025, tpms_pressure_fl=2.9, tpms_pressure_fr=2.9, tpms_pressure_rl=2.8, tpms_pressure_rr=2.9,
                 since=(dt.datetime.utcnow() - dt.timedelta(hours=2)).isoformat() + 'Z')


_n = dt.datetime.utcnow()
DEMO_SLEEP = dict(state='online', since=(_n - dt.timedelta(minutes=47)).isoformat(), sec24=11.5 * 3600,
                  last=dict(start=(_n - dt.timedelta(hours=9, minutes=40)).isoformat(), end=(_n - dt.timedelta(minutes=47)).isoformat()))


def demo_points(did):
    r = random.Random(did)
    lat, lon, soc = 44.4268 + r.uniform(-.05, .05), 26.1025 + r.uniform(-.08, .08), 80
    hd = r.uniform(0, 6.28)
    n, t0, pts = 140, dt.datetime.utcnow() - dt.timedelta(days=1), []
    for k in range(n):
        hd += r.uniform(-.18, .18)
        v = 40 + 35 * math.sin(k / 14) + r.uniform(-6, 6)
        step = max(v, 5) / 3600 * 15 / 111
        lat += math.cos(hd) * step
        lon += math.sin(hd) * step * .72
        soc -= .035
        pts.append([(t0 + dt.timedelta(seconds=k * 15)).isoformat(), lat, lon, max(0, round(v)), round(v * 1.3 - 20 + r.uniform(-12, 12)), round(soc, 1), 80 + 6 * math.sin(k / 22)])
    return pts


def demo_charge_points(cid):
    r = random.Random(cid)
    dc = DEMO['charges'][cid - 1]['dc'] if 0 < cid <= len(DEMO['charges']) else False
    n, soc, e, pts = 60, r.randint(14, 40), 0.0, []
    t0 = dt.datetime.utcnow() - dt.timedelta(hours=3)
    for k in range(n):
        p = (150 * (1 - soc / 105) ** 1.4 if dc else 10.8) + r.uniform(-.4, .4)
        soc = min(95, soc + p * .02 * 5 / 1.0 * (60 / n) / 3)
        e += p * 3 / 60
        pts.append([(t0 + dt.timedelta(minutes=k * 3)).isoformat(), round(max(p, 1), 1), round(soc, 1), 400 if dc else 230, round(p * 1000 / (400 if dc else 230), 1), round(e, 1)])
    return pts


def demo_overview(days):
    by_day = {}
    for d in DEMO['drives']:
        k = d['start_date'][:10]
        x = by_day.setdefault(k, dict(day=k, km=0, kwh=0))
        x['km'] += d['distance']
        x['kwh'] += d['kwh']
    ch = {}
    for c in DEMO['charges']:
        k = c['start_date'][:10]
        x = ch.setdefault(k, dict(day=k, kwh=0, cost=0))
        x['kwh'] += c['charge_energy_added']
        x['cost'] += c['cost']
    D = DEMO['drives']
    C = DEMO['charges']
    V = [d for d in D if d['distance'] >= 1 and d['kwh'] > 0 and d['kwh'] * 1000 / d['distance'] <= 1500]                  # aceeasi regula ca in features/metrics.py
    return dict(days=days, drives=dict(n=len(D), km=sum(d['distance'] for d in D), minutes=sum(d['duration_min'] for d in D), kwh=sum(d['kwh'] for d in D), n_v=len(V), km_v=sum(d['distance'] for d in V), kwh_v=sum(d['kwh'] for d in V), vmax=max(d['speed_max'] for d in D)),
                charges=dict(n=len(C), kwh=sum(c['charge_energy_added'] for c in C), cost=sum(c['cost'] for c in C), cost_eff=sum(c['cost'] for c in C), kwh_c=sum(c['charge_energy_added'] for c in C), manual_n=0, minutes=sum(c['duration_min'] for c in C)),
                by_day=sorted(by_day.values(), key=lambda x: x['day']), charge_by_day=sorted(ch.values(), key=lambda x: x['day']), odometer=18432.4,
                ice=ice_calc(sorted(by_day.values(), key=lambda x: x['day']), sum(d['kwh'] for d in D), sum(c['cost'] for c in C), sum(c['charge_energy_added'] for c in C), l100=7.2, book=[(x['day'], round(7.3 + .3 * math.sin(i / 3), 3)) for i, x in enumerate(sorted(by_day.values(), key=lambda x: x['day']))], manual=0))


DEMO_VD = dict(caps=dict(rear_seats=True), climate_state=dict(driver_temp_setting=21.0, passenger_temp_setting=21.0, is_climate_on=False, seat_heater_left=0, seat_heater_right=0, seat_heater_rear_left=0,
                                   seat_heater_rear_center=0, seat_heater_rear_right=0, steering_wheel_heater=False, is_front_defroster_on=False, defrost_mode=0,
                                   cabin_overheat_protection='On', cop_activation_temperature='High'),
               charge_state=dict(charge_current_request=16, charge_current_request_max=32, charge_limit_soc=90, scheduled_charging_mode='StartAt',
                                 scheduled_charging_start_time_minutes=120, scheduled_departure_time_minutes=450, preconditioning_enabled=True, off_peak_charging_enabled=False),
               charge_schedules=[dict(id=1, name='Acasă', days_of_week=127, start_enabled=True, start_time=120, end_enabled=True, end_time=360, enabled=True, one_time=False)],
               precondition_schedules=[dict(id=2, days_of_week=62, precondition_time=435, enabled=True, one_time=False)])


def demo_sleep(days):
    r = random.Random(3)
    now = dt.datetime.utcnow()
    runs, t = [], now - dt.timedelta(days=days)
    sleeping = True
    while t < now:
        m = r.choice([25, 38, 90, 200, 420]) if sleeping else r.choice([12, 12, 13, 25, 60])
        e = min(t + dt.timedelta(minutes=m), now)
        runs.append(dict(s='sleep' if sleeping else 'awake', start=t.isoformat(), end=e.isoformat() if e < now else None))
        t, sleeping = e, not sleeping
    return dict(days=days, runs=runs, sleep_pct=72.4, sleep_h=round(days * 24 * .724, 1), wakes=19, short_wakes=9, short_med=12.1,
                idle=[dict(start=(now - dt.timedelta(hours=30 + 20 * i)).isoformat(), end=(now - dt.timedelta(hours=18 + 20 * i)).isoformat(), hours=12 + i, sleep_h=9 + i * .5, drop=1 + i % 2, kwh=round(.6 + i * .2, 2), per_h=round((1 + i % 2) / (12 + i), 3), pct_sleep=75) for i in range(5)],
                idle_hours=88, idle_drop=7, idle_kwh=4.8, per_h=.08, kwh_day=1.3, by_day=[dict(day=(now - dt.timedelta(days=d)).date().isoformat(), pct=round(60 + 25 * random.Random(d).random(), 1)) for d in range(days - 1, -1, -1)])


def demo_health():
    r = random.Random(5)
    now = dt.datetime.utcnow()
    cap = [dict(date=(now - dt.timedelta(days=60 - i * 3)).isoformat(), cap=round(57.4 - i * .03 + r.uniform(-.5, .5), 1)) for i in range(20)]
    curves = [dict(id=i, date=(now - dt.timedelta(days=5 * i)).isoformat(), dc=i % 2 == 0, pts=[[s, round((150 * (1 - s / 105) ** 1.4 if i % 2 == 0 else 10.8) + r.uniform(-3, 3), 1)] for s in range(10, 95, 5)]) for i in range(4)]
    return dict(capacity=cap, cap_now=57.0, cap_first=57.5, degradation=0.9, curves=curves, by_temp=[dict(x=t, wh=int(128 + (15 - t) * 1.4), n=6) for t in range(-5, 30, 5)], by_speed=[dict(x=s, wh=int(110 + abs(s - 60) * 1.1), n=8) for s in range(20, 140, 20)])


def demo_battery():
    now = dt.date.today()
    rng = [dict(week=(now - dt.timedelta(weeks=w)).isoformat(), range100=round(540 - (52 - w) * .06 + random.Random(w).uniform(-3, 3), 1), rated100=0) for w in range(52, -1, -4)]
    return dict(range100=rng, states=[dict(s='online', hours=214), dict(s='asleep', hours=412), dict(s='offline', hours=6)],
                updates=[dict(start_date=(dt.datetime.utcnow() - dt.timedelta(days=12)).isoformat(), version='2026.14.3'), dict(start_date=(dt.datetime.utcnow() - dt.timedelta(days=45)).isoformat(), version='2026.8.6')])



# ---------------------------------------------------------------- Home Assistant (comenzi locale prin ESP32 BLE + date solare)
import core.ha as _core_ha                          # noqa: E402
_core_ha.S = sys.modules[__name__]            # functiile din core/ha.py citesc restul aplicatiei prin S, la apel
from core.ha import HA, _integral, ble_plan, ble_run, charge_solar, ha_history, ha_ok, ha_req, ha_state          # noqa: E402,F401  (mutate in core/ha.py; re-exportate)

# ---------------------------------------------------------------- Tesla Fleet API (comenzi)
import core.tesla as _core_tesla                          # noqa: E402
_core_tesla.S = sys.modules[__name__]            # functiile din core/tesla.py citesc restul aplicatiei prin S, la apel
from core.tesla import CMD_LAST, FL, KEYPUB, _num, _run_command, access_token, build_cmd, caps_infer, fleet_status, http, login_url, oauth_callback, partner_register, proxy_ctx, run_command, vehicle_call, vehicle_data, vin_for          # noqa: E402,F401  (mutate in core/tesla.py; re-exportate)

# ---------------------------------------------------------------- configurare din aplicatie (/data/config.json; suprascrie valorile din .env)
CFGFILE = DATA_DIR + '/config.json'
CFG = {}
CFG_SECRETS = ('fleet_secret', 'pin', 'ha_token', 'notify_webhook', 'app_password', 'tessie_token', 'update_token', 'telegram_token', 'duck_token')
CFG_KEYS = CFG_SECRETS + ('telegram_chat', 'update_check', 'update_webhook', 'app_url', 'price_grid', 'fleet_id', 'fleet_domain', 'fleet_base', 'ha_url', 'ha_prefix', 'ha_ble', 'ha_grid', 'ha_pv', 'currency', 'ampwhere', 'ampwhere_country', 'tesla_renders', 'allowed_hosts', 'inet_on', 'inet_mode', 'inet_domain', 'duck_domain', 'duck_token', 'inet_staging', 'inet_email', 'ice_l100', 'fuel_type', 'fuel_price', 'fuel_country', 'link_tm', 'link_gf', 'acc_team', 'acc_aud', 'acc_email', 'roles')
EU_BASE = 'https://fleet-api.prd.eu.vn.cloud.tesla.com'
_tz = os.environ.get('TZ', '') or 'UTC'
LOCAL_TZ = _tz if re.fullmatch(r'[A-Za-z0-9_+\-/]{1,40}', _tz) else 'UTC'      # zilele din statistici se grupeaza pe ora locala, nu UTC


def cfg_load():
    global CFG
    CFG = jload(CFGFILE, {}) or {}


def cfg_save():
    jsave(CFGFILE, CFG)


def cget(k, env='', d=''):
    v = CFG.get(k)
    if v not in (None, ''):
        return v
    return os.environ.get(env, d) if env else d


def apply_config():
    """Aplica configuratia (aplicatie > .env) pe dictionarele folosite de restul serverului, fara repornire."""
    global NHOOK, CURRENCY, APPURL
    FL.update(cid=cget('fleet_id', 'FLEET_CLIENT_ID'), secret=cget('fleet_secret', 'FLEET_CLIENT_SECRET'), domain=cget('fleet_domain', 'FLEET_DOMAIN'),
              pin=cget('pin', 'APP_PIN'), base=cget('fleet_base', 'FLEET_BASE', EU_BASE))
    HA.update(url=str(cget('ha_url', 'HA_URL')).rstrip('/'), token=cget('ha_token', 'HA_TOKEN'), prefix=cget('ha_prefix', 'HA_BLE_PREFIX', 'tesla_ble'),
              ble=str(cget('ha_ble', 'BLE_FIRST', '1')).lower() in ('1', 'true'), grid=cget('ha_grid', 'HA_GRID_IMPORT'), pv=cget('ha_pv', 'HA_PV_POWER'))
    NHOOK = cget('notify_webhook', 'NOTIFY_WEBHOOK')
    APPURL = str(cget('app_url', 'APP_URL')).rstrip('/')
    CURRENCY = cget('currency', 'CURRENCY', '€')
    LINKS.update(teslamate=cget('link_tm', 'TESLAMATE_URL'), grafana=cget('link_gf', 'GRAFANA_URL'))
    AUTH['pw'] = cget('app_password', 'APP_PASSWORD')
    ACCESS.update(team=cget('acc_team', 'ACCESS_TEAM'), aud=cget('acc_aud', 'ACCESS_AUD'), email=cget('acc_email', 'ACCESS_EMAIL'))
    if not os.environ.get('SESSION_SECRET'):          # secret persistent pentru cookie-urile de sesiune (supravietuiesc repornirii)
        try:
            sf = os.path.join(os.path.dirname(CFGFILE), 'session_secret')
            try:
                with open(sf) as fh:
                    sec = fh.read().strip()
            except OSError:
                sec = ''
            if len(sec) < 32:                                  # lipsa sau trunchiat (oprire in timpul scrierii): regeneram, atomic
                sec = secrets.token_hex(32)
                os.makedirs(os.path.dirname(sf), exist_ok=True)
                fd = os.open(sf + '.tmp', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, 'w') as f:
                    f.write(sec)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(sf + '.tmp', sf)
            AUTH['secret'] = sec.encode()
        except Exception:
            pass
    _JWKS.clear()
    ROLES.clear()
    ROLES.update({k.strip().lower(): (v.strip().lower() if v.strip().lower() in ('admin', 'family', 'viewer') else 'viewer')        # rol necunoscut/typo = cel mai mic (viewer)
                  for k, _, v in (x.partition(':') for x in str(cget('roles', 'ROLES')).split(',') if ':' in x)})


def cfg_public():
    g = lambda k, env='', d='': cget(k, env, d)
    return dict(
        fleet=dict(id=g('fleet_id', 'FLEET_CLIENT_ID'), domain=g('fleet_domain', 'FLEET_DOMAIN'), base=g('fleet_base', 'FLEET_BASE', EU_BASE), secret_set=bool(FL['secret']), pin_set=bool(FL['pin'])),
        ha=dict(url=HA['url'], token_set=bool(HA['token']), prefix=HA['prefix'], ble=HA['ble'], grid=HA['grid'], pv=HA['pv']),
        notify=dict(webhook_set=bool(NHOOK)), tessie=dict(token_set=bool(cget('tessie_token', 'TESSIE_TOKEN'))),
        telegram=dict(token_set=bool(cget('telegram_token', 'TELEGRAM_TOKEN')), chat=cget('telegram_chat', 'TELEGRAM_CHAT', '')),
        update=dict(check=update_cfg_on(), webhook=cget('update_webhook', 'UPDATE_WEBHOOK', ''), token_set=bool(cget('update_token', 'UPDATE_TOKEN', '')), private=APP_VERSION.endswith('-private')),
        display=dict(app_url=APPURL, price_grid=cget('price_grid', 'PRICE_GRID', ''), currency=CURRENCY, ampwhere_country=cget('ampwhere_country', 'AMPWHERE_COUNTRY', 'auto'), tesla_renders=str(cget('tesla_renders', 'TESLA_RENDERS', '1')).lower() in ('1', 'true', 'yes', 'on'), ampwhere=str(cget('ampwhere', 'AMPWHERE', '1')).strip().lower() in ('1', 'true', 'yes', 'on'), ice_l100=cget('ice_l100', 'ICE_L100', ''), fuel_type=fuel_conf()['type'], fuel_price=cget('fuel_price', 'FUEL_PRICE', ''), fuel_country=fuel_conf()['country'], teslamate=LINKS['teslamate'], grafana=LINKS['grafana']),
        inet=dict(on=str(cget('inet_on', 'INET_ON', '0')).lower() in ('1', 'true'), mode=cget('inet_mode', 'INET_MODE', 'duckdns'), own_domain=cget('inet_domain', 'INET_DOMAIN', ''), domain=cget('duck_domain', 'DUCK_DOMAIN', ''), token_set=bool(cget('duck_token', 'DUCK_TOKEN', '')),
                  staging=str(cget('inet_staging', 'INET_STAGING', '0')).lower() in ('1', 'true'), email=cget('inet_email', 'INET_EMAIL', ''), allowed_hosts=cget('allowed_hosts', 'ALLOWED_HOSTS', '')),
        access=dict(team=ACCESS['team'], aud=ACCESS['aud'], email=ACCESS['email'], roles=str(cget('roles', 'ROLES')), password_set=bool(AUTH['pw'])))


def cfg_update(b):
    errs = []
    new = dict(CFG)
    if 'update_webhook' in b:                          # idem pentru tokenul updater-ului
        nw = str(b['update_webhook'] or '').strip()
        if nw and nw != str(cget('update_webhook', 'UPDATE_WEBHOOK', '')) and cget('update_token', 'UPDATE_TOKEN', '') and not str(b.get('update_token') or '').strip():
            errs.append('Ai schimbat adresa updater-ului: introdu din nou și tokenul.')
    if 'ha_url' in b:                                  # tokenul HA nu trebuie sa ajunga la un alt server fara sa-l introduci din nou
        nu = str(b['ha_url'] or '').strip().rstrip('/')
        if nu and nu != str(HA['url']).rstrip('/') and HA['token'] and not str(b.get('ha_token') or '').strip():
            errs.append('Ai schimbat adresa Home Assistant: introdu din nou și tokenul de acces (nu îl trimit către o adresă nouă fără să-l reconfirmi).')
    for k in CFG_KEYS:
        if k not in b:
            continue
        v = b[k]
        v = '' if v is None else (str(v).strip() if not isinstance(v, bool) else ('1' if v else '0'))
        if k in CFG_SECRETS and v == '':
            continue                                   # camp secret lasat gol = pastreaza
        if v == '__clear__':
            new.pop(k, None)
            continue
        if k in ('ha_url', 'link_tm', 'link_gf', 'app_url', 'update_webhook') and v and not v.startswith(('http://', 'https://')):
            errs.append('%s trebuie să înceapă cu http:// sau https://' % k)
        if k == 'notify_webhook' and not v.startswith(('http://', 'https://')):
            errs.append('webhook invalid')
        if k == 'fleet_domain' and ('/' in v or ' ' in v):
            errs.append('domeniul se scrie fără https:// și fără /')
        if k in ('ice_l100', 'fuel_price') and v:
            try:
                x = float(v.replace(',', '.'))
                if not (0 <= x <= (60 if k == 'ice_l100' else 1000)):
                    raise ValueError
                v = v.replace(',', '.')
            except ValueError:
                errs.append('valoare invalidă pentru %s' % k)
        if k == 'telegram_chat' and v and not re.fullmatch(r'-?\d{3,20}|@\w{4,40}', v):
            errs.append('chat Telegram: număr (ex. 123456789 sau -100123…) sau @canal')
        if k == 'telegram_token' and v and v != '__clear__' and not re.fullmatch(r'\d{6,12}:[\w-]{20,60}', v):
            errs.append('token Telegram invalid (arată ca 123456789:AA…)')
        if k == 'update_check' and v not in ('', '0', '1'):
            errs.append('update_check invalid')
        if k == 'fuel_type' and v not in ('', 'euro95', 'diesel', 'manual'):
            errs.append('tip combustibil invalid')
        if k == 'fuel_country' and v and not re.fullmatch(r'[A-Za-z -]{2,40}', v):
            errs.append('țara se scrie cu litere (ex. Romania, Germany)')
        if k == 'price_grid' and v:
            try:
                float(v.replace(',', '.'))
                v = v.replace(',', '.')
            except ValueError:
                errs.append('preț invalid')
        if k == 'pin' and len(v) < 6:
            errs.append('PIN-ul trebuie să aibă minim 6 caractere')
        if k == 'app_password' and len(v) < 12:
            errs.append('parola trebuie să aibă minim 12 caractere')
        if k == 'fleet_base' and v and v not in (EU_BASE, 'https://fleet-api.prd.na.vn.cloud.tesla.com', 'https://fleet-api.prd.cn.vn.cloud.tesla.cn'):
            errs.append('regiune invalidă')
        if k in ('inet_on', 'inet_staging') and v not in ('', '0', '1'):
            errs.append('%s invalid' % k)
        if k == 'inet_mode' and v not in ('', 'duckdns', 'own'):
            errs.append('mod invalid')
        if k == 'inet_domain' and v and v != '__clear__':
            v = re.sub(r'^https?://', '', v.strip().lower()).split('/')[0].split(':')[0].strip('.')
            if not re.fullmatch(r'([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}', v) or re.fullmatch(r'[0-9.]+', v):
                errs.append('domeniu invalid: scrie numele complet, fără https:// (ex. casa.go.ro)')
        if k == 'duck_domain' and v and v != '__clear__':
            v = re.sub(r'^https?://', '', v.strip().lower()).strip('/')
            v = v[:-len('.duckdns.org')] if v.endswith('.duckdns.org') else v
            if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}', v):
                errs.append('DuckDNS: scrie doar numele subdomeniului (ex. masina pentru masina.duckdns.org)')
        if k == 'duck_token' and v and v != '__clear__' and not re.fullmatch(r'[0-9a-fA-F-]{30,40}', v):
            errs.append('token DuckDNS invalid (arată ca xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx)')
        if k == 'inet_email' and v and v != '__clear__' and not re.fullmatch(r'[^@\s]{1,64}@[^@\s]{1,200}\.[A-Za-z]{2,}', v):
            errs.append('e-mail invalid')
        if k == 'allowed_hosts' and v and v != '__clear__':
            hosts = [x.strip().lower() for x in re.split(r'[,\s;]+', v) if x.strip()]
            if any(not re.fullmatch(r'[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?', x) for x in hosts):
                errs.append('adrese permise: nume de domenii separate prin virgulă, fără https:// și fără port')
            v = ','.join(hosts)
        if k == 'ampwhere_country' and v and v != '__clear__':
            parts = [x.strip().lower() for x in re.split(r'[,\s;]+', v) if x.strip()]
            if parts != ['auto'] and any(x not in ('ro', 'bg', 'lt', 'gr', 'hu', 'cz', 'sk', 'hr', 'si', 'it', 'cy', 'md', 'tr', 'rs') for x in parts):
                errs.append('țări AmpWhere: auto sau coduri precum ro,hu')
            v = ','.join(parts)
        if k == 'tesla_renders' and v not in ('', '0', '1'):
            errs.append('tesla_renders invalid')
        if k == 'roles' and v and any((':' not in x or x.split(':')[1].strip() not in ('admin', 'family', 'viewer')) for x in v.split(',')):
            errs.append('roluri: email:family,email2:viewer')
        if len(v) > 600:
            errs.append('%s prea lung' % k)
        new[k] = v
    if str(new.get('inet_on', '')) == '1' and not (new.get('app_password') or os.environ.get('APP_PASSWORD', '')):
        errs.append('Setează întâi o parolă pentru acces din internet (mai sus) — fără ea aplicația nu se expune pe internet')
    if errs:
        return False, '; '.join(errs)
    CFG.clear()
    CFG.update(new)
    cfg_save()
    apply_config()
    if INET:
        threading.Thread(target=INET.apply, daemon=True).start()          # porneste / opreste HTTPS-ul si actualizarea DuckDNS dupa schimbarea setarilor
    if fuel_conf()['type'] != 'manual':
        threading.Thread(target=fuel_fetch, daemon=True).start()          # pret nou imediat dupa schimbarea tipului/tarii
    return True, ''


def ha_entities():
    """Senzori de putere (W) din HA + sugestii automate pentru importul din retea si productia fotovoltaica."""
    c, r = ha_req('GET', '/api/states', timeout=15)
    if c != 200 or not isinstance(r, list):
        return dict(ok=False, msg='HA a răspuns %s' % c, entities=[])
    ents = []
    for x in r:
        eid = x.get('entity_id', '')
        at = x.get('attributes') or {}
        if eid.startswith('sensor.') and at.get('unit_of_measurement') == 'W':
            ents.append(dict(id=eid, name=at.get('friendly_name') or eid, state=x.get('state')))
    def best(pats, bad=()):
        sc = []
        for e in ents:
            t = (e['id'] + ' ' + e['name']).lower()
            if any(b in t for b in bad):
                continue
            pts = sum(1 for pat in pats if re.search(pat, t))
            if pts:
                sc.append((pts, -len(e['id']), e['id']))
        return max(sc)[2] if sc else ''
    return dict(ok=True, entities=sorted(ents, key=lambda e: e['id'])[:600],
                grid=best([r'grid', r'import', r'retea|rețea|reteaua', r'power'], bad=('export', 'l1_', 'l2_', 'l3_', 'ct1', 'frequency', 'voltage')),
                pv=best([r'pv', r'solar|fotovolt', r'power'], bad=('pv1', 'pv2', 'pv3', 'pv4', 'today', 'total', 'voltage', 'current', 'battery', 'grid', 'forecast', 'solcast', 'helios', 'estimat', 'power_production', 'next_')))


def cfg_test(what):
    if what == 'ha':
        if not ha_ok():
            return dict(ok=False, msg='Home Assistant nu e configurat.')
        try:
            c, r = ha_req('GET', '/api/', timeout=6)
        except Exception as e:  # noqa
            return dict(ok=False, msg='Nu mă pot conecta: %s' % e)
        if c != 200:
            return dict(ok=False, msg='HA a răspuns %s (token invalid?).' % c)
        st = ha_state('binary_sensor.%s_status' % HA['prefix'])
        ble = 'ESP32 BLE conectat la mașină' if st and st.get('state') == 'on' else ('ESP32 găsit, dar nu e conectat la mașină' if st else 'entitățile BLE nu există (verifică prefixul)')
        return dict(ok=True, msg='Conectat la Home Assistant. %s.' % ble)
    if what == 'notify':
        return dict(ok=True, msg='Trimis.' if notify('test', '🔔 Test notificare', 'Notificările din aplicația Tesla funcționează.') else 'Salvat doar în istoric (nu e configurat webhook-ul).')
    return dict(ok=False, msg='necunoscut')


# ---------------------------------------------------------------- Profiler (flux live Fleet Telemetry: 200+ semnale, pe sesiuni scurte)
# Profiler (flux live Fleet Telemetry): mutat in features/profiler.py (PF, pf_*, tel_live, TEL_* se exporta pe S la init)


# ---------------------------------------------------------------- import din Tessie (vezi importer.py)
# (Import din Tessie: mutat in features/tessie_import.py)



# ---------------------------------------------------------------- notificari (cablu, incarcare gata, usi) -> telefon prin webhook Home Assistant + istoric in aplicatie
# (Notificari: mutat in features/notifications.py)



# ---------------------------------------------------------------- acces din internet (parola + cookie semnat)
import hashlib, html as html_mod, ipaddress          # noqa: E402,F401  (folosite si in server.py)
import core.auth as _core_auth                          # noqa: E402
_core_auth.S = sys.modules[__name__]            # functiile din core/auth.py citesc restul aplicatiei prin S, la apel
from core.auth import ACCESS, AUTH, FAILS, FAMILY_OK, LOGIN, ROLES, SESS, _JWKS, access_ok, lan_unprotected, login_html, sess_epoch, sess_make, sess_ok, sess_revoke_all          # noqa: E402,F401  (mutate in core/auth.py; re-exportate)

# ---------------------------------------------------------------- HTTP
_HC = [0.0, None, False]      # momentul, rezultatul, valid


def has_cars():
    """True/False = exista/nu exista masini; None = baza de date inaccesibila. Rezultatul se retine 10 s (3 s cand e None) ca o baza cazuta sa nu incetineasca fiecare cerere."""
    if DEMO_ONLY:
        return False
    now = time.time()
    if _HC[2] and now - _HC[0] < (3 if _HC[1] is None else 10):
        return _HC[1]
    try:
        v = bool(q('select 1 from cars limit 1'))
    except Exception:
        v = None  # DB inaccesibil
    _HC[:] = [now, v, True]
    return v


# Model 3 "Highland" (2024+) si Model Y "Juniper" (2025+): codurile actuale din configuratorul Tesla (caroserie, jante de baza, interior, vedere 3/4).
# Doar codurile care raspund (altfel serverul Tesla da 412); culorile fara cod valid cad pe cea mai apropiata.
COMPOSITOR = {
    '3': dict(model='m3', base='$MT367', wheel='$W38C', interior='$IBB8', view='STUD_FRONT34',
              paints={'PearlWhite': '$PPSW', 'StealthGrey': '$PN01', 'Quicksilver': '$PN00', 'RedMulticoat': '$PR01'}, fallback='$PN01'),
    'Y': dict(model='my', base='$MTY61', wheel='$WY18P', interior='$IBB6', view='FRONT34',
              paints={'PearlWhite': '$PPSW', 'SolidBlack': '$PBSB', 'DeepBlue': '$PPSB', 'DeepBlueMetallic': '$PPSB', 'StealthGrey': '$PN01', 'Quicksilver': '$PN00', 'RedMulticoat': '$PR01'}, fallback='$PN01'),
}


def compositor_url(c, view=None):
    """Poza 3/4 a masinii de la configuratorul Tesla (decupata pe masina), pentru Model 3 / Model Y; None pentru restul modelelor."""
    k = COMPOSITOR.get(str(c.get('model') or '').upper())
    if not k or str(cget('tesla_renders', 'TESLA_RENDERS', '1')).lower() not in ('1', 'true', 'yes', 'on'):           # 0 = nu cerem imagini de la Tesla (implicit in versiunea publica)
        return None
    paint = k['paints'].get(str(c.get('color') or ''), k['fallback'])
    return ('https://static-assets.tesla.com/configurator/compositor?context=design_studio_2&options=%s,%s,%s,%s&view=%s&model=%s&size=1920&bkba_opt=1&crop=1200,700,370,230&overlay=0&'
            % (k['base'], paint, k['wheel'], k['interior'], view or k['view'], k['model']))


def car_photo():
    """Fotografia de sus a masinii pusa de utilizator (/data/car.png, apoi static/car.png); None daca nu exista."""
    for f in (os.path.join(DATA_DIR, 'car.png'), os.path.join(STATIC, 'car.png')):
        if os.path.isfile(f):
            return f
    return None


CAR_TINT = {'StealthGrey': '#6e757e', 'Quicksilver': '#aeb6bf', 'SolidBlack': '#1c1f23', 'MidnightSilver': '#5b6168', 'MidnightSilverMetallic': '#5b6168',
            'DeepBlue': '#1f3f7a', 'DeepBlueMetallic': '#1f3f7a', 'RedMulticoat': '#b3202b', 'UltraRed': '#b3202b', 'SilverMetallic': '#aeb6bf', 'MidnightCherryRed': '#6b1230'}


def car_top(model, color):
    """Fotografia de sus a unui Model 3 / Y (static/car-m3/), revopsita in culoarea masinii (alb = poza neschimbata); None pentru S/X si necunoscut."""
    if str(model or '').upper() not in ('3', 'Y'):
        return None
    hx = CAR_TINT.get(str(color or ''))
    f = os.path.join(STATIC, 'car-m3', (hx[1:] if hx else 'white') + '.webp')
    return f if os.path.isfile(f) else None


def car_default_svg(svg, color):
    """Desenul generic al masinii (vedere de sus), colorat in culoarea masinii. Alb (PearlWhite / necunoscut) = desenul neschimbat."""
    hx = CAR_TINT.get(str(color or ''))
    if not hx:
        return svg
    r, g, b = (int(hx[i:i + 2], 16) for i in (1, 3, 5))
    mix = lambda t, k: '#%02x%02x%02x' % tuple(round(v + (t - v) * k) for v in (r, g, b))
    stops = (mix(0, .16), mix(255, .2), mix(0, .2))
    gradient = re.search(rb'<linearGradient id="b".*?</linearGradient>', svg, re.S)
    if not gradient:
        return svg
    n = [0]

    def sub(m):
        n[0] += 1
        return b'stop-color="' + stops[min(n[0] - 1, 2)].encode() + b'"'
    return svg[:gradient.start()] + re.sub(rb'stop-color="#[0-9a-fA-F]{3,6}"', sub, gradient.group(0)) + svg[gradient.end():]


def car_image(c):
    """Imaginea masinii e servita la /car.png: /data/car.png (a utilizatorului), apoi static/car.png, apoi desenul generic car-default.svg."""
    return '/car.png'


def live_for(car_id):
    return dict(LIVE.get(car_id, {}))


TPMS_NONE = {}                                    # masina -> cand am constatat ca nu a raportat NICIODATA presiuni (TPMS indirect, ex. Model 3 RWD 2026); reverificam din 6 in 6 ore


def api_state():
    cl = has_cars()
    if cl:
        out = []
        for c in cars():
            lv = live_for(c['id'])
            if not lv:
                p = q("select date, latitude, longitude, battery_level, usable_battery_level, ideal_battery_range_km, est_battery_range_km, rated_battery_range_km, odometer, outside_temp, inside_temp, "
                      "tpms_pressure_fl, tpms_pressure_fr, tpms_pressure_rl, tpms_pressure_rr, is_climate_on from positions where car_id=%s order by date desc limit 1", (c['id'],))
                if p:
                    lv = {k: v for k, v in p[0].items() if k != 'date'}
                    lv['since'] = p[0]['date']
                    lv['state'] = 'offline'
            if lv.get('tpms_pressure_fl') is None and time.time() - TPMS_NONE.get(c['id'], 0) > 6 * 3600:
                try:
                    tp = q("select tpms_pressure_fl, tpms_pressure_fr, tpms_pressure_rl, tpms_pressure_rr, date from positions "
                           "where car_id=%s and tpms_pressure_fl is not null order by date desc limit 1", (c['id'],))
                    if tp:
                        lv = dict(lv, **{k: v for k, v in tp[0].items() if k.startswith('tpms_')})
                        lv['tpms_date'] = tp[0]['date']
                        TPMS_NONE.pop(c['id'], None)
                    elif lv.get('battery_level') is not None:
                        TPMS_NONE[c['id']] = time.time()                       # masina raporteaza alte date, dar niciodata presiuni: nu mai scanam istoricul la fiecare cerere
                except Exception:
                    pass
            if any(lv.get('tpms_pressure_' + k) is not None for k in ('fl', 'fr', 'rl', 'rr')):
                TPMS_NONE.pop(c['id'], None)
            c['tpms'] = 'none' if c['id'] in TPMS_NONE and lv.get('tpms_pressure_fl') is None else 'ok'
            try:
                c['sleep'] = sleep_info(c['id'])
            except Exception:
                c['sleep'] = None
            c['live'] = lv
            c['image'] = car_image(c)
            c['photo'] = bool(car_photo() or car_top(c.get('model'), c.get('color')))        # poza de sus (a utilizatorului sau a Modelului 3); fara ea, vederea implicita e randarea 3/4 Tesla
            c['image34'] = compositor_url(c) if not os.environ.get('CAR_OPTIONS') else None                 # vederea 3/4 (Model 3 / Y)
            c['live_age'] = (time.time() - LIVE_TS[c['id']]) if c['id'] in LIVE_TS else None
            out.append(c)
        return dict(demo=False, cars=out, links=LINKS, mqtt=bool(LIVE), lan_open=lan_unprotected(), currency=CURRENCY, app=app_brief(), tessie=bool(globals().get('tessie_has_data') and tessie_has_data()))
    return dict(demo=True, public_demo=DEMO_ONLY, cars=[dict(DEMO_CAR, live=DEMO_LIVE, live_age=0, image=car_image(DEMO_CAR), photo=bool(car_photo() or car_top(DEMO_CAR.get('model'), DEMO_CAR.get('color'))), image34=compositor_url(DEMO_CAR), sleep=DEMO_SLEEP)],
                links=({} if DEMO_ONLY else LINKS), mqtt=False, db_error=(cl is None and not DEMO_ONLY), lan_open=lan_unprotected(), currency=CURRENCY, app=app_brief())


CSP = os.environ.get('CSP') or (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob: https://tile.openstreetmap.org https://tiles.openfreemap.org https://static-assets.tesla.com; "
    "connect-src 'self' https://tile.openstreetmap.org https://tiles.openfreemap.org https://api.open-meteo.com https://archive-api.open-meteo.com; "
    "worker-src 'self' blob:; child-src blob:; font-src 'self' data:; manifest-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'")
SEC_HEADERS = [('Content-Security-Policy', CSP if 'frame-ancestors' in CSP else CSP + "; frame-ancestors 'none'"), ('X-Frame-Options', 'DENY'), ('X-Content-Type-Options', 'nosniff'), ('Referrer-Policy', 'strict-origin-when-cross-origin'),
               ('Permissions-Policy', 'geolocation=(), camera=(), microphone=(), payment=()')]


class NotFound(Exception):
    pass


# ---- extensii: modulele din features/ isi inregistreaza rute, hook-uri si sarcini de fundal
ROUTES = {}                      # (metoda, cale) -> (functie, optiuni)
PREFIX_ROUTES = []               # [(metoda, prefix, functie, optiuni)], cele mai lungi prefixe primele
MQTT_HOOKS = []                  # fn(car, key, vechi, nou, cunoscut) - in thread-ul MQTT, trebuie sa fie rapide
NOTIFY_SINKS = []                # fn(kind, title, msg, data) - receptori suplimentari de notificari (push, Telegram)
AUDIT_HOOKS = []                 # fn(kind, **kw)
BG_TASKS = []                    # sarcini de fundal pornite (supravegheat) la start
PUBLIC_ROUTES = []               # fn(handler, cale, parametri) -> (cod, corp, content-type[, csp]) sau None - pe portul PUBLIC (fara autentificare: modulul isi face singur verificarile)
CTX = threading.local()          # CTX.actor = cine a dat comanda (user:rol / rule:id / system)
FEATURES_FAILED = {}              # module din features/ care nu au pornit: {nume: eroare} (setat de features.load, vizibil in /api/health)
OWN = None                       # baza de date proprie (features.store.Store), setata de features.load()
PLACES = None                    # features.places: match(lat, lon) -> loc salvat cu pret pe kWh
ENERGYSRC = None                 # features.energysrc: originea energiei din casa (retea / solar / baterie) pe minute, pentru costul real al incarcarilor
CREDITS = None                   # features.credits: adjust(rand, date_salvate) -> costul real dupa creditul cumparat la furnizor (sau None)
INET = None                       # features.inet: HTTPS direct din internet (Let's Encrypt + DuckDNS)
INET_TLS = None                   # contextul TLS al listenerului public (pus de features.inet); None = HTTP simplu
STATION_LINK = None                # features.stations: asociaza o incarcare cu statia ei (doar daca exista o sursa de statii)
DRIVECOST = None                  # features.drivecost: annotate(car, curse) adauga costul electric / termic / echivalentul in l/100 km
TAGS = None                      # features.tags: ids(kind, nume) si attach(kind, randuri) pentru filtrarea/afisarea tag-urilor


class Raw:
    """Raspuns binar dintr-o ruta de modul: fie `body` (bytes), fie `path` (fisier trimis in bucati; sters dupa trimitere daca delete=True)."""
    def __init__(self, body=None, path=None, ctype='application/octet-stream', headers=None, code=200, delete=False):
        self.body, self.path, self.ctype, self.headers, self.code, self.delete = body, path, ctype, headers or {}, code, delete


def route(method, path, pin=False, role='user', prefix=False, db=False, family_names=None):
    """Inregistreaza o ruta: role = 'any' (orice utilizator autentificat), 'user' (nu viewer), 'family' (family+admin), 'admin'. pin=True cere PIN-ul (POST).
    db=True: ruta citeste din Postgres-ul TeslaMate; daca baza nu raspunde, cererea primeste 503 (DBDown), nu date demo.
    family_names: multime de nume (ultimul segment al caii) pe care rolul `family` le poate apela chiar daca ruta cere `admin` (comenzile masinii)."""
    def deco(fn):
        o = dict(pin=pin, role=role, db=db, family_names=family_names)
        if prefix:
            PREFIX_ROUTES.append((method, path, fn, o))
            PREFIX_ROUTES.sort(key=lambda r: -len(r[1]))
        else:
            ROUTES[(method, path)] = (fn, o)
        return fn
    return deco


def route_lookup(method, path):
    r = ROUTES.get((method, path))
    if r:
        return r
    for m, pre, fn, o in PREFIX_ROUTES:
        if m == method and path.startswith(pre):
            return fn, o
    return None


@route('POST', '/api/logout_all', pin=True, role='admin')
def _logout_all(h, b):
    sess_revoke_all()
    log('audit: toate sesiunile cu parola au fost revocate')
    return dict(ok=True)


def audit(kind, **kw):
    for fn in list(AUDIT_HOOKS):
        try:
            fn(kind, **kw)
        except Exception as e:  # noqa
            log('audit hook: %s' % e)



# Un `viewer` (un email din Access care nu e administrator si nu e in ROLES) vede doar starea live si informatiile aplicatiei. Orice alta ruta GET /api/* cere cel putin rolul
# 'user', la fel ca rutele din features/ (care il cereau deja): inainte, rutele vechi (curse, incarcari, prezentare, somn, profiler...) nu verificau rolul si un viewer le citea.
VIEWER_GET_OK = ('/api/health', '/api/state', '/api/stream', '/api/version', '/api/changelog', '/api/config', '/api/fleet/status')


def viewer_may_get(path):
    return path in VIEWER_GET_OK
PINF = {}                       # ip -> [momente cu PIN gresit]
PIN_LOCK = threading.Lock()
FAILS_LOCK = threading.Lock()


def allowed_hosts():
    """Numele cu care se poate deschide aplicatia din reteaua locala (pe langa IP-uri, localhost, .local...): Setari -> Securitate (sau ALLOWED_HOSTS), adresa aplicatiei si domeniul DuckDNS."""
    out = {x.strip().lower() for x in re.split(r'[,\s;]+', str(cget('allowed_hosts', 'ALLOWED_HOSTS', ''))) if x.strip()}
    if APPURL:
        out.add((urlparse(APPURL).hostname or '').lower())
    if INET and INET.fqdn():
        out.add(INET.fqdn())
    return out


class H(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.0'
    timeout = 30                 # socket: o conexiune care nu trimite nimic nu mai tine un thread la nesfarsit
    role = 'admin'

    def log_message(self, *a):
        pass

    def via_internet(self):
        return _core_auth.via_internet(self)

    def run_route(self, r, data):
        fn, o = r
        need = o['role']
        if DEMO_ONLY and need == 'admin':
            return self.send_json(dict(ok=False, reason='Indisponibil în demonstrație.'), 403)      # instanta publica: rutele de administrare ale modulelor (backup, zone, linkuri) nu raspund
        if not authz.route_allows(self.role, o, self.path.split('?', 1)[0]):
            return self.send_json(dict(ok=False, reason='Nu ai permisiunea pentru această acțiune (rol: %s).' % self.role), 403)
        if o.get('db') and has_cars() is None:
            raise DBDown()                                # baza TeslaMate nu raspunde: eroare 503, NU date demo
        CTX.actor = 'user:%s' % self.role                 # comenzile pornite din rute de module (valet, handoff...) se jurnalizeaza pe utilizator, nu pe "system"
        try:
            res = fn(self, data)
        finally:
            CTX.actor = 'system'
        if isinstance(res, Raw):
            return self.send_raw(res)
        if isinstance(res, tuple):                        # (corp, cod HTTP) pentru rutele care raspund cu alt cod decat 200
            return self.send_json(res[0], res[1])
        return self.send_json(dict(ok=True) if res is None else res)

    def send_raw(self, r):
        size = os.path.getsize(r.path) if r.path else len(r.body or b'')
        try:
            self.send_response(r.code)
            self.send_header('Content-Type', r.ctype)
            self.send_header('Content-Length', str(size))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            for k, v in r.headers.items():
                self.send_header(k, v)
            self.end_headers()
            if r.path:
                with open(r.path, 'rb') as f:
                    while True:
                        chunk = f.read(1 << 16)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
            else:
                self.wfile.write(r.body or b'')
        finally:
            if r.path and r.delete:
                try:
                    os.remove(r.path)
                except OSError:
                    pass

    def host_ok(self):
        return _core_auth.host_ok(self)

    def host_msg(self):
        return _core_auth.host_msg(self)

    def origin_ok(self):
        return _core_auth.origin_ok(self)

    def client_ip(self):
        return _core_auth.client_ip(self)

    def read_body(self, limit=1 << 20):
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            raise ValueError('Content-Length invalid')
        if n < 0 or n > limit:
            raise ValueError('corpul cererii e prea mare')
        return self.rfile.read(n) if n else b''

    def pin_check(self):
        """(ok, motiv, cod HTTP). Max. 5 PIN-uri gresite / 10 min per IP si 30 in total (core/auth.py)."""
        return _core_auth.pin_check(self)

    def private_peer(self):
        return _core_auth.private_peer(self)

    def authed(self):
        p = _core_auth.authenticate(self)
        if p is None:
            return False
        if p.role:
            self.role = p.role                      # rolul vine doar din Cloudflare Access; altfel ramane cel implicit
        return True

    def lang(self):
        return (self.headers.get('Accept-Language') or 'en')[:2]

    def page(self, code, html, extra=None):
        b = html.encode()
        self.send_response(code)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        for k, v in SEC_HEADERS:
            self.send_header(k, v)
        self.send_header('Content-Length', str(len(b)))
        for k, v in (extra or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def do_login(self):
        t = LOGIN['ro' if self.lang().lower().startswith('ro') else 'en']
        ip, now = self.client_ip(), time.time()
        if not AUTH['pw']:
            return self.page(403, login_html(self.lang(), t['off']))
        with FAILS_LOCK:                                       # rezervam incercarea inainte de verificare: cererile paralele nu mai trec de limita
            for k in list(FAILS):
                FAILS[k] = [x for x in FAILS[k] if now - x < 600]
                if not FAILS[k]:
                    del FAILS[k]
            if len(FAILS.get(ip, [])) >= 5 or sum(len(v) for v in FAILS.values()) >= 50:
                return self.page(429, login_html(self.lang(), t['lock']))
            FAILS.setdefault(ip, []).append(now)
        try:
            form = parse_qs(self.read_body(4096).decode('utf-8', 'replace'))
        except ValueError:
            return self.page(400, login_html(self.lang(), t['bad']))
        pw = (form.get('password') or [''])[0]
        if secrets.compare_digest(pw.encode('utf-8', 'replace'), AUTH['pw'].encode('utf-8', 'replace')):
            with FAILS_LOCK:
                FAILS.pop(ip, None)
            ck = 'sess=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Strict%s' % (sess_make(), 30 * 86400, '; Secure' if self.via_internet() else '')
            self.send_response(303)
            self.send_header('Location', '/')
            self.send_header('Set-Cookie', ck)
            self.end_headers()
            return
        log('audit: parola gresita ip=%s' % ip)
        return self.page(401, login_html(self.lang(), t['bad']))

    def send_json(self, obj, code=200):
        self._sent = (code, obj)                          # pentru modul umbra al deciziei de acces (core/authz.py)
        b = json.dumps(obj, default=str).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def shadow_authz(self, method):
        """Mod umbra: compara decizia de acces calculata de core.authz cu raspunsul dat de codul vechi (nu schimba nimic in raspuns)."""
        try:
            sent = getattr(self, '_sent', None)
            if DEMO_ONLY or not sent or not hasattr(self, 'path'):
                return
            p = urlparse(self.path).path
            r = route_lookup(method, p)
            authz.compare(self.role, method, p, r[1] if r else None, VIEWER_GET_OK, FAMILY_OK, sent[0], sent[1], log)
        except Exception as e:  # noqa
            log('authz shadow: %s' % e)

    def do_GET(self):
        self._sent = None
        try:
            return self.do_GET_main()
        finally:
            self.shadow_authz('GET')

    def do_POST(self):
        self._sent = None
        try:
            return self.do_POST_main()
        finally:
            self.shadow_authz('POST')

    def do_GET_main(self):
        u = urlparse(self.path)
        a = {k: v[0] for k, v in parse_qs(u.query).items()}
        p = u.path
        if not self.host_ok():
            return self.send_json(dict(error='host', reason=self.host_msg()), 421)
        if p == '/login':
            return self.page(200, login_html(self.lang()))
        if p == '/logout':
            self.send_response(303)
            self.send_header('Location', '/login')
            self.send_header('Set-Cookie', 'sess=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict')
            self.end_headers()
            return
        if p != '/api/health' and not self.authed():
            if p.startswith('/api/'):
                return self.send_json(dict(error='auth'), 401)
            return self.page(401, login_html(self.lang()))
        try:
            if self.role == 'viewer' and p.startswith('/api/') and not viewer_may_get(p):
                return self.send_json(dict(error='forbidden', reason='Nu ai permisiunea pentru această pagină (rol: viewer).'), 403)
            if p == '/api/health':
                db = True if DEMO_ONLY else (has_cars() is not None)
                if not self.authed():                         # fara autentificare: doar starea (healthcheck-ul Docker), fara versiune/fire de executie
                    return self.send_json(dict(ok=db, db=db), 200 if db else 503)
                return self.send_json(dict(ok=db, db=db, version=APP_VERSION, mqtt=(MQ_STATE['up'] if MQ['host'] else None), threads={k: t.is_alive() for k, t in THREADS.items()}, modules=dict(loaded=len(FEATURES), failed=FEATURES_FAILED), authz_shadow=dict(authz.SHADOW), context_undeclared=APPCTX.report()), 200 if db else 503)
            if p == '/api/state':
                d = api_state()
                d['role'] = self.role
                return self.send_json(d)
            if p == '/api/stream':
                return self.stream()
            if p == '/api/profiler/stream':
                return self.stream(PF['clients'])
            if p == '/api/profiler/export.csv':
                b = pf_csv().encode()
                self.send_response(200)
                self.send_header('Content-Type', 'text/csv; charset=utf-8')
                self.send_header('Content-Disposition', 'attachment; filename="profiler.csv"')
                self.send_header('Content-Length', str(len(b)))
                self.end_headers()
                self.wfile.write(b)
                return
            if p.startswith('/api/fleet/') and DEMO_ONLY:
                return self.send_json(dict(error='disabled in demo'), 404)
            if p == '/api/fleet/status':
                return self.send_json(fleet_status())
            if p == '/api/fleet/login':
                if self.role != 'admin':
                    return self.send_json(dict(error='Doar administratorul poate conecta contul Tesla.'), 403)
                if not (FL['cid'] and FL['domain']):
                    return self.send_json(dict(error='Fleet API nu e configurat.'), 400)
                self.send_response(302)
                self.send_header('Location', login_url())
                self.end_headers()
                return
            r = route_lookup('GET', p)
            if r:
                return self.run_route(r, a)
            if p.startswith('/api/'):
                return self.send_json(dict(error='not found'))           # rutele GET /api/* sunt inregistrate in features/legacy_api.py (si in module)
        except DBDown:
            return self.send_json(dict(error='db', reason='Baza de date TeslaMate nu răspunde.'), 503)
        except NotFound:
            return self.send_json(dict(error='not found'), 404)
        except (ValueError, TypeError) as e:                     # parametri gresiti (int('abc') etc.): 400, nu 500
            log('GET %s: cerere invalida: %s' % (p, e), flush=True)
            return self.send_json(dict(error='cerere invalidă', reason=str(e)[:120]), 400)
        except Exception as e:  # noqa
            log('GET %s: %s' % (p, e), flush=True)
            return self.send_json(dict(error='eroare internă'), 500)
        return self.static(p, a)

    def do_POST_main(self):
        u = urlparse(self.path)
        if not self.host_ok():
            return self.send_json(dict(ok=False, reason=self.host_msg()), 421)
        if not self.origin_ok():
            return self.send_json(dict(ok=False, reason='Origine interzisă.'), 403)
        if u.path == '/api/profiler/ingest':
            tok = os.environ.get('INGEST_TOKEN', '')
            if not tok or not secrets.compare_digest(self.headers.get('X-Ingest-Token', '').encode('utf-8', 'replace'), tok.encode('utf-8', 'replace')):
                return self.send_json(dict(ok=False), 401)
            try:
                pf_ingest((json.loads(self.read_body(2_000_000) or b'{}')).get('records') or [])
            except Exception as e:  # noqa
                log('profiler ingest: %s' % e, flush=True)
                return self.send_json(dict(ok=False, error='cerere invalidă'), 400)
            return self.send_json(dict(ok=True))
        if DEMO_ONLY and u.path in ('/api/profiler/start', '/api/profiler/stop'):
            try:
                raw = self.read_body(65536)
                body = json.loads(raw) if raw else {}
                return self.send_json(pf_start(1, body.get('profile'), body.get('minutes', 5)) if u.path.endswith('start') else pf_stop())
            except RuntimeError as e:
                return self.send_json(dict(ok=False, reason=str(e)[:300]), 400)
            except Exception as e:  # noqa
                log('profiler demo: %s' % e, flush=True)
                return self.send_json(dict(ok=False, reason='cerere invalidă'), 400)
        if DEMO_ONLY:
            return self.send_json(dict(ok=False, reason='demo'), 403)
        if u.path == '/login':
            return self.do_login()
        if not self.authed():
            return self.send_json(dict(ok=False, reason='auth'), 401)
        try:
            if not self.headers.get('Content-Type', '').lower().startswith('application/json'):
                return self.send_json(dict(ok=False, reason='Content-Type trebuie să fie application/json.'), 415)
            raw = self.read_body()
            body = json.loads(raw) if raw else {}
            if not isinstance(body, dict):
                raise ValueError('se aștepta un obiect JSON')
            r = route_lookup('POST', u.path)
            if r and not r[1]['pin']:
                return self.run_route(r, body)
            if self.role == 'viewer':
                return self.send_json(dict(ok=False, reason='Nu ai permisiunea pentru această acțiune (rol: viewer).'), 403)
            # Actualizarea din aplicatie merge si cat timp nu ai setat inca un PIN (administratorul e deja verificat mai sus); cu PIN setat se cere ca oricare alta comanda.
            pin_free = u.path in ('/api/update/check', '/api/update/apply') and not FL['pin'] and self.role == 'admin'
            pok, why, pcode = (True, '', 200) if pin_free else self.pin_check()
            if not pok:
                return self.send_json(dict(ok=False, reason=why), pcode)
            if r and r[1]['pin']:
                return self.run_route(r, body)
            # cale necunoscuta: rolurile mai mici decat admin primesc 403 inaintea lui 404 (ca inainte de mutarea rutelor in features/legacy_api.py)
            if self.role != 'admin':
                return self.send_json(dict(ok=False, reason='Nu ai permisiunea pentru această acțiune (rol: %s).' % self.role), 403)
        except ValueError as e:
            return self.send_json(dict(ok=False, reason='Cerere invalidă: %s' % e), 400)
        except NotFound:
            return self.send_json(dict(ok=False, reason='Nu există.'), 404)
        except KeyError as e:
            return self.send_json(dict(ok=False, reason='Cerere invalidă: lipsește câmpul %s' % e), 400)
        except RuntimeError as e:                         # mesajele RuntimeError sunt scrise pentru utilizator ("contul Tesla nu e autorizat", "baza e ocupata"...)
            log('POST %s: %s' % (u.path, e), flush=True)
            return self.send_json(dict(ok=False, reason=str(e)[:300]), 500)
        except Exception as e:  # noqa                    # SQL / cai de fisiere / biblioteci: doar in jurnal, clientul primeste un mesaj general
            log('POST %s: %s: %s' % (u.path, type(e).__name__, e), flush=True)
            return self.send_json(dict(ok=False, reason='Eroare internă (detalii în jurnalul aplicației).'), 500)
        return self.send_json(dict(error='not found'), 404)

    def stream(self, group=None):
        group = CLIENTS if group is None else group
        qu = queue.Queue(maxsize=500)
        with CLOCK:
            if len(CLIENTS) + len(PF['clients']) >= int(os.environ.get('MAX_SSE', '60')):
                self.send_response(503)
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            group.add(qu)
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Accel-Buffering', 'no')
        self.end_headers()
        try:
            self.wfile.write(b'retry: 3000\n\n')
            self.wfile.flush()
            while True:
                try:
                    m = qu.get(timeout=15)
                    self.wfile.write(b'data: ' + json.dumps(m).encode() + b'\n\n')
                except queue.Empty:
                    self.wfile.write(b': ping\n\n')
                self.wfile.flush()
        except Exception:
            pass
        finally:
            with CLOCK:
                group.discard(qu)

    def static(self, p, a=None):
        if p in ('/', ''):
            p = '/index.html'
        f = os.path.normpath(os.path.join(STATIC, p.lstrip('/')))
        if p == '/car.png':
            f = car_photo() or car_top((a or {}).get('m'), (a or {}).get('c')) or os.path.join(STATIC, 'car-default.svg')
        elif not (f == STATIC or f.startswith(STATIC + os.sep)):
            f = ''
        if not f or not os.path.isfile(f):
            self.send_response(404)
            self.end_headers()
            return
        ct = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml',
              '.json': 'application/json', '.webmanifest': 'application/manifest+json', '.png': 'image/png', '.webp': 'image/webp'}.get(os.path.splitext(f)[1], 'application/octet-stream')
        b = open(f, 'rb').read()
        if p == '/car.png' and f.endswith('.svg'):
            b = car_default_svg(b, (a or {}).get('c'))
        cc = 'no-cache'
        if os.path.basename(f) == 'index.html':          # scripturile/stilurile primesc ?v=<amprenta>: un telefon cu o copie veche in memorie nu le mai poate refolosi
            v = static_build()
            b = re.sub(rb'(src|href)="((?!https?:|/)[\w./-]+\.(?:js|css))"', lambda m: m.group(1) + b'="' + m.group(2) + b'?v=' + v.encode() + b'"', b)
            cc = 'no-store'
        elif p != '/car.png' and (a or {}).get('v') == static_build():
            cc = 'public, max-age=31536000, immutable'       # adresa poarta amprenta curenta: continutul ei nu se mai schimba, deci browserul nu mai intreaba deloc
        b, enc, etag = static_encode(b, ct, self.headers.get('Accept-Encoding', ''))
        if self.headers.get('If-None-Match') and etag in [x.strip() for x in self.headers.get('If-None-Match').split(',')]:
            self.send_response(304)                          # copia din browser e buna: fara corp
            self.send_header('ETag', etag)
            self.send_header('Cache-Control', cc)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header('Content-Type', ct)
        self.send_header('Cache-Control', cc)
        self.send_header('ETag', etag)
        self.send_header('Vary', 'Accept-Encoding')
        if enc:
            self.send_header('Content-Encoding', enc)
        for k, v in SEC_HEADERS:
            self.send_header(k, v)
        self.send_header('Content-Length', str(len(b)))
        self.end_headers()
        self.wfile.write(b)


class PublicH(BaseHTTPRequestHandler):
    """Singurul lucru expus public (prin tunel): cheia publica Tesla + callback-ul OAuth. Nimic altceva."""
    protocol_version = 'HTTP/1.0'
    timeout = 30

    def log_message(self, *a):
        pass

    def out(self, code, body, ct='text/plain; charset=utf-8', csp=None):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header('Content-Type', ct)
        self.send_header('Content-Length', str(len(b)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', csp or "default-src 'none'; style-src 'unsafe-inline'")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == '/.well-known/appspecific/com.tesla.3p.public-key.pem' and os.path.isfile(KEYPUB):
            return self.out(200, open(KEYPUB, 'rb').read(), 'application/x-pem-file')
        if u.path == '/auth/callback':
            a = {k: v[0] for k, v in parse_qs(u.query).items()}
            if a.get('code') and a.get('state'):
                ok, msg = oauth_callback(a['code'], a['state'])
            else:
                ok, msg = False, a.get('error_description') or a.get('error') or 'Lipseste codul de autorizare.'
            msg = html_mod.escape(msg)
            html = ('<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">'
                    '<body style="font-family:system-ui;background:#0b0d10;color:#eceff3;padding:40px;text-align:center">'
                    '<h2>%s %s</h2><p style="color:#8f99a4">Poti inchide pagina si reveni in aplicatie.</p>' % ('&#10003;' if ok else '&#9888;', msg))
            return self.out(200 if ok else 400, html, 'text/html; charset=utf-8')
        for fn in list(PUBLIC_ROUTES):
            try:
                r = fn(self, u.path, {k: v[0] for k, v in parse_qs(u.query).items()})
            except Exception as e:  # noqa
                log('ruta publica: %s' % e)
                return self.out(500, 'eroare')
            if r:
                return self.out(*r)
        return self.out(404, 'not found')

    def do_POST(self):
        return self.out(405, 'method not allowed')


class HS(H):
    """Handler al listenerului HTTPS direct din internet (Setari -> Securitate -> Acces direct din internet): aceeasi aplicatie, dar fara incredere in nicio informatie din cerere:
    antetele Cloudflare / X-Forwarded-For se ignora, IP-ul clientului e cel al conexiunii, Host-ul trebuie sa fie domeniul tau, Origin-ul se verifica, iar fara parola nu se serveste nimic.
    Pe langa aplicatie raspunde si la rutele publice (cheia Tesla, callback-ul OAuth, linkurile de partajare)."""
    out = PublicH.out

    def via_internet(self):
        return True

    def client_ip(self):
        return self.client_address[0]

    def host_ok(self):
        h = (self.headers.get('Host') or '').strip().lower()
        host = h.rsplit(':', 1)[0] if (':' in h and not h.startswith('[')) else h
        return bool(host) and host in allowed_hosts()

    def origin_ok(self):
        o = self.headers.get('Origin')
        return not o or (urlparse(o).netloc or '').lower() == (self.headers.get('Host') or '').strip().lower()

    def end_headers(self):
        self.send_header('Strict-Transport-Security', 'max-age=15552000')
        super().end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        if not self.host_ok():
            return self.send_json(dict(error='host', reason=self.host_msg()), 421)
        if u.path in ('/.well-known/appspecific/com.tesla.3p.public-key.pem', '/auth/callback'):
            return PublicH.do_GET(self)
        a = {k: v[0] for k, v in parse_qs(u.query).items()}
        for fn in list(PUBLIC_ROUTES):
            try:
                r = fn(self, u.path, a)
            except Exception as e:  # noqa
                log('ruta publica: %s' % e)
                return self.out(500, 'eroare')
            if r:
                return self.out(*r)
        return H.do_GET(self)


class TlsServer(ThreadingHTTPServer):
    """Server HTTPS pentru internet: handshake-ul TLS se face in firul conexiunii (cu timeout), nu in bucla de accept, si numarul de conexiuni simultane e limitat."""
    daemon_threads = True
    request_queue_size = 64
    max_conn = 80

    def __init__(self, addr, handler, holder):
        super().__init__(addr, handler)
        self.holder = holder
        self.sem = threading.BoundedSemaphore(self.max_conn)

    def process_request(self, request, client_address):
        if not self.sem.acquire(blocking=False):
            return self.shutdown_request(request)                       # prea multe conexiuni deschise: refuzam
        try:
            super().process_request(request, client_address)
        except Exception:  # noqa
            self.sem.release()
            raise

    def finish_request(self, request, client_address):
        try:
            request.settimeout(15)
            tls = self.holder.ctx.wrap_socket(request, server_side=True)
        except Exception:  # noqa
            self.sem.release()
            return                                                      # handshake esuat (client vechi, scanner...): nimic de raportat
        try:
            if tls.selected_alpn_protocol() == 'acme-tls/1' or getattr(self.holder, 'challenge_only', False):
                return                                                  # validare Let's Encrypt (TLS-ALPN-01) sau emitere in curs: handshake-ul a fost tot raspunsul, aplicatia nu se serveste
            self.RequestHandlerClass(tls, client_address, self)
        finally:
            try:
                self.linger_close(tls)
            finally:
                self.sem.release()

    @staticmethod
    def linger_close(tls):
        """Inchidere "cu asteptare": FIN dupa raspuns, apoi golim ce mai trimite clientul (de ex. corpul unui POST respins devreme cu 401/403/421) si abia apoi inchidem. Fara asta, date
        necitite la close() fac TCP sa trimita RST si clientul poate pierde raspunsul."""
        try:
            tls.shutdown(socket.SHUT_WR)
            tls.settimeout(1.0)
            left = 262144
            while left > 0:
                c = tls.recv(8192)
                if not c:
                    break
                left -= len(c)
        except (OSError, ssl.SSLError):
            pass
        finally:
            try:
                tls.close()
            except OSError:
                pass


PUBLIC = dict(srv=None, mode='http')


def serve_public():
    """Portul public: HTTP simplu cu rutele publice (implicit) sau HTTPS cu aplicatia intreaga, daca features.inet are un certificat gata (public_restart() il reporneste in celalalt mod)."""
    port = int(os.environ.get('PUBLIC_PORT', '4101'))
    PUBLIC['stop'] = False
    while not PUBLIC.get('stop'):
        holder = INET_TLS if (INET_TLS is not None and getattr(INET_TLS, 'ctx', None) is not None) else None
        srv = TlsServer(('0.0.0.0', port), HS, holder) if holder else ThreadingHTTPServer(('0.0.0.0', port), PublicH)
        PUBLIC.update(srv=srv, mode='tls' if holder else 'http')
        log('port public %d: %s' % (port, 'HTTPS (acces direct din internet)' if holder else 'HTTP (rute publice)'), flush=True)
        try:
            srv.serve_forever()
        finally:
            srv.server_close()
        if not PUBLIC.get('stop'):
            time.sleep(0.3)


def public_restart():
    """Opreste listenerul public; serve_public() il porneste din nou in modul potrivit (HTTP / HTTPS)."""
    s = PUBLIC.get('srv')
    if s:
        threading.Thread(target=s.shutdown, daemon=True).start()


cfg_load()
apply_config()


THREADS = {}

import features                                        # noqa: E402  (modulele isi inregistreaza rutele/hook-urile la incarcare)
FEATURES = features.load(sys.modules[__name__])


def supervise(fn):
    """Porneste fn intr-un thread si o relanseaza (cu pauza 2..60 s) daca iese cu exceptie; iesirea normala (ex. fara MQTT configurat) nu se relanseaza."""
    def run():
        delay = 2
        while True:
            try:
                fn()
                return
            except Exception as e:  # noqa
                log('thread %s a cazut: %s' % (fn.__name__, e))
                time.sleep(delay)
                delay = min(delay * 2, 60)
    t = threading.Thread(target=run, daemon=True, name=fn.__name__)
    t.start()
    THREADS[fn.__name__] = t
    return t


if __name__ == '__main__':
    log('pornit: demo=%s mqtt=%s ha=%s pin=%s parola=%s access=%s module=%s' % (DEMO_ONLY, bool(MQ['host']), bool(HA['url']), bool(FL['pin']), bool(AUTH['pw']), bool(ACCESS['team']), ','.join(FEATURES)))
    if not DEMO_ONLY:
        for fn in [mqtt_thread, rules_clock, pf_watch, la_loop, ble_state_loop, fuel_loop, update_loop, serve_public] + BG_TASKS:
            supervise(fn)
    ThreadingHTTPServer(('0.0.0.0', PORT), H).serve_forever()
