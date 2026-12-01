"""Costuri (#/costs): cat ai scos efectiv din buzunar pentru energie in perioada aleasa, unde, si cat din banii astia s-a dus pe condus, pe stationare (clima, preincalzire,
Sentry, somn) si cat a ramas. Cifra principala e SUMA PLATITA la incarcari (costul efectiv al fiecarei incarcari: manual > credit > Tesla > real din Home Assistant > loc salvat >
TeslaMate, ca in lista de incarcari). Imparțirea pe condus / stationare e o estimare (FIFO pe cursa din features.drivecost + consumul in stationare din features.idleuse), iar ce ramane
nealocat (energie ramasa in baterie sau scazuta din ea fata de inceputul perioadei, plus marja estimarii) e aratat separat, nu ascuns.

Invarianti (verificati in tests/test_costs.py):
  * paid = suma costului incarcarilor din perioada (cele fara pret nu se evalueaza, se numara);
  * suma pe furnizori = paid;
  * consumed = condus + stationare, rest = paid - consumed;
  * per_100km = suma / km condusi * 100."""
import datetime as dt
import re

UNKNOWN = ''
HOME_RE = re.compile(r'^(acas|home)', re.I)        # furnizorul dedus / setat pentru incarcarile de acasa
DAY_MAX, WEEK_MAX = 45, 240                        # peste 45 de zile graficul e pe saptamani, peste 240 pe luni


def _when(x):
    if isinstance(x, dt.datetime):
        return x.replace(tzinfo=None)
    try:
        return dt.datetime.fromisoformat(str(x).replace('Z', '')).replace(tzinfo=None)
    except ValueError:
        return None


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _local(w, tz):
    return w.replace(tzinfo=dt.timezone.utc).astimezone(tz).replace(tzinfo=None) if tz else w


