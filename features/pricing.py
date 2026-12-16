"""Costul incarcarilor (manual > credit > Tesla > real din HA > loc salvat > TeslaMate), furnizori, cursuri valutare, pretul combustibilului si comparatia cu masina termica. Mutat din server.py (B4); numele de server se citesc prin S la fiecare apel, ca inainte (globale ale lui server)."""
import datetime
import datetime as dt
import json
import re
import threading
import time
from core.logutil import log
from core.files import jload, jsave

ctx = None


# ---------------------------------------------------------------- cost / furnizor per incarcare (doar in aplicatie) + pret combustibil zilnic
METAFILE = ''     # {id_incarcare: {cost: total, provider: nume}} - nu se scrie nimic in TeslaMate   # se stabileste in init(): S.DATA_DIR + '/charge_meta.json'
FUELFILE = ''     # {days: {YYYY-MM-DD: {euro95: EUR/l, diesel: EUR/l, rate: EUR->moneda, cur: cod, upd: data sursei, ts: cand am citit}}}   # se stabileste in init(): S.DATA_DIR + '/fuel_prices.json'
MLOCK = threading.Lock()
PROV_AUTO = [(r'supercharger', 'Tesla Supercharger'), (r'acas|home', 'Acasă'), (r'ionity', 'Ionity'), (r'renovatio', 'Renovatio'), (r'enel', 'Enel X'), (r'eldrive', 'Eldrive'),
             (r'electrica', 'Electrica'), (r'\bmol\b', 'MOL'), (r'omv', 'OMV'), (r'petrom', 'Petrom'), (r'kaufland', 'Kaufland'), (r'lidl', 'Lidl'), (r'mega image', 'Mega Image'),
             (r'fastned', 'Fastned'), (r'allego', 'Allego'), (r'shell', 'Shell Recharge'), (r'virta', 'Virta'), (r'nelion', 'Nelion'), (r'plugpoint|plug point', 'PlugPoint'),
             (r'rompetrol', 'Rompetrol'), (r'lukoil', 'Lukoil'), (r'socar', 'Socar'), (r'electra', 'Electra'), (r'atlante', 'Atlante')]
CUR_CODES = {'lei': 'RON', 'ron': 'RON', '€': 'EUR', 'eur': 'EUR', '$': 'USD', 'usd': 'USD', '£': 'GBP', 'gbp': 'GBP', 'zł': 'PLN', 'pln': 'PLN', 'kč': 'CZK', 'czk': 'CZK',
             'ft': 'HUF', 'huf': 'HUF', 'лв': 'BGN', 'bgn': 'BGN', 'chf': 'CHF', 'sek': 'SEK', 'dkk': 'DKK', 'nok': 'NOK',
             **{c.lower(): c for c in ('ISK', 'TRY', 'MDL', 'RSD', 'UAH', 'AUD', 'CAD', 'JPY', 'CNY', 'INR', 'BRL', 'MXN', 'ZAR', 'ILS', 'AED')}, '₺': 'TRY'}
FXFILE = ''      # {"EUR>RON": [moment, curs]}   # se stabileste in init(): S.DATA_DIR + '/fx_rates.json'
FX_TTL = 12 * 3600
FX_CACHE = {}


def fx_rate(frm, to):
    """Cursul frm -> to: ECB prin frankfurter.dev, iar pentru monedele pe care BCE nu le publica (MDL, RSD, UAH...) open.er-api.com. Tinut 12 h in memorie si pe disc;
    la eroare, ultimul curs cunoscut. Se trimit doar codurile monedelor. None daca nu exista niciun curs."""
    frm, to = str(frm or '').strip().upper(), str(to or '').strip().upper()
    if not (re.fullmatch(r'[A-Z]{3}', frm) and re.fullmatch(r'[A-Z]{3}', to)):
        return None
    if frm == to:
        return 1.0
    k = '%s>%s' % (frm, to)
    now = time.time()
    hit = ctx.FX_CACHE.get(k) or (_json_file(ctx.FXFILE, {}) or {}).get(k)
    if hit:
        ctx.FX_CACHE[k] = tuple(hit)
        if now - hit[0] < FX_TTL:
            return float(hit[1])
    rate = None
    try:
        rate = float(json.loads(ctx._get_text('https://api.frankfurter.dev/v1/latest?base=%s&symbols=%s' % (frm, to), 15))['rates'][to])
    except Exception:  # noqa
        try:
            j = json.loads(ctx._get_text('https://open.er-api.com/v6/latest/' + frm, 15))
            if j.get('result') == 'success':
                rate = float(j['rates'][to])
        except Exception as e:  # noqa
            log('curs %s:' % k, str(e)[:80], flush=True)
    if rate and rate > 0:
        ctx.FX_CACHE[k] = (now, rate)
        with MLOCK:
            d = _json_file(ctx.FXFILE, {}) or {}
            d[k] = [now, rate]
            _json_save(ctx.FXFILE, dict(list(d.items())[-60:]))
        return rate
    return float(hit[1]) if hit else None
