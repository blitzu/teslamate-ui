"""Credit cumparat la un furnizor (pachet): platesti X si primesti credit mai mare in bani ("1000 lei pentru 2000 lei credit" la iHunt) sau in kilometri de autonomie
("100 lei pentru 1000 km" la Tesla Supercharger). Cat timp furnizorul unei incarcari are un pachet, costul ei real se calculeaza singur din pret de lista:
  - bani:  cost real = cost la tarif de lista x (platit / credit)          (2000 credit pentru 1000 lei = 50% din tariful afisat)
  - km:    cost real = km de autonomie adaugati x (platit / km cumparati)   (1000 km pentru 100 lei = 0,10 lei/km)
Un cost scris de tine de mana ramane neatins (e suma reala); un cost venit din tariful ales al unei statii e pret de lista, deci i se aplica creditul.
Nu se scrie nimic in TeslaMate; pachetele stau in baza proprie a aplicatiei."""
import datetime as dt
import re
import threading
import time

MAX_PACKS = 60


def clean(s, n=40):
    return re.sub(r'[<>"\r\n]', '', str(s or '')).strip()[:n]


def num(x, lo, hi, what):
    try:
        v = float(str(x).replace(',', '.'))
    except (TypeError, ValueError):
        raise ValueError(what + ' invalid')
    if not (lo < v <= hi):
        raise ValueError(what + ' invalid')
    return round(v, 4)


def parse(b):
    """Pachetul din cerere, validat: furnizor, tip ('money' | 'km'), suma platita, creditul primit (bani sau km), de la ce data se aplica (optional)."""
    prov = clean(b.get('provider'))
    if not prov:
        raise ValueError('Scrie furnizorul.')
    kind = {'km': 'km', 'voucher': 'voucher'}.get(str(b.get('kind')), 'money')
    paid = 0.0 if kind == 'voucher' else num(b.get('paid'), 0, 1e7, 'Suma plătită')
    amount = num(b.get('amount'), 0, 1e7, {'money': 'Creditul primit', 'km': 'Kilometrii', 'voucher': 'Valoarea voucherului'}[kind])
    since = str(b.get('since') or '').strip()[:10]
    if since and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', since):
        raise ValueError('Data invalidă.')
    if kind == 'voucher' and not since:
        since = dt.date.today().isoformat()                                  # un voucher se aplica de la data primirii, nu incarcarilor de dinainte
    fee = 0.0 if kind == 'voucher' or str(b.get('fee') or '').strip() == '' else num(b.get('fee'), -1, 1000, 'Taxa')
    if fee < 0:
        raise ValueError('Taxa invalidă')
    expires = str(b.get('expires') or '').strip()[:10]
    if expires and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', expires):
        raise ValueError('Data de expirare invalidă.')
    if expires and since and expires < since:
        raise ValueError('Data de expirare e înaintea datei de la care se aplică.')
    return dict(provider=prov, kind=kind, paid=paid, amount=amount, since=since, expires=expires, note=clean(b.get('note'), 60), fee=fee,
                fee_in_credit=0 if str(b.get('fee_in_credit', '1')).lower() in ('0', 'false', 'no') else 1,
                km_kwh=None if kind != 'km' or str(b.get('km_kwh') or '').strip() == '' else num(b.get('km_kwh'), 0.2, 50, 'Kilometrii pe kWh'),
                source='tesla' if kind == 'km' and str(b.get('source')) == 'tesla' else '')


def rate(p):
    """bani: cat platesti pentru 1 leu de credit (0,5 = jumatate din pret); km: lei pe kilometru de autonomie."""
    return p['paid'] / p['amount']


def pick(packs, provider, day):
    """Pachetul care se aplica unei incarcari: al furnizorului ei, valabil la data ei; daca sunt mai multe, cel mai recent (dupa data de la care se aplica)."""
    prov = str(provider or '').strip().casefold()
    d = str(day)[:10]
    ok = [p for p in packs if p['kind'] != 'voucher' and p['provider'].casefold() == prov and (not p.get('since') or p['since'] <= d) and (not p.get('expires') or d <= p['expires'])]
    return max(ok, key=lambda p: (p.get('since') or '', p['id'])) if ok else None


