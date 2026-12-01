"""Acces la Postgres-ul TeslaMate (doar citire din aplicatie): configurarea conexiunii, limita de conexiuni simultane si `q()`. Mutat verbatim din server.py (B2):
o conexiune noua la fiecare interogare (un pool vine separat, in spatele unui comutator)."""
import datetime as dt
import os
import threading

DB = dict(host=os.environ.get('DATABASE_HOST', 'database'), user=os.environ.get('DATABASE_USER', 'teslamate'),
          password=os.environ.get('DATABASE_PASS', ''), dbname=os.environ.get('DATABASE_NAME', 'teslamate'), connect_timeout=5)
DB_SEM = threading.BoundedSemaphore(int(os.environ.get('DB_MAX_CONN', '8')))     # cel mult atatea conexiuni simultane catre Postgres-ul TeslaMate


class DBDown(Exception):
    pass


def q(sql, args=()):
    import psycopg2, psycopg2.extras
    if not DB_SEM.acquire(timeout=20):
        raise RuntimeError('baza de date e ocupată')
    try:
        cn = psycopg2.connect(options='-c statement_timeout=20000', **DB)
        try:
            with cn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute(sql, args)
                rows = cur.fetchall()
            return [{k: (v.isoformat() if isinstance(v, (dt.datetime, dt.date)) else (float(v) if hasattr(v, 'quantize') else v)) for k, v in r.items()} for r in rows]
        finally:
            cn.close()
    finally:
        DB_SEM.release()
