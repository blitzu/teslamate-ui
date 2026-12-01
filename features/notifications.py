"""Notificari (cablu, incarcare gata, usi), reguli de automatizare si Live Activities iOS. Mutat din server.py (B5); numele de server se citesc prin S la fiecare apel, ca inainte (globale ale lui server)."""
import datetime as dt
import os
import re
import secrets
import threading
import time
from core.logutil import log
from core.files import jload, jsave

S = None


NFILE = ''                                         # se stabileste in init(): S.DATA_DIR + '/notify.json'
NHOOK = os.environ.get('NOTIFY_WEBHOOK', '')
APPURL = os.environ.get('APP_URL', '').rstrip('/')
KIND_ROUTE = dict(plugged='#/charges', charge_done='#/charges', charge_cost='#/charges', door='#/car', update='#/car', low_batt='#/car', rule='#/auto', live='#/car', test='#/notifications', app_update='#/settings')


KIND_ACTIONS = {           # butoane pe notificarile obisnuite (Live Activity nu are butoane); executate de automatizarea din HA prin ESP32 BLE
    'plugged': [('TESLA_CHARGE_START', 'Pornește încărcarea'), ('TESLA_CHARGE_STOP', 'Oprește încărcarea'), ('TESLA_CABLE_RELEASE', 'Deblochează cablul')],
    'charge_done': [('TESLA_CABLE_RELEASE', 'Deblochează cablul'), ('TESLA_CLIMATE_ON', 'Pornește clima')],
    'door': [('TESLA_LOCK', 'Încuie mașina')],
}


def app_link(kind='live'):
    return (S.APPURL + '/' + S.KIND_ROUTE.get(kind, '#/car')) if S.APPURL else None
NDEFAULT = dict(plugged=True, charge_done=True, charge_cost=True, door=True, update=True, low_batt=True, live=True, live_drive=False, actions=True, app_update=True, away_only=False)
AWAY_KINDS = ('plugged', 'door')                                    # cu "doar in afara casei": notificarile astea (si cardurile 'open'/'plugged') nu se trimit cat masina e acasa


def at_home(car=None):
    lv = S.LIVE.get(car if car is not None else next(iter(S.LIVE), None), {}) or {}
    rx = 'acas|home'
    try:
        rx = S.ALERTS.cfg()['not_plugged_night']['home']
    except Exception:  # noqa
        pass
    return bool(re.search(rx, str(lv.get('geofence') or ''), re.I))
EVENTS = []          # cele mai noi primele, max 60
NLOCK = threading.Lock()
LAST_SENT = {}


def nset_load():
    try:
        return dict(S.NDEFAULT, **{k: bool(v) for k, v in (jload(NFILE, {}) or {}).items() if k in S.NDEFAULT})
    except Exception:
        return dict(S.NDEFAULT)


def nset_save(d):
    try:
        jsave(NFILE, d)
    except Exception as e:  # noqa
        log('notify save:', e, flush=True)


def notify(kind, title, msg, data=None, log=True):
    ev = dict(t=dt.datetime.utcnow().replace(microsecond=0).isoformat(), kind=kind, title=title, msg=msg)
    if log:
        with S.NLOCK:
            S.EVENTS.insert(0, ev)
            del S.EVENTS[60:]
    if kind in AWAY_KINDS and S.nset_load().get('away_only') and S.at_home():
        return False                                                        # acasa: nu trimitem (ramane in istoricul din aplicatie)
    if S.NHOOK:
        payload = dict(title=title, message=msg, kind=kind)
        if data is None:
            data = {}
            if S.app_link(kind):
                data['url'] = S.app_link(kind)                                # atingerea notificarii deschide aplicatia
            if kind in STATE_KINDS:
                data['tag'] = 'tesla_' + kind                                # poate fi inlocuita si stearsa automat cand evenimentul a trecut
            if KIND_ACTIONS.get(kind) and S.nset_load().get('actions', True):
                data['actions'] = [dict(action=a, title=t) for a, t in KIND_ACTIONS[kind]]
                data['tag'] = 'tesla_' + kind
        if data:
            payload['data'] = data
        threading.Thread(target=lambda: S.http(S.NHOOK, payload, timeout=10), daemon=True).start()
    for sink in list(S.NOTIFY_SINKS):
        threading.Thread(target=sink, args=(kind, title, msg, data), daemon=True).start()
    return bool(S.NHOOK) or bool(S.NOTIFY_SINKS)


