"""Fisierele statice ale aplicatiei: compresie gzip + ETag, amprenta de build (?v=...), servirea din static/ si a imaginii masinii. Mutat din server.py (C4);
`serve_static(h, ...)` primeste handlerul HTTP, iar numele din server (STATIC, APP_VERSION, car_photo...) se citesc prin S la fiecare apel."""
import hashlib
import os
import re
import time

S = None

_BUILD = [0.0, '']


GZ_CACHE = {}                       # amprenta continutului -> bytes comprimati (un fisier static se comprima o singura data)
GZ_TYPES = ('text/html', 'text/javascript', 'text/css', 'image/svg+xml', 'application/json', 'application/manifest+json')


def static_encode(b, ct, accept_encoding):
    """(corp, Content-Encoding sau None, ETag) pentru un fisier static: gzip daca browserul il accepta si tipul se comprima bine; ETag din continut (diferit pentru varianta comprimata)."""
    h = hashlib.sha1(b).hexdigest()[:20]
    if len(b) > 1024 and ct.split(';')[0] in GZ_TYPES and 'gzip' in (accept_encoding or '').lower():
        z = GZ_CACHE.get(h)
        if z is None:
            import gzip
            z = gzip.compress(b, 6, mtime=0)
            if len(GZ_CACHE) > 300:
                GZ_CACHE.clear()
            GZ_CACHE[h] = z
        return z, 'gzip', '"%s-gz"' % h
    return b, None, '"%s"' % h


def static_build():
    """Amprenta fisierelor aplicatiei (cale, marime, data) + versiunea: se schimba la orice deploy. Clientul o compara si se reincarca singur."""
    if time.time() - _BUILD[0] < 10 and _BUILD[1]:
        return _BUILD[1]
    h = hashlib.sha1(S.APP_VERSION.encode())
    try:
        for root, _, files in sorted(os.walk(S.STATIC)):
            for f in sorted(files):
                p = os.path.join(root, f)
                st = os.stat(p)
                h.update(('%s|%d|%d;' % (os.path.relpath(p, S.STATIC), st.st_size, int(st.st_mtime))).encode())
    except OSError:
        pass
    _BUILD[0], _BUILD[1] = time.time(), h.hexdigest()[:10]
    return _BUILD[1]


def serve_static(h, p, a=None):
    if p in ('/', ''):
        p = '/index.html'
    f = os.path.normpath(os.path.join(S.STATIC, p.lstrip('/')))
    if p == '/car.png':
        f = S.car_photo() or S.car_top((a or {}).get('m'), (a or {}).get('c')) or os.path.join(S.STATIC, 'car-default.svg')
    elif not (f == S.STATIC or f.startswith(S.STATIC + os.sep)):
        f = ''
    if not f or not os.path.isfile(f):
        h.send_response(404)
        h.end_headers()
        return
    ct = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml',
          '.json': 'application/json', '.webmanifest': 'application/manifest+json', '.png': 'image/png', '.webp': 'image/webp'}.get(os.path.splitext(f)[1], 'application/octet-stream')
    b = open(f, 'rb').read()
    if p == '/car.png' and f.endswith('.svg'):
        b = S.car_default_svg(b, (a or {}).get('c'))
    cc = 'no-cache'
    if os.path.basename(f) == 'index.html':          # scripturile/stilurile primesc ?v=<amprenta>: un telefon cu o copie veche in memorie nu le mai poate refolosi
        v = static_build()
        b = re.sub(rb'(src|href)="((?!https?:|/)[\w./-]+\.(?:js|css))"', lambda m: m.group(1) + b'="' + m.group(2) + b'?v=' + v.encode() + b'"', b)
        cc = 'no-store'
    elif p != '/car.png' and (a or {}).get('v') == static_build():
        cc = 'public, max-age=31536000, immutable'       # adresa poarta amprenta curenta: continutul ei nu se mai schimba, deci browserul nu mai intreaba deloc
    b, enc, etag = static_encode(b, ct, h.headers.get('Accept-Encoding', ''))
    if h.headers.get('If-None-Match') and etag in [x.strip() for x in h.headers.get('If-None-Match').split(',')]:
        h.send_response(304)                          # copia din browser e buna: fara corp
        h.send_header('ETag', etag)
        h.send_header('Cache-Control', cc)
        h.end_headers()
        return
    h.send_response(200)
    h.send_header('Content-Type', ct)
    h.send_header('Cache-Control', cc)
    h.send_header('ETag', etag)
    h.send_header('Vary', 'Accept-Encoding')
    if enc:
        h.send_header('Content-Encoding', enc)
    for k, v in S.SEC_HEADERS:
        h.send_header(k, v)
    h.send_header('Content-Length', str(len(b)))
    h.end_headers()
    h.wfile.write(b)
