"""Istoric din TeslaMate: masini, curse, incarcari (lantul de cost il da features/pricing.py), calatorii, somn/stationare, baterie, prezentare (overview) si scor de condus. Mutat din server.py (B3); numele de server se citesc prin S la fiecare apel, ca inainte (globale ale lui server)."""
import datetime
import datetime as dt
import math
import random
import re
from core.logutil import log

ctx = None




NAME_A = "coalesce(nullif(g.name,''), nullif(trim(both ', ' from concat_ws(', ', a.name, a.road, a.city)),''), a.display_name, '—')"
NAME_B = NAME_A.replace('g.', 'g2.').replace('a.', 'a2.')


def cars():
    return ctx.q("select c.id, coalesce(c.name,'Tesla') as name, c.model, c.trim_badging as trim, c.marketing_name, c.exterior_color as color, c.efficiency, c.vin, c.wheel_type from cars c order by c.display_priority, c.id")


DRIVE_SQL = f"""select d.id, d.start_date, d.end_date, d.distance, d.duration_min, d.speed_max, d.power_max, d.start_km, d.end_km,
        d.outside_temp_avg, d.inside_temp_avg, d.ascent, d.descent,
        (d.start_ideal_range_km - d.end_ideal_range_km) * c.efficiency as kwh,
        {NAME_A} as start_name, {NAME_B} as end_name, sp.battery_level as start_soc, ep.battery_level as end_soc,
        sp.latitude as start_lat, sp.longitude as start_lon, ep.latitude as end_lat, ep.longitude as end_lon
      from drives d join cars c on c.id=d.car_id
      left join geofences g on g.id=d.start_geofence_id left join addresses a on a.id=d.start_address_id
      left join geofences g2 on g2.id=d.end_geofence_id left join addresses a2 on a2.id=d.end_address_id
      left join positions sp on sp.id=d.start_position_id left join positions ep on ep.id=d.end_position_id
      where d.car_id=%s and d.end_date is not null"""


def _dtparam(s):
    """Data/ora din parametrul unei cereri (ISO, UTC); None daca lipseste sau e gresita."""
    try:
        return dt.datetime.fromisoformat(str(s).replace('Z', '')).replace(tzinfo=None) if s else None
    except ValueError:
        return None


def list_filters(a, kind):
    """(de la, pana la, id-uri) din ?from=&to=&tag= ; id-uri None = fara filtru pe tag."""
    tag = str(a.get('tag') or '').strip()
    ids = None
    if tag:
        ids = ctx.TAGS.ids(kind, tag) if ctx.TAGS else []
    return _dtparam(a.get('from')), _dtparam(a.get('to')), ids


def drives(car, limit, offset, lo=None, hi=None, ids=None):
    sql, par = ctx.DRIVE_SQL, [car]
    if lo:
        sql += ' and d.start_date >= %s'
        par.append(lo)
    if hi:
        sql += ' and d.start_date < %s'
        par.append(hi)
    if ids is not None:
        sql += ' and d.id = any(%s)'
        par.append(list(ids))
    return ctx.q(sql + " order by d.start_date desc limit %s offset %s", tuple(par) + (limit, offset))


def drives_by_ids(car, ids):
    return ctx.q(ctx.DRIVE_SQL + " and d.id = any(%s) order by d.start_date", (car, list(ids)))