def _once(kind, secs=90):
    now = time.time()
    if now - S.LAST_SENT.get(kind, 0) < secs:
        return False
    S.LAST_SENT[kind] = now
    return True


DOOR_LOCK_GRACE = 10                                                 # secunde de asteptat inainte de alerta "deschis cat masina e blocata"
OPEN_KEYS = {'doors_open': 'o ușă', 'trunk_open': 'portbagajul', 'frunk_open': 'frunk-ul', 'windows_open': 'un geam'}


STATE_KINDS = ('plugged', 'charge_done', 'door', 'low_batt', 'update')       # notificari care descriu o stare: dispar singure cand starea trece


def notify_clear_check(car, key, new):
    """Sterge de pe telefon notificarile al caror eveniment a trecut: cablu scos, usa inchisa, baterie refacuta, update instalat."""
    lv = S.LIVE.get(car, {})
    if key == 'plugged_in' and new is False:
        S.notify_clear('tesla_plugged', 'plugged')
        S.notify_clear('tesla_charge_done', 'charge_done')
    elif key in OPEN_KEYS and new is False and not any(lv.get(k) is True for k in OPEN_KEYS):
        S.notify_clear('tesla_door', 'door')
    elif key == 'battery_level' and isinstance(new, (int, float)) and new >= 20:
        S.notify_clear('tesla_low_batt', 'low_batt')
    elif key == 'update_available' and new is False:
        S.notify_clear('tesla_update', 'update')
    if key == 'plugged_in' and new is True:
        S.notify_clear('tesla_low_batt', 'low_batt')


COST_ASKED = 'cost_asked'                                            # id-urile incarcarilor pentru care am cerut deja costul (kv in baza proprie)


def charge_cost_check(car):
    """True cand s-a terminat treaba (notificare trimisa sau nu mai e nevoie); False cat timp incarcarea nu e inchisa de TeslaMate."""
    rows = S._charges_rows(car, 1, 0)
    if not rows or not rows[0].get('end_date') or (dt.datetime.utcnow() - S._dtp(rows[0]['end_date'])).total_seconds() > 40 * 60:
        return False                                               # ultima incarcare inchisa e veche: a noastra nu s-a inchis inca
    r = rows[0]
    if S.STATION_LINK:
        try:
            S.STATION_LINK(r)                                                # incarcarea tocmai inchisa: asociaz-o cu statia (furnizor + tarife), fara sa atingi costul; nu depinde de notificare
        except Exception as e:  # noqa
            log('asociere statie:', str(e)[:100], flush=True)
    if not S.nset_load().get('charge_cost', True):
        return True
    asked = S.OWN.kv_get(S.COST_ASKED, []) or []
    if r['id'] in asked:
        return True
    S.OWN.kv_set(S.COST_ASKED, (asked + [r['id']])[-50:])
    r = S.decorate([r])[0]
    if r.get('cost_manual') is not None or r.get('cost_eff') is not None or not (r.get('charge_energy_added') or 0) > 0.5:
        return True                                                # costul se stie deja (tarif / loc salvat / manual) sau incarcare neglijabila
    nm = (S.LIVE.get(car, {}) or {}).get('display_name') or 'Tesla'
    soc = ' (%s%% → %s%%)' % (r['start_soc'], r['end_soc']) if r.get('start_soc') is not None and r.get('end_soc') is not None else ''
    msg = '%s: +%s kWh%s la %s. Atinge ca să introduci costul — îl folosesc la costul curselor.' % (nm, nf1(r['charge_energy_added']), soc, r.get('name') or 'locație necunoscută')
    data = dict(path='#/charge/%s' % r['id'])
    if S.APPURL:
        data.update(url=S.APPURL + '/#/charge/%s' % r['id'], tag='tesla_charge_cost')
    S.notify('charge_cost', '💶 Cât a costat încărcarea?', msg, data)
    return True


