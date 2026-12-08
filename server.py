#!/usr/bin/env python3
"""TeslaMate UI (stil Tessie): backend. MQTT (live) + Postgres TeslaMate (istoric) -> JSON/SSE. Fara date demo cat timp TeslaMate nu are masini => mod DEMO."""
import sys, json, math, os, re, queue, random, secrets, threading, time, datetime as dt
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
import core.static as _core_static                    # noqa: E402
import core.sse as _core_sse                          # noqa: E402
_core_static.S = _core_sse.S = sys.modules[__name__]   # fisiere statice + SSE: citesc restul aplicatiei prin S, la apel
from core.static import static_build, static_encode    # noqa: E402,F401  (mutate in core/static.py; re-exportate)
import core.pg as _core_pg   # noqa: E402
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




def app_brief():
    return dict(version=APP_VERSION, commit=BUILD_COMMIT, build=static_build(), latest=UPD['latest'] if (update_enabled() and update_newer()) else '')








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
            if c['id'] in BTEMP:                                        # temperatura bateriei din Fleet Telemetry (features/profiler.py)
                lv = dict(lv, batt_temp=BTEMP[c['id']])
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
            r = route_lookup('GET', p)
            deny = authz.gate(self.role, 'GET', p, None if DEMO_ONLY else (r[1] if r else None), VIEWER_GET_OK, FAMILY_OK)       # decizia de rol: core/authz.py (aceeasi functie pe care o masoara modul umbra)
            if deny:
                return self.send_json(*deny)
            if p == '/api/health':
                db = True if DEMO_ONLY else (has_cars() is not None)
                if not self.authed():                         # fara autentificare: doar starea (healthcheck-ul Docker), fara versiune/fire de executie
                    return self.send_json(dict(ok=db, db=db), 200 if db else 503)
                return self.send_json(dict(ok=db, db=db, version=APP_VERSION, mqtt=(MQ_STATE['up'] if MQ['host'] else None), threads={k: t.is_alive() for k, t in THREADS.items()}, modules=dict(loaded=len(FEATURES), failed=FEATURES_FAILED), authz_shadow=dict(authz.SHADOW), context_undeclared=APPCTX.report(), db_pool=dict(_core_pg.STATS, on=_core_pg.POOL_ON, idle=len(_core_pg._IDLE))), 200 if db else 503)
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
                if not (FL['cid'] and FL['domain']):
                    return self.send_json(dict(error='Fleet API nu e configurat.'), 400)
                self.send_response(302)
                self.send_header('Location', login_url())
                self.end_headers()
                return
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
                return self.send_json(*authz.gate(self.role, 'POST', u.path, r[1] if r else None, VIEWER_GET_OK, FAMILY_OK))
            # Actualizarea din aplicatie merge si cat timp nu ai setat inca un PIN (administratorul e deja verificat mai sus); cu PIN setat se cere ca oricare alta comanda.
            pin_free = u.path in ('/api/update/check', '/api/update/apply') and not FL['pin'] and self.role == 'admin'
            pok, why, pcode = (True, '', 200) if pin_free else self.pin_check()
            if not pok:
                return self.send_json(dict(ok=False, reason=why), pcode)
            if r and r[1]['pin']:
                return self.run_route(r, body)
            # cale necunoscuta: rolurile mai mici decat admin primesc 403 inaintea lui 404 (ca inainte de mutarea rutelor in features/legacy_api.py)
            deny = authz.gate(self.role, 'POST', u.path, None, VIEWER_GET_OK, FAMILY_OK)
            if deny:
                return self.send_json(*deny)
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
        return _core_sse.stream(self, group)

    def static(self, p, a=None):
        return _core_static.serve_static(self, p, a)




import core.public as _core_public                    # noqa: E402
_core_public.S = sys.modules[__name__]
from core.public import PUBLIC, PublicH, public_restart, serve_public    # noqa: E402,F401  (mutate in core/public.py; re-exportate)
from core.tlsserver import TlsServer                  # noqa: E402,F401  (mutat in core/tlsserver.py; re-exportat)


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
