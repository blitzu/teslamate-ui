"""Autentificare: parola + cookie semnat (sesiuni), JWT Cloudflare Access, roluri, pagina de login. Mutat verbatim din server.py (E3); numele din server se citesc prin S la fiecare apel."""
import os
import secrets
import time
from core.logutil import log

S = None


import hashlib
import hmac
import ipaddress
import re
from urllib.parse import urlparse
AUTH = dict(pw=os.environ.get('APP_PASSWORD', ''), secret=(os.environ.get('SESSION_SECRET') or secrets.token_hex(32)).encode())


def lan_unprotected():
    """Avertismentul "reteaua locala nu are parola": doar cand nu exista nicio protectie. Cu Cloudflare Access configurat, internetul e protejat si reteaua de acasa e considerata de incredere."""
    return not S.AUTH['pw'] and not S.ACCESS.get('team') and not S.DEMO_ONLY
FAILS = {}   # ip -> [timestamps]
LOGIN = {
    'ro': dict(title='Autentificare', pw='Parolă', go='Intră', bad='Parolă greșită.', lock='Prea multe încercări. Reia peste câteva minute.', off='Accesul din internet nu este configurat.'),
    'en': dict(title='Sign in', pw='Password', go='Sign in', bad='Wrong password.', lock='Too many attempts. Try again in a few minutes.', off='Internet access is not configured.'),
}


def _sess_key():
    return S.AUTH['secret'] + hashlib.sha256(str(S.AUTH['pw']).encode('utf-8', 'replace')).digest()


SESS = dict(epoch=None)                                           # sesiunile emise INAINTE de acest moment nu mai sunt valide ("iesire de pe toate dispozitivele")


def sess_epoch():
    if S.SESS['epoch'] is None:
        try:
            S.SESS['epoch'] = int(float(S.OWN.kv_get('sess_epoch', 0) or 0)) if S.OWN else 0
        except Exception:  # noqa
            S.SESS['epoch'] = 0
    return S.SESS['epoch']


def sess_revoke_all():
    S.SESS['epoch'] = int(time.time())
    if S.OWN:
        S.OWN.kv_set('sess_epoch', S.SESS['epoch'])
    return S.SESS['epoch']


def sess_make():
    body = '%d.%s' % (int(time.time()), secrets.token_hex(8))        # nonce: doua sesiuni emise in aceeasi secunda au valori diferite
    return body + '.' + hmac.new(_sess_key(), body.encode(), hashlib.sha256).hexdigest()


def sess_ok(v):
    try:
        ts, nonce, sig = v.split('.', 2)
        good = hmac.new(_sess_key(), ('%s.%s' % (ts, nonce)).encode(), hashlib.sha256).hexdigest()
        t = int(ts)
        return hmac.compare_digest(sig, good) and time.time() - t < 30 * 86400 and t >= sess_epoch()
    except Exception:
        return False


ACCESS = dict(team=os.environ.get('ACCESS_TEAM', ''), aud=os.environ.get('ACCESS_AUD', ''), email=os.environ.get('ACCESS_EMAIL', ''))
# roluri pe e-mail (doar prin Cloudflare Access): ROLES='sotia@example.com:family,musafir@example.com:viewer'; ACCESS_EMAIL = administratorul
ROLES = {k.strip().lower(): v.strip() for k, _, v in (x.partition(':') for x in os.environ.get('ROLES', '').split(',') if ':' in x)}
FAMILY_OK = {'lock', 'unlock', 'climate_on', 'climate_off', 'set_temps', 'seat_heater', 'steering_heater', 'defrost', 'charge_start', 'charge_stop', 'flash', 'honk', 'wake', 'sentry_on', 'sentry_off'}
_JWKS = []


_JWT_BAD = {}                                                     # amprenta tokenului respins -> momentul (memorie scurta)


