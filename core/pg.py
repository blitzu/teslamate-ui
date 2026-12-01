"""Acces la Postgres-ul TeslaMate (doar citire din aplicatie): configurarea conexiunii, limita de conexiuni simultane si `q()`.
Pool simplu de conexiuni (B2b): conexiunile libere se refolosesc (autocommit, deci niciodata "idle in transaction"), cele mai vechi de PG_POOL_IDLE secunde sau inchise de server se arunca,
o conexiune care a dat eroare nu se mai pune inapoi, iar o conexiune refolosita care s-a stricat intre timp se reincearca o data cu una noua. PG_POOL=0 readuce o conexiune noua la fiecare interogare.
Numarul de conexiuni deschise simultan ramane limitat de DB_SEM (DB_MAX_CONN)."""
import datetime as dt
import os
import threading
import time

DB = dict(host=os.environ.get('DATABASE_HOST', 'database'), user=os.environ.get('DATABASE_USER', 'teslamate'),
          password=os.environ.get('DATABASE_PASS', ''), dbname=os.environ.get('DATABASE_NAME', 'teslamate'), connect_timeout=5)
DB_SEM = threading.BoundedSemaphore(int(os.environ.get('DB_MAX_CONN', '8')))     # cel mult atatea conexiuni simultane catre Postgres-ul TeslaMate


POOL_ON = os.environ.get('PG_POOL', '1') != '0'
POOL_IDLE = float(os.environ.get('PG_POOL_IDLE', '60'))
_IDLE = []                                                    # [(conexiune, ora ultimei folosiri)]
_PLOCK = threading.Lock()
STATS = dict(opened=0, reused=0, retried=0)


class DBDown(Exception):
    pass


def _connect():
    import psycopg2
    cn = psycopg2.connect(options='-c statement_timeout=20000', **DB)
    if POOL_ON:
        cn.autocommit = True
    STATS['opened'] += 1
    return cn


def _take():
    """O conexiune libera si inca buna din pool, sau None."""
    now = time.monotonic()
    while True:
        with _PLOCK:
            if not _IDLE:
                return None
            cn, ts = _IDLE.pop()
        if not cn.closed and now - ts < POOL_IDLE:
            return cn
        _close(cn)


def _close(cn):
    try:
        cn.close()
    except Exception:  # noqa
        pass


def _give_back(cn):
    with _PLOCK:
        if len(_IDLE) < DB_SEM._initial_value:
            _IDLE.append((cn, time.monotonic()))
            return
    _close(cn)


def pool_close():
    with _PLOCK:
        old = _IDLE[:]
        del _IDLE[:]
    for cn, _ in old:
        _close(cn)


def _run(cn, sql, args):
    import psycopg2.extras
    with cn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, args)
        rows = cur.fetchall()
    return [{k: (v.isoformat() if isinstance(v, (dt.datetime, dt.date)) else (float(v) if hasattr(v, 'quantize') else v)) for k, v in r.items()} for r in rows]


def q(sql, args=()):
    import psycopg2
    if not DB_SEM.acquire(timeout=20):
        raise RuntimeError('baza de date e ocupată')
    try:
        if not POOL_ON:
            cn = _connect()
            try:
                return _run(cn, sql, args)
            finally:
                cn.close()
        cn = _take()
        reused = cn is not None
        if reused:
            STATS['reused'] += 1
        for attempt in (0, 1):
            if cn is None:
                cn = _connect()
            try:
                rows = _run(cn, sql, args)
            except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
                _close(cn)
                cn = None
                if reused and attempt == 0 and not isinstance(e, psycopg2.errors.QueryCanceled):                   # conexiunea refolosita s-a stricat (restart Postgres): o singura reincercare, pe una noua
                    STATS['retried'] += 1
                    reused = False
                    continue
                raise
            except BaseException:                             # eroare SQL / anulare: conexiunea nu se mai refoloseste
                _close(cn)
                raise
            _give_back(cn)
            return rows
    finally:
        DB_SEM.release()
