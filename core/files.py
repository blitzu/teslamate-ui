"""Fisiere JSON din /data: citire tolerantă la corupere si scriere atomica. Mutat verbatim din server.py (B1)."""
import json
import os
import shutil
import threading

from .logutil import log

FLOCK = threading.RLock()      # un singur lock pentru citire-modificare-scriere pe fisierele din /data


def jload(path, default):
    """JSON din fisier. Lipsa fisierului = valoarea implicita. Fisier corupt: pastreaza o copie .bad, incearca copia .bak si abia apoi valoarea implicita (cu log)."""
    if not os.path.exists(path):
        return default
    for p in (path, path + '.bak'):
        try:
            with open(p) as f:
                return json.load(f)
        except FileNotFoundError:
            continue
        except Exception as e:  # noqa
            log('json corupt %s: %s' % (p, e), flush=True)
            if p == path:
                try:
                    shutil.copy2(p, p + '.bad')
                except OSError:
                    pass
    return default


def jsave(path, obj):
    """Scriere atomica: fisier temporar + fsync + replace; versiunea anterioara ramane in .bak (o oprire in timpul scrierii nu mai trunchiaza fisierul)."""
    with FLOCK:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.tmp'
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as f:
            json.dump(obj, f)
            f.flush()
            os.fsync(f.fileno())
        if os.path.exists(path):
            try:
                shutil.copy2(path, path + '.bak')
            except OSError:
                pass
        os.replace(tmp, path)
