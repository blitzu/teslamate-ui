"""Versiune si actualizari (GitHub Releases, updater), changelog. Mutat din server.py (B4); numele de server se citesc prin S la fiecare apel, ca inainte (globale ale lui server)."""
import json
import os
import re
import socket
import threading
import time
import urllib
from core.files import jload, jsave
from core.logutil import log

S = None


def _read_version():
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(S.__file__)), 'VERSION')) as f:
            return f.read().strip() or '0.0.0'
    except OSError:
        return '0.0.0'


APP_VERSION = '0.0.0'                        # semver; "-private" la sfarsit = build local fara verificare de versiuni noi
BUILD_COMMIT = (os.environ.get('BUILD_COMMIT') or '')[:7]
UPDATE_REPO = os.environ.get('UPDATE_REPO', 'blitzu/teslamate-ui')
UPDFILE = ''                                       # se stabileste in init(): S.DATA_DIR + '/update.json'
UPD = dict(latest='', url='', notes='', published='', checked=0, error='', notified='')
ULOCK = threading.Lock()


def ver_tuple(v):
    s = str(v or '').replace('-private', '')
    m = re.match(r'^\s*v?(\d+)(?:\.(\d+))?(?:\.(\d+))?', s)
    base = tuple(int(x or 0) for x in m.groups()) if m else (0, 0, 0)
    return base + (0 if re.match(r'^\s*v?\d+(?:\.\d+){0,2}-', s) else 1,)          # 1.6.0-rc1 < 1.6.0


def update_cfg_on():
    return str(S.cget('update_check', 'UPDATE_CHECK', '1')).lower() in ('1', 'true')


def update_enabled():
    return S.update_cfg_on() and not S.APP_VERSION.endswith('-private')


def update_newer():
    return bool(S.UPD['latest']) and S.ver_tuple(S.UPD['latest']) > S.ver_tuple(S.APP_VERSION)


def update_check():
    """Intreaba GitHub care e ultimul release (o cerere fara date personale); notifica o singura data per versiune noua."""
    try:
        r = json.loads(S._get_text('https://api.github.com/repos/%s/releases/latest' % UPDATE_REPO, 20))
        tag = str(r.get('tag_name') or '')
        if not tag:
            raise ValueError('niciun release publicat')
        with ULOCK:
            S.UPD.update(latest=tag.lstrip('v'), url=str(r.get('html_url') or ''), notes=str(r.get('body') or '')[:2000], published=str(r.get('published_at') or ''), checked=int(time.time()), error='')
            newer = S.update_newer()
            first = newer and S.UPD['notified'] != S.UPD['latest']
            if first:
                S.UPD['notified'] = S.UPD['latest']
            jsave(S.UPDFILE, dict(S.UPD))
        if first and S.nset_load().get('app_update', True):
            S.notify('app_update', '🆕 Versiune nouă: v%s' % S.UPD['latest'], 'Ai v%s. Deschide Setări → Versiune și actualizări%s.' % (S.APP_VERSION, ' și apasă „Actualizează acum”' if S.updater_conn()[0] else ' ca să vezi ce s-a schimbat'))
        return dict(ok=True, latest=S.UPD['latest'], newer=newer)
    except Exception as e:  # noqa
        msg = 'niciun release publicat încă' if (isinstance(e, urllib.error.HTTPError) and e.code == 404) else str(e)[:200]
        with ULOCK:
            S.UPD.update(error=msg, checked=int(time.time()))
        log('verificare versiune: %s' % msg)
        return dict(ok=False, reason=msg)


def update_loop():
    time.sleep(90)
    while True:
        if S.update_enabled():
            S.update_check()
        time.sleep(12 * 3600)


UPD_TOKEN_FILE = ''                                # se stabileste in init(): S.DATA_DIR + '/updater.token'
UPD_DEFAULT_URL = 'http://updater:8080/update'


def updater_conn():
    """(adresa, token) al updater-ului: cel setat de utilizator (ex. Watchtower); altfel updater-ul inclus in stack, gasit prin fisierul de token pe care si-l creeaza singur."""
    url = str(S.cget('update_webhook', 'UPDATE_WEBHOOK', ''))
    tok = str(S.cget('update_token', 'UPDATE_TOKEN', ''))
    if not url and not tok:
        try:
            with open(S.UPD_TOKEN_FILE) as f:
                t = f.read().strip()
            if t:
                return S.UPD_DEFAULT_URL, t
        except OSError:
            pass
    return url, tok