def credit_km(p, km, kwh):
    """Kilometri de credit scazuti de o incarcare: cu factorul pachetului (km pe kWh luat de la incarcator, potrivit cu aplicatia furnizorului) = kWh x factor;
    fara factor, autonomia nominala adaugata (estimare)."""
    if p.get('km_kwh') and kwh:
        return float(kwh) * p['km_kwh']
    return km if km and km > 0 else None


def by_tesla(p, tesla):
    """Kilometrii se iau din istoricul Tesla: cand ai ales asa pe pachet, sau cand Tesla a mai cerut bani (creditul nu a acoperit tot, deci datele ei sunt cele corecte)."""
    return bool(tesla) and (p.get('source') == 'tesla' or (tesla.get('due') or 0) > 0)


def adjust(p, list_cost=None, km=None, voucher=0.0, kwh=None, tesla=None, limit=None):
    """Costul real dupa credit (sau None daca lipseste ce trebuie), ca (cost, de_la_credit): bani => din costul de lista, km => din kilometrii adaugati.
    Taxa de conectare a pachetului (pe sesiune) se adauga la fiecare incarcare: la creditul in bani se plateste din credit (se aduna la pretul de lista) sau separat, in bani;
    la creditul in km se plateste mereu separat. de_la_credit = cat din pretul de lista a trecut prin credit. Voucherele (bani gratis) se scad primele din ce trece prin credit."""
    fee = p.get('fee') or 0
    if p['kind'] == 'km':
        if by_tesla(p, tesla):                                               # kilometrii exacti din istoricul Tesla (+ ce s-a platit in plus, daca creditul nu a acoperit tot)
            k = tesla['credit_km'] * tesla['share']
            return (round(k * rate(p) + fee + (tesla.get('due') or 0), 2), k) if k > 0 else None
        k = credit_km(p, km, kwh)
        if not k or k <= 0:
            return None
        if limit is not None and limit < k - 0.01:                           # creditul s-a terminat pe parcurs: restul sesiunii la pret de lista (daca il stim)
            if list_cost is None or limit <= 0:
                return None
            return round(limit * rate(p) + fee + list_cost * (1 - limit / k), 2), limit
        return round(k * rate(p) + fee, 2), k
    if list_cost is None:
        return None
    fic = p.get('fee_in_credit', 1)
    through = list_cost + (fee if fic else 0)
    due = max(0.0, through - voucher)
    covered = due if limit is None else max(0.0, min(due, limit))            # peste ce a mai ramas in pachet se plateste pretul intreg
    return round(covered * rate(p) + (due - covered) + (0 if fic else fee), 2), round(through, 2)


def range_km(r):
    r0, r1 = r.get('start_rated_range_km'), r.get('end_rated_range_km')
    return float(r1) - float(r0) if r0 is not None and r1 is not None else None


def info_row(packs, r):
    """Pachetul care se aplica unei incarcari, chiar daca ea are cost scris de mana: pentru "pretul real" afisat langa tarifele statiilor. Pentru km, si echivalentul pe kWh."""
    p = pick(packs, r.get('provider'), r.get('start_date') or '')
    if not p:
        return None
    out = dict(pack=p['id'], kind=p['kind'], rate=round(rate(p), 4), km_kwh=p.get('km_kwh'))
    kwh, km = r.get('charge_energy_used') or r.get('charge_energy_added'), range_km(r)
    if p['kind'] == 'km' and kwh:
        k = credit_km(p, km, kwh)
        if k:
            out['per_kwh'] = round(rate(p) * k / float(kwh), 3)
    return out


CASH = dict(id=0, kind='money', paid=1.0, amount=1.0, fee=0, fee_in_credit=1)       # fara pachet cumparat: banii se platesc la tariful de lista (pentru vouchere)


def basis(r, e):
    """(se_aplica, cost_de_lista): costul de pe care pleaca creditul. Un cost scris de tine (alt decat kWh x tariful statiei alese) e suma reala si nu se atinge (False)."""
    kwh = r.get('charge_energy_used') or r.get('charge_energy_added')
    st = e.get('station') or {}
    tar, sel = st.get('tariffs') or [], int(st.get('sel', -1) if st.get('sel') is not None else -1)
    t = tar[sel] if 0 <= sel < len(tar) else None
    manual = e.get('cost')
    if manual is None:
        return True, r.get('cost_eff')
    if e.get('voucher') is not None:
        return True, float(manual)                                           # ai scris si voucherul: suma e pretul intreg de pe bon
    if t and kwh and abs(float(manual) - round(float(t['price']) * float(kwh), 2)) <= 0.011:
        return True, float(manual)                                           # costul vine din tariful statiei: e pret de lista
    return False, None


