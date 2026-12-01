"""Setarile din aplicatie (Setari -> ...): ce vede clientul din configurare (`cfg_public`), salvarea ei (`cfg_update`), senzorii de putere din Home Assistant si testele de conexiune.
Mutat din server.py (D2): le foloseste doar features/legacy_api.py; numele din server se citesc prin S la fiecare apel (testele pot sa le inlocuiasca)."""
import os
import re
import threading

ctx = None


def cfg_public():
    g = lambda k, env='', d='': ctx.cget(k, env, d)
    return dict(
        fleet=dict(id=g('fleet_id', 'FLEET_CLIENT_ID'), domain=g('fleet_domain', 'FLEET_DOMAIN'), base=g('fleet_base', 'FLEET_BASE', ctx.EU_BASE), secret_set=bool(ctx.FL['secret']), pin_set=bool(ctx.FL['pin'])),
        ha=dict(url=ctx.HA['url'], token_set=bool(ctx.HA['token']), prefix=ctx.HA['prefix'], ble=ctx.HA['ble'], grid=ctx.HA['grid'], pv=ctx.HA['pv']),
        notify=dict(webhook_set=bool(ctx.NHOOK)), tessie=dict(token_set=bool(ctx.cget('tessie_token', 'TESSIE_TOKEN'))),
        telegram=dict(token_set=bool(ctx.cget('telegram_token', 'TELEGRAM_TOKEN')), chat=ctx.cget('telegram_chat', 'TELEGRAM_CHAT', '')),
        update=dict(check=ctx.update_cfg_on(), webhook=ctx.cget('update_webhook', 'UPDATE_WEBHOOK', ''), token_set=bool(ctx.cget('update_token', 'UPDATE_TOKEN', '')), private=ctx.APP_VERSION.endswith('-private')),
        display=dict(app_url=ctx.APPURL, price_grid=ctx.cget('price_grid', 'PRICE_GRID', ''), currency=ctx.CURRENCY, ampwhere_country=ctx.cget('ampwhere_country', 'AMPWHERE_COUNTRY', 'auto'), tesla_renders=str(ctx.cget('tesla_renders', 'TESLA_RENDERS', '1')).lower() in ('1', 'true', 'yes', 'on'), ampwhere=str(ctx.cget('ampwhere', 'AMPWHERE', '1')).strip().lower() in ('1', 'true', 'yes', 'on'), ice_l100=ctx.cget('ice_l100', 'ICE_L100', ''), fuel_type=ctx.fuel_conf()['type'], fuel_price=ctx.cget('fuel_price', 'FUEL_PRICE', ''), fuel_country=ctx.fuel_conf()['country'], teslamate=ctx.LINKS['teslamate'], grafana=ctx.LINKS['grafana']),
        inet=dict(on=str(ctx.cget('inet_on', 'INET_ON', '0')).lower() in ('1', 'true'), mode=ctx.cget('inet_mode', 'INET_MODE', 'duckdns'), own_domain=ctx.cget('inet_domain', 'INET_DOMAIN', ''), domain=ctx.cget('duck_domain', 'DUCK_DOMAIN', ''), token_set=bool(ctx.cget('duck_token', 'DUCK_TOKEN', '')),
                  staging=str(ctx.cget('inet_staging', 'INET_STAGING', '0')).lower() in ('1', 'true'), email=ctx.cget('inet_email', 'INET_EMAIL', ''), allowed_hosts=ctx.cget('allowed_hosts', 'ALLOWED_HOSTS', '')),
        access=dict(team=ctx.ACCESS['team'], aud=ctx.ACCESS['aud'], email=ctx.ACCESS['email'], roles=str(ctx.cget('roles', 'ROLES')), password_set=bool(ctx.AUTH['pw'])))