def drive_points(did):
    rows = ctx.q("select date, latitude, longitude, speed, power, battery_level, elevation from positions where drive_id=%s order by date", (did,))
    step = max(1, len(rows) // 500)
    pick = rows[::step] + ([rows[-1]] if rows and (len(rows) - 1) % step else [])         # mereu si ultimul punct (destinatia)
    return [[r['date'], r['latitude'], r['longitude'], r['speed'], r['power'], r['battery_level'], r['elevation']] for r in pick]


RC_CACHE = {}        # (id, senzor, pret) -> cost real; incarcarile terminate nu se mai schimba


def real_cost(row, allow_fetch=True):
    """Cost real estimat al unei incarcari AC de acasa: energia importata din retea (istoric HA) x tarif. None daca nu se aplica / nu e in cache si nu se mai poate interoga."""
    try:
        price = float(ctx.cget('price_grid', 'PRICE_GRID', '') or 0) or float(row.get('tariff') or 0)
    except (TypeError, ValueError):
        price = float(row.get('tariff') or 0)
    if not price or row.get('dc') or (row.get('power_max') or 0) > 25 or not row.get('end_date') or not re.search(r'acas|home', row.get('name') or '', re.I):
        return None, False
    k = (row['id'], ctx.HA['grid'], price)
    if k in ctx.RC_CACHE:
        return ctx.RC_CACHE[k], False
    if not allow_fetch:
        return None, False
    t0, t1 = ctx._dtp(row['start_date']), ctx._dtp(row['end_date'])
    a, b = t0.replace(tzinfo=dt.timezone.utc).timestamp(), t1.replace(tzinfo=dt.timezone.utc).timestamp()
    cap = row.get('charge_energy_used') or row.get('charge_energy_added')
    es = ctx.ENERGYSRC.for_charge(row['id'], a, b) if (ctx.ENERGYSRC and cap) else None
    if es:                                            # originea energiei pe minute: retea directa + bateria casei incarcata din retea; soarele si bateria incarcata din soare = 0
        ctx.RC_CACHE[k] = round(es['phi'] * cap * price, 2)
        return ctx.RC_CACHE[k], True
    hist = ctx.ha_history(ctx.HA['grid'], t0 - dt.timedelta(minutes=1), t1)
    if not hist:                                      # eroare/lipsa istoric: nu cacha "0,00" pana la repornire
        return None, True
    grid = ctx._integral(hist, a, b)
    if cap:
        grid = min(grid, cap)                          # importul casei nu poate depasi energia luata de masina
    ctx.RC_CACHE[k] = round(grid * price, 2)
    return ctx.RC_CACHE[k], True


def charges(car, limit, offset, cid=None, lo=None, hi=None, ids=None, budget=20):
    """Incarcarile cu costul EFECTIV al fiecareia (manual > credit > Tesla > real din Home Assistant > loc salvat > TeslaMate): singurul loc unde se aplica lantul, folosit de TOATE paginile
    (liste, Sumar, Costuri, costul curselor, rapoarte, credit, statii), ca aceeasi incarcare sa aiba acelasi cost peste tot.
    `budget` = cate interogari NOI in Home Assistant are voie sa faca cererea; restul vine din cache (0 = doar din cache, fara nicio interogare). Cache-ul se completeaza cu
    features.drivecost.warm si la urmatoarele deschideri."""
    rows = ctx._charges_rows(car, limit, offset, cid, lo, hi, ids)
    if ctx.HA['grid']:
        for r in rows:
            try:
                val, fetched = ctx.real_cost(r, budget > 0)
                budget -= 1 if fetched else 0
                r['cost_real'] = val
            except Exception as e:  # noqa
                budget = 0                            # HA nu raspunde: nu mai incerca pentru restul randurilor (altfel cererea dureaza minute)
                log('real cost:', e, flush=True)
    return ctx.decorate(rows)


def _charges_rows(car, limit, offset, cid=None, lo=None, hi=None, ids=None):
    extra, par = '', []
    if lo:
        extra += ' and cp.start_date >= %s'
        par.append(lo)
    if hi:
        extra += ' and cp.start_date < %s'
        par.append(hi)
    if ids is not None:
        extra += ' and cp.id = any(%s)'
        par.append(list(ids))
    return ctx.q(f"""select cp.id, cp.start_date, cp.end_date, cp.charge_energy_added, cp.charge_energy_used, cp.duration_min, cp.cost, g.cost_per_unit as tariff,
        coalesce(pp.latitude, a.latitude) as lat, coalesce(pp.longitude, a.longitude) as lon,
        cp.start_battery_level as start_soc, cp.end_battery_level as end_soc, cp.outside_temp_avg, cp.start_rated_range_km, cp.end_rated_range_km,
        (select max(charger_power) from charges ch where ch.charging_process_id=cp.id) as power_max,
        coalesce((select bool_or(fast_charger_present) from charges ch where ch.charging_process_id=cp.id), false) as dc,
        {ctx.NAME_A} as name
      from charging_processes cp left join geofences g on g.id=cp.geofence_id left join addresses a on a.id=cp.address_id left join positions pp on pp.id=cp.position_id
      where cp.car_id=%s and cp.end_date is not null {'and cp.id=%s' if cid else ''}{extra} order by cp.start_date desc limit %s offset %s""", (car,) + ((cid,) if cid else ()) + tuple(par) + (limit, offset))


def charge_points(cid):
    rows = ctx.q("select date, charger_power, battery_level, charger_voltage, charger_actual_current, charge_energy_added from charges where charging_process_id=%s order by date", (cid,))
    step = max(1, len(rows) // 400)
    pick = rows[::step] + ([rows[-1]] if rows and (len(rows) - 1) % step else [])
    return [[r['date'], r['charger_power'], r['battery_level'], r['charger_voltage'], r['charger_actual_current'], r['charge_energy_added']] for r in pick]


TRIP_GAP = dt.timedelta(hours=2)     # curse cu pauza mai mica de 2 h = aceeasi calatorie


def _dtp(x):
    return dt.datetime.fromisoformat(x)


TRIP_MAX = 30                                                     # curse legate intr-o calatorie (la fel ca in pagina Journey, fara plafon de 12)


def trip(car, did):
    """Calatorie = cursa ceruta + cursele vecine cu pauza < 2 h. Intoarce segmentele cu puncte si opririle dintre ele (oprire / incarcare)."""
    rows = ctx.q("""select id, start_date, end_date from drives where car_id=%s and end_date is not null
        and start_date between (select start_date - interval '3 days' from drives where id=%s) and (select end_date + interval '3 days' from drives where id=%s)
        order by start_date""", (car, did, did))
    idx = next((i for i, r in enumerate(rows) if r['id'] == did), None)
    if idx is None:
        return dict(segments=[], stops=[])
    lo = hi = idx
    while lo > 0 and hi - lo < TRIP_MAX - 1 and ctx._dtp(rows[lo]['start_date']) - ctx._dtp(rows[lo - 1]['end_date']) < ctx.TRIP_GAP:
        lo -= 1
    while hi < len(rows) - 1 and hi - lo < TRIP_MAX - 1 and ctx._dtp(rows[hi + 1]['start_date']) - ctx._dtp(rows[hi]['end_date']) < ctx.TRIP_GAP:
        hi += 1
    chain = rows[lo:hi + 1]
    info = {d['id']: d for d in ctx.drives_by_ids(car, [r['id'] for r in chain])}
    per = max(120, 1400 // len(chain))
    segs = []
    for r in chain:
        pts = ctx.q("select date, latitude, longitude, speed, power, battery_level, elevation from positions where drive_id=%s order by date", (r['id'],))
        step = max(1, -(-len(pts) // per))
        sel = pts[::step]
        if pts and sel[-1] is not pts[-1]:
            sel.append(pts[-1])
        segs.append(dict(drive=info.get(r['id'], r), points=[[p['date'], p['latitude'], p['longitude'], p['speed'], p['power'], p['battery_level'], p['elevation']] for p in sel]))
    stops = []
    for a, b in zip(segs, segs[1:]):
        if not a['points']:
            continue
        t0, t1 = ctx._dtp(a['drive']['end_date']), ctx._dtp(b['drive']['start_date'])
        lat, lon = a['points'][-1][1], a['points'][-1][2]
        ch = ctx.q(f"""select cp.id, cp.start_date, cp.end_date, cp.charge_energy_added kwh, cp.start_battery_level s0, cp.end_battery_level s1,
            coalesce((select bool_or(fast_charger_present) from charges x where x.charging_process_id=cp.id), false) dc, {ctx.NAME_A} as name
            from charging_processes cp left join geofences g on g.id=cp.geofence_id left join addresses a on a.id=cp.address_id
            where cp.car_id=%s and cp.end_date is not null and cp.start_date between %s and %s order by cp.start_date limit 1""",
               (car, t0 - dt.timedelta(minutes=10), t1))
        if ch:
            c = ch[0]
            stops.append(dict(kind='charge', lat=lat, lon=lon, start=c['start_date'], end=c['end_date'], kwh=c['kwh'], s0=c['s0'], s1=c['s1'], dc=c['dc'], name=c['name']))
        else:
            stops.append(dict(kind='stop', lat=lat, lon=lon, start=a['drive']['end_date'], end=b['drive']['start_date'], name=a['drive'].get('end_name')))
    return dict(segments=segs, stops=stops)


def demo_trip(did):
    d1 = next((d for d in ctx.DEMO['drives'] if d['id'] == did), ctx.DEMO['drives'][0])
    p1 = ctx.demo_points(d1['id'])
    t_end = ctx._dtp(p1[-1][0])
    r = random.Random(did + 99)
    lat, lon, soc, hd = p1[-1][1], p1[-1][2], 34.0, r.uniform(0, 6.28)
    start2 = t_end + dt.timedelta(minutes=24)
    p2 = []
    for k in range(140):
        hd += r.uniform(-.14, .14)
        v = 70 + 30 * math.sin(k / 12) + r.uniform(-8, 8)
        step = max(v, 5) / 3600 * 20 / 111
        lat += math.cos(hd) * step
        lon += math.sin(hd) * step * .72
        soc -= .09
        p2.append([(start2 + dt.timedelta(seconds=k * 20)).isoformat(), lat, lon, max(0, round(v)), round(v * 1.3 - 30 + r.uniform(-25, 15)), round(soc, 1), 120 + 40 * math.sin(k / 18)])
    end2 = ctx._dtp(p2[-1][0])
    mk = lambda i, a, b, pts, n0, n1: dict(id=i, start_date=a.isoformat(), end_date=b.isoformat(), distance=round(len(pts) * 0.33, 1), duration_min=round((b - a).total_seconds() / 60),
                                          start_name=n0, end_name=n1, start_soc=pts[0][5], end_soc=pts[-1][5], kwh=round(len(pts) * 0.33 * 0.15, 1))
    segs = [dict(drive=mk(d1['id'], ctx._dtp(p1[0][0]), t_end, p1, d1['start_name'], 'Supercharger Pitești'), points=p1),
            dict(drive=mk(d1['id'] + 1000, start2, end2, p2, 'Supercharger Pitești', 'Sibiu'), points=p2)]
    stops = [dict(kind='charge', lat=p1[-1][1], lon=p1[-1][2], start=t_end.isoformat(), end=start2.isoformat(), kwh=17.9, s0=round(p1[-1][5]), s1=round(p1[-1][5] + 28), dc=True, name='Supercharger Pitești')]
    return dict(segments=segs, stops=stops)


def _runs(rows, now):
    """Contopeste randurile din states in intervale (sleep = asleep+offline, awake = online), cronologic."""
    out = []
    for r in rows:
        k = 'sleep' if r['s'] in ('asleep', 'offline') else 'awake'
        st, en = r['start_date'], r['end_date']
        if out and out[-1]['s'] == k and out[-1]['end'] == st:
            out[-1]['end'] = en
        else:
            out.append(dict(s=k, start=st, end=en))
    return out


def sleep_report(car, days, full=False):
    """Somn si consum in repaus: intervale de somn/veghe, scurgere de baterie intre activitati (curse/incarcari), tipar de treziri."""
    now = dt.datetime.utcnow()
    since = now - dt.timedelta(days=days)
    P = lambda x: dt.datetime.fromisoformat(x) if x else now
    rows = ctx.q("select state::text as s, start_date, end_date from states where car_id=%s and coalesce(end_date, now() at time zone 'utc') > %s order by start_date", (car, since))
    runs = _runs(rows, now)
    for r in runs:                                   # taie la fereastra ceruta
        if P(r['start']) < since:
            r['start'] = since.isoformat()
    sleep_s = sum((min(P(r['end']), now) - P(r['start'])).total_seconds() for r in runs if r['s'] == 'sleep')
    win = max((now - since).total_seconds(), 1)
    # trezirile scurte repetate (tipar de tip 'ciclu BLE'): perioade veghe intre doua somnuri, fara curse/incarcari
    eff = (ctx.q("select efficiency from cars where id=%s", (car,)) or [{'efficiency': 0.15}])[0]['efficiency'] or 0.15
    acts = ctx.q(f"""select 'd' as k, d.start_date, d.end_date, sp.battery_level as s0, ep.battery_level as s1, sp.ideal_battery_range_km as r0, ep.ideal_battery_range_km as r1, {NAME_B} as place
        from drives d left join positions sp on sp.id=d.start_position_id left join positions ep on ep.id=d.end_position_id
        left join geofences g2 on g2.id=d.end_geofence_id left join addresses a2 on a2.id=d.end_address_id
        where d.car_id=%s and d.end_date is not null and d.end_date > %s
        union all select 'c', cp.start_date, cp.end_date, cp.start_battery_level, cp.end_battery_level, cp.start_ideal_range_km, cp.end_ideal_range_km, {ctx.NAME_A} as place
        from charging_processes cp left join geofences g on g.id=cp.geofence_id left join addresses a on a.id=cp.address_id
        where cp.car_id=%s and cp.end_date is not null and cp.end_date > %s order by 2""", (car, since, car, since))
    busy = [(P(a['start_date']), P(a['end_date'])) for a in acts]
    awake = [(P(r['end']) - P(r['start'])).total_seconds() / 60 for i, r in enumerate(runs)
             if r['s'] == 'awake' and r['end'] and 0 < i < len(runs) - 1 and not any(b0 < P(r['end']) and b1 > P(r['start']) for b0, b1 in busy)]      # fara curse/incarcari in ele
    short = [m for m in awake if 8 <= m <= 16]
    idle = []
    for a, b in zip(acts, acts[1:]):
        t0, t1 = P(a['end_date']), P(b['start_date'])
        hrs = (t1 - t0).total_seconds() / 3600
        if hrs < 0.5 or a['s1'] is None or b['s0'] is None:
            continue
        sl = sum(max(0, (min(P(r['end']), t1) - max(P(r['start']), t0)).total_seconds()) for r in runs if r['s'] == 'sleep') / 3600
        drop = a['s1'] - b['s0']
        kwh = ((a['r1'] or 0) - (b['r0'] or 0)) * eff if a['r1'] is not None and b['r0'] is not None else None
        idle.append(dict(place=a.get('place'), start=a['end_date'], end=b['start_date'], hours=round(hrs, 2), sleep_h=round(sl, 2), drop=drop, kwh=round(kwh, 2) if kwh is not None else None,
                         per_h=round(drop / hrs, 3), pct_sleep=round(sl / hrs * 100)))
    tot_h = sum(i['hours'] for i in idle)
    tot_drop = sum(i['drop'] for i in idle)
    tot_kwh = sum(i['kwh'] for i in idle if i['kwh'] is not None)
    by_day = {}
    try:
        import zoneinfo
        tz = zoneinfo.ZoneInfo(ctx.LOCAL_TZ)
    except Exception:  # noqa
        tz = dt.timezone.utc
    for r in runs:                                                   # zilele se taie la miezul noptii LOCAL (ca restul statisticilor), durata din timestamp-uri (corect si la schimbarea orei)
        if r['s'] != 'sleep':
            continue
        a, b = P(r['start']).replace(tzinfo=dt.timezone.utc).astimezone(tz), min(P(r['end']), now).replace(tzinfo=dt.timezone.utc).astimezone(tz)
        while a < b:
            d0 = a.replace(hour=0, minute=0, second=0, microsecond=0)
            e = min(b, (d0 + dt.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0))
            if e <= a:
                break
            k = d0.date().isoformat()
            by_day[k] = by_day.get(k, 0) + (e.timestamp() - a.timestamp())
            a = e
    return dict(days=days, runs=runs[-300:], sleep_pct=round(sleep_s / win * 100, 1), sleep_h=round(sleep_s / 3600, 1),
                wakes=len([r for r in runs if r['s'] == 'awake']), short_wakes=len(short), short_med=round(sorted(short)[len(short) // 2], 1) if short else None,
                idle=idle[::-1][:30], **(dict(idle_all=idle[::-1]) if full else {}), idle_hours=round(tot_h, 1), idle_drop=tot_drop, idle_kwh=round(tot_kwh, 1), per_h=round(tot_drop / tot_h, 3) if tot_h else None,
                kwh_day=round(tot_kwh / (tot_h / 24), 2) if tot_h else None, by_day=[dict(day=k, pct=round(v / 864, 1)) for k, v in sorted(by_day.items())])


def activity(car, days, limit):
    """Cronologie unificata: curse, incarcari, stationari (>= 1 h), update-uri software, evenimente/automatizari din aplicatie."""
    since = dt.datetime.utcnow() - dt.timedelta(days=days)
    ev = []
    for d in ctx.drives(car, 2000, 0, since):
        if ctx._dtp(d['start_date']) >= since:
            ev.append(dict(type='drive', t=d['start_date'], end=d['end_date'], id=d['id'], title='%s → %s' % (d['start_name'], d['end_name']),
                           km=d['distance'], kwh=d['kwh'], soc0=d['start_soc'], soc1=d['end_soc']))
    for c in ctx.charges(car, 2000, 0, None, since):               # acelasi cost ca in lista de incarcari (inclusiv costul real)
        if ctx._dtp(c['start_date']) >= since:
            ev.append(dict(type='charge', t=c['start_date'], end=c['end_date'], id=c['id'], title=c['name'], kwh=c['charge_energy_added'], soc0=c['start_soc'], soc1=c['end_soc'], dc=c['dc'], cost=c['cost_eff']))
    try:
        for i in ctx.sleep_report(car, min(days, 30), full=True)['idle_all']:
            if i['hours'] >= 1:
                ev.append(dict(type='parked', t=i['start'], end=i['end'], title=i['place'] or '—', hours=i['hours'], drop=i['drop'], sleep_pct=i['pct_sleep'], kwh=i['kwh']))
    except Exception as e:  # noqa
        log('activity parked:', e, flush=True)
    for u in ctx.q("select start_date, version from updates where car_id=%s and start_date > %s", (car, since)):
        ev.append(dict(type='update', t=u['start_date'], title=u['version']))
    with ctx.NLOCK:
        app_ev = list(ctx.EVENTS)
    for e in app_ev:
        if ctx._dtp(e['t']) >= since:
            ev.append(dict(type='app', t=e['t'], title=e['title'], msg=e['msg'], kind=e['kind']))
    ev.sort(key=lambda x: x['t'], reverse=True)
    return ev[:limit]


def demo_activity():
    now = dt.datetime.utcnow()
    ev = []
    for d in ctx.DEMO['drives'][:12]:
        ev.append(dict(type='drive', t=d['start_date'], end=d['end_date'], id=d['id'], title='%s → %s' % (d['start_name'], d['end_name']), km=d['distance'], kwh=d['kwh'], soc0=d['start_soc'], soc1=d['end_soc']))
    for c in ctx.DEMO['charges'][:5]:
        ev.append(dict(type='charge', t=c['start_date'], end=c['end_date'], id=c['id'], title=c['name'], kwh=c['charge_energy_added'], soc0=c['start_soc'], soc1=c['end_soc'], dc=c['dc'], cost=c['cost']))
    ev.append(dict(type='update', t=(now - dt.timedelta(days=12)).isoformat(), title='2026.14.3'))
    ev.append(dict(type='parked', t=(now - dt.timedelta(hours=20)).isoformat(), end=(now - dt.timedelta(hours=8)).isoformat(), title='Acasă', hours=12, drop=1, sleep_pct=78, kwh=0.6))
    ev.sort(key=lambda x: x['t'], reverse=True)
    return ev


def battery_health(car):
    """Capacitate utilizabila estimata din incarcari, curbe de incarcare comparate, consum in functie de temperatura si viteza."""
    ses = ctx.q("""select cp.id, cp.start_date, cp.charge_energy_added as kwh, cp.start_battery_level as s0, cp.end_battery_level as s1,
        (select bool_or(fast_charger_present) from charges ch where ch.charging_process_id=cp.id) as dc
        from charging_processes cp where cp.car_id=%s and cp.end_date is not null and cp.charge_energy_added > 3 and cp.end_battery_level - cp.start_battery_level >= 15
        order by cp.start_date""", (car,))
    cap = [dict(date=x['start_date'], cap=round(x['kwh'] / (x['s1'] - x['s0']) * 100, 1)) for x in ses]
    vals = [c['cap'] for c in cap]
    med = lambda v: sorted(v)[len(v) // 2] if v else None
    now_c, first_c = (med(vals[-8:]), med(vals[:8])) if len(vals) >= 16 else (med(vals), None)     # sub 16 sesiuni esantioanele s-ar suprapune: nu pretindem o degradare
    last = [x for x in ses[-12:]][-6:]
    curves = []
    for x in last:
        pts = ctx.q("""select battery_level as soc, avg(charger_power) as kw from charges where charging_process_id=%s and battery_level is not null and charger_power is not null
            group by battery_level order by 1""", (x['id'],))
        bucket = {}
        for p in pts:
            bucket.setdefault(int(p['soc']) // 5 * 5, []).append(p['kw'])
        curves.append(dict(id=x['id'], date=x['start_date'], dc=bool(x['dc']), pts=[[k, round(sum(v) / len(v), 1)] for k, v in sorted(bucket.items())]))
    eff = (ctx.q("select efficiency from cars where id=%s", (car,)) or [{'efficiency': 0.15}])[0]['efficiency'] or 0.15
    dr = ctx.q("""select d.distance, d.duration_min, d.outside_temp_avg as t, (d.start_ideal_range_km - d.end_ideal_range_km) as rng from drives d
        where d.car_id=%s and d.end_date is not null and d.distance > 5 and d.duration_min > 3 and d.start_date > (now() at time zone 'utc') - interval '1 year'""", (car,))
    bt, bs = {}, {}
    for d in dr:
        if d['rng'] is None or d['distance'] is None or d['distance'] <= 0:
            continue
        wh = d['rng'] * eff * 1000 / d['distance']
        if not 40 < wh < 400:
            continue
        if d['t'] is not None:
            bt.setdefault(int(d['t'] // 5 * 5), []).append(wh)
        sp = d['distance'] / d['duration_min'] * 60
        bs.setdefault(int(sp // 20 * 20), []).append(wh)
    f = lambda b: [dict(x=k, wh=round(sum(v) / len(v)), n=len(v)) for k, v in sorted(b.items())]
    return dict(capacity=cap, cap_now=now_c, cap_first=first_c, degradation=round((1 - now_c / first_c) * 100, 1) if now_c and first_c else None,
                curves=curves, by_temp=f(bt), by_speed=f(bs))


HARD_WIN, HARD_BRAKE, HARD_ACCEL = 1.5, 3.0, 3.5     # fereastra (s) si pragurile (m/s2) pentru franare/accelerare brusca
SCORE_REF_KM = 30                                    # cursele mai lungi de atat au penalizarea micsorata proportional


def hard_events(pts, win=HARD_WIN, brake=HARD_BRAKE, accel=HARD_ACCEL):
    """pts = [(secunde, km/h)]. Numara EPISOADE de franare/accelerare brusca, cu acceleratia masurata pe o fereastra de ~1,5 s: viteza vine in km/h intregi
    si punctele pot fi la 0,25 s, iar intre doua puncte vecine o treapta de 1-2 km/h ar parea 1-2 m/s2 (zgomot de cuantizare)."""
    n, k = len(pts), 0
    acc = brk = 0
    in_acc = in_brk = False
    for i in range(n):
        k = max(k, i)
        while k < n and pts[k][0] - pts[i][0] < win:
            k += 1
        if k >= n:
            break
        dtt = pts[k][0] - pts[i][0]
        if dtt > 6:
            continue                                     # gol in date: nu estimam
        g = (pts[k][1] - pts[i][1]) / 3.6 / dtt
        if g > accel:
            if not in_acc:
                acc, in_acc = acc + 1, True
        elif g < accel * 0.5:
            in_acc = False
        if g < -brake:
            if not in_brk:
                brk, in_brk = brk + 1, True
        elif g > -brake * 0.5:
            in_brk = False
    return acc, brk


def drive_score(acc, brk, km):
    """100 - (5 x franari + 3 x accelerari), cu penalizarea scazuta proportional pentru cursele mai lungi de 30 km."""
    scale = SCORE_REF_KM / max(float(km or 0), SCORE_REF_KM)
    return max(0, round(100 - (5 * brk + 3 * acc) * scale))


def drive_events(did):
    """Evenimente din puncte brute: franari/accelerari bruste, energie recuperata, scor de conducere."""
    rows = ctx.q("select date, speed, power from positions where drive_id=%s and speed is not null order by date", (did,))
    regen = 0.0
    pts = []
    for r in rows:
        pts.append((ctx._dtp(r['date']).timestamp(), r['speed']))
    for a, b in zip(rows, rows[1:]):
        dtt = (ctx._dtp(b['date']) - ctx._dtp(a['date'])).total_seconds()
        if 0 < dtt <= 6 and b['power'] is not None and b['power'] < 0:
            regen += -b['power'] * dtt / 3600
    acc, brk = ctx.hard_events(pts)
    d = ctx.q("select distance from drives where id=%s", (did,))
    return dict(hard_accel=acc, hard_brake=brk, regen_kwh=round(regen, 2), score=ctx.drive_score(acc, brk, d[0]['distance'] if d else 0))


# O cursa conteaza in Wh/km doar daca are autonomie la ambele capete, cel putin 1 km, energie pozitiva si sub 1500 Wh/km (aceeasi regula ca la Statistici consum)
VALID_DRIVE_SQL = """d.distance >= 1 and d.start_ideal_range_km is not null and d.end_ideal_range_km is not null
    and (d.start_ideal_range_km-d.end_ideal_range_km)*c.efficiency > 0 and (d.start_ideal_range_km-d.end_ideal_range_km)*c.efficiency*1000/d.distance <= 1500"""


def overview(car, days, lo=None, hi=None):
    """Totaluri pe perioada: ultimele `days` zile, sau [lo, hi) cand e data (ca listele si restul statisticilor)."""
    since = lo or (dt.datetime.utcnow() - dt.timedelta(days=days))
    until = hi
    dh, ch_h = (' and d.start_date < %s' if until else ''), (' and start_date < %s' if until else '')
    P = (car, since) + ((until,) if until else ())
    d = ctx.q("""select count(*) n, coalesce(sum(d.distance),0) km, coalesce(sum(d.distance) filter (where d.start_ideal_range_km is not null and d.end_ideal_range_km is not null),0) km_e,
        coalesce(sum(d.duration_min),0) minutes,
        coalesce(sum((d.start_ideal_range_km-d.end_ideal_range_km)*c.efficiency),0) kwh, coalesce(max(d.speed_max),0) vmax,
        coalesce(sum(d.distance) filter (where """ + VALID_DRIVE_SQL + """),0) km_v,
        coalesce(sum((d.start_ideal_range_km-d.end_ideal_range_km)*c.efficiency) filter (where """ + VALID_DRIVE_SQL + """),0) kwh_v,
        count(*) filter (where """ + VALID_DRIVE_SQL + """) n_v
        from drives d join cars c on c.id=d.car_id where d.car_id=%s and d.start_date>=%s""" + dh + """ and d.end_date is not null""", P)[0]
    ch = ctx.q("""select count(*) n, coalesce(sum(charge_energy_added),0) kwh, coalesce(sum(cost),0) cost, coalesce(sum(duration_min),0) minutes
        from charging_processes where car_id=%s and start_date>=%s""" + ch_h + """ and end_date is not null""", P)[0]
    byday = ctx.q(f"""select to_char(date_trunc('day', d.start_date at time zone 'UTC' at time zone '{ctx.LOCAL_TZ}'),'YYYY-MM-DD') as day, sum(d.distance) km,
        sum((d.start_ideal_range_km-d.end_ideal_range_km)*c.efficiency) kwh from drives d join cars c on c.id=d.car_id
        where d.car_id=%s and d.start_date>=%s""" + dh + """ and d.end_date is not null group by 1 order by 1""", P)
    chday = ctx.q(f"""select to_char(date_trunc('day', start_date at time zone 'UTC' at time zone '{ctx.LOCAL_TZ}'),'YYYY-MM-DD') as day, sum(charge_energy_added) kwh, sum(cost) cost
        from charging_processes where car_id=%s and start_date>=%s""" + ch_h + """ and end_date is not null group by 1 order by 1""", P)
    try:                                                      # cost efectiv: acelasi lant ca in lista de incarcari (manual > real > loc salvat > TeslaMate), prin decorate()
        budget, tot, man, kwh_c = 60, 0.0, 0, 0.0         # kwh_c = kWh doar din sesiunile cu cost cunoscut (pentru pretul mediu pe kWh)
        rows = ctx.charges(car, 5000, 0, None, since, until, None, budget=budget)
        import zoneinfo
        ltz = zoneinfo.ZoneInfo(ctx.LOCAL_TZ)
        per_day = {}
        for r in rows:
            if r['cost_eff'] is not None:
                tot += r['cost_eff']
                kwh_c += r['charge_energy_added'] or 0
                day = ctx._dtp(r['start_date']).replace(tzinfo=dt.timezone.utc).astimezone(ltz).strftime('%Y-%m-%d')
                per_day[day] = per_day.get(day, 0.0) + r['cost_eff']
            man += 1 if r.get('cost_manual') is not None else 0
        ch['cost_eff'] = round(tot, 2)
        ch['manual_n'] = man
        ch['kwh_c'] = round(kwh_c, 2)
        for x in chday:                                       # barele zilnice folosesc aceleasi costuri ca totalul
            x['cost'] = round(per_day.get(x['day'], 0.0), 2)
        if ctx.ha_ok() and ctx.HA['grid']:
            ch['cost_real'] = ch['cost_eff']
    except Exception as e:  # noqa
        log('overview cost:', e, flush=True)
    odo = ctx.q("select max(odometer) odo from positions where car_id=%s", (car,))
    ev_total = None
    if ctx.DRIVECOST:
        try:
            ev_total = ctx.DRIVECOST.total(car, [r['id'] for r in ctx.q("select id from drives where car_id=%s and start_date>=%s" + (' and start_date < %s' if until else '') + " and end_date is not null", P)])
        except Exception as e:  # noqa
            log('cost curse (stats):', e, flush=True)
    ice = ctx.ice_calc(byday, d['kwh'], ch.get('cost_eff', ch['cost']), ch.get('kwh_c', ch['kwh']), ev_total=ev_total)
    return dict(days=days, drives=d, charges=ch, by_day=byday, charge_by_day=chday, odometer=(odo[0]['odo'] if odo else None), ice=ice)


def period_days(lo, hi, default=30):
    """Cate zile are perioada [lo, hi) (sau pana acum), ca eticheta si ca valoare pentru calculele "pe zi"."""
    if not lo:
        return default
    return max(1, int(((hi or dt.datetime.utcnow()) - lo).total_seconds() // 86400) + (0 if hi else 1))


def sleep_info(car):
    """Somn din tabelul states TeslaMate. Atentie: la aceasta masina 'offline' = adormita (confirmat cu senzorul BLE), deci asleep+offline = somn;
    randurile consecutive se contopesc intr-un singur interval de somn."""
    rows = ctx.q("select state::text as s, start_date, end_date from states where car_id=%s order by start_date desc limit 120", (car,))
    if not rows:
        return None
    now = dt.datetime.utcnow()
    P = lambda x: dt.datetime.fromisoformat(x) if x else now
    runs = []                                    # (sleeping?, start, end|None) de la cel mai nou la cel mai vechi
    for r in rows:
        sl = r['s'] in ('asleep', 'offline')
        if runs and runs[-1][0] == sl:
            runs[-1][1] = r['start_date']
        else:
            runs.append([sl, r['start_date'], r['end_date']])
    cur = runs[0]
    prev = next((x for x in runs[1:] if x[0] and x[2]), None) if cur[0] else next((x for x in runs if x[0] and x[2]), None)
    lo = now - dt.timedelta(hours=24)
    sec24 = sum(max(0, (min(P(x[2]), now) - max(P(x[1]), lo)).total_seconds()) for x in runs if x[0])
    return dict(state='asleep' if cur[0] else 'online', since=cur[1], last=dict(start=prev[1], end=prev[2]) if prev else None, sec24=sec24)


def battery(car):
    rng = ctx.q("""select to_char(date_trunc('week', date),'YYYY-MM-DD') week, avg(ideal_battery_range_km*100.0/battery_level) as range100,
        avg(rated_battery_range_km*100.0/battery_level) as rated100 from positions
        where car_id=%s and battery_level>=20 and ideal_battery_range_km is not null and date>now() - interval '2 years' group by 1 order by 1""", (car,))
    states = ctx.q("""select state::text as s, sum(extract(epoch from (coalesce(end_date, now()) - start_date)))/3600 as hours from states
        where car_id=%s and start_date>now() - interval '30 days' group by 1""", (car,))
    upd = ctx.q("select start_date, version from updates where car_id=%s order by start_date desc limit 8", (car,))
    return dict(range100=rng, states=states, updates=upd)


EXPORTS = ['DRIVE_SQL', 'HARD_ACCEL', 'HARD_BRAKE', 'HARD_WIN', 'NAME_A', 'NAME_B', 'RC_CACHE', 'SCORE_REF_KM', 'TRIP_GAP', 'TRIP_MAX', 'VALID_DRIVE_SQL', '_charges_rows', '_dtp', '_dtparam', '_runs', 'activity', 'battery', 'battery_health', 'cars', 'charge_points', 'charges', 'demo_activity', 'demo_trip', 'drive_events', 'drive_points', 'drive_score', 'drives', 'drives_by_ids', 'hard_events', 'list_filters', 'overview', 'period_days', 'real_cost', 'sleep_info', 'sleep_report', 'trip']


# --- dependente (tools/gen_needs.py) ---
NEEDS = ('DEMO', 'DRIVECOST', 'DRIVE_SQL', 'ENERGYSRC', 'EVENTS', 'HA', 'LOCAL_TZ', 'NAME_A', 'NLOCK', 'RC_CACHE', 'TAGS', 'TRIP_GAP',
    '_charges_rows', '_dtp', '_integral', 'cget', 'charges', 'decorate', 'demo_points', 'drive_score', 'drives', 'drives_by_ids', 'ha_history',
    'ha_ok', 'hard_events', 'ice_calc', 'q', 'real_cost', 'sleep_report',)
PROVIDES = ()
# --- /dependente ---


def init(ctx_):
    global ctx
    ctx = ctx_
    for n in EXPORTS:
        setattr(ctx, n, globals()[n])