def allocate(packs, items):
    """Voucherele (bani gratis) se scad primele din incarcari, de la cel mai vechi la cel mai nou, in ordinea cronologica a incarcarilor.
    items = [{id, provider, start, base, fixed}] doar pentru incarcarile la care se aplica creditul. fixed = voucherul scris de tine la incarcare: se rezerva primul, exact atat.
    Intoarce ({id_incarcare: cat acopera voucherele}, {id_voucher: {n, used}})."""
    vouchers = sorted([p for p in packs if p['kind'] == 'voucher'], key=lambda p: (p.get('since') or '', p['id']))
    left = {v['id']: float(v['amount']) for v in vouchers}
    per, per_v = {}, {v['id']: dict(n=0, used=0.0) for v in vouchers}
    fixed = {x['id'] for x in items if x.get('fixed') is not None}
    if not vouchers and not fixed:
        return per, per_v
    for it in sorted(items, key=lambda x: (x['id'] not in fixed, str(x['start']), x['id'])):
        mine = it['id'] in fixed
        if it.get('base') is None and not mine:
            continue
        p = pick(packs, it['provider'], it['start'])
        if p and p['kind'] == 'km':
            continue                                                       # voucherele sunt in bani, nu in km
        if mine:
            need = float(it['fixed'])
            if need:
                per[it['id']] = need                                       # reducerea e cea scrisa, chiar daca voucherul nu e trecut la pachete
        else:
            need = float(it['base']) + ((p.get('fee') or 0) if p and p.get('fee_in_credit', 1) else 0)
        prov, day = str(it['provider'] or '').strip().casefold(), str(it['start'])[:10]
        for v in vouchers:
            if need <= 0.004:
                break
            if v['provider'].casefold() != prov or left[v['id']] <= 0.004 or (v.get('since') and v['since'] > day) or (v.get('expires') and v['expires'] < day):
                continue
            take = min(left[v['id']], need)
            left[v['id']] -= take
            need -= take
            if not mine:
                per[it['id']] = per.get(it['id'], 0.0) + take
            per_v[v['id']]['n'] += 1
            per_v[v['id']]['used'] += take
    return per, per_v


def drain(packs, items):
    """Consumul pachetelor in ordinea incarcarilor: {id_incarcare: (id_pachet, cat ia din credit)}; (None, 0) = furnizorul avea pachet(e), dar creditul s-a terminat.
    items = [{id, provider, start, base, voucher, km, kwh, tesla}]; base None = cost scris de tine (consuma doar kilometri, nu bani din credit)."""
    paid_packs = [p for p in packs if p['kind'] != 'voucher']
    left = {p['id']: float(p['amount']) for p in paid_packs}
    out = {}
    for it in sorted(items, key=lambda x: (str(x['start']), x['id'])):
        p = pick([q for q in paid_packs if left[q['id']] > 0.004], it['provider'], it['start'])
        if not p:
            if pick(paid_packs, it['provider'], it['start']):
                out[it['id']] = (None, 0.0)
            continue
        if p['kind'] == 'km':
            t = it.get('tesla')
            need = t['credit_km'] * t['share'] if by_tesla(p, t) else credit_km(p, it.get('km'), it.get('kwh')) or 0.0
        elif it.get('base') is None:
            continue
        else:
            need = it['base'] + ((p.get('fee') or 0) if p.get('fee_in_credit', 1) else 0) - (it.get('voucher') or 0)
        take = max(0.0, min(left[p['id']], need))
        left[p['id']] -= take
        out[it['id']] = (p['id'], take)
    return out