FUEL_STATE = dict(last=0, err='')


def provider_auto(name):
    for rx, nm in PROV_AUTO:
        if re.search(rx, name or '', re.I):
            return nm
    return ''


def _json_file(path, default):
    return jload(path, default)


def _json_save(path, obj):
    jsave(path, obj)


def meta_load():
    return _json_file(ctx.METAFILE, {})


def station_clean(st):
    """Statia asociata unei incarcari: nume, furnizor, adresa si tarifele ei (AC/DC...), plus tariful ales (sel). Valorile sunt curatate si limitate; None = sterge."""
    if not st:
        return None
    if not isinstance(st, dict):
        raise ValueError('statie invalida')
    clean = lambda x, n: re.sub(r'[<>"\r\n]', '', str(x or '')).strip()[:n]
    tar = []
    for t in (st.get('tariffs') or [])[:8]:
        if not isinstance(t, dict):
            continue
        price = float(t.get('price') or 0)
        if not (0 <= price < 1000):
            raise ValueError('tarif invalid')
        kind = str(t.get('kind') or '').lower()
        tar.append(dict(kind=kind if kind in ('ac', 'dc', 'manual') else '', price=round(price, 3), per_h=round(max(0.0, min(1000.0, float(t.get('per_h') or 0))), 2),
                        orig_price=round(max(0.0, min(100000.0, float(t.get('orig_price') or 0))), 3), orig_cur=clean(t.get('orig_cur'), 5),
                        cur=clean(t.get('cur'), 5), power=round(max(0.0, min(2000.0, float(t.get('power') or 0)))), n=int(max(0, min(999, int(t.get('n') or 0))))))
    sel = int(st.get('sel', -1))
    out = dict(name=clean(st.get('name'), 80), provider=clean(st.get('provider'), 40), address=clean(st.get('address'), 120), tariffs=tar, sel=sel if -1 <= sel < len(tar) else -1,
               auto=bool(st.get('auto')), src=clean(st.get('src'), 20))
    if not out['name'] and not out['provider']:
        raise ValueError('statie fara nume')
    return out


def meta_update(cid, body):
    """Seteaza/sterge costul total si furnizorul unei incarcari (cheie lipsa = neschimbat; '' sau null = sterge)."""
    cid = str(int(cid))
    with MLOCK:
        m = ctx.meta_load()
        e = dict(m.get(cid) or {})
        if 'cost' in body:
            v = body['cost']
            if v is None or str(v).strip() == '':
                e.pop('cost', None)
            else:
                v = float(str(v).replace(',', '.'))
                if not (0 <= v < 100000):
                    raise ValueError('cost invalid')
                e['cost'] = round(v, 2)
        if 'voucher' in body:                                                # cat a acoperit voucherul la incarcarea asta (0 = fara voucher); gol = repartizare automata
            v = body['voucher']
            if v is None or str(v).strip() == '':
                e.pop('voucher', None)
            else:
                v = float(str(v).replace(',', '.'))
                if not (0 <= v < 100000):
                    raise ValueError('voucher invalid')
                e['voucher'] = round(v, 2)
        if 'provider' in body:
            p = re.sub(r'[<>"]', '', str(body['provider'] or '')).strip()[:40]
            if p:
                e['provider'] = p
            else:
                e.pop('provider', None)
        if 'station' in body:
            st = ctx.station_clean(body['station'])
            if st:
                e['station'] = st
            else:
                e.pop('station', None)
        if e:
            m[cid] = e
        else:
            m.pop(cid, None)
        _json_save(ctx.METAFILE, m)
    invalidate_cost_caches()
    return e


