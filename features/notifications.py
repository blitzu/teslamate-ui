"""Notificari (cablu, incarcare gata, usi), reguli de automatizare si Live Activities iOS. Mutat din server.py (B5); numele de server se citesc prin S la fiecare apel, ca inainte (globale ale lui server)."""
import datetime as dt
import os
import re
import secrets
import threading
import time
from core.logutil import log
from core.files import jload, jsave

ctx = None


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
    return (ctx.APPURL + '/' + ctx.KIND_ROUTE.get(kind, '#/car')) if ctx.APPURL else None
NDEFAULT = dict(plugged=True, charge_done=True, charge_cost=True, door=True, update=True, low_batt=True, live=True, live_drive=False, actions=True, app_update=True, away_only=False)
AWAY_KINDS = ('plugged', 'door')                                    # cu "doar in afara casei": notificarile astea (si cardurile 'open'/'plugged') nu se trimit cat masina e acasa


def at_home(car=None):
    lv = ctx.LIVE.get(car if car is not None else next(iter(ctx.LIVE), None), {}) or {}
    rx = 'acas|home'
    try:
        rx = ctx.ALERTS.cfg()['not_plugged_night']['home']
    except Exception:  # noqa
        pass
    return bool(re.search(rx, str(lv.get('geofence') or ''), re.I))
EVENTS = []          # cele mai noi primele, max 60
NLOCK = threading.Lock()
LAST_SENT = {}


def nset_load():
    try:
        return dict(ctx.NDEFAULT, **{k: bool(v) for k, v in (jload(NFILE, {}) or {}).items() if k in ctx.NDEFAULT})
    except Exception:
        return dict(ctx.NDEFAULT)


def nset_save(d):
    try:
        jsave(NFILE, d)
    except Exception as e:  # noqa
        log('notify save:', e, flush=True)


def notify(kind, title, msg, data=None, log=True):
    ev = dict(t=dt.datetime.utcnow().replace(microsecond=0).isoformat(), kind=kind, title=title, msg=msg)
    if log:
        with ctx.NLOCK:
            ctx.EVENTS.insert(0, ev)
            del ctx.EVENTS[60:]
    if kind in AWAY_KINDS and ctx.nset_load().get('away_only') and ctx.at_home():
        return False                                                        # acasa: nu trimitem (ramane in istoricul din aplicatie)
    if ctx.NHOOK:
        payload = dict(title=title, message=msg, kind=kind)
        if data is None:
            data = {}
            if ctx.app_link(kind):
                data['url'] = ctx.app_link(kind)                                # atingerea notificarii deschide aplicatia
            if kind in STATE_KINDS:
                data['tag'] = 'tesla_' + kind                                # poate fi inlocuita si stearsa automat cand evenimentul a trecut
            if KIND_ACTIONS.get(kind) and ctx.nset_load().get('actions', True):
                data['actions'] = [dict(action=a, title=t) for a, t in KIND_ACTIONS[kind]]
                data['tag'] = 'tesla_' + kind
        if data:
            payload['data'] = data
        threading.Thread(target=lambda: ctx.http(ctx.NHOOK, payload, timeout=10), daemon=True).start()
    for sink in list(ctx.NOTIFY_SINKS):
        threading.Thread(target=sink, args=(kind, title, msg, data), daemon=True).start()
    return bool(ctx.NHOOK) or bool(ctx.NOTIFY_SINKS)


def _once(kind, secs=90):
    now = time.time()
    if now - ctx.LAST_SENT.get(kind, 0) < secs:
        return False
    ctx.LAST_SENT[kind] = now
    return True


DOOR_LOCK_GRACE = 10                                                 # secunde de asteptat inainte de alerta "deschis cat masina e blocata"
OPEN_KEYS = {'doors_open': 'o ușă', 'trunk_open': 'portbagajul', 'frunk_open': 'frunk-ul', 'windows_open': 'un geam'}


STATE_KINDS = ('plugged', 'charge_done', 'door', 'low_batt', 'update')       # notificari care descriu o stare: dispar singure cand starea trece


