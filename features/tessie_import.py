"""Import din Tessie (vezi importer.py): pornire, stare, anulare. Mutat din server.py (B6); numele de server se rezolva prin S la fiecare apel."""
import os
import threading
import time
from core.logutil import log

ctx = None


IMP = dict(running=False, phase='', done=0, total=0, result=None, error='', dry=False, started=0)
ILOCK = threading.Lock()


def imp_conn():
    import psycopg2
    return psycopg2.connect(**ctx.DB)


def imp_action(car, body):
    import importer
    token = ctx.cget('tessie_token', 'TESSIE_TOKEN')
    act = body.get('action')
    if act == 'undo':
        if not (os.path.isfile(importer.LEDGER) or os.path.isfile(importer.LEDGER + '.pending')):
            return dict(ok=False, reason='Nu există niciun import de anulat.')
        with ILOCK:
            if IMP['running']:
                return dict(ok=False, reason='Un import rulează acum; așteaptă să se termine.')
            cn = imp_conn()
            try:
                undone = importer.undo(cn)
            finally:
                cn.close()
            try:
                purge_fn = globals().get('tessie_purge')
                if purge_fn:
                    purge_fn()                                                       # si datele din baza proprie (staționari, sanatatea bateriei, alerte...)
            except Exception as e:  # noqa
                log('import tessie: nu am putut sterge datele proprii:', e)
            return dict(ok=True, undone=undone)
    if not token:
        return dict(ok=False, reason='Salvează mai întâi tokenul Tessie în Setări.')
    if act == 'vehicles':
        try:
            vs = importer.vehicles(token)
        except importer.TessieError as e:
            return dict(ok=False, reason=str(e))
        return dict(ok=True, vehicles=[dict(vin_tail=v['vin'][-6:], name=v['name'], match=(v['vin'] == ctx.vin_for(car))) for v in vs])
    vin = ctx.vin_for(car)
    if not vin:
        return dict(ok=False, reason='Nu există VIN în TeslaMate.')
    mode = 'older' if body.get('mode') == 'older' else 'gaps'
    if act == 'preview':
        cn = imp_conn()
        try:
            r = importer.preview(cn, token, vin, car, mode=mode)
        except importer.TessieError as e:
            return dict(ok=False, reason=str(e))
        finally:
            cn.close()
        r['already'] = os.path.isfile(importer.LEDGER) or os.path.isfile(importer.LEDGER + '.pending')
        return r
    if act in ('dry', 'run'):
        if act == 'run' and not body.get('confirm'):
            return dict(ok=False, reason='Confirmă importul.')
        with ILOCK:
            if IMP['running']:
                return dict(ok=False, reason='Un import rulează deja.')
            IMP.update(running=True, phase='Pornesc…', done=0, total=0, result=None, error='', dry=(act == 'dry'), started=time.time())

        def work():
            cn = None
            try:
                cn = imp_conn()
                IMP['result'] = importer.run(cn, token, vin, car, IMP, dry_run=(act == 'dry'), mode=mode, sink=globals().get('tessie_save'))
            except Exception as e:  # noqa
                if cn:
                    cn.rollback()
                IMP['error'] = str(e)[:400]
                log('import tessie:', e, flush=True)
            finally:
                if cn:
                    cn.close()
                IMP['running'] = False
        threading.Thread(target=work, daemon=True).start()
        return dict(ok=True, started=True)
    return dict(ok=False, reason='acțiune necunoscută')


EXPORTS = ['ILOCK', 'IMP', 'imp_action', 'imp_conn']


# --- dependente (tools/gen_needs.py) ---
NEEDS = ('DB', 'cget', 'vin_for',)
PROVIDES = ()
# --- /dependente ---


def init(ctx_):
    global ctx
    ctx = ctx_
    for n in EXPORTS:
        setattr(ctx, n, globals()[n])