PROV_CACHE = {}


def invalidate_cost_caches():
    """Costul / furnizorul unei incarcari s-a schimbat: costul curselor (FIFO din features.drivecost) si lista de furnizori se recalculeaza acum, nu dupa ce expira cache-ul (30 s)."""
    ctx.PROV_CACHE.clear()
    dc = ctx.DRIVECOST
    if dc is not None and hasattr(dc, 'cache'):
        dc.cache.clear()
    cr = ctx.CREDITS
    if cr is not None and hasattr(cr, 'reset'):
        cr.reset()


def provider_list(car, demo=False):
    """Toti furnizorii folositi pana acum (setati manual sau dedusi din locatie), in ordine alfabetica: pentru lista din pagina incarcarii."""
    k = (car, demo)
    hit = ctx.PROV_CACHE.get(k)
    if hit and time.time() - hit[0] < 30:
        return hit[1]
    rows = ctx.decorate([dict(c) for c in ctx.DEMO['charges']]) if demo else ctx.charges(car, 5000, 0, budget=0)
    out = sorted({r['provider'] for r in rows if r.get('provider')}, key=str.casefold)
    ctx.PROV_CACHE[k] = (time.time(), out)
    return out


def _price(t):
    try:
        return float(t.get('price') or 0)
    except (TypeError, ValueError, AttributeError):
        return 0.0


def _fits(t, dc):
    """Tariful merge la incarcarea asta: fara tip / scris de tine, sau acelasi tip (AC/DC), si are un pret."""
    return str(t.get('kind') or '') in ('', 'manual', 'dc' if dc else 'ac') and _price(t) > 0


def _station_key(st):
    return (str(st.get('name') or '').strip().casefold(), str(st.get('provider') or '').strip().casefold())


def _selected(st):
    tar, sel = st.get('tariffs') or [], int(st.get('sel', -1) if st.get('sel') is not None else -1)
    return tar[sel] if 0 <= sel < len(tar) else None


def chosen_tariffs(meta):
    """Tarifele alese de tine, pe statie: {(nume, furnizor): [(id_incarcare, tarif)]}."""
    out = {}
    for cid, e in meta.items():
        st = e.get('station') or {}
        t = None if st.get('auto') else _selected(st)
        if t and str(cid).isdigit():
            out.setdefault(_station_key(st), []).append((int(cid), t))
    return out


def station_tariff(cid, st, chosen, dc):
    """Tariful cu care se estimeaza o incarcare fara cost: ultimul ales de tine la statia asta, altfel cel potrivit de sursa, altfel singurul pret posibil."""
    mine = [p for p in chosen.get(_station_key(st), []) if _fits(p[1], dc)]
    mine = [p for p in mine if p[1].get('kind') in ('ac', 'dc')] or mine           # pretul de lista al statiei bate un pret scris de tine (poate fi deja redus)
    if mine:
        return max([p for p in mine if p[0] <= cid] or mine, key=lambda p: p[0])[1]
    t = _selected(st)
    if t and _fits(t, dc):
        return t
    same = [t for t in st.get('tariffs') or [] if _fits(t, dc)]
    return same[0] if len({_price(t) for t in same}) == 1 else None


