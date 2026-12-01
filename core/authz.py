"""Decizia de acces (cine are voie la ce ruta), ca functie pura, scrisa separat de dispecerul HTTP (Faza C2).

In productie ruleaza in MOD UMBRA: serverul decide in continuare dupa codul vechi din `H.do_GET` / `H.do_POST` / `run_route`, iar `decide()` doar calculeaza ce ar fi decis si
`observed_denied()` citeste ce s-a raspuns de fapt; orice diferenta se numara (`SHADOW`) si se scrie in jurnal ca `authz-mismatch`. Dupa o perioada fara diferente, dispecerul poate trece pe `decide()`.
Se compara doar rolul: cererile oprite mai devreme de PIN / origine / autentificare nu spun nimic despre rol si se sar (None)."""
import threading

ROLES_OK = {'any': ('admin', 'family', 'user', 'viewer'), 'user': ('admin', 'family', 'user'), 'family': ('admin', 'family'), 'admin': ('admin',)}
SHADOW = dict(checked=0, skipped=0, mismatch=0, last=None)
_LOCK = threading.Lock()
DENY_WORDS = ('permisiunea', 'Doar administratorul', 'forbidden', 'Rolul tău')


def route_allows(role, opts, path=''):
    opts = opts or {}
    if role in ROLES_OK.get(opts.get('role', 'any'), ()):
        return True
    names = opts.get('family_names')
    return bool(names) and role == 'family' and path.rsplit('/', 1)[-1] in names


def decide(role, method, path, opts, viewer_get_ok, family_ok):
    """True = rolul are voie, False = nu, None = nu se poate spune (rute cu alta autentificare). `opts` = optiunile rutei inregistrate sau None."""
    if not path.startswith('/api/'):
        return True
    if method == 'GET':
        if role == 'viewer' and path not in viewer_get_ok:
            return False
        if path == '/api/fleet/login':
            return role == 'admin'
        return route_allows(role, opts, path) if opts else True
    if method == 'POST':
        if path in ('/api/profiler/ingest', '/login'):
            return None
        if opts and not opts.get('pin'):
            return route_allows(role, opts, path)
        if role == 'viewer':
            return False
        if opts:
            return route_allows(role, opts, path)
        name = path.rsplit('/', 1)[1] if path.startswith('/api/cmd/') else ''
        return role == 'admin' or (role == 'family' and name in family_ok)
    return None


DENY_MSG = dict(
    viewer_page=lambda role: dict(error='forbidden', reason='Nu ai permisiunea pentru această pagină (rol: viewer).'),
    fleet_login=lambda role: dict(error='Doar administratorul poate conecta contul Tesla.'),
    action=lambda role: dict(ok=False, reason='Nu ai permisiunea pentru această acțiune (rol: %s).' % role),
)


def gate(role, method, path, opts, viewer_get_ok, family_ok):
    """None = trece (sau nu se poate spune), altfel (corp, 403) cu mesajul potrivit rutei; aceeasi decizie ca `decide()`, nu a doua copie a regulilor."""
    if decide(role, method, path, opts, viewer_get_ok, family_ok) is not False:
        return None
    if method == 'GET' and role == 'viewer' and path not in viewer_get_ok:
        return DENY_MSG['viewer_page'](role), 403
    if method == 'GET' and path == '/api/fleet/login':
        return DENY_MSG['fleet_login'](role), 403
    return DENY_MSG['action'](role), 403


def observed_denied(code, body):
    """True = cererea a fost refuzata pentru rol; False = a trecut de poarta rolului (oricare ar fi rezultatul rutei); None = oprita de altceva (autentificare, PIN, origine, limita)."""
    if code in (401, 421, 415, 429):
        return None
    if code == 403:
        text = ' '.join(str(v) for v in body.values()) if isinstance(body, dict) else str(body)
        return True if any(w in text for w in DENY_WORDS) else None
    return False


def compare(role, method, path, opts, viewer_get_ok, family_ok, code, body, log=None):
    want = decide(role, method, path, opts, viewer_get_ok, family_ok)
    got = observed_denied(code, body)
    with _LOCK:
        if want is None or got is None:
            SHADOW['skipped'] += 1
            return None
        SHADOW['checked'] += 1
        if want == (not got):
            return True
        SHADOW['mismatch'] += 1
        SHADOW['last'] = '%s %s rol=%s decide=%s raspuns=%s' % (method, path, role, 'permis' if want else 'refuzat', code)
    if log:
        log('authz-mismatch: ' + SHADOW['last'])
    return False
