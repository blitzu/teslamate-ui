"""Rutele GET /api/* care erau scrise intr-un lant de `if p == ...` in `H.api` (server.py): acum sunt rute inregistrate, cu rol si `db=True` declarate la vedere (Faza C1).
Corpul fiecarei rute e cel vechi; numele din server se citesc prin S la apel (testele care le inlocuiesc pe S merg ca inainte).

Rolurile: poarta viewer-ului ramane in `do_GET` (VIEWER_GET_OK); aici 'user' = tot ce nu e pentru viewer, 'any' = rutele pe care si viewer-ul le vede."""
import time

from core.files import jload

S = None


def _req(a, demo_probe=True):
    """(demo, masina, limita, decalaj) ca in vechiul H.api: `demo` = TeslaMate nu are nicio masina; limita ajunge la 2001 (pagina dubleaza la 'Incarca inca' si cere +1)."""
    demo = S.has_cars() is False
    return demo, int(a.get('car', 1)), min(int(a.get('limit', 40)), 2001), int(a.get('offset', 0))


def _id(h):
    return int(h.path.split('?', 1)[0].rsplit('/', 1)[1])


# --- dependente (tools/gen_needs.py) ---
NEEDS = ('DATA_DIR', 'DEMO', 'DEMO_ONLY', 'DEMO_VD', 'DRIVECOST', 'EVENTS', 'FAMILY_OK', 'FL', 'FLOCK', 'IMP', 'LIVE', 'NDEFAULT', 'NHOOK', 'NLOCK',
    'NotFound', 'PF', 'PF_META', 'RLOCK', 'RLOG', 'TAGS', 'activity', 'battery', 'battery_health', 'caps_infer', 'cfg_public', 'cfg_test',
    'cfg_update', 'changelog_entries', 'charge_points', 'charge_solar', 'charges', 'decorate', 'demo_activity', 'demo_battery', 'demo_charge_points',
    'demo_health', 'demo_overview', 'demo_points', 'demo_sleep', 'demo_trip', 'drive_events', 'drive_points', 'drives', 'drives_by_ids',
    'fuel_fetch', 'fuel_info', 'ha_entities', 'ha_ok', 'has_cars', 'imp_action', 'list_filters', 'log', 'meta_update', 'notify', 'notify_clear',
    'nset_load', 'nset_save', 'overview', 'partner_register', 'period_days', 'pf_cfg_get', 'pf_start', 'pf_status', 'pf_stop', 'provider_list', 'q',
    'route', 'rule_clean', 'rules_load', 'rules_save', 'run_command', 'sleep_report', 'trip', 'update_apply', 'update_check', 'vehicle_data',
    'version_info', 'vin_for',)
PROVIDES = ()
# --- /dependente ---