def update_apply():
    """Cere actualizarea unui updater extern (ex. Watchtower HTTP API): aplicatia nu are acces la Docker si nu isi poate inlocui singura containerul."""
    url, tok = S.updater_conn()
    if not url:
        return dict(ok=False, reason='Nu e configurat niciun updater (Setări → Actualizări).')
    try:
        c, r = S.http(url, None, headers=({'Authorization': 'Bearer ' + tok} if tok else {}), method='POST', timeout=300)
    except Exception as e:  # noqa
        import http.client as _hc
        cause = getattr(e, 'reason', e)
        if isinstance(cause, (ConnectionRefusedError, socket.gaierror)) or (isinstance(e, urllib.error.URLError) and not isinstance(cause, (TimeoutError, ConnectionResetError, BrokenPipeError, _hc.RemoteDisconnected, _hc.IncompleteRead))):
            return dict(ok=False, reason='Nu pot ajunge la updater (%s). Verifică dacă rulează (docker compose ps).' % str(e)[:100])
        return dict(ok=True, reason='Cererea a fost trimisă; conexiunea s-a întrerupt (normal dacă aplicația se repornește): %s' % str(e)[:120])
    return dict(ok=c < 300, code=c, reason='' if c < 300 else 'Updater-ul a răspuns %s.' % c)


def changelog_entries(limit=8):
    """Intrarile din CHANGELOG.md (de langa server.py): [{version, date, notes}], cele mai noi primele."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(S.__file__)), 'CHANGELOG.md'), encoding='utf-8') as f:
            txt = f.read()
    except OSError:
        return []
    out = []
    for m in re.finditer(r'^## +v?(\d+(?:\.\d+){0,2})(?: *[-–—] *([0-9-]+))?[ \t]*\n(.*?)(?=^## |\Z)', txt, re.M | re.S):
        out.append(dict(version=m.group(1), date=m.group(2) or '', notes=m.group(3).strip()))
    return out[:limit]


def version_info():
    with ULOCK:
        u = dict(S.UPD)
    return dict(version=S.APP_VERSION, commit=S.BUILD_COMMIT, repo=UPDATE_REPO, check=S.update_cfg_on(), private=S.APP_VERSION.endswith('-private'), latest=u['latest'], newer=S.update_newer(),
                url=u['url'], notes=u['notes'], published=u['published'], checked=u['checked'], error=u['error'], can_apply=bool(S.updater_conn()[0]), builtin_updater=S.updater_conn()[0] == S.UPD_DEFAULT_URL)


EXPORTS = ['APP_VERSION', 'BUILD_COMMIT', 'ULOCK', 'UPD', 'UPDATE_REPO', 'UPDFILE', 'UPD_DEFAULT_URL', 'UPD_TOKEN_FILE', '_read_version', 'changelog_entries', 'update_apply', 'update_cfg_on', 'update_check', 'update_enabled', 'update_loop', 'update_newer', 'updater_conn', 'ver_tuple', 'version_info']


# --- dependente (tools/gen_needs.py) ---
NEEDS = ('APP_VERSION', 'BUILD_COMMIT', 'DATA_DIR', 'UPD', 'UPDFILE', 'UPD_DEFAULT_URL', 'UPD_TOKEN_FILE', '__file__', '_get_text', 'cget', 'http',
    'notify', 'nset_load', 'update_cfg_on', 'update_check', 'update_enabled', 'update_newer', 'updater_conn', 'ver_tuple',)
PROVIDES = ()
# --- /dependente ---


def init(S_):
    global S
    S = S_
    global APP_VERSION, UPDFILE, UPD_TOKEN_FILE
    APP_VERSION = _read_version()
    UPDFILE = S.DATA_DIR + '/update.json'
    UPD_TOKEN_FILE = S.DATA_DIR + '/updater.token'
    UPD.update({k: v for k, v in (jload(UPDFILE, {}) or {}).items() if k in UPD})        # starea retinuta de la ultima verificare
    for n in EXPORTS:
        setattr(S, n, globals()[n])