def charge_cost_prompt(car):
    """Dupa o incarcare: cand TeslaMate o inchide (cu cateva zeci de secunde intarziere) si nu are niciun pret pentru ea, notificare cu link direct la incarcarea respectiva."""
    def run():
        try:
            for _ in range(9):
                time.sleep(45)
                if S.charge_cost_check(car):
                    return
        except Exception as e:  # noqa
            log('cost incarcare:', e, flush=True)
    threading.Thread(target=run, daemon=True).start()


def nf1(x):
    return ('%.1f' % float(x)).rstrip('0').rstrip('.')


LOW_BATT_CONFIRM_S = 90                                              # o valoare mica de baterie trebuie sa se mentina atat inainte sa trimitem alerta (MQTT poate da o citire falsa cand masina se trezeste / opreste)
LOW_BATT_PENDING = set()


def low_batt_confirm_later(car):
    """Alerta "baterie scazuta" nu pleaca la prima citire: asteptam LOW_BATT_CONFIRM_S secunde si abia apoi verificam din nou starea, ca o valoare falsa de o secunda sa nu trimita nimic."""
    if car in LOW_BATT_PENDING:
        return
    LOW_BATT_PENDING.add(car)

    def check():
        try:
            lv = S.LIVE.get(car, {})
            soc = lv.get('battery_level')
            if (isinstance(soc, (int, float)) and 1 <= soc < 20 and not lv.get('plugged_in') and lv.get('shift_state') in (None, 'P')
                    and S.nset_load().get('low_batt') and S._once('low_batt:%s' % car, 12 * 3600)):
                S.notify('low_batt', '🪫 Baterie scăzută', '%s: baterie %s%% și nu e conectată la priză.' % (lv.get('display_name') or 'Tesla', soc))
        except Exception as e:  # noqa
            log('low_batt:', e, flush=True)
        finally:
            LOW_BATT_PENDING.discard(car)
    t = threading.Timer(S.LOW_BATT_CONFIRM_S, check)
    t.daemon = True
    t.start()