def decorate(rows):
    """Adauga furnizorul (manual sau dedus din locatie) si costul efectiv: manual > Tesla > real (energie din retea) > loc salvat > TeslaMate > tariful statiei (estimat);
    peste pretul de lista se aplica apoi creditul / voucherele furnizorului."""
    m = ctx.meta_load()
    chosen = chosen_tariffs(m)
    for r in rows:
        e = m.get(str(r['id'])) or {}
        r['cost_manual'] = e.get('cost')
        r['voucher_manual'] = e.get('voucher')
        r['station'] = e.get('station')
        r['provider_set'] = bool(e.get('provider'))
        ts = ctx.CREDITS.tesla_match(r) if ctx.CREDITS else None                        # sesiunea exista in istoricul Tesla: e Supercharger, orice statie ar fi ghicit sursa dupa coordonate
        if ts and r['station'] and r['station'].get('auto') and str(r['station'].get('provider') or '').casefold() != 'tesla':
            r['station'] = None
        r['provider'] = e.get('provider') or (r['station'] or {}).get('provider') or ctx.provider_auto(r.get('name'))      # manual > statia asociata > dedus din numele locului
        if ts and not e.get('provider') and 'tesla' not in r['provider'].casefold():
            r['provider'] = 'Tesla'
        r['cost_place'] = r['place_name'] = r['place_price'] = None
        if ctx.PLACES and r.get('lat') is not None and r.get('lon') is not None:         # loc salvat cu pret pe kWh: kWh x pret (acelasi kWh ca la TeslaMate: consumati din retea, altfel adaugati)
            pl = ctx.PLACES.match(r['lat'], r['lon'])
            kwh = r.get('charge_energy_used') or r.get('charge_energy_added')
            if pl and kwh:
                r['cost_place'], r['place_name'], r['place_price'] = round(float(kwh) * pl['price'], 2), pl['name'], pl['price']
        r['cost_tesla'] = ctx.CREDITS.tesla_cost(r) if ctx.CREDITS and e.get('cost') is None else None          # platit la Tesla (istoricul Supercharger), cand sesiunea nu a fost din credit
        r['cost_eff'] = e['cost'] if e.get('cost') is not None else (r['cost_tesla'] if r['cost_tesla'] is not None else (r['cost_real'] if r.get('cost_real') is not None else (r['cost_place'] if r['cost_place'] is not None else r.get('cost'))))
        r['cost_est'], r['cost_station'], r['station_price'] = False, None, None
        if r['cost_eff'] is None and ts and ts['paid'] and ts['due'] == 0:          # Tesla nu a cerut bani (credit): nu se inventeaza un cost de la statie
            r['cost_eff'] = 0.0
        if r['cost_eff'] is None and r.get('station') and not ts:                                    # statie publica fara cost: kWh x tariful statiei (pret de lista, marcat "estimat")
            kwh = r.get('charge_energy_used') or r.get('charge_energy_added')
            t = station_tariff(int(r['id']), r['station'], chosen, r.get('dc'))
            if t and kwh:
                r['cost_est'], r['station_price'] = True, _price(t)
                r['cost_station'] = r['cost_eff'] = round(float(kwh) * _price(t), 2)
        r['credit'] = ctx.CREDITS.adjust(r, e) if ctx.CREDITS else None          # credit cumparat la furnizor (bani sau km): costul real in loc de pretul de lista
        if r['credit']:
            r['cost_list'], r['cost_eff'] = r['credit']['list'], r['credit']['cost']
        r['credit_rate'] = ctx.CREDITS.info(r) if ctx.CREDITS else None          # pachetul valabil (chiar si cu cost scris de mana): pentru pretul real afisat langa tarife
    return rows


def _fnum(x, d=0.0):
    try:
        return float(str(x).replace(',', '.'))
    except (TypeError, ValueError):
        return d


def local_today():
    """Data de azi in fusul orar al aplicatiei (TZ), nu cel al sistemului: preturile si zilele din statistici se grupeaza pe aceeasi zi locala."""
    try:
        import zoneinfo
        return dt.datetime.now(zoneinfo.ZoneInfo(ctx.LOCAL_TZ)).date()
    except Exception:  # noqa
        return dt.date.today()


def fuel_conf():
    ft = str(ctx.cget('fuel_type', 'FUEL_TYPE', 'euro95')).lower()
    return dict(type=ft if ft in ('euro95', 'diesel', 'manual') else 'euro95', manual=_fnum(ctx.cget('fuel_price', 'FUEL_PRICE', '')),
                l100=_fnum(ctx.cget('ice_l100', 'ICE_L100', '')), country=str(ctx.cget('fuel_country', 'FUEL_COUNTRY', 'Romania')) or 'Romania')


def fuel_book(fc=None):
    """Pretul pe litru (in moneda aplicatiei) pentru fiecare zi stocata, pentru combustibilul ales: [(zi, pret)] sortat."""
    fc = fc or ctx.fuel_conf()
    out = []
    if fc['type'] != 'manual':
        code = ctx.CUR_CODES.get(str(ctx.CURRENCY).strip().lower(), '')
        slug = re.sub(r'[^A-Za-z-]', '', fc['country'].strip().replace(' ', '-')) or 'Romania'
        for day, d in sorted((_json_file(ctx.FUELFILE, {}).get('days') or {}).items()):
            if (d.get('cur') or code) != code or (d.get('country') or slug) != slug:
                continue                                  # citiri facute pentru alta moneda/tara nu se amesteca
            eur, rate = d.get(fc['type']), d.get('rate')
            if eur and rate:
                out.append((day, round(eur * rate, 3)))
    return out