def notify_clear_check(car, key, new):
    """Sterge de pe telefon notificarile al caror eveniment a trecut: cablu scos, usa inchisa, baterie refacuta, update instalat."""
    lv = ctx.LIVE.get(car, {})
    if key == 'plugged_in' and new is False:
        ctx.notify_clear('tesla_plugged', 'plugged')
        ctx.notify_clear('tesla_charge_done', 'charge_done')
    elif key in OPEN_KEYS and new is False and not any(lv.get(k) is True for k in OPEN_KEYS):
        ctx.notify_clear('tesla_door', 'door')
    elif key == 'battery_level' and isinstance(new, (int, float)) and new >= 20:
        ctx.notify_clear('tesla_low_batt', 'low_batt')
    elif key == 'update_available' and new is False:
        ctx.notify_clear('tesla_update', 'update')
    if key == 'plugged_in' and new is True:
        ctx.notify_clear('tesla_low_batt', 'low_batt')


COST_ASKED = 'cost_asked'                                            # id-urile incarcarilor pentru care am cerut deja costul (kv in baza proprie)


def charge_cost_check(car):
    """True cand s-a terminat treaba (notificare trimisa sau nu mai e nevoie); False cat timp incarcarea nu e inchisa de TeslaMate."""
    rows = ctx._charges_rows(car, 1, 0)
    if not rows or not rows[0].get('end_date') or (dt.datetime.utcnow() - ctx._dtp(rows[0]['end_date'])).total_seconds() > 40 * 60:
        return False                                               # ultima incarcare inchisa e veche: a noastra nu s-a inchis inca
    r = rows[0]
    if ctx.STATION_LINK:
        try:
            ctx.STATION_LINK(r)                                                # incarcarea tocmai inchisa: asociaz-o cu statia (furnizor + tarife), fara sa atingi costul; nu depinde de notificare
        except Exception as e:  # noqa
            log('asociere statie:', str(e)[:100], flush=True)
    if not ctx.nset_load().get('charge_cost', True):
        return True
    asked = ctx.OWN.kv_get(ctx.COST_ASKED, []) or []
    if r['id'] in asked:
        return True
    ctx.OWN.kv_set(ctx.COST_ASKED, (asked + [r['id']])[-50:])
    r = ctx.decorate([r])[0]
    if r.get('cost_manual') is not None or r.get('cost_eff') is not None or not (r.get('charge_energy_added') or 0) > 0.5:
        return True                                                # costul se stie deja (tarif / loc salvat / manual) sau incarcare neglijabila
    nm = (ctx.LIVE.get(car, {}) or {}).get('display_name') or 'Tesla'
    soc = ' (%s%% → %s%%)' % (r['start_soc'], r['end_soc']) if r.get('start_soc') is not None and r.get('end_soc') is not None else ''
    msg = '%s: +%s kWh%s la %s. Atinge ca să introduci costul — îl folosesc la costul curselor.' % (nm, nf1(r['charge_energy_added']), soc, r.get('name') or 'locație necunoscută')
    data = dict(path='#/charge/%s' % r['id'])
    if ctx.APPURL:
        data.update(url=ctx.APPURL + '/#/charge/%s' % r['id'], tag='tesla_charge_cost')
    ctx.notify('charge_cost', '💶 Cât a costat încărcarea?', msg, data)
    return True


def charge_cost_prompt(car):
    """Dupa o incarcare: cand TeslaMate o inchide (cu cateva zeci de secunde intarziere) si nu are niciun pret pentru ea, notificare cu link direct la incarcarea respectiva."""
    def run():
        try:
            for _ in range(9):
                time.sleep(45)
                if ctx.charge_cost_check(car):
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
            lv = ctx.LIVE.get(car, {})
            soc = lv.get('battery_level')
            if (isinstance(soc, (int, float)) and 1 <= soc < 20 and not lv.get('plugged_in') and lv.get('shift_state') in (None, 'P')
                    and ctx.nset_load().get('low_batt') and ctx._once('low_batt:%s' % car, 12 * 3600)):
                ctx.notify('low_batt', '🪫 Baterie scăzută', '%s: baterie %s%% și nu e conectată la priză.' % (lv.get('display_name') or 'Tesla', soc))
        except Exception as e:  # noqa
            log('low_batt:', e, flush=True)
        finally:
            LOW_BATT_PENDING.discard(car)
    t = threading.Timer(ctx.LOW_BATT_CONFIRM_S, check)
    t.daemon = True
    t.start()