def notify_check(car, key, old, new):
    if key == 'charging_state' and old == 'Charging' and new in ('Complete', 'Stopped', 'Disconnected'):
        S.charge_cost_prompt(car)
    if key in ('charging_state', 'plugged_in', 'battery_level', 'shift_state', 'doors_open', 'trunk_open', 'frunk_open', 'windows_open', 'locked', 'charge_limit_soc', 'time_to_full_charge'):
        S.la_poke(car)
    if old is None or old == new:
        return
    notify_clear_check(car, key, new)
    lv = S.LIVE.get(car, {})
    nm = lv.get('display_name') or 'Tesla'
    st = S.nset_load()
    soc = lv.get('battery_level')
    if key == 'plugged_in' and new is True and st['plugged'] and S._once('plugged'):
        S.notify('plugged', '🔌 Cablu conectat', '%s: cablul a fost conectat%s.' % (nm, ' (baterie %s%%)' % soc if soc is not None else ''))
    elif key == 'charging_state' and new == 'Complete' and st['charge_done'] and S._once('charge_done', 600):
        S.notify('charge_done', '🔋 Încărcare terminată', '%s: baterie %s%%%s.' % (nm, soc if soc is not None else '?', ', limita %s%%' % lv['charge_limit_soc'] if lv.get('charge_limit_soc') else ''))
    elif key == 'update_available' and new is True and st['update'] and S._once('update', 6 * 3600):
        S.notify('update', '⬇️ Update software disponibil', '%s: versiune nouă %s.' % (nm, lv.get('update_version') or ''))
    elif key == 'battery_level' and isinstance(new, (int, float)) and 1 <= new < 20 <= (old or 0) and st['low_batt'] and not lv.get('plugged_in') and lv.get('shift_state') in (None, 'P'):
        low_batt_confirm_later(car)
    elif key in OPEN_KEYS and new is True and st['door']:
        what = OPEN_KEYS[key]

        def later():
            l2 = S.LIVE.get(car, {})
            if l2.get(key) is True and l2.get('shift_state') in (None, 'P') and S._once('door_left:' + key, 1800):
                S.notify('door', '🚪 Lăsat deschis', '%s: %s e deschis(ă) de peste 5 minute.' % (nm, what))

        def arm_left_open():
            t = threading.Timer(300, later)
            t.daemon = True
            t.start()
        if lv.get('locked') and key != 'windows_open':
            def still_locked():                       # mașina se descuie singură când deschizi ușa (cheie / telefon): starea "locked" ajunge cu o secundă-două după ușă, deci nu alertam pe loc
                l2 = S.LIVE.get(car, {})
                if l2.get(key) is True and l2.get('locked') and S._once('door_locked:' + key, 120):
                    S.notify('door', '⚠️ Deschis cât mașina e blocată', '%s: s-a deschis %s deși mașina e blocată.' % (nm, what))
                elif l2.get(key) is True:
                    arm_left_open()                   # s-a descuiat: regula obișnuită "lăsat deschis"
            t = threading.Timer(S.DOOR_LOCK_GRACE, still_locked)
            t.daemon = True
            t.start()
            return
        arm_left_open()



# ---------------------------------------------------------------- automatizari (reguli salvate in /data/rules.json)
RFILE = ''                                         # se stabileste in init(): S.DATA_DIR + '/rules.json'
RULE_TYPES = ('arrive_gate', 'depart_climate', 'plug_limit')
RLOG = []            # ultimele executii
RLOCK = threading.Lock()


def rules_load():
    r = jload(RFILE, [])
    return r if isinstance(r, list) else []


def rules_save(rs):
    jsave(RFILE, rs)


def rule_log(msg, ok=True):
    with S.RLOCK:
        S.RLOG.insert(0, dict(t=dt.datetime.utcnow().replace(microsecond=0).isoformat(), msg=msg, ok=ok))
        del S.RLOG[40:]
    S.notify('rule', '⚙️ Automatizare', msg)


def rule_exec(car, rule, name, arg=None):
    def go():
        S.CTX.actor = 'rule:%s' % (rule.get('name') or rule.get('id') or rule.get('type'))
        try:
            r = S.run_command(car, name, arg)
            rule_log('%s: %s %s%s' % (rule.get('name') or rule['type'], name, 'OK' if r.get('ok') else 'EȘUAT', ' (BLE)' if r.get('via') == 'ble' else ''), bool(r.get('ok')))
        except Exception as e:  # noqa
            rule_log('%s: %s eșuat - %s' % (rule.get('name') or rule['type'], name, e), False)
    threading.Thread(target=go, daemon=True).start()


def rules_check(car, key, old, new, known=True):
    """Evenimente MQTT -> reguli de tip eveniment. `known` = valoarea veche chiar a fost vazuta (nu e primul mesaj dupa repornire).
    Fereastra anti-repetare (_once) se consuma doar cand regula chiar se potriveste, nu la orice mesaj MQTT."""
    if old == new or not known:
        return
    lv = S.LIVE.get(car, {})
    for r in S.rules_load():
        if not r.get('enabled'):
            continue
        t = r.get('type')
        if t == 'arrive_gate' and key == 'geofence' and str(new) == str(r.get('geofence')) and old != new:
            if S._once('rule:%s' % r['id'], 600):
                S.rule_exec(car, r, 'homelink')
        elif t == 'plug_limit' and key == 'plugged_in' and new is True and (not r.get('geofence') or str(lv.get('geofence')) == str(r.get('geofence'))):
            if S._once('rule:%s' % r['id'], 600):
                S.rule_exec(car, r, 'charge_limit', int(r.get('limit', 80)))


