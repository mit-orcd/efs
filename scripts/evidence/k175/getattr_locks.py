#!/usr/bin/env python3
"""getattr_locks.py: pthread lock calls on the paths to a getattr in raft_host.c.

For every call of efs_meta_apply_getattr(_rev), and every call of a function
that reaches one, print the pthread mutex/rwlock calls made earlier in the same
function. A text search: it sees no lock taken by name through a helper, and the
printed pairs are for a reader to match.
"""
import re
from pathlib import Path

src = (Path(__file__).resolve().parents[3] / 'src/server/raft_host.c').read_text().split('\n')
funcs, i = {}, 0
while i < len(src):
    m = re.match(r'(?:static\s+)?[A-Za-z_][\w \*]*?\b(\w+)\(', src[i])
    if m and not src[i].rstrip().endswith(';'):
        j = i
        while j < len(src) and '{' not in src[j] and not src[j].rstrip().endswith(';'):
            j += 1
        if j < len(src) and '{' in src[j]:
            k = j
            while k < len(src) and not src[k].startswith('}'):
                k += 1
            funcs[m.group(1)] = (i, k)
            i = k + 1
            continue
    i += 1
lock = re.compile(r'pthread_(mutex|rwlock|spin)_\w*lock\w*\s*\(')
todo, done, sites = ['efs_meta_apply_getattr', 'efs_meta_apply_getattr_rev'], set(), 0
while todo:
    callee = todo.pop(0)
    for name, (a, b) in sorted(funcs.items(), key=lambda f: f[1]):
        for n in range(a + 1, b):
            if name == callee or not re.search(r'\b%s\s*\(' % callee, src[n]):
                continue
            sites += 1
            held = [(x + 1, src[x].strip()) for x in range(a, n) if lock.search(src[x])]
            print('%s:%d calls %s: %d lock calls before' % (name, n + 1, callee, len(held)))
            for x, text in held:
                print('    %d %s' % (x, text))
            if name not in done:
                done.add(name)
                todo.append(name)
print('%d call sites, %d functions' % (sites, len(done)))