def cfg_update(b):
    errs = []
    new = dict(ctx.CFG)
    if 'update_webhook' in b:                          # idem pentru tokenul updater-ului
        nw = str(b['update_webhook'] or '').strip()
        if nw and nw != str(ctx.cget('update_webhook', 'UPDATE_WEBHOOK', '')) and ctx.cget('update_token', 'UPDATE_TOKEN', '') and not str(b.get('update_token') or '').strip():
            errs.append('Ai schimbat adresa updater-ului: introdu din nou și tokenul.')
    if 'ha_url' in b:                                  # tokenul HA nu trebuie sa ajunga la un alt server fara sa-l introduci din nou
        nu = str(b['ha_url'] or '').strip().rstrip('/')
        if nu and nu != str(ctx.HA['url']).rstrip('/') and ctx.HA['token'] and not str(b.get('ha_token') or '').strip():
            errs.append('Ai schimbat adresa Home Assistant: introdu din nou și tokenul de acces (nu îl trimit către o adresă nouă fără să-l reconfirmi).')
    for k in ctx.CFG_KEYS:
        if k not in b:
            continue
        v = b[k]
        v = '' if v is None else (str(v).strip() if not isinstance(v, bool) else ('1' if v else '0'))
        if k in ctx.CFG_SECRETS and v == '':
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
        if k == 'fleet_base' and v and v not in (ctx.EU_BASE, 'https://fleet-api.prd.na.vn.cloud.tesla.com', 'https://fleet-api.prd.cn.vn.cloud.tesla.cn'):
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
    ctx.CFG.clear()
    ctx.CFG.update(new)
    ctx.cfg_save()
    ctx.apply_config()
    if ctx.INET:
        threading.Thread(target=ctx.INET.apply, daemon=True).start()          # porneste / opreste HTTPS-ul si actualizarea DuckDNS dupa schimbarea setarilor
    if ctx.fuel_conf()['type'] != 'manual':
        threading.Thread(target=ctx.fuel_fetch, daemon=True).start()          # pret nou imediat dupa schimbarea tipului/tarii
    return True, ''


def ha_entities():
    """Senzori de putere (W) din HA + sugestii automate pentru importul din retea si productia fotovoltaica."""
    c, r = ctx.ha_req('GET', '/api/states', timeout=15)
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
        if not ctx.ha_ok():
            return dict(ok=False, msg='Home Assistant nu e configurat.')
        try:
            c, r = ctx.ha_req('GET', '/api/', timeout=6)
        except Exception as e:  # noqa
            return dict(ok=False, msg='Nu mă pot conecta: %s' % e)
        if c != 200:
            return dict(ok=False, msg='HA a răspuns %s (token invalid?).' % c)
        st = ctx.ha_state('binary_sensor.%s_status' % ctx.HA['prefix'])
        ble = 'ESP32 BLE conectat la mașină' if st and st.get('state') == 'on' else ('ESP32 găsit, dar nu e conectat la mașină' if st else 'entitățile BLE nu există (verifică prefixul)')
        return dict(ok=True, msg='Conectat la Home Assistant. %s.' % ble)
    if what == 'notify':
        return dict(ok=True, msg='Trimis.' if ctx.notify('test', '🔔 Test notificare', 'Notificările din aplicația Tesla funcționează.') else 'Salvat doar în istoric (nu e configurat webhook-ul).')
    return dict(ok=False, msg='necunoscut')


EXPORTS = ['cfg_public', 'cfg_test', 'cfg_update', 'ha_entities']


# --- dependente (tools/gen_needs.py) ---
NEEDS = ('ACCESS', 'APPURL', 'APP_VERSION', 'AUTH', 'CFG', 'CFG_KEYS', 'CFG_SECRETS', 'CURRENCY', 'EU_BASE', 'FL', 'HA', 'INET', 'LINKS', 'NHOOK',
    'apply_config', 'cfg_save', 'cget', 'fuel_conf', 'fuel_fetch', 'ha_ok', 'ha_req', 'ha_state', 'notify', 'update_cfg_on',)
PROVIDES = ()
# --- /dependente ---


def init(ctx_):
    global ctx
    ctx = ctx_
    for n in EXPORTS:
        setattr(ctx, n, globals()[n])