def series(ch, dr, lo, hi, now, tz=None):
    """Banii platiti si kilometrii pe zi / saptamana / luna (dupa lungimea perioadei), ca sa se poata desena evolutia. Suma `home + other` pe toate casetele = suma platita;
    suma `km` = kilometrii perioadei. Casetele fara nimic sunt incluse (zero), ca axa timpului sa fie corecta."""
    pts = [(_local(_when(x['start_date']), tz), x) for x in ch + dr if _when(x.get('start_date'))]
    if not pts:
        return dict(unit='day', items=[])
    first = _local(lo, tz) if lo else min(p[0] for p in pts)
    last = _local((hi or now) - dt.timedelta(seconds=1), tz) if hi or lo else max(p[0] for p in pts)
    span = max(1, (last.date() - first.date()).days + 1)
    unit = 'day' if span <= DAY_MAX else 'week' if span <= WEEK_MAX else 'month'

    def key(d):
        d = d.date()
        if unit == 'week':
            d = d - dt.timedelta(days=d.weekday())
        elif unit == 'month':
            d = d.replace(day=1)
        return d

    keys, k = [], key(first)
    end = key(last)
    while k <= end:
        keys.append(k)
        k = k + dt.timedelta(days=1) if unit == 'day' else k + dt.timedelta(days=7) if unit == 'week' else (k.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    acc = {k: dict(k=k.isoformat(), home=0.0, other=0.0, km=0.0, kwh=0.0) for k in keys}
    for w, x in pts:
        b = acc.get(key(w))
        if b is None:
            continue
        if 'charge_energy_added' in x:
            b['kwh'] += _f(x.get('charge_energy_added'))
            if x.get('cost_eff') is not None:
                b['home' if HOME_RE.match((x.get('provider') or '').strip()) else 'other'] += _f(x['cost_eff'])
        else:
            b['km'] += _f(x.get('distance'))
    items = [dict(k=b['k'], home=round(b['home'], 2), other=round(b['other'], 2), km=round(b['km'], 1), kwh=round(b['kwh'], 1)) for b in acc.values()]
    return dict(unit=unit, items=items)


def summarize(charges, drives, drive_costs, idle, lo=None, hi=None, now=None, tz=None):
    """charges: randuri decorate (start_date, charge_energy_added, charge_energy_used, cost_eff, provider); drives: randuri de curse (id, start_date, distance, kwh);
    drive_costs: {id_cursa: (cost, pret_kwh, estimat)}; idle: rezultatul features.idleuse (kwh, cost) sau None; [lo, hi): perioada (None = nelimitat)."""
    now = now or dt.datetime.utcnow()

    def inside(x):
        w = _when(x.get('start_date'))
        return w is not None and (lo is None or w >= lo) and (hi is None or w < hi)

    ch = [c for c in charges if inside(c)]
    dr = [d for d in drives if inside(d)]
    priced = [c for c in ch if c.get('cost_eff') is not None]
    paid = round(sum(_f(c['cost_eff']) for c in priced), 2)
    kwh_added = sum(_f(c.get('charge_energy_added')) for c in ch)
    kwh_used = sum(_f(c.get('charge_energy_used')) for c in ch)
    kwh_priced = sum(_f(c.get('charge_energy_added')) for c in priced)

    by = {}
    for c in ch:
        name = (c.get('provider') or UNKNOWN).strip()
        b = by.setdefault(name, dict(name=name, n=0, kwh=0.0, paid=0.0, unpriced=0, kwh_priced=0.0))
        b['n'] += 1
        b['kwh'] += _f(c.get('charge_energy_added'))
        if c.get('cost_eff') is None:
            b['unpriced'] += 1
        else:
            b['paid'] += _f(c['cost_eff'])
            b['kwh_priced'] += _f(c.get('charge_energy_added'))
    providers = sorted((dict(name=b['name'], n=b['n'], kwh=round(b['kwh'], 1), paid=round(b['paid'], 2), unpriced=b['unpriced'],
                             price=round(b['paid'] / b['kwh_priced'], 3) if b['kwh_priced'] > 0 else None) for b in by.values()), key=lambda b: (-b['paid'], b['name']))

    km = sum(_f(d.get('distance')) for d in dr)
    dcost = [(drive_costs or {}).get(d.get('id')) for d in dr]
    driving_cost = round(sum(c[0] for c in dcost if c), 2) if any(dcost) else None
    driving_kwh = sum(_f(d.get('kwh')) for d in dr if _f(d.get('kwh')) > 0)
    parked = None
    if idle:
        parked = dict(kwh=round(_f(idle.get('kwh')), 2), cost=None if idle.get('cost') is None else round(_f(idle['cost']), 2), hours=idle.get('hours'),
                      cats=[dict(key=c['key'], kwh=c['kwh'], cost=c.get('cost')) for c in idle.get('cats', []) if c.get('kwh', 0) > 0])
    consumed = rest = None
    if driving_cost is not None and parked and parked['cost'] is not None:
        consumed = round(driving_cost + parked['cost'], 2)
        rest = round(paid - consumed, 2)

    days = None
    if lo is not None:
        days = max(1, int(((hi or now) - lo).total_seconds() // 86400) + (0 if hi else 1))
    elif ch or dr:
        first = min(w for w in (_when(x.get('start_date')) for x in ch + dr) if w)
        days = max(1, (now - first).days + 1)
    return dict(
        paid=paid if priced else None, n=len(ch), n_priced=len(priced), n_unpriced=len(ch) - len(priced),
        kwh_added=round(kwh_added, 1), kwh_used=round(kwh_used, 1), price_kwh=round(paid / kwh_priced, 3) if kwh_priced > 0 else None,
        providers=providers,
        km=round(km, 1), drives=len(dr),
        driving=dict(cost=driving_cost, kwh=round(driving_kwh, 1)), parked=parked, consumed=consumed, rest=rest,
        per100=dict(paid=round(paid / km * 100, 2) if priced and km > 0 else None, consumed=round(consumed / km * 100, 2) if consumed is not None and km > 0 else None),
        per_day=round(paid / days, 2) if priced and days else None, days=days,
        series=series(ch, dr, lo, hi, now, tz))


IDLE_MAX_DAYS = 400


# --- dependente (tools/gen_needs.py) ---
NEEDS = ('DBDown', 'DRIVECOST', 'IDLEUSE', 'LOCAL_TZ', '_charges_rows', 'charges', 'decorate', 'drives', 'has_cars', 'list_filters', 'log', 'route',)
PROVIDES = ()
# --- /dependente ---


def init(ctx):
    @ctx.route('GET', '/api/costs')
    def api(h, a):
        hc = ctx.has_cars()
        if hc is None:
            raise ctx.DBDown()
        if hc is False:
            return dict(empty=True)
        car = int(a.get('car', 1))
        lo, hi, _ = ctx.list_filters(a, 'drive')
        charges = ctx.charges(car, 100000, 0, None, lo, hi, None, budget=60)       # lantul unic de cost (features: server.charges): real din Home Assistant pentru cat apuca sa citeasca, restul din cache
        without = ctx.decorate(ctx._charges_rows(car, 100000, 0, lo=lo, hi=hi))      # acelasi lant, fara costul real din HA: ce ar fi iesit la tariful din TeslaMate
        drives = ctx.drives(car, 100000, 0, lo, hi)
        dc = getattr(ctx, 'DRIVECOST', None)
        try:
            costs = dc.costs(car, False) if dc else {}
        except Exception:  # noqa
            costs = {}
        idle, skipped = None, None
        idle_fn = getattr(ctx, 'IDLEUSE', None)
        starts = [_when(x.get('start_date')) for x in list(charges) + list(drives) if x.get('start_date')]
        first = lo or (min(w for w in starts if w) if any(starts) else None)
        if idle_fn and first:
            if ((hi or dt.datetime.utcnow()) - first).days > IDLE_MAX_DAYS:
                skipped = 'long'
            else:
                try:
                    idle = idle_fn(car, first, hi)
                except Exception as e:  # noqa
                    ctx.log('costuri: consum in stationare:', str(e)[:100], flush=True)
                    skipped = 'error'
        try:
            import zoneinfo
            tz = zoneinfo.ZoneInfo(ctx.LOCAL_TZ)
        except Exception:  # noqa
            tz = None
        out = summarize(charges, drives, costs, idle, lo, hi, tz=tz)
        real = [c for c in charges if c.get('cost_real') is not None]
        out['real_n'] = len(real)                                                # incarcari evaluate dupa energia luata efectiv din retea
        out['real_saved'] = round(sum(_f(w['cost_eff']) for w in without if w.get('cost_eff') is not None) - sum(_f(c['cost_eff']) for c in charges if c.get('cost_eff') is not None), 2) if real else None
        if skipped:
            out['idle_skipped'] = skipped
        return out