def notify_check(car, key, old, new):
    if key == 'charging_state' and old == 'Charging' and new in ('Complete', 'Stopped', 'Disconnected'):
        ctx.charge_cost_prompt(car)
    if key in ('charging_state', 'plugged_in', 'battery_level', 'shift_state', 'doors_open', 'trunk_open', 'frunk_open', 'windows_open', 'locked', 'charge_limit_soc', 'time_to_full_charge'):
        ctx.la_poke(car)
    if old is None or old == new:
        return
    notify_clear_check(car, key, new)
    lv = ctx.LIVE.get(car, {})
    nm = lv.get('display_name') or 'Tesla'
    st = ctx.nset_load()
    soc = lv.get('battery_level')
    if key == 'plugged_in' and new is True and st['plugged'] and ctx._once('plugged'):
        ctx.notify('plugged', '🔌 Cablu conectat', '%s: cablul a fost conectat%s.' % (nm, ' (baterie %s%%)' % soc if soc is not None else ''))
    elif key == 'charging_state' and new == 'Complete' and st['charge_done'] and ctx._once('charge_done', 600):
        ctx.notify('charge_done', '🔋 Încărcare terminată', '%s: baterie %s%%%s.' % (nm, soc if soc is not None else '?', ', limita %s%%' % lv['charge_limit_soc'] if lv.get('charge_limit_soc') else ''))
    elif key == 'update_available' and new is True and st['update'] and ctx._once('update', 6 * 3600):
        ctx.notify('update', '⬇️ Update software disponibil', '%s: versiune nouă %s.' % (nm, lv.get('update_version') or ''))
    elif key == 'battery_level' and isinstance(new, (int, float)) and 1 <= new < 20 <= (old or 0) and st['low_batt'] and not lv.get('plugged_in') and lv.get('shift_state') in (None, 'P'):
        low_batt_confirm_later(car)
    elif key in OPEN_KEYS and new is True and st['door']:
        what = OPEN_KEYS[key]

        def later():
            l2 = ctx.LIVE.get(car, {})
            if l2.get(key) is True and l2.get('shift_state') in (None, 'P') and ctx._once('door_left:' + key, 1800):
                ctx.notify('door', '🚪 Lăsat deschis', '%s: %s e deschis(ă) de peste 5 minute.' % (nm, what))

        def arm_left_open():
            t = threading.Timer(300, later)
            t.daemon = True
            t.start()
        if lv.get('locked') and key != 'windows_open':
            def still_locked():                       # mașina se descuie singură când deschizi ușa (cheie / telefon): starea "locked" ajunge cu o secundă-două după ușă, deci nu alertam pe loc
                l2 = ctx.LIVE.get(car, {})
                if l2.get(key) is True and l2.get('locked') and ctx._once('door_locked:' + key, 120):
                    ctx.notify('door', '⚠️ Deschis cât mașina e blocată', '%s: s-a deschis %s deși mașina e blocată.' % (nm, what))
                elif l2.get(key) is True:
                    arm_left_open()                   # s-a descuiat: regula obișnuită "lăsat deschis"
            t = threading.Timer(ctx.DOOR_LOCK_GRACE, still_locked)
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
    with ctx.RLOCK:
        ctx.RLOG.insert(0, dict(t=dt.datetime.utcnow().replace(microsecond=0).isoformat(), msg=msg, ok=ok))
        del ctx.RLOG[40:]
    ctx.notify('rule', '⚙️ Automatizare', msg)


