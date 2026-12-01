"""Calatorii: cursele separate de pauze scurte (< gap) se grupeaza intr-o singura calatorie, cu opririle si incarcarile dintre ele.
Aceeasi pauza (setare) e folosita si de reluarea 3D a traseului, ca lista si reluarea sa arate acelasi lant de curse."""
import datetime as dt
import time

from features.metrics import totals


def parse(s):
    return dt.datetime.fromisoformat(s) if s else None


def cost_of(g):
    """Costul energiei unei calatorii = suma costurilor curselor (campurile puse de drivecost.annotate); None daca nicio cursa nu are cost."""
    c = [d for d in g if d.get('cost_ev') is not None]
    if not c:
        return dict(cost_ev=None, price_kwh=None, cost_est=None, cost_ice=None, ice_saving=None, eq_l100=None)
    cost, km = sum(d['cost_ev'] for d in c), sum(d.get('distance') or 0 for d in c)
    kwh = sum(d.get('kwh') or 0 for d in c)
    litres = sum(d['cost_ev'] / d['fuel_price'] for d in c if d.get('fuel_price'))
    ice = [d['cost_ice'] for d in c if d.get('cost_ice') is not None]
    n_ice = len(ice) == len(c)
    return dict(cost_ev=round(cost, 2), price_kwh=round(cost / kwh, 3) if kwh else None, cost_est=any(d.get('cost_est') for d in c),
                cost_ice=round(sum(ice), 2) if n_ice else None, ice_saving=round(sum(ice) - cost, 2) if n_ice else None,
                eq_l100=round(litres / km * 100, 2) if km > 0 and all(d.get('fuel_price') for d in c) else None)


def _avg(xs):
    xs = [float(x) for x in xs if x is not None]
    return round(sum(xs) / len(xs), 1) if xs else None


def group(drives, charges, gap):
    """drives: lista de curse (cu start_date/end_date ISO); charges: incarcari; gap: timedelta. Intoarce calatoriile, cele mai noi primele."""
    ds = sorted((d for d in drives if d.get('end_date')), key=lambda d: d['start_date'])
    groups, cur = [], []
    for d in ds:
        if cur and parse(d['start_date']) - parse(cur[-1]['end_date']) >= gap:
            groups.append(cur)
            cur = []
        cur.append(d)
    if cur:
        groups.append(cur)
    out = []
    for g in groups:
        a, b = parse(g[0]['start_date']), parse(g[-1]['end_date'])
        ch = [c for c in charges if c.get('end_date') and a <= parse(c['start_date']) <= b]
        km = sum(d.get('distance') or 0 for d in g)
        kwh = sum(d.get('kwh') or 0 for d in g)
        mt = totals(g)                                                  # Wh/km doar din cursele valide (regula comuna)
        stops = []
        for x, y in zip(g, g[1:]):
            n = y.get('start_name')
            if n and n != '—' and n not in stops:
                stops.append(n)
        out.append(dict(**cost_of(g), id=g[0]['id'], start=g[0]['start_date'], end=g[-1]['end_date'], n_drives=len(g), km=round(km, 1), drive_min=round(sum(d.get('duration_min') or 0 for d in g)),
                        total_min=round((b - a).total_seconds() / 60), kwh=round(kwh, 1), wh_km=round(mt['wh_km']) if mt['wh_km'] is not None else None,
                        start_name=g[0].get('start_name'), end_name=g[-1].get('end_name'), stops=stops[:6], speed_max=max((d.get('speed_max') or 0 for d in g), default=0),
                        a_lat=g[0].get('start_lat'), a_lon=g[0].get('start_lon'), b_lat=g[-1].get('end_lat'), b_lon=g[-1].get('end_lon'), temp=_avg([d.get('outside_temp_avg') for d in g]),
                        n_charges=len(ch), charge_kwh=round(sum(c.get('charge_energy_added') or 0 for c in ch), 1),
                        charge_cost=round(sum((c.get('cost_eff') if c.get('cost_eff') is not None else c.get('cost')) or 0 for c in ch), 2), drive_ids=[d['id'] for d in g]))
    out.sort(key=lambda t: t['start'], reverse=True)
    return out


# --- dependente (tools/gen_needs.py) ---
NEEDS = ('DBDown', 'DEMO', 'DRIVECOST', 'OWN', 'TRIP_GAP', 'charges', 'decorate', 'demo_trip', 'drives', 'has_cars', 'route', 'trip',)
PROVIDES = ('TRIP_GAP',)
# --- /dependente ---


def init(ctx):
    def set_gap(h):
        ctx.TRIP_GAP = dt.timedelta(hours=h)

    gh = ctx.OWN.kv_get('trip_gap_h', 2)
    set_gap(gh if gh in (1, 2, 3, 4, 6, 12) else 2)

    @ctx.route('GET', '/api/trips')
    def list_trips(h, a):
        hc = ctx.has_cars()
        if hc is None:
            raise ctx.DBDown()
        days = max(1, min(int(a.get('days', 90)), 730))
        since = (dt.datetime.utcnow() - dt.timedelta(days=days)).isoformat()
        car = int(a.get('car', 1))
        if hc is False:
            drives = [dict(d) for d in ctx.DEMO['drives']]
            charges = ctx.decorate([dict(c) for c in ctx.DEMO['charges']])
        else:
            drives = ctx.drives(car, 5000, 0, dt.datetime.fromisoformat(since))
            charges = ctx.charges(car, 3000, 0, None, dt.datetime.fromisoformat(since))
        if ctx.DRIVECOST:
            ctx.DRIVECOST.annotate(car, drives, hc is False)
        trips = group(drives, charges, ctx.TRIP_GAP)
        return dict(gap_h=int(ctx.TRIP_GAP.total_seconds() // 3600), trips=trips)

    @ctx.route('POST', '/api/trips/gap', pin=True, role='admin')
    def gap(h, b):
        v = int(b.get('hours', 2))
        if v not in (1, 2, 3, 4, 6, 12):
            raise ValueError('pauza: 1, 2, 3, 4, 6 sau 12 ore')
        ctx.OWN.kv_set('trip_gap_h', v)
        set_gap(v)
        return dict(ok=True, gap_h=v)

    @ctx.route('GET', '/api/trips/detail')
    def detail(h, a):
        hc = ctx.has_cars()
        if hc is None:
            raise ctx.DBDown()
        did = int(a['id'])
        car = int(a.get('car', 1))
        data = ctx.demo_trip(did) if hc is False else ctx.trip(car, did)
        ids = [s['drive']['id'] for s in data['segments'] if s.get('drive')]
        # fara punctele complete in lista de curse; harta primeste punctele deja esantionate de trip()
        return dict(segments=data['segments'], stops=data['stops'], ids=ids)