def rules_clock():
    """Reguli cu ora (clima inainte de plecare): verificate la fiecare 30 s."""
    last = {}
    tz = None
    try:
        import zoneinfo
        tz = zoneinfo.ZoneInfo(os.environ.get('TZ', 'UTC'))
    except Exception:
        pass
    while True:
        time.sleep(30)
        try:
            now = dt.datetime.now(tz) if tz else dt.datetime.now()
            for r in S.rules_load():
                if r.get('enabled') and r.get('type') == 'depart_climate':
                    days = r.get('days') or 'ALL'
                    wd = now.weekday()
                    if days == 'WEEKDAYS' and wd > 4 or days == 'WEEKEND' and wd < 5:
                        continue
                    if now.strftime('%H:%M') == r.get('time') and last.get(r['id']) != now.strftime('%Y-%m-%d'):
                        last[r['id']] = now.strftime('%Y-%m-%d')
                        for c in list(S.LIVE):
                            S.rule_exec(c, r, 'climate_on')
        except Exception as e:  # noqa
            log('rules clock:', e, flush=True)


def rule_clean(b):
    t = b.get('type')
    if t not in RULE_TYPES:
        raise ValueError('tip invalid')
    r = dict(id=secrets.token_hex(4), type=t, enabled=True, name=str(b.get('name') or '')[:60])
    if t in ('arrive_gate', 'plug_limit'):
        r['geofence'] = str(b.get('geofence') or '')[:80]
        if t == 'arrive_gate' and not r['geofence']:
            raise ValueError('alege locul (geofence)')
    if t == 'plug_limit':
        r['limit'] = int(max(50, min(100, float(b.get('limit', 80)))))
    if t == 'depart_climate':
        hh = str(b.get('time') or '07:30')
        if not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', hh):
            raise ValueError('ora invalida')
        r['time'] = hh
        r['days'] = b.get('days') if b.get('days') in ('ALL', 'WEEKDAYS', 'WEEKEND') else 'ALL'
    return r


# ---------------------------------------------------------------- Live Activities iOS (prin webhook HA -> notify.mobile_app_*: live_update + tag)
LA_TAG = 'tesla_status'
SUP = str.maketrans('0123456789', '⁰¹²³⁴⁵⁶⁷⁸⁹')
LA_CLEAR_GAP = 2.0                                                  # pauza intre inchiderea cardului vechi si pornirea celui nou (secunde)
LA = dict(kind='unknown', sent=0.0, soc=None, since=0.0, timer=None)       # 'unknown' = dupa repornire nu stim ce arata telefonul: daca nu mai e nimic de aratat, il stergem o data


def notify_clear(tag, kind='clear'):
    """Cere telefonului sa stearga notificarea cu acest tag (automatizarea din HA o trece la clear_notification)."""
    if S.NHOOK:
        threading.Thread(target=lambda: S.http(S.NHOOK, dict(clear=True, tag=tag, kind=kind), timeout=10), daemon=True).start()


def la_clear():
    S.notify_clear(LA_TAG, 'live')