def rule_exec(car, rule, name, arg=None):
    def go():
        ctx.CTX.actor = 'rule:%s' % (rule.get('name') or rule.get('id') or rule.get('type'))
        try:
            r = ctx.run_command(car, name, arg)
            rule_log('%s: %s %s%s' % (rule.get('name') or rule['type'], name, 'OK' if r.get('ok') else 'EȘUAT', ' (BLE)' if r.get('via') == 'ble' else ''), bool(r.get('ok')))
        except Exception as e:  # noqa
            rule_log('%s: %s eșuat - %s' % (rule.get('name') or rule['type'], name, e), False)
    threading.Thread(target=go, daemon=True).start()


def rules_check(car, key, old, new, known=True):
    """Evenimente MQTT -> reguli de tip eveniment. `known` = valoarea veche chiar a fost vazuta (nu e primul mesaj dupa repornire).
    Fereastra anti-repetare (_once) se consuma doar cand regula chiar se potriveste, nu la orice mesaj MQTT."""
    if old == new or not known:
        return
    lv = ctx.LIVE.get(car, {})
    for r in ctx.rules_load():
        if not r.get('enabled'):
            continue
        t = r.get('type')
        if t == 'arrive_gate' and key == 'geofence' and str(new) == str(r.get('geofence')) and old != new:
            if ctx._once('rule:%s' % r['id'], 600):
                ctx.rule_exec(car, r, 'homelink')
        elif t == 'plug_limit' and key == 'plugged_in' and new is True and (not r.get('geofence') or str(lv.get('geofence')) == str(r.get('geofence'))):
            if ctx._once('rule:%s' % r['id'], 600):
                ctx.rule_exec(car, r, 'charge_limit', int(r.get('limit', 80)))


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
            for r in ctx.rules_load():
                if r.get('enabled') and r.get('type') == 'depart_climate':
                    days = r.get('days') or 'ALL'
                    wd = now.weekday()
                    if days == 'WEEKDAYS' and wd > 4 or days == 'WEEKEND' and wd < 5:
                        continue
                    if now.strftime('%H:%M') == r.get('time') and last.get(r['id']) != now.strftime('%Y-%m-%d'):
                        last[r['id']] = now.strftime('%Y-%m-%d')
                        for c in list(ctx.LIVE):
                            ctx.rule_exec(c, r, 'climate_on')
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
    if ctx.NHOOK:
        threading.Thread(target=lambda: ctx.http(ctx.NHOOK, dict(clear=True, tag=tag, kind=kind), timeout=10), daemon=True).start()


def la_clear():
    ctx.notify_clear(LA_TAG, 'live')


def la_payload(car):
    """Starea curenta -> (tip, titlu, mesaj, data pentru Live Activity) sau None cand nu e nimic de aratat."""
    lv = ctx.LIVE.get(car, {})
    st = ctx.nset_load()
    nm = lv.get('display_name') or 'Tesla'
    soc = lv.get('battery_level')
    lim = lv.get('charge_limit_soc') or 100
    base = dict(tag=LA_TAG, live_update=True)
    if ctx.app_link('live'):
        base['url'] = ctx.app_link('live')
    if soc is None:
        return None
    shift = lv.get('shift_state')
    opened = [w for k, w in OPEN_KEYS.items() if lv.get(k) is True]
    quiet_home = bool(st.get('away_only')) and ctx.at_home(car)               # "doar in afara casei": fara carduri 'deschis' / 'conectata' acasa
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
    st = ctx.nset_load()
    if not ctx.NHOOK:
        return
    if not st.get('live'):                                          # oprit din setari cat timp un card era afisat: il sterg
        if ctx.LA['kind'] not in (None, 'cleared'):
            la_clear()
            ctx.LA.update(kind=None, soc=None)
        return
    now = time.time()
    pl = ctx.la_payload(car)
    if pl is None:
        if ctx.LA['kind'] not in (None, 'cleared'):                    # inclusiv 'unknown' (dupa repornire)
            la_clear()
        ctx.LA.update(kind=None, soc=None)
        return
    kind, title, msg, data = pl
    soc = ctx.LIVE.get(car, {}).get('battery_level')
    if kind == 'complete' and ctx.LA['kind'] == 'complete' and now - ctx.LA['since'] > 900:       # dupa 15 min incheie cardul "terminat"
        la_clear()
        ctx.LA.update(kind='cleared', soc=None)
        return
    if ctx.LA['kind'] == 'cleared' and kind == 'complete':
        return
    changed = kind != ctx.LA['kind']
    min_gap = 55 if kind == 'drive' else 90
    if changed or (soc != ctx.LA['soc'] and now - ctx.LA['sent'] > min_gap) or (kind == 'charge' and now - ctx.LA['sent'] > 120) or (kind == 'drive' and now - ctx.LA['sent'] > 240):
        if changed:
            ctx.LA['since'] = now
            if ctx.LA['kind'] in (None, 'cleared', 'unknown'):
                # Pornire "din nimic": iOS poate tine un card vechi cu acelasi tag (jeton pierdut) si atunci nici actualizarea, nici cardul nou nu apar. Il inchidem intai (nu consuma din bugetul de pornire).
                try:
                    ctx.http(ctx.NHOOK, dict(clear=True, tag=LA_TAG, kind='live'), timeout=10)
                    time.sleep(ctx.LA_CLEAR_GAP)
                except Exception as e:  # noqa
                    log('live activity clear:', e, flush=True)
        ctx.LA.update(kind=kind, sent=now, soc=soc)
        ctx.notify('live', title, msg, data, log=False)


