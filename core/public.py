"""Portul public (prin tunel): PublicH (cheia Tesla + callback OAuth + rutele publice ale modulelor), bucla serve_public (HTTP sau HTTPS cu aplicatia intreaga) si public_restart. Mutat din server.py (C4)."""
import html as html_mod
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from core.tlsserver import TlsServer

S = None


class PublicH(BaseHTTPRequestHandler):
    """Singurul lucru expus public (prin tunel): cheia publica Tesla + callback-ul OAuth. Nimic altceva."""
    protocol_version = 'HTTP/1.0'
    timeout = 30

    def log_message(self, *a):
        pass

    def out(self, code, body, ct='text/plain; charset=utf-8', csp=None):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header('Content-Type', ct)
        self.send_header('Content-Length', str(len(b)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', csp or "default-src 'none'; style-src 'unsafe-inline'")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == '/.well-known/appspecific/com.tesla.3p.public-key.pem' and os.path.isfile(S.KEYPUB):
            return self.out(200, open(S.KEYPUB, 'rb').read(), 'application/x-pem-file')
        if u.path == '/auth/callback':
            a = {k: v[0] for k, v in parse_qs(u.query).items()}
            if a.get('code') and a.get('state'):
                ok, msg = S.oauth_callback(a['code'], a['state'])
            else:
                ok, msg = False, a.get('error_description') or a.get('error') or 'Lipseste codul de autorizare.'
            msg = html_mod.escape(msg)
            html = ('<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">'
                    '<body style="font-family:system-ui;background:#0b0d10;color:#eceff3;padding:40px;text-align:center">'
                    '<h2>%s %s</h2><p style="color:#8f99a4">Poti inchide pagina si reveni in aplicatie.</p>' % ('&#10003;' if ok else '&#9888;', msg))
            return self.out(200 if ok else 400, html, 'text/html; charset=utf-8')
        for fn in list(S.PUBLIC_ROUTES):
            try:
                r = fn(self, u.path, {k: v[0] for k, v in parse_qs(u.query).items()})
            except Exception as e:  # noqa
                S.log('ruta publica: %s' % e)
                return self.out(500, 'eroare')
            if r:
                return self.out(*r)
        return self.out(404, 'not found')

    def do_POST(self):
        return self.out(405, 'method not allowed')


PUBLIC = dict(srv=None, mode='http')


def serve_public():
    """Portul public: HTTP simplu cu rutele publice (implicit) sau HTTPS cu aplicatia intreaga, daca features.inet are un certificat gata (public_restart() il reporneste in celalalt mod)."""
    port = int(os.environ.get('PUBLIC_PORT', '4101'))
    PUBLIC['stop'] = False
    while not PUBLIC.get('stop'):
        holder = S.INET_TLS if (S.INET_TLS is not None and getattr(S.INET_TLS, 'ctx', None) is not None) else None
        srv = TlsServer(('0.0.0.0', port), S.HS, holder) if holder else ThreadingHTTPServer(('0.0.0.0', port), PublicH)
        PUBLIC.update(srv=srv, mode='tls' if holder else 'http')
        S.log('port public %d: %s' % (port, 'HTTPS (acces direct din internet)' if holder else 'HTTP (rute publice)'), flush=True)
        try:
            srv.serve_forever()
        finally:
            srv.server_close()
        if not PUBLIC.get('stop'):
            time.sleep(0.3)


def public_restart():
    """Opreste listenerul public; serve_public() il porneste din nou in modul potrivit (HTTP / HTTPS)."""
    s = PUBLIC.get('srv')
    if s:
        threading.Thread(target=s.shutdown, daemon=True).start()