def fuel_lookup(book, day, manual=0.0):
    """(pret, tip): exact = citit in ziua respectiva; carry = ultimul pret cunoscut dinainte; early = primul pret cunoscut (zile anterioare primei citiri); manual."""
    import bisect
    if book:
        i = bisect.bisect_left(book, (day, -1))
        if i < len(book) and book[i][0] == day:
            return book[i][1], 'exact'
        if i > 0:
            return book[i - 1][1], 'carry'
        return book[0][1], 'early'
    return (manual, 'manual') if manual else (None, None)


def fuel_fetch():
    """Citeste pretul national mediu (Euro 95 / Diesel, EUR/l) de pe fuel-prices.eu - pentru Romania vine din Monitorul Preturilor Carburantilor - si il stocheaza pe ziua de azi."""
    fc = ctx.fuel_conf()
    slug = re.sub(r'[^A-Za-z-]', '', fc['country'].strip().replace(' ', '-')) or 'Romania'
    try:
        txt = ctx._get_text('https://www.fuel-prices.eu/%s/llms.txt' % slug)
        try:
            e95v, dslv, updv = parse_llms(txt)
        except ValueError:
            raise ValueError('format necunoscut la fuel-prices.eu/%s' % slug)
        code = ctx.CUR_CODES.get(str(ctx.CURRENCY).strip().lower(), '')
        rate = None
        if code == 'EUR':
            rate = 1.0
        elif code:
            rate = ctx.fx_rate('EUR', code)
            if not rate:
                raise ValueError('curs EUR -> %s indisponibil' % code)
        day = local_today().isoformat()
        with MLOCK:
            data = _json_file(ctx.FUELFILE, {})
            data.setdefault('days', {})[day] = dict(euro95=e95v, diesel=dslv, rate=rate, cur=code, upd=updv, ts=int(time.time()), country=slug)
            _json_save(ctx.FUELFILE, data)
        FUEL_STATE.update(last=time.time(), err='')
        return dict(ok=True, day=day, euro95=e95v, diesel=dslv, rate=rate, cur=code)
    except Exception as e:  # noqa
        FUEL_STATE['err'] = str(e)[:200]
        log('fuel:', e, flush=True)
        return dict(ok=False, reason=str(e)[:200])


def fuel_loop():
    time.sleep(25)
    while True:
        if ctx.fuel_conf()['type'] != 'manual':
            ctx.fuel_fetch()
        time.sleep(6 * 3600)


def fuel_info():
    fc = ctx.fuel_conf()
    book = ctx.fuel_book(fc)
    return dict(type=fc['type'], country=fc['country'], l100=fc['l100'], manual=fc['manual'] or None, currency=ctx.CURRENCY, convertible=bool(ctx.CUR_CODES.get(str(ctx.CURRENCY).strip().lower())),
                today=ctx.fuel_lookup(book, local_today().isoformat(), fc['manual'])[0], days=[dict(day=d, price=p) for d, p in book[-120:]], last=FUEL_STATE['last'] or None, error=FUEL_STATE['err'] or None,
                source='fuel-prices.eu (Monitorul Prețurilor Carburanților)' if fc['country'].lower() == 'romania' else 'fuel-prices.eu')


