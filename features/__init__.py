"""Module optionale ale aplicatiei. Fiecare modul din MODULES are o functie `init(S)` (S = modulul server) si isi inregistreaza singur rutele HTTP
(`S.route(...)`), sarcinile de fundal (`S.BG_TASKS`), hook-urile MQTT (`S.MQTT_HOOKS`), receptorii de notificari (`S.NOTIFY_SINKS`) si tabelele (`S.OWN.migrate`)."""
import importlib

MODULES = ['config_api', 'legacy_api', 'updates', 'history', 'pricing', 'notifications', 'profiler', 'tessie_import', 'events', 'backup', 'alerts', 'sleepguard', 'service', 'trips', 'software', 'telegram', 'reports', 'pzu', 'push', 'share', 'handoff', 'zones', 'tags', 'places', 'chstats', 'drivecost', 'stations', 'ampwhere', 'inet', 'tessie_data', 'livedrive', 'teslacredit', 'credits', 'similar', 'idleuse', 'energysrc', 'usage', 'costs']          # modulele noi se adauga aici, in ordinea initializarii


def load(S):
    """Porneste modulele. Un modul care nu porneste nu opreste aplicatia (restul merg), dar ramane vizibil: `S.FEATURES_FAILED` {nume: eroare} apare in /api/health (utilizator
    autentificat), iar cu STRICT_FEATURES=1 pornirea se opreste (pentru teste si pentru un deploy care trebuie sa-si dea seama imediat ca un modul s-a stricat)."""
    import os
    from .store import Store
    S.OWN = Store(S.DATA_DIR + '/app.db')
    from core.context import AppContext
    ctx = AppContext(S)
    S.APPCTX = ctx                                    # vederile modulelor: ce nume din server foloseste fiecare (core/context.py); S.APPCTX.report() = nume nedeclarate
    loaded, failed = [], {}
    for name in MODULES:
        try:
            mod = importlib.import_module('features.' + name)
            needs = getattr(mod, 'NEEDS', None)
            view = ctx.view(name, needs, set(getattr(mod, 'PROVIDES', ())) | set(getattr(mod, 'EXPORTS', ()))) if needs is not None else S
            mod.init(view)
            loaded.append(name)
        except Exception as e:  # noqa
            failed[name] = '%s: %s' % (type(e).__name__, str(e)[:160])
            S.log('modul %s nu a pornit: %s' % (name, e))
    S.FEATURES_FAILED = failed
    if failed and os.environ.get('STRICT_FEATURES') == '1':
        raise RuntimeError('module care nu au pornit (STRICT_FEATURES=1): ' + ', '.join(sorted(failed)))
    return loaded