def la_payload(car):
    """Starea curenta -> (tip, titlu, mesaj, data pentru Live Activity) sau None cand nu e nimic de aratat."""
    lv = S.LIVE.get(car, {})
    st = S.nset_load()
    nm = lv.get('display_name') or 'Tesla'
    soc = lv.get('battery_level')
    lim = lv.get('charge_limit_soc') or 100
    base = dict(tag=LA_TAG, live_update=True)
    if S.app_link('live'):
        base['url'] = S.app_link('live')
    if soc is None:
        return None
    shift = lv.get('shift_state')
    opened = [w for k, w in OPEN_KEYS.items() if lv.get(k) is True]
    quiet_home = bool(st.get('away_only')) and S.at_home(car)               # "doar in afara casei": fara carduri 'deschis' / 'conectata' acasa
    if opened and shift in (None, 'P') and lv.get('locked') is not False and not quiet_home:
        return 'open', 'Deschis', opened[0].capitalize(), dict(base, critical_text='Deschis', notification_icon='mdi:car-door', notification_icon_color='#FFB15C', progress=soc, progress_max=100, progress_bar_color='#FFB15C')
    cs = lv.get('charging_state')
    if cs == 'Charging':
        tl = lv.get('time_to_full_charge') or 0
        kwf = float(lv.get('charger_power') or 0)                  # TeslaMate da kW intregi: rafinam cu tensiune x curent (1 sau 3 faze, cea mai apropiata de valoarea raportata)
        v_, a_ = lv.get('charger_voltage'), lv.get('charger_actual_current')
        if v_ and a_:
            kwf = min((v_ * a_ * ph / 1000.0 for ph in (1, 3)), key=lambda x: abs(x - kwf))
        kw = ('%.1f' % kwf).replace('.', ',')
        rest = ('%d h %02d min' % (int(tl), int(tl % 1 * 60))) if tl >= 1 else ('%d min' % max(1, round(tl * 60))) if tl else ''
        d = dict(base, critical_text=rest or '%s%%' % soc, notification_icon='mdi:ev-station', notification_icon_color='#4CC2A0', progress=soc, progress_max=max(lim, soc + 1), progress_bar_color='#4CC2A0',
                 background_color='#0B0D10', text_color='#FFFFFF')
        added = lv.get('charge_energy_added')
        parts = [('%s rămase' % rest) if rest else 'Se încarcă']
        if added:
            parts.append('+%s kWh' % ('%.1f' % float(added)).replace('.', ','))
        return 'charge', '%s%% · %s kW' % (soc, kw), ' · '.join(parts), d
    if cs == 'Complete' and lv.get('plugged_in'):
        return 'complete', 'Încărcare terminată', '%s%%' % soc, dict(base, critical_text='%s%%' % soc, notification_icon='mdi:battery-check', notification_icon_color='#4CC2A0', progress=soc, progress_max=100, progress_bar_color='#4CC2A0')
    if st.get('live_drive') and shift in ('D', 'R', 'N'):
        v = lv.get('speed') or 0
        return 'drive', 'În mers', '%d km/h' % round(v), dict(base, critical_text='%d km/h' % round(v), notification_icon='mdi:car', notification_icon_color='#7AA8FF', progress=soc, progress_max=100, progress_bar_color='#7AA8FF', silent=True)
    if lv.get('plugged_in') and cs in ('Stopped', 'NoPower', 'Starting', None, 'Disconnected') and shift in (None, 'P') and not quiet_home:
        return 'plugged', 'Conectată', '%s%%' % soc, dict(base, critical_text='%s%%' % soc, notification_icon='mdi:ev-plug-type2', notification_icon_color='#8F99A4', progress=soc, progress_max=100, progress_bar_color='#8F99A4')
    return None