def ice_calc(by_day, ev_kwh, ev_cost, kwh_charged, l100=None, book=None, manual=None, ev_total=None):
    """Compara km parcursi cu o masina termica: litri = km/100 x l/100km, la pretul combustibilului din fiecare zi (stocat zilnic)."""
    fc = ctx.fuel_conf()
    l100 = fc['l100'] if l100 is None else l100
    if not l100 or l100 <= 0:
        return dict(enabled=False, type=fc['type'], currency=ctx.CURRENCY)
    book = ctx.fuel_book(fc) if book is None else book
    manual = fc['manual'] if manual is None else manual
    cost = liters = km_tot = 0.0
    miss = 0
    est_all = []
    days = []
    for x in by_day:
        km = x.get('km') or 0
        p, kind = ctx.fuel_lookup(book, x['day'], manual)
        if p is None:
            miss += 1
            continue
        lit = km / 100 * l100
        cost += lit * p
        liters += lit
        km_tot += km
        est_all.append(kind in ('carry', 'early'))
        days.append(dict(day=x['day'], km=round(km, 1), price=round(p, 3), cost=round(lit * p, 2), kind=kind))
    all_km = sum((x.get('km') or 0) for x in by_day)
    ev = None
    if ev_total is not None and km_tot > 0 and all_km > 0:
        ev = round(ev_total * min(1.0, km_tot / all_km), 2)                            # suma costurilor curselor (FIFO), la fel ca in lista de curse
    elif kwh_charged and ev_cost is not None and ev_kwh and km_tot > 0 and all_km > 0:
        ev = round(ev_kwh * ev_cost / kwh_charged * min(1.0, km_tot / all_km), 2)      # EV pe aceleasi zile ca termica (cele fara pret nu intra in niciuna)
    avg = round(cost / liters, 3) if liters else None
    return dict(enabled=True, type=fc['type'], l100=l100, currency=ctx.CURRENCY, km=round(km_tot, 1), liters=round(liters, 1), cost=round(cost, 2), avg_price=avg,
                ev_cost=ev, saving=round(cost - ev, 2) if ev is not None else None, per100_ice=round(l100 * avg, 2) if avg else None,
                per100_ev=round(ev / km_tot * 100, 2) if (ev is not None and km_tot) else None, est_days=sum(est_all[-90:]), missing_days=miss, days=days[-90:],
                prices=[dict(day=d, price=p) for d, p in book if not by_day or d >= by_day[0]['day']][-200:])


EXPORTS = ['CUR_CODES', 'FUELFILE', 'FUEL_STATE', 'FXFILE', 'FX_CACHE', 'FX_TTL', 'METAFILE', 'MLOCK', 'PROV_AUTO', 'PROV_CACHE', '_fnum', '_json_file', '_json_save', 'decorate', 'fuel_book', 'fuel_conf', 'fuel_fetch', 'fuel_info', 'fuel_lookup', 'fuel_loop', 'fx_rate', 'ice_calc', 'invalidate_cost_caches', 'local_today', 'meta_load', 'meta_update', 'parse_llms', 'provider_auto', 'provider_list', 'station_clean']


def parse_llms(txt):
    """(Euro 95 EUR/l, Diesel EUR/l, data sursei) din pagina llms.txt a fuel-prices.eu."""
    e95 = re.search(r'^Euro 95\s+€\s*([0-9]+\.[0-9]+)', txt, re.M)
    dsl = re.search(r'^Diesel\s+€\s*([0-9]+\.[0-9]+)', txt, re.M)
    upd = re.search(r'^Last updated:\s*(\d{4}-\d{2}-\d{2})', txt, re.M)
    if not (e95 and dsl):
        raise ValueError('format necunoscut')
    return float(e95.group(1)), float(dsl.group(1)), (upd.group(1) if upd else '')


# --- dependente (tools/gen_needs.py) ---
NEEDS = ('CREDITS', 'CURRENCY', 'CUR_CODES', 'DATA_DIR', 'DEMO', 'DRIVECOST', 'FUELFILE', 'FXFILE', 'FX_CACHE', 'LOCAL_TZ', 'METAFILE', 'PLACES',
    'PROV_CACHE', '_get_text', 'cget', 'charges', 'decorate', 'fuel_book', 'fuel_conf', 'fuel_fetch', 'fuel_lookup', 'fx_rate', 'meta_load',
    'provider_auto', 'station_clean',)
PROVIDES = ()
# --- /dependente ---


def init(ctx_):
    global ctx
    ctx = ctx_
    global METAFILE, FUELFILE, FXFILE
    METAFILE = ctx.DATA_DIR + '/charge_meta.json'
    FUELFILE = ctx.DATA_DIR + '/fuel_prices.json'
    FXFILE = ctx.DATA_DIR + '/fx_rates.json'
    for n in EXPORTS:
        setattr(ctx, n, globals()[n])
