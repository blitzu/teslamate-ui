"""Contextul aplicatiei (Faza D): ce vede fiecare modul din features/ din restul aplicatiei.

Pana acum modulele primeau `S` = modulul server.py intreg: orice nume al lui era "dependenta" lor, nescrisa nicaieri. Acum fiecare modul primeste o VEDERE (`ModuleView`)
asupra aceluiasi modul server si isi declara dependentele in `NEEDS` (nume citite din server) si `PROVIDES` (nume pe care le pune el pe server). Vederea:
  - citeste mereu valoarea CURENTA din server (un test care inlocuieste `S.q` il vede, ca inainte);
  - cu STRICT_CONTEXT=1 (testele) refuza numele nedeclarate -> ContextError (nu AttributeError, ca `getattr(S, 'x', default)` sa nu-l inghita);
  - fara strict (productie) le lasa sa treaca, dar le retine in `ctx.undeclared` (vizibil in /api/health), ca o dependenta noua nedeclarata sa nu opreasca aplicatia.
Dependentele se declara cu `python tools/gen_needs.py` (scaneaza `S.<nume>`, `self.S.<nume>`, `getattr/hasattr(S, 'nume')`); testul `test_context` impune ca declaratia sa fie la zi."""
import os
import threading


class ContextError(Exception):
    """Un modul foloseste din server un nume pe care nu si l-a declarat in NEEDS / PROVIDES."""


class AppContext:
    def __init__(self, backing, strict=None):
        self.backing = backing
        self.strict = (os.environ.get('STRICT_CONTEXT') == '1') if strict is None else strict
        self.undeclared = {}                          # {modul: {nume, ...}} - doar in modul nestrict
        self._lock = threading.Lock()

    def view(self, module, needs=None, provides=()):
        return ModuleView(self, module, None if needs is None else frozenset(needs), frozenset(provides))

    def note(self, module, name):
        with self._lock:
            seen = self.undeclared.setdefault(module, set())
            if name not in seen:
                seen.add(name)
                log = getattr(self.backing, 'log', None)
                if log:
                    log('context: modulul %s foloseste %s fara sa-l declare in NEEDS' % (module, name))

    def report(self):
        with self._lock:
            return {m: sorted(n) for m, n in self.undeclared.items()}


class ModuleView:
    __slots__ = ('_ctx', '_module', '_needs', '_provides', '_backing')

    def __init__(self, ctx, module, needs, provides):
        object.__setattr__(self, '_ctx', ctx)
        object.__setattr__(self, '_module', module)
        object.__setattr__(self, '_needs', needs)
        object.__setattr__(self, '_provides', provides)
        object.__setattr__(self, '_backing', ctx.backing)

    def _check(self, name):
        needs = self._needs
        if needs is None or name in needs or name in self._provides:
            return
        if self._ctx.strict:
            self._ctx.note(self._module, name)            # ramane in raport chiar daca un `except Exception` inghite eroarea
            raise ContextError('modulul %s foloseste %s din server fara sa-l declare (NEEDS)' % (self._module, name))
        self._ctx.note(self._module, name)

    def __getattr__(self, name):
        if name.startswith('__'):                       # __file__, protocoale (copy, inspect): nu sunt dependente declarate
            return getattr(self._backing, name)
        self._check(name)
        return getattr(self._backing, name)

    def __setattr__(self, name, value):
        self._check(name)
        setattr(self._backing, name, value)