def la_sync(car=1):
    """Trimite/actualizeaza/inchide Live Activity-ul in functie de starea masinii (apelat dupa evenimente MQTT si periodic)."""
    st = S.nset_load()
    if not S.NHOOK:
        return
    if not st.get('live'):                                          # oprit din setari cat timp un card era afisat: il sterg
        if S.LA['kind'] not in (None, 'cleared'):
            la_clear()
            S.LA.update(kind=None, soc=None)
        return
    now = time.time()
    pl = S.la_payload(car)
    if pl is None:
        if S.LA['kind'] not in (None, 'cleared'):                    # inclusiv 'unknown' (dupa repornire)
            la_clear()
        S.LA.update(kind=None, soc=None)
        return
    kind, title, msg, data = pl
    soc = S.LIVE.get(car, {}).get('battery_level')
    if kind == 'complete' and S.LA['kind'] == 'complete' and now - S.LA['since'] > 900:       # dupa 15 min incheie cardul "terminat"
        la_clear()
        S.LA.update(kind='cleared', soc=None)
        return
    if S.LA['kind'] == 'cleared' and kind == 'complete':
        return
    changed = kind != S.LA['kind']
    min_gap = 55 if kind == 'drive' else 90
    if changed or (soc != S.LA['soc'] and now - S.LA['sent'] > min_gap) or (kind == 'charge' and now - S.LA['sent'] > 120) or (kind == 'drive' and now - S.LA['sent'] > 240):
        if changed:
            S.LA['since'] = now
            if S.LA['kind'] in (None, 'cleared', 'unknown'):
                # Pornire "din nimic": iOS poate tine un card vechi cu acelasi tag (jeton pierdut) si atunci nici actualizarea, nici cardul nou nu apar. Il inchidem intai (nu consuma din bugetul de pornire).
                try:
                    S.http(S.NHOOK, dict(clear=True, tag=LA_TAG, kind='live'), timeout=10)
                    time.sleep(S.LA_CLEAR_GAP)
                except Exception as e:  # noqa
                    log('live activity clear:', e, flush=True)
        S.LA.update(kind=kind, sent=now, soc=soc)
        S.notify('live', title, msg, data, log=False)


def la_poke(car):
    """Debounce: dupa un eveniment MQTT asteapta 4 s (sa se adune mai multe campuri) si abia apoi sincronizeaza."""
    if S.LA['timer']:
        return

    def go():
        S.LA['timer'] = None
        try:
            S.la_sync(car)
        except Exception as e:  # noqa
            log('live activity:', e, flush=True)
    S.LA['timer'] = threading.Timer(4.0, go)
    S.LA['timer'].daemon = True
    S.LA['timer'].start()


def notify_reconcile(car):
    """O data dupa pornire: sterge de pe telefon notificarile de stare ramase de dinainte (repornire, cablu scos cat aplicatia era oprita etc.), daca starea lor nu mai e adevarata."""
    lv = S.LIVE.get(car, {})
    if not lv:
        return
    if lv.get('plugged_in') is False:
        S.notify_clear('tesla_plugged', 'plugged')
        S.notify_clear('tesla_charge_done', 'charge_done')
    if not any(lv.get(k) is True for k in OPEN_KEYS):
        S.notify_clear('tesla_door', 'door')
    soc = lv.get('battery_level')
    if (isinstance(soc, (int, float)) and soc >= 20) or lv.get('plugged_in') is True:
        S.notify_clear('tesla_low_batt', 'low_batt')
    if lv.get('update_available') is False:
        S.notify_clear('tesla_update', 'update')


# TeslaMate nu intreaba masina cat timp doarme sau e "suspended", deci un frunk deschis/inchis sau o incuiere nu apar in MQTT (valorile retinute raman vechi).
# ESP32 BLE (prin HA) vede masina fara s-o trezeasca: schimbarile lui trec prin acelasi drum ca cele din MQTT, deci apar si cardurile Live Activity.
BLE_CLOSURES = (('cover.%s_frunk', 'frunk_open', {'open': True, 'closed': False}), ('cover.%s_trunk', 'trunk_open', {'open': True, 'closed': False}),
                ('lock.%s_doors', 'locked', {'locked': True, 'unlocked': False}))
BLE_SEEN = {}