def la_poke(car):
    """Debounce: dupa un eveniment MQTT asteapta 4 s (sa se adune mai multe campuri) si abia apoi sincronizeaza."""
    if ctx.LA['timer']:
        return

    def go():
        ctx.LA['timer'] = None
        try:
            ctx.la_sync(car)
        except Exception as e:  # noqa
            log('live activity:', e, flush=True)
    ctx.LA['timer'] = threading.Timer(4.0, go)
    ctx.LA['timer'].daemon = True
    ctx.LA['timer'].start()


def notify_reconcile(car):
    """O data dupa pornire: sterge de pe telefon notificarile de stare ramase de dinainte (repornire, cablu scos cat aplicatia era oprita etc.), daca starea lor nu mai e adevarata."""
    lv = ctx.LIVE.get(car, {})
    if not lv:
        return
    if lv.get('plugged_in') is False:
        ctx.notify_clear('tesla_plugged', 'plugged')
        ctx.notify_clear('tesla_charge_done', 'charge_done')
    if not any(lv.get(k) is True for k in OPEN_KEYS):
        ctx.notify_clear('tesla_door', 'door')
    soc = lv.get('battery_level')
    if (isinstance(soc, (int, float)) and soc >= 20) or lv.get('plugged_in') is True:
        ctx.notify_clear('tesla_low_batt', 'low_batt')
    if lv.get('update_available') is False:
        ctx.notify_clear('tesla_update', 'update')


# TeslaMate nu intreaba masina cat timp doarme sau e "suspended", deci un frunk deschis/inchis sau o incuiere nu apar in MQTT (valorile retinute raman vechi).
# ESP32 BLE (prin HA) vede masina fara s-o trezeasca: schimbarile lui trec prin acelasi drum ca cele din MQTT, deci apar si cardurile Live Activity.
BLE_CLOSURES = (('cover.%s_frunk', 'frunk_open', {'open': True, 'closed': False}), ('cover.%s_trunk', 'trunk_open', {'open': True, 'closed': False}),
                ('lock.%s_doors', 'locked', {'locked': True, 'unlocked': False}))
BLE_SEEN = {}


