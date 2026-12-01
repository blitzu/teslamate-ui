"""Jurnalul aplicatiei: o linie cu data si ora pe stdout (docker logs)."""
import builtins
import time


def log(*a, **k):
    builtins.print(time.strftime('%Y-%m-%d %H:%M:%S'), *a, flush=True)