def access_ok(token):
    """Valideaza JWT-ul Cloudflare Access (semnatura, audienta, emitent) - cererea a trecut deci prin autentificarea Access."""
    if not (S.ACCESS['team'] and S.ACCESS['aud'] and token):
        return False
    bad_key = hashlib.sha256(token.encode('utf-8', 'replace')).hexdigest()[:20]
    if time.time() - _JWT_BAD.get(bad_key, 0) < 60:
        return False                                              # acelasi token respins acum: nu mai cerem certificatele si nu mai umplem jurnalul
    try:
        import jwt
        if not S._JWKS:
            S._JWKS.append(jwt.PyJWKClient('https://%s/cdn-cgi/access/certs' % S.ACCESS['team'], cache_keys=True, lifespan=3600))
        key = S._JWKS[0].get_signing_key_from_jwt(token).key
        claims = jwt.decode(token, key, algorithms=['RS256'], audience=S.ACCESS['aud'], issuer='https://' + S.ACCESS['team'])
        em = str(claims.get('email') or '').lower()
        return (em or '__noemail__') if (S.ROLES or not S.ACCESS['email'] or em == S.ACCESS['email'].lower()) else False     # fara email in JWT (service token) = viewer, nu admin
    except Exception as e:  # noqa
        log('access jwt:', e, flush=True)
        if len(_JWT_BAD) > 500:
            _JWT_BAD.clear()
        _JWT_BAD[bad_key] = time.time()
        return False


def login_html(lang, msg=''):
    t = S.LOGIN['ro' if lang.lower().startswith('ro') else 'en']
    note = '<p class="m">%s</p>' % msg if msg else ''
    return ('<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>%s</title>'
            '<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0b0d10;color:#eceff3;font-family:system-ui,sans-serif}'
            'form{width:min(86vw,340px);background:#14181d;border:1px solid #ffffff12;border-radius:22px;padding:26px}h1{margin:0 0 16px;font-size:22px}'
            'input,button{width:100%%;box-sizing:border-box;border-radius:14px;border:1px solid #ffffff1a;background:#0b0d10;color:#eceff3;font:inherit;padding:13px;margin-top:10px}'
            'button{background:#6fd6b8;color:#06231b;font-weight:800;border:0;cursor:pointer}.m{color:#ffb3b3;margin:10px 0 0;font-size:14px}</style>'
            '<form method=post action=/login><h1>%s</h1><input type=password name=password placeholder="%s" autofocus autocomplete=current-password>'
            '<button>%s</button>%s</form>') % (t['title'], t['title'], t['pw'], t['go'], note)


# ---------------------------------------------------------------- cererea -> Principal (E3). `req` = orice obiect cu .headers, .client_address si metodele via_internet() / client_ip() / private_peer()
# (handler-ul H si subclasele lui HS / PublicH le implementeaza, deci politica ramane aceeasi pe fiecare port).
class Principal:
    """Cine face cererea. `role` = rolul stabilit de Cloudflare Access (None = ramane rolul implicit al handler-ului); `source` = de unde stim: demo / access / session / lan."""
    __slots__ = ('source', 'role', 'email')

    def __init__(self, source, role=None, email=None):
        self.source, self.role, self.email = source, role, email


def authenticate(req):
    """Principal sau None (neautentificat). Aceleasi reguli ca vechiul H.authed: Access (JWT verificat) > parola/cookie; fara parola doar adrese private."""
    if S.DEMO_ONLY:
        return Principal('demo')
    if req.via_internet():
        em = S.access_ok(req.headers.get('Cf-Access-Jwt-Assertion', ''))
        if em:
            return Principal('access', S.ROLES.get(em, 'admin' if (S.ACCESS['email'] and em == S.ACCESS['email'].lower()) else 'viewer'), em)      # a trecut de Cloudflare Access (verificat criptografic)
        if not S.AUTH['pw']:
            return None            # din internet fara parola configurata: totul inchis
    elif not S.AUTH['pw']:
        return Principal('lan') if req.private_peer() else None      # fara parola: deschis doar pentru adrese private/locale (UI avertizeaza); cu parola setata cere autentificare peste tot
    for part in req.headers.get('Cookie', '').split(';'):
        k, _, v = part.strip().partition('=')
        if k == 'sess' and S.sess_ok(v):
            return Principal('session')
    return None