def init(S_):
    global S
    S = S_
    route = S.route

    @route('GET', '/api/drives', role='user', db=True)
    def _drives(h, a):
        demo, car, lim, off = _req(a)
        if demo:
            return S.DRIVECOST.annotate(car, [dict(x) for x in S.DEMO['drives'][off:off + lim]], True) if S.DRIVECOST else S.DEMO['drives'][off:off + lim]
        lo, hi, ids = S.list_filters(a, 'drive')
        rows = S.drives(car, lim, off, lo, hi, ids)
        if S.DRIVECOST:
            S.DRIVECOST.annotate(car, rows)
        return S.TAGS.attach('drive', rows) if S.TAGS else rows

    @route('GET', '/api/drive/', role='user', prefix=True, db=True)
    def _drive(h, a):
        demo = _req(a)[0]
        did = _id(h)
        return dict(points=S.demo_points(did) if demo else S.drive_points(did), events=dict(hard_accel=2, hard_brake=1, regen_kwh=0.9, score=89) if demo else S.drive_events(did))

    @route('GET', '/api/trip/', role='user', prefix=True, db=True)
    def _trip(h, a):
        demo, car = _req(a)[:2]
        did = _id(h)
        return S.demo_trip(did) if demo else S.trip(car, did)

    @route('GET', '/api/charges', role='user', db=True)
    def _charges(h, a):
        demo, car, lim, off = _req(a)
        if demo:
            return S.decorate([dict(x) for x in S.DEMO['charges'][off:off + lim]])
        lo, hi, ids = S.list_filters(a, 'charge')
        rows = S.charges(car, lim, off, None, lo, hi, ids)
        return S.TAGS.attach('charge', rows) if S.TAGS else rows

    @route('GET', '/api/charge_row/', role='user', prefix=True, db=True)
    def _charge_row(h, a):
        demo, car = _req(a)[:2]
        cid = _id(h)
        rows = S.decorate([dict(x) for x in S.DEMO['charges'] if x['id'] == cid]) if demo else S.charges(car, 1, 0, cid)
        if not rows:
            raise S.NotFound()
        if S.TAGS and not demo:
            S.TAGS.attach('charge', rows)
        rows[0]['providers'] = S.provider_list(car, demo)
        return rows[0]

    @route('GET', '/api/drive_row/', role='user', prefix=True, db=True)
    def _drive_row(h, a):
        demo, car = _req(a)[:2]
        did = _id(h)
        rows = [dict(x) for x in S.DEMO['drives'] if x['id'] == did] if demo else S.drives_by_ids(car, [did])
        if not rows:
            raise S.NotFound()
        if S.DRIVECOST:
            S.DRIVECOST.annotate(car, rows, demo)
        if S.TAGS and not demo:
            S.TAGS.attach('drive', rows)
        return rows[0]

    @route('GET', '/api/charge/', role='user', prefix=True, db=True)
    def _charge_points(h, a):
        demo = _req(a)[0]
        cid = _id(h)
        return dict(points=S.demo_charge_points(cid) if demo else S.charge_points(cid))

    @route('GET', '/api/overview', role='user', db=True)
    def _overview(h, a):
        demo, car = _req(a)[:2]
        lo, hi, _ = S.list_filters(a, 'drive')
        days = S.period_days(lo, hi) if lo else max(1, min(int(a.get('days', 30)), 3650))
        return S.demo_overview(min(days, 730)) if demo else S.overview(car, days, lo, hi)

    @route('GET', '/api/fuel', role='user')
    def _fuel(h, a):
        return S.fuel_info()

    @route('GET', '/api/version', role='any')
    def _version(h, a):
        return S.version_info()

    @route('GET', '/api/changelog', role='any')
    def _changelog(h, a):
        return S.changelog_entries(max(1, min(int(a.get('limit', 8)), 50)))

    @route('GET', '/api/battery', role='user', db=True)
    def _battery(h, a):
        demo, car = _req(a)[:2]
        return S.demo_battery() if demo else S.battery(car)

    @route('GET', '/api/sleep', role='user', db=True)
    def _sleep(h, a):
        demo, car = _req(a)[:2]
        n = max(1, min(int(a.get('days', 7)), 60))
        return S.demo_sleep(n) if demo else S.sleep_report(car, n)

    @route('GET', '/api/activity', role='user', db=True)
    def _activity(h, a):
        demo, car = _req(a)[:2]
        return S.demo_activity() if demo else S.activity(car, min(int(a.get('days', 30)), 90), min(int(a.get('limit', 120)), 300))

    @route('GET', '/api/health_battery', role='user', db=True)
    def _health_battery(h, a):
        demo, car = _req(a)[:2]
        return S.demo_health() if demo else S.battery_health(car)

    @route('GET', '/api/charge_solar/', role='user', prefix=True, db=True)
    def _charge_solar(h, a):
        demo = _req(a)[0]
        return dict(available=False) if demo else S.charge_solar(_id(h))

    @route('GET', '/api/caps', role='user', db=True)
    def _caps(h, a):
        demo, car = _req(a)[:2]
        return dict(rear_seats=True) if demo else S.caps_infer(car)

    @route('GET', '/api/vdata', role='user', db=True)
    def _vdata(h, a):
        demo, car = _req(a)[:2]
        return S.DEMO_VD if demo else S.vehicle_data(car, a.get('force') == '1' and h.role != 'viewer')

    @route('GET', '/api/import/tessie/status', role='user')
    def _import_status(h, a):
        return dict(S.IMP)

    @route('GET', '/api/profiler/diag', role='user')
    def _profiler_diag(h, a):
        car = int(a.get('car', 1))
        PF = S.PF
        if S.DEMO_ONLY or PF['sim']:
            return dict(ok=True, sim=True)
        if time.time() - PF['diag'][0] < 8 and PF['diag'][1]:
            return PF['diag'][1]
        vin = S.vin_for(car)
        b, resp, c = S.pf_cfg_get(vin) if vin else (None, {}, 0)
        nf = len((b or {}).get('fields') or {})
        base = jload(S.DATA_DIR + '/profiler_base.json', None) or {}
        nb = len(base.get('fields') or {}) or 1                       # configuratia de baza (Sentry + usi/incuiere/geamuri), nu doar Sentry
        out = dict(ok=bool(b), synced=resp.get('synced'), fields=nf, base_fields=nb, normal=nf <= nb, state=S.LIVE.get(car, {}).get('state'), code=c)
        PF['diag'] = (time.time(), out)
        return out

    @route('GET', '/api/profiler', role='user')
    def _profiler(h, a):
        PF = S.PF
        with PF['lock']:                                  # pf_ingest modifica dictionarele din alt thread
            vals = {k: [v[0], v[1]] for k, v in PF['values'].items()}
            hist = {k: [x[1] for x in list(v)[-120:]] for k, v in PF['hist'].items()}
        return dict(S.pf_status(), meta=S.PF_META, values=vals, hist=hist)

    @route('GET', '/api/config', role='any')
    def _config(h, a):
        demo = _req(a)[0]
        if h.role != 'admin':
            return dict(error='forbidden')
        return dict(demo=True) if demo else dict(S.cfg_public(), role=h.role)

    @route('GET', '/api/config/ha_entities', role='user')
    def _ha_entities(h, a):
        if h.role != 'admin' or not S.ha_ok():
            return dict(ok=False, entities=[])
        return S.ha_entities()

    @route('GET', '/api/rules', role='user')
    def _rules(h, a):
        demo = _req(a)[0]
        fg = []
        try:
            fg = [x['n'] for x in S.q("select distinct name as n from geofences where name is not null order by 1")]
        except Exception:
            pass
        with S.RLOCK:
            lg = list(S.RLOG)
        return dict(rules=[] if demo else S.rules_load(), log=lg, geofences=fg or ['Acasă'], ha=S.ha_ok())

    @route('GET', '/api/notify', role='user')
    def _notify(h, a):
        with S.NLOCK:
            ev = list(S.EVENTS)
        return dict(events=ev, settings=S.nset_load(), hook=bool(S.NHOOK))

    # ---- POST (inainte hardcodate in H.do_POST): aceleasi reguli de PIN si rol, acum declarate la inregistrare
    @route('POST', '/api/notify/settings', role='user')
    def _notify_settings(h, body):
        st = S.nset_load()
        st.update({k: bool(v) for k, v in body.items() if k in S.NDEFAULT})
        S.nset_save(st)
        return dict(ok=True, settings=st)

    @route('POST', '/api/notify/test', role='user')
    def _notify_test(h, body):
        return dict(ok=True, sent=S.notify('test', '🔔 Test notificare', 'Notificările din aplicația Tesla funcționează.'))

    def _config_pin(h):
        """Configurarea: PIN-ul doar daca e setat; fara PIN, doar din reteaua locala. None = poate continua, altfel (corp, cod)."""
        if S.FL['pin']:
            pok, why, pcode = h.pin_check()
            if not pok:
                return dict(ok=False, reason=why), pcode
        if not S.FL['pin'] and h.via_internet():
            return dict(ok=False, reason='Setează mai întâi PIN-ul din rețeaua locală (acasă).'), 403
        return None

    @route('POST', '/api/config', role='admin')
    def _config_save(h, body):
        denied = _config_pin(h)
        if denied:
            return denied
        ok, err = S.cfg_update(body)
        return (dict(ok=ok, reason=err, config=S.cfg_public()), 200) if ok else (dict(ok=False, reason=err), 400)

    @route('POST', '/api/config/test', role='admin')
    def _config_test(h, body):
        denied = _config_pin(h)
        return denied or S.cfg_test(body.get('what'))

    @route('POST', '/api/import/tessie', pin=True, role='admin')
    def _import_tessie(h, body):
        return S.imp_action(int(body.get('car', 1)), body)

    @route('POST', '/api/charge/meta', pin=True, role='admin')
    def _charge_meta(h, body):
        try:
            cid = int(body.get('id'))
            if not S.q('select 1 from charging_processes where id=%s', (cid,)):
                return dict(ok=False, reason='Încărcare inexistentă'), 404
            meta = S.meta_update(cid, body)
            if meta.get('cost') is not None:
                S.notify_clear('tesla_charge_cost', 'charge_cost')           # costul a fost introdus: notificarea nu mai are rost
            return dict(ok=True, meta=meta)
        except (TypeError, ValueError) as e:
            return dict(ok=False, reason='Valoare invalidă (%s)' % e), 400

    @route('POST', '/api/fuel/refresh', pin=True, role='admin')
    def _fuel_refresh(h, body):
        return S.fuel_fetch()

    @route('POST', '/api/update/check', pin=True, role='admin')
    def _update_check(h, body):
        return dict(S.update_check(), info=S.version_info())

    @route('POST', '/api/update/apply', pin=True, role='admin')
    def _update_apply(h, body):
        res = S.update_apply()
        S.log('audit: update apply rol=%s ip=%s ok=%s' % (h.role, h.client_ip(), res.get('ok')))
        return res

    @route('POST', '/api/profiler/start', pin=True, role='admin')
    def _profiler_start(h, body):
        return S.pf_start(int(body.get('car', 1)), body.get('profile'), body.get('minutes', 5))

    @route('POST', '/api/profiler/stop', pin=True, role='admin')
    def _profiler_stop(h, body):
        return S.pf_stop(int(body.get('car', 1)), force=bool(body.get('force')))

    @route('POST', '/api/rules', pin=True, role='admin')
    def _rules_save(h, body):
        with S.FLOCK:                                     # doua cereri simultane nu mai pierd o modificare
            rs = S.rules_load()
            if body.get('delete'):
                rs = [r for r in rs if r['id'] != body['delete']]
            elif body.get('toggle'):
                for r in rs:
                    if r['id'] == body['toggle']:
                        r['enabled'] = not r.get('enabled')
            else:
                rs.append(S.rule_clean(body))
            S.rules_save(rs[:30])
        return dict(ok=True, rules=rs)

    @route('POST', '/api/fleet/register', pin=True, role='admin')
    def _fleet_register(h, body):
        return S.partner_register()

    @route('POST', '/api/cmd/', pin=True, role='admin', prefix=True, family_names=S.FAMILY_OK)
    def _cmd(h, body):
        name = h.path.split('?', 1)[0].rsplit('/', 1)[1]
        res = S.run_command(int(body.get('car', 1)), name, body.get('arg'))
        S.log('audit: cmd=%s rol=%s ip=%s ok=%s via=%s' % (name, h.role, h.client_ip(), (res or {}).get('ok'), (res or {}).get('via', 'fleet')))
        return res
