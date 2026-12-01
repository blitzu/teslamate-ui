#!/usr/bin/env python3
"""Scaneaza features/*.py si scrie in fiecare modul NEEDS (nume citite din server) si PROVIDES (nume puse pe server), inaintea lui `def init(`.
    python tools/gen_needs.py          # actualizeaza fisierele
    python tools/gen_needs.py --check  # nu scrie; iese cu 1 daca vreo declaratie nu e la zi (folosit si de tests/test_context.py)
Detectat: `ctx.x`, `self.ctx.x`, `getattr/hasattr(ctx, 'x')`, `ctx.x = ...` (in features/; `S` = vechiul nume, inca recunoscut); `EXPORTS` (profiler etc.) intra automat la PROVIDES la rulare."""
import ast
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = {'__init__', 'store', 'acme', 'tls', 'fx'}          # fara init(ctx) sau care nu citesc din server
BEGIN, END = '# --- dependente (tools/gen_needs.py) ---', '# --- /dependente ---'


def is_S(node):
    return (isinstance(node, ast.Name) and node.id in ('ctx', 'S')) or (isinstance(node, ast.Attribute) and node.attr in ('ctx', 'S') and isinstance(node.value, ast.Name) and node.value.id == 'self')


def scan(src):
    tree = ast.parse(src)
    needs, provides = set(), set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and is_S(n.value):
            (provides if isinstance(n.ctx, ast.Store) else needs).add(n.attr)
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ('getattr', 'hasattr', 'setattr') and n.args and is_S(n.args[0]) \
                and len(n.args) > 1 and isinstance(n.args[1], ast.Constant) and isinstance(n.args[1].value, str):
            (provides if n.func.id == 'setattr' else needs).add(n.args[1].value)
    return sorted(needs), sorted(provides)


def render(needs, provides):
    def tup(name, items):
        body = ', '.join(repr(x) for x in items)
        out, line = [], name + ' = ('
        for i, x in enumerate(repr(v) for v in items):
            piece = x + ','
            if len(line) + len(piece) + 1 > 150:
                out.append(line.rstrip())
                line = '    '
            line += piece + ' '
        out.append(line.rstrip() + ')')
        return '\n'.join(out) if items else name + ' = ()'
    return '\n'.join([BEGIN, tup('NEEDS', needs), tup('PROVIDES', provides), END]) + '\n'


def process(path, write):
    src = open(path, encoding='utf-8').read()
    clean = re.sub(re.escape(BEGIN) + r'.*?' + re.escape(END) + r'\n\n*', '', src, flags=re.S)
    needs, provides = scan(clean)
    block = render(needs, provides)
    m = re.search(r'^def init\(', clean, re.M)
    if not m:
        return None
    new = clean[:m.start()] + block + '\n\n' + clean[m.start():]
    if new != src and write:
        open(path, 'w', encoding='utf-8').write(new)
    return new == src


def main():
    check = '--check' in sys.argv
    stale = []
    d = os.path.join(ROOT, 'features')
    for f in sorted(os.listdir(d)):
        if f.endswith('.py') and f[:-3] not in SKIP:
            ok = process(os.path.join(d, f), not check)
            if ok is False:
                stale.append(f)
    if check and stale:
        print('declaratii nelaZi:', ', '.join(stale))
        sys.exit(1)


if __name__ == '__main__':
    main()