def ble_state_sync(car=1):
    """O trecere: citeste din HA starea frunk/portbagaj/incuietori BLE si o aplica daca a aparut o schimbare (sau la prima citire, daca difera de ce stim)."""
    if not (ctx.ha_ok() and ctx.HA['ble']) or not ctx.LIVE.get(car):
        return 0
    try:
        code, door = ctx.ha_req('GET', '/api/states/binary_sensor.%s_door_driver_front' % ctx.HA['prefix'], timeout=6)
    except Exception:  # noqa
        return 0                                                      # nu stim daca placa a citit masina: nu credem nimic in trecerea asta
    if code != 404 and not (code == 200 and door.get('state') in ('on', 'off')):     # 404 = firmware fara senzorul de usi, nu blocam functia
        return 0                                                      # placa tocmai a pornit (firmware nou / restart) si nu a citit inca masina: cover-urile arata implicit "open", nu e starea reala
    n = 0
    for tpl, key, vals in BLE_CLOSURES:
        eid = tpl % ctx.HA['prefix']
        st = ctx.ha_state(eid)
        if not st or st.get('state') not in vals:
            continue                                                  # unknown / unavailable / opening / closing
        marker = st.get('last_changed')
        first = eid not in ctx.BLE_SEEN
        changed = ctx.BLE_SEEN.get(eid) != marker
        ctx.BLE_SEEN[eid] = marker
        val = vals[st['state']]
        if (first or changed) and ctx.LIVE[car].get(key) != val:
            ctx.live_apply(car, key, val)
            n += 1
    return n


def ble_state_loop():
    while True:
        time.sleep(15)
        try:
            ctx.ble_state_sync()
        except Exception as e:  # noqa
            log('ble stare:', e, flush=True)


def la_loop():
    reconciled = False
    while True:
        time.sleep(45)
        try:
            for c in list(ctx.LIVE):
                ctx.la_sync(c)
                if not reconciled and ctx.NHOOK and ctx.LIVE.get(c):
                    ctx.notify_reconcile(c)
                    reconciled = True
        except Exception as e:  # noqa
            log('live loop:', e, flush=True)


EXPORTS = ['APPURL', 'AWAY_KINDS', 'BLE_CLOSURES', 'BLE_SEEN', 'COST_ASKED', 'DOOR_LOCK_GRACE', 'EVENTS', 'KIND_ACTIONS', 'KIND_ROUTE', 'LA', 'LAST_SENT', 'LA_CLEAR_GAP', 'LA_TAG', 'LOW_BATT_CONFIRM_S', 'LOW_BATT_PENDING', 'NDEFAULT', 'NFILE', 'NHOOK', 'NLOCK', 'OPEN_KEYS', 'RFILE', 'RLOCK', 'RLOG', 'RULE_TYPES', 'STATE_KINDS', 'SUP', '_once', 'app_link', 'at_home', 'ble_state_loop', 'ble_state_sync', 'charge_cost_check', 'charge_cost_prompt', 'la_clear', 'la_loop', 'la_payload', 'la_poke', 'la_sync', 'low_batt_confirm_later', 'nf1', 'notify', 'notify_check', 'notify_clear', 'notify_clear_check', 'notify_reconcile', 'nset_load', 'nset_save', 'rule_clean', 'rule_exec', 'rule_log', 'rules_check', 'rules_clock', 'rules_load', 'rules_save']


# --- dependente (tools/gen_needs.py) ---
NEEDS = ('ALERTS', 'APPURL', 'BLE_SEEN', 'COST_ASKED', 'CTX', 'DATA_DIR', 'DOOR_LOCK_GRACE', 'EVENTS', 'HA', 'KIND_ROUTE', 'LA', 'LAST_SENT',
    'LA_CLEAR_GAP', 'LIVE', 'LOW_BATT_CONFIRM_S', 'NDEFAULT', 'NHOOK', 'NLOCK', 'NOTIFY_SINKS', 'OWN', 'RLOCK', 'RLOG', 'STATION_LINK',
    '_charges_rows', '_dtp', '_once', 'app_link', 'at_home', 'ble_state_sync', 'charge_cost_check', 'charge_cost_prompt', 'decorate', 'ha_ok',
    'ha_req', 'ha_state', 'http', 'la_payload', 'la_poke', 'la_sync', 'live_apply', 'notify', 'notify_clear', 'notify_reconcile', 'nset_load',
    'rule_exec', 'rules_load', 'run_command',)
PROVIDES = ()
# --- /dependente ---


def init(ctx_):
    global ctx
    ctx = ctx_
    global NFILE, RFILE
    NFILE = ctx.DATA_DIR + '/notify.json'
    RFILE = ctx.DATA_DIR + '/rules.json'
    for n in EXPORTS:
        setattr(ctx, n, globals()[n])
    