def adjust_row(packs, r, e, voucher=0.0, tesla=None, cover=None):
    """Pentru o incarcare (r = randul ei dupa furnizor si cost_eff, e = datele salvate in aplicatie, voucher = cat din pret acopera voucherele): dict cu costul real si detaliile, sau None cand nu se aplica."""
    if cover is None:
        p = pick(packs, r.get('provider'), r.get('start_date') or '')
    else:                                                                    # din consumul cronologic: pachetul din care s-a luat, sau niciunul (terminat)
        p = next((q for q in packs if q['id'] == cover[0]), None)
    if not p and not voucher:
        return None
    p = p or dict(CASH, provider=r.get('provider'))
    if p['kind'] == 'km':
        voucher = 0.0
    ok, base = basis(r, e)
    if not ok:
        return None
    km = range_km(r)
    kwh = r.get('charge_energy_used') or r.get('charge_energy_added')
    res = adjust(p, base, km, voucher, kwh, tesla, None if cover is None or not p.get('id') else cover[1])
    if res is None:
        return None
    cost, via = res
    return dict(pack=p['id'], kind=p['kind'], rate=round(rate(p), 4), list=round(via, 2) if p['kind'] == 'money' else None, base=round(base, 2) if base is not None else None,
                fee=p.get('fee') or 0, fee_in_credit=bool(p.get('fee_in_credit', 1)), voucher=round(voucher, 2), km=round(via, 1) if p['kind'] == 'km' else (round(km, 1) if km else None), kwh=round(float(kwh), 2) if kwh else None, km_kwh=p.get('km_kwh'),
                tesla=dict(sid=tesla['sid'], start=tesla['start'], site=tesla['site'], kwh=tesla['kwh'], km=round(tesla['credit_km'] * tesla['share'], 1)) if p['kind'] == 'km' and by_tesla(p, tesla) else None, cost=cost)


def calibrate(kwh_total, amount, left):
    """Kilometri de credit pe kWh potriviti cu aplicatia furnizorului: cat s-a consumat dupa ea (credit - ramas) impartit la energia luata de la incarcator de incarcarile care i se potrivesc."""
    left = float(left)
    if not (0 <= left <= amount):
        raise ValueError('Kilometrii rămași trebuie să fie între 0 și %g.' % amount)
    if not kwh_total or kwh_total <= 0:
        raise ValueError('Nicio încărcare de potrivit: nu pot calcula factorul.')
    return round(max(0.2, min(50.0, (amount - left) / kwh_total)), 4)


def tally(data):
    """Folosirea fiecarui pachet din incarcarile decorate. La pachetele in km, incarcarile cu cost scris de tine (deci neatinse de credit) consuma totusi kilometri din credit:
    se numara la folosit (`typed` = cate), cu costul lor lasat cum e."""
    use = {}
    for r in data:
        c = r.get('credit')
        if not c:
            ci = r.get('credit_rate')
            km = range_km(r)
            kwh = r.get('charge_energy_used') or r.get('charge_energy_added')
            k = credit_km(dict(km_kwh=ci.get('km_kwh')), km, kwh) if ci and ci['kind'] == 'km' else None
            if k and k > 0:
                u = use.setdefault(ci['pack'], dict(n=0, kwh=0.0, used=0.0, real=0.0, list=0.0, typed=0))
                u['n'] += 1
                u['typed'] += 1
                u['kwh'] += kwh or 0
                u['used'] += k
            continue
        u = use.setdefault(c['pack'], dict(n=0, kwh=0.0, used=0.0, real=0.0, list=0.0, typed=0))
        u['n'] += 1
        u['kwh'] += r.get('charge_energy_used') or r.get('charge_energy_added') or 0
        u['real'] += c['cost']
        u['list'] += (c['base'] or 0) + (c['fee'] or 0) - (c['voucher'] or 0)               # pretul de lista echivalent (cu taxa), fara partea platita din voucher
        u['used'] += (c['km'] or 0) if c['kind'] == 'km' else (c['list'] or 0) - (c['voucher'] or 0)
    return {k: dict(n=u['n'], kwh=round(u['kwh'], 1), kwh_exact=u['kwh'], used=round(u['used'], 1), real=round(u['real'], 2), saved=round(u['list'] - u['real'], 2) if u['list'] else None, typed=u['typed']) for k, u in use.items()}


# --- dependente (tools/gen_needs.py) ---
NEEDS = ('CREDITS', 'DBDown', 'DEMO', 'OWN', 'TESLA', 'charges', 'decorate', 'has_cars', 'invalidate_cost_caches', 'log', 'meta_load',
    'provider_list', 'q', 'route',)