def ble_state_sync(car=1):
    """O trecere: citeste din HA starea frunk/portbagaj/incuietori BLE si o aplica daca a aparut o schimbare (sau la prima citire, daca difera de ce stim)."""
    if not (S.ha_ok() and S.HA['ble']) or not S.LIVE.get(car):
        return 0
    door = S.ha_state('binary_sensor.%s_door_driver_front' % S.HA['prefix'])
    if door and door.get('state') in ('unknown', 'unavailable'):
        return 0                                                      # placa tocmai a pornit (firmware nou / restart) si nu a citit inca masina: cover-urile arata implicit "open", nu e starea reala
    n = 0
    for tpl, key, vals in BLE_CLOSURES:
        eid = tpl % S.HA['prefix']
        st = S.ha_state(eid)
        if not st or st.get('state') not in vals:
            continue                                                  # unknown / unavailable / opening / closing
        marker = st.get('last_changed')
        first = eid not in S.BLE_SEEN
        changed = S.BLE_SEEN.get(eid) != marker
        S.BLE_SEEN[eid] = marker
        val = vals[st['state']]
        if (first or changed) and S.LIVE[car].get(key) != val:
            S.live_apply(car, key, val)
            n += 1
    return n


def ble_state_loop():
    while True:
        time.sleep(15)
        try:
            S.ble_state_sync()
        except Exception as e:  # noqa
            log('ble stare:', e, flush=True)


def la_loop():
    reconciled = False
    while True:
        time.sleep(45)
        try:
            for c in list(S.LIVE):
                S.la_sync(c)
                if not reconciled and S.NHOOK and S.LIVE.get(c):
                    S.notify_reconcile(c)
                    reconciled = True
        except Exception as e:  # noqa
            log('live loop:', e, flush=True)


EXPORTS = ['APPURL', 'AWAY_KINDS', 'BLE_CLOSURES', 'BLE_SEEN', 'COST_ASKED', 'DOOR_LOCK_GRACE', 'EVENTS', 'KIND_ACTIONS', 'KIND_ROUTE', 'LA', 'LAST_SENT', 'LA_CLEAR_GAP', 'LA_TAG', 'LOW_BATT_CONFIRM_S', 'LOW_BATT_PENDING', 'NDEFAULT', 'NFILE', 'NHOOK', 'NLOCK', 'OPEN_KEYS', 'RFILE', 'RLOCK', 'RLOG', 'RULE_TYPES', 'STATE_KINDS', 'SUP', '_once', 'app_link', 'at_home', 'ble_state_loop', 'ble_state_sync', 'charge_cost_check', 'charge_cost_prompt', 'la_clear', 'la_loop', 'la_payload', 'la_poke', 'la_sync', 'low_batt_confirm_later', 'nf1', 'notify', 'notify_check', 'notify_clear', 'notify_clear_check', 'notify_reconcile', 'nset_load', 'nset_save', 'rule_clean', 'rule_exec', 'rule_log', 'rules_check', 'rules_clock', 'rules_load', 'rules_save']


# --- dependente (tools/gen_needs.py) ---
NEEDS = ('ALERTS', 'APPURL', 'BLE_SEEN', 'COST_ASKED', 'CTX', 'DATA_DIR', 'DOOR_LOCK_GRACE', 'EVENTS', 'HA', 'KIND_ROUTE', 'LA', 'LAST_SENT',
    'LA_CLEAR_GAP', 'LIVE', 'LOW_BATT_CONFIRM_S', 'NDEFAULT', 'NHOOK', 'NLOCK', 'NOTIFY_SINKS', 'OWN', 'RLOCK', 'RLOG', 'STATION_LINK',
    '_charges_rows', '_dtp', '_once', 'app_link', 'at_home', 'ble_state_sync', 'charge_cost_check', 'charge_cost_prompt', 'decorate', 'ha_ok',
    'ha_state', 'http', 'la_payload', 'la_poke', 'la_sync', 'live_apply', 'notify', 'notify_clear', 'notify_reconcile', 'nset_load', 'rule_exec',
    'rules_load', 'run_command',)
PROVIDES = ()
# --- /dependente ---


def init(S_):
    global S
    S = S_
    global NFILE, RFILE
    NFILE = S.DATA_DIR + '/notify.json'
    RFILE = S.DATA_DIR + '/rules.json'
    for n in EXPORTS:
        setattr(S, n, globals()[n])
    