def private_peer(req):
    try:
        ip = ipaddress.ip_address(req.client_address[0].split('%')[0])
        if getattr(ip, 'ipv4_mapped', None):
            ip = ip.ipv4_mapped
        return ip.is_private or ip.is_loopback or ip.is_link_local
    except ValueError:
        return False


def via_internet(req):
    return any(k in req.headers for k in ('Cf-Connecting-Ip', 'Cf-Ray', 'Cf-Visitor', 'X-Forwarded-For'))


def client_ip(req):
    return req.headers.get('Cf-Connecting-Ip') or req.client_address[0]     # X-Forwarded-For nu mai e crezut (il poate scrie orice client)


def origin_ok(req):
    """POST din browser: Origin (daca exista) trebuie sa fie chiar aplicatia. Prin Cloudflare Host poate fi rescris de tunel, deci acolo nu se verifica."""
    o = req.headers.get('Origin')
    if not o or S.DEMO_ONLY or req.via_internet():
        return True
    return (urlparse(o).netloc or '').lower() == (req.headers.get('Host') or '').strip().lower()


def pin_check(req):
    """(ok, motiv, cod HTTP). Max. 5 PIN-uri gresite / 10 min per IP si 30 in total; comparatie in timp constant, pe octeti."""
    ip, now = req.client_ip(), time.time()
    got = req.headers.get('X-Pin', '')
    wrong = False
    with S.PIN_LOCK:                                    # limita, compararea si inregistrarea esecului se fac sub acelasi lacat: N cereri paralele nu trec de limita
        for k in list(S.PINF):
            S.PINF[k] = [x for x in S.PINF[k] if now - x < 600]
            if not S.PINF[k]:
                del S.PINF[k]
        if len(S.PINF.get(ip, [])) >= 5 or sum(len(v) for v in S.PINF.values()) >= 30:
            return False, 'Prea multe încercări greșite. Reia peste 10 minute.', 429
        if S.FL['pin'] and secrets.compare_digest(got.encode('utf-8', 'replace'), S.FL['pin'].encode('utf-8', 'replace')):
            return True, '', 200
        if S.FL['pin'] and got:
            S.PINF.setdefault(ip, []).append(now)
            wrong = True
    if wrong:
        log('audit: PIN gresit ip=%s' % ip)
    return False, 'PIN greșit.' if S.FL['pin'] else 'PIN greșit sau neconfigurat.', 403


def host_ok(req):
    """Din LAN (fara header-ele Cloudflare) accepta doar Host = IP, localhost, nume simplu/.local/.lan sau din ALLOWED_HOSTS / APP_URL: un domeniu strain care a fost rezolvat la IP-ul tau local (DNS rebinding) e refuzat."""
    if S.DEMO_ONLY or req.via_internet():
        return True
    h = (req.headers.get('Host') or '').strip().lower()
    host = (h.split(']')[0] + ']') if h.startswith('[') else h.rsplit(':', 1)[0] if ':' in h else h
    host = host.strip('[]')
    if not host or re.fullmatch(r'[0-9.]+', host) or ':' in host or '.' not in host or host == 'localhost' or host.endswith(('.localhost', '.local', '.lan', '.home.arpa', '.internal')):
        return True
    return host in S.allowed_hosts()


def host_msg(req):
    """Mesajul pentru 421: spune ce adresa a fost refuzata si cum se rezolva (ALLOWED_HOSTS in .env + docker compose up -d, sau APP_URL in Setari)."""
    h = re.sub(r'[^A-Za-z0-9.:\[\]-]', '', (req.headers.get('Host') or '').strip())[:100] or '?'
    return 'Adresa „%s” nu e permisă. Adaug-o în Setări → Securitate → Adrese permise (deschide aplicația prin IP-ul serverului), sau setează „Adresa aplicației” în Setări → Afișare.' % h