PROVIDES = ('CREDITS',)
# --- /dependente ---


def init(ctx):
    ctx.OWN.migrate('credits', ['create table credit_packs (id integer primary key, provider text not null, kind text not null, paid real not null, amount real not null, since text, note text, ts real)',
                              'alter table credit_packs add column fee real not null default 0', 'alter table credit_packs add column fee_in_credit integer not null default 1',
                              'alter table credit_packs add column km_kwh real', 'alter table credit_packs add column expires text', 'alter table credit_packs add column source text'])
    cache = {'t': 0, 'rows': []}

    def rows():
        if time.time() - cache['t'] > 30:
            cache['rows'], cache['t'] = ctx.OWN.rows('select id, provider, kind, paid, amount, since, note, fee, fee_in_credit, km_kwh, expires, source from credit_packs'), time.time()
        return cache['rows']

    tl = threading.local()
    led = {'t': 0, 'v': ({}, {}), 'cover': {}}

    def ledger():
        """Cat din fiecare incarcare acopera voucherele si din ce pachet se ia restul (toate incarcarile, o data la 30 s; fara pachete nu se calculeaza nimic)."""
        if time.time() - led['t'] < 30:
            return led['v']
        packs = rows()
        if not packs:
            led['t'], led['v'], led['cover'] = time.time(), ({}, {}), {}
            return led['v']
        items = []
        tl.busy = True                                                      # in timpul calculului baza (cost_eff) e cea dinainte de credit
        try:
            meta = ctx.meta_load()
            for r in Credits.source():
                e = meta.get(str(r['id'])) or {}
                ok, base = basis(r, e)
                items.append(dict(id=r['id'], provider=r.get('provider'), start=r.get('start_date') or '', base=base if ok else None, fixed=e.get('voucher'), km=range_km(r),
                                  kwh=r.get('charge_energy_used') or r.get('charge_energy_added'), tesla=ctx.TESLA.match_row(r) if getattr(ctx, 'TESLA', None) else None))
        except Exception as e:  # noqa
            ctx.log('credit vouchere:', str(e)[:100], flush=True)
        finally:
            tl.busy = False
        per, per_v = allocate(packs, items)
        for it in items:
            it['voucher'] = per.get(it['id'], 0.0)
        led['t'], led['v'], led['cover'] = time.time(), (per, per_v), drain(packs, items)
        return led['v']

    class Credits:
        @staticmethod
        def source():
            """Toate incarcarile (toate masinile), decorate fara credit; inlocuibila in teste."""
            out = []
            for c in ctx.q('select id from cars order by id'):
                out += ctx.charges(c['id'], 5000, 0, budget=0)
            return out

        def adjust(self, r, e):
            if getattr(tl, 'busy', False):
                return None
            tesla = ctx.TESLA.match_row(r) if getattr(ctx, 'TESLA', None) else None
            voucher = float(e['voucher']) if e.get('voucher') is not None else ledger()[0].get(r['id'], 0.0)
            return adjust_row(rows(), r, e, voucher, tesla, led['cover'].get(r['id']))

        def tesla_match(self, r):
            """Sesiunea Supercharger din istoricul Tesla pentru o incarcare, sau None."""
            return ctx.TESLA.match_row(r) if getattr(ctx, 'TESLA', None) else None

        def tesla_cost(self, r):
            """Costul real platit la Tesla pentru o incarcare Supercharger neacoperita de credit (din istoricul Tesla), sau None."""
            return ctx.TESLA.cost(r) if getattr(ctx, 'TESLA', None) else None

        def ledger(self):
            return ledger()

        def reset(self):
            led['t'] = 0

        def info(self, r):
            packs = rows()
            if not getattr(tl, 'busy', False):
                ledger()
                cover = led['cover'].get(r['id'])
                if cover is not None:
                    packs = [p for p in packs if p['id'] == cover[0]]
            return info_row(packs, r)

    ctx.CREDITS = Credits()

    def recompute():
        """Un pachet nou / modificat / sters (mai ales cu data primirii in trecut) schimba costul incarcarilor de la acea data incolo: golim tot ce tine costuri derivate
        (pachetele si vouchere din memorie, costul curselor FIFO, lista de furnizori), ca urmatoarea cerere sa le refaca de la zero pe toate."""
        cache['t'] = led['t'] = 0
        if hasattr(ctx, 'invalidate_cost_caches'):
            ctx.invalidate_cost_caches()

    def usage(car, demo):
        """Cat s-a folosit din fiecare pachet (din incarcarile care i se potrivesc) si cat a ramas din credit."""
        return tally(ctx.decorate([dict(c) for c in ctx.DEMO['charges']]) if demo else ctx.charges(car, 5000, 0, budget=0))

    @ctx.route('GET', '/api/credits')
    def listing(h, a):
        hc = ctx.has_cars()
        if hc is None:
            raise ctx.DBDown()
        car = int(a.get('car', 1))
        packs = ctx.OWN.rows('select id, provider, kind, paid, amount, since, note, fee, fee_in_credit, km_kwh, expires, source from credit_packs order by since, id')               # cronologic dupa data primirii (fara data = primele)
        use = usage(car, hc is False) if packs else {}
        per_v = ctx.CREDITS.ledger()[1] if any(p['kind'] == 'voucher' for p in packs) else {}
        tesla = getattr(ctx, 'TESLA', None)
        for p in packs:
            if p['kind'] == 'voucher':
                u = per_v.get(p['id']) or dict(n=0, used=0)
                p['rate'] = 0
                p['usage'] = dict(n=u['n'], kwh=0, used=round(u['used'], 2), real=0, saved=round(u['used'], 2))
                continue
            p['rate'] = round(rate(p), 4)
            p['usage'] = use.get(p['id']) or dict(n=0, kwh=0, used=0, real=0, saved=None, typed=0)
            tu = tesla.usage(p) if tesla and p.get('source') == 'tesla' else None
            if tu:                                                           # dupa Tesla: kilometri folositi exact, din istoricul Supercharger
                p['usage'] = dict(p['usage'], n=tu['n'], kwh=tu['kwh'], used=tu['used'], tesla=True, real=round(tu['used'] * p['rate'], 2))
        return dict(packs=packs, providers=ctx.provider_list(car, hc is False), tesla=tesla.status() if tesla else None)

    @ctx.route('POST', '/api/credits/save', pin=True, role='user')
    def save(h, b):
        p = parse(b)
        left = str(b.get('left_now') if b.get('left_now') is not None else '').strip().replace(',', '.')
        if left and p['kind'] != 'km':
            left = ''
        if left:
            float(left)                                                      # valideaza inainte sa scriem ceva
        if b.get('id'):
            pid = int(b['id'])
            ctx.OWN.run('update credit_packs set provider=?, kind=?, paid=?, amount=?, since=?, note=?, fee=?, fee_in_credit=?, km_kwh=?, expires=?, source=?, ts=? where id=?',
                      (p['provider'], p['kind'], p['paid'], p['amount'], p['since'], p['note'], p['fee'], p['fee_in_credit'], p['km_kwh'], p['expires'], p['source'], time.time(), pid))
        else:
            if ctx.OWN.one('select count(*) n from credit_packs')['n'] >= MAX_PACKS:
                raise ValueError('Maxim %d pachete.' % MAX_PACKS)
            ctx.OWN.run('insert into credit_packs(provider, kind, paid, amount, since, note, fee, fee_in_credit, km_kwh, expires, source, ts) values(?,?,?,?,?,?,?,?,?,?,?,?)',
                      (p['provider'], p['kind'], p['paid'], p['amount'], p['since'], p['note'], p['fee'], p['fee_in_credit'], p['km_kwh'], p['expires'], p['source'], time.time()))
            pid = ctx.OWN.one('select max(id) m from credit_packs')['m']
        recompute()
        if left:                                                             # "mai am X km" din aplicatia furnizorului => km de credit pe kWh
            kwh = (tally(Credits.source()).get(pid) or {}).get('kwh_exact', 0.0)
            k = calibrate(kwh, p['amount'], left)
            ctx.OWN.run('update credit_packs set km_kwh=?, ts=? where id=?', (k, time.time(), pid))
            recompute()

    @ctx.route('POST', '/api/credits/delete', pin=True, role='user')
    def delete(h, b):
        ctx.OWN.run('delete from credit_packs where id=?', (int(b.get('id', 0)),))
        recompute()
