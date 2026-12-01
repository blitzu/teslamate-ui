"""Fluxul SSE (/api/stream si /api/profiler/stream): o coada per client, ping la 15 s, limita MAX_SSE. Mutat din server.py (C4); starea (CLIENTS, CLOCK, PF) ramane in server."""
import json
import os
import queue

S = None


def stream(h, group=None):
    group = S.CLIENTS if group is None else group
    qu = queue.Queue(maxsize=500)
    with S.CLOCK:
        if len(S.CLIENTS) + len(S.PF['clients']) >= int(os.environ.get('MAX_SSE', '60')):
            h.send_response(503)
            h.send_header('Content-Length', '0')
            h.end_headers()
            return
        group.add(qu)
    h.send_response(200)
    h.send_header('Content-Type', 'text/event-stream')
    h.send_header('Cache-Control', 'no-store')
    h.send_header('X-Accel-Buffering', 'no')
    h.end_headers()
    try:
        h.wfile.write(b'retry: 3000\n\n')
        h.wfile.flush()
        while True:
            try:
                m = qu.get(timeout=15)
                h.wfile.write(b'data: ' + json.dumps(m).encode() + b'\n\n')
            except queue.Empty:
                h.wfile.write(b': ping\n\n')
            h.wfile.flush()
    except Exception:
        pass
    finally:
        with S.CLOCK:
            group.discard(qu)
