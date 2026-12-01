"""Poolul de conexiuni Postgres (core/pg.py): refolosire, aruncarea conexiunilor vechi/inchise/care au dat eroare, o reincercare pe conexiune noua, PG_POOL=0.
Fara baza reala: modulul psycopg2 e inlocuit cu unul fals pe durata testului."""
import os
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DATA_DIR', tempfile.mkdtemp(prefix='tesla-ui-pg-'))
sys.path.insert(0, ROOT)
from core import pg  # noqa: E402


class OperationalError(Exception):
    pass


class InterfaceError(Exception):
    pass


class QueryCanceled(OperationalError):
    pass


class FakeCursor:
    def __init__(self, cn):
        self.cn = cn

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, args):
        self.cn.log.append(sql)
        err = self.cn.fail.pop(0) if self.cn.fail else None
        if err:
            raise err
        self.rows = [{'n': 1}]

    def fetchall(self):
        return self.rows


class FakeConn:
    made = []

    def __init__(self, fail=()):
        self.fail, self.log, self.closed, self.autocommit = list(fail), [], False, False
        FakeConn.made.append(self)

    def cursor(self, cursor_factory=None):
        return FakeCursor(self)

    def close(self):
        self.closed = True


def fake_psycopg2(queue):
    m = types.ModuleType('psycopg2')
    m.OperationalError, m.InterfaceError = OperationalError, InterfaceError
    m.errors = types.SimpleNamespace(QueryCanceled=QueryCanceled)
    m.extras = types.SimpleNamespace(RealDictCursor=object)
    m.connect = lambda **kw: queue.pop(0) if queue else FakeConn()
    return m


class PoolTest(unittest.TestCase):
    def setUp(self):
        self.saved = {k: sys.modules.get(k) for k in ('psycopg2', 'psycopg2.errors', 'psycopg2.extras')}
        self.queue = []
        m = fake_psycopg2(self.queue)
        sys.modules.update({'psycopg2': m, 'psycopg2.errors': m.errors, 'psycopg2.extras': m.extras})
        FakeConn.made.clear()
        pg.pool_close()
        pg.STATS.update(opened=0, reused=0, retried=0)
        self.on, self.idle = pg.POOL_ON, pg.POOL_IDLE
        pg.POOL_ON = True

    def tearDown(self):
        pg.pool_close()
        pg.POOL_ON, pg.POOL_IDLE = self.on, self.idle
        for k, v in self.saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    def test_reuses_one_connection_in_autocommit(self):
        for _ in range(3):
            self.assertEqual(pg.q('select 1'), [{'n': 1}])
        self.assertEqual(len(FakeConn.made), 1)
        self.assertTrue(FakeConn.made[0].autocommit)
        self.assertEqual(pg.STATS, dict(opened=1, reused=2, retried=0))

    def test_pool_off_opens_and_closes_each_time(self):
        pg.POOL_ON = False
        pg.q('select 1')
        pg.q('select 1')
        self.assertEqual(len(FakeConn.made), 2)
        self.assertTrue(all(c.closed for c in FakeConn.made))

    def test_old_idle_connection_is_dropped(self):
        pg.q('select 1')
        pg.POOL_IDLE = 0
        pg.q('select 1')
        self.assertEqual(len(FakeConn.made), 2)
        self.assertTrue(FakeConn.made[0].closed)

    def test_closed_by_server_is_replaced(self):
        pg.q('select 1')
        FakeConn.made[0].closed = True
        pg.q('select 1')
        self.assertEqual(len(FakeConn.made), 2)

    def test_broken_reused_connection_retries_once_on_a_new_one(self):
        pg.q('select 1')
        FakeConn.made[0].fail = [OperationalError('server closed the connection')]
        self.assertEqual(pg.q('select 2'), [{'n': 1}])
        self.assertEqual(len(FakeConn.made), 2)
        self.assertTrue(FakeConn.made[0].closed)
        self.assertEqual(pg.STATS['retried'], 1)

    def test_fresh_connection_error_is_not_retried(self):
        self.queue.append(FakeConn(fail=[OperationalError('down')]))
        with self.assertRaises(OperationalError):
            pg.q('select 1')
        self.assertEqual(pg.STATS['retried'], 0)
        self.assertTrue(FakeConn.made[0].closed)

    def test_statement_timeout_is_not_retried_and_connection_not_reused(self):
        pg.q('select 1')
        FakeConn.made[0].fail = [QueryCanceled('canceling statement')]
        with self.assertRaises(QueryCanceled):
            pg.q('select pg_sleep(99)')
        self.assertEqual(len(FakeConn.made), 1)
        self.assertEqual(pg.STATS['retried'], 0)
        pg.q('select 1')
        self.assertEqual(len(FakeConn.made), 2)

    def test_sql_error_closes_connection_and_releases_the_semaphore(self):
        pg.q('select 1')
        FakeConn.made[0].fail = [ValueError('syntax error')]
        with self.assertRaises(ValueError):
            pg.q('selec')
        self.assertTrue(FakeConn.made[0].closed)
        for _ in range(pg.DB_SEM._initial_value + 2):                 # semaforul nu s-a scurs
            pg.q('select 1')

    def test_idle_pool_never_exceeds_the_connection_limit(self):
        import threading
        errs = []

        def work():
            try:
                pg.q('select 1')
            except Exception as e:  # noqa
                errs.append(e)
        ts = [threading.Thread(target=work) for _ in range(30)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errs, [])
        self.assertLessEqual(len(pg._IDLE), pg.DB_SEM._initial_value)


if __name__ == '__main__':
    unittest.main()
