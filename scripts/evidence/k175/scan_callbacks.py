#!/usr/bin/env python3
"""Which callbacks that run inside a KV read section can reach a coordinator or a Raft wait? Static, textual, over src/.
Lists every call of a scan API with its callback, follows wrappers that pass their own `cb` on, and prints for each
callback the shortest static call chain to a target (or `-`). Function pointers other than the targets below are listed
as `indirect` so they get read by hand. usage: scan_callbacks.py [repo-root]. `--selftest` checks that the search finds a
planted chain (the K175 shape, through a helper) and that no live scan of the tree reaches a target."""
import re, sys, tempfile
from collections import deque
from pathlib import Path

SCANS = ('efs_kv_scan', 'efs_kv_scan_prefix', 'efs_kv_scan_from', 'efs_kv_lsm_scan_work', 'efs_kv_lsm_scan_yield')
PRIVATE = ('efs_kv_lsm_snapshot_scan',)  # reads a pinned private snapshot: no view_rw
TARGET = re.compile(r'\b(host_read_index\w*|host_wait_applied|host_waiter_sleep|host_propose_wait\w*|host_txn_coord|'
                    r'host_txn_read_coord)\s*\(|(?<![\w.>])coord\s*\(|(?:->|\.)coord\s*\(')
INDIRECT = re.compile(r'(?:->|\.)(\w+)\s*\(|\(\s*\*\s*([\w.>-]+)\s*\)\s*\(')  # calls this cannot follow
# not Raft, but anything that can block while the read section is held (reported beside the verdict)
BLOCK = re.compile(r'\b(pthread_mutex_lock|pthread_rwlock_\w*lock|pthread_cond_\w*wait|usleep|nanosleep|sleep|poll|'
                   r'efs_conn_\w+|fsync|fdatasync|pread|pwrite)\s*\(')


def strip(text):
    """blank comments and string/char literals, keeping line numbers"""
    return re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'',
                  lambda m: re.sub(r'[^\n]', ' ', m.group(0)), text, flags=re.S)


def functions(root):
    out = {}  # (file, name) -> (line, header, body)
    for path in sorted(Path(root, 'src').rglob('*.[ch]')):
        text = strip(path.read_text(errors='replace'))
        for m in re.finditer(r'^[A-Za-z_][^\n;={}()#]*?\b(\w+)\s*\(([^;{}]*?)\)\s*\{', text, re.M):
            depth, i = 1, m.end()
            while depth and i < len(text):
                depth += {'{': 1, '}': -1}.get(text[i], 0)
                i += 1
            out[(str(path.relative_to(root)), m.group(1))] = (text.count('\n', 0, m.start()) + 1, m.group(2),
                                                             text[m.end() - 1:i], text.count('\n', 0, m.end() - 1) + 1)
    return out


def resolve(funcs, byname, file, name):
    if (file, name) in funcs: return (file, name)
    c = byname.get(name, [])
    return c[0] if c else None


def args_of(body, start):
    depth, i, cur, out = 1, start, '', []
    while depth and i < len(body):
        ch = body[i]
        depth += {'(': 1, ')': -1}.get(ch, 0)
        if depth == 1 and ch == ',': out.append(cur.strip()); cur = ''
        elif depth: cur += ch
        i += 1
    return out + [cur.strip()]


def chain(funcs, byname, key):
    """shortest call chain from `key` to a function containing a target; also the indirect calls met on the way"""
    seen, q, indirect, found = {key}, deque([(key, [key[1]])]), [], None
    while q:
        k, path = q.popleft()
        line, _, body, first = funcs[k]
        m = TARGET.search(body)
        if m and not found:
            found = path + [m.group(0).rstrip('( ').lstrip('->.') + f' at {k[0]}:{first + body.count(chr(10), 0, m.start())}']
        for im in INDIRECT.finditer(body):
            indirect.append(f'{im.group(1) or im.group(2)} at {k[0]}:{first + body.count(chr(10), 0, im.start())}')
        for bm in BLOCK.finditer(body):
            indirect.append(f'[blocks] {bm.group(1)} at {k[0]}:{first + body.count(chr(10), 0, bm.start())} via {">".join(path)}')
        for n in re.findall(r'\b([A-Za-z_]\w*)\b', body):  # calls and function names passed as values
            t = resolve(funcs, byname, k[0], n)
            if t and t not in seen:
                seen.add(t); q.append((t, path + [t[1]]))
    return found, indirect


def main(root):
    funcs = functions(root)
    byname = {}
    for k in funcs: byname.setdefault(k[1], []).append(k)
    wrappers = {n: None for n in SCANS + PRIVATE}  # name -> private?
    for n in PRIVATE: wrappers[n] = True
    for n in SCANS: wrappers[n] = False
    sites, changed, done = [], True, set()
    while changed:  # a function that forwards its own callback parameter is a scan API too
        changed = False
        for (file, name), (line, header, body, first) in funcs.items():
            for m in re.finditer(r'\b(\w+)\s*\(', body):
                api = m.group(1)
                if api not in wrappers or api == name: continue
                at = first + body.count('\n', 0, m.start())
                if (file, at, api) in done: continue
                a = args_of(body, m.end())
                cbs = [x.lstrip('&') for x in a if resolve(funcs, byname, file, x.lstrip('&'))]
                forwarded = [x for x in a if re.search(r'\(\s*\*\s*%s\s*\)' % re.escape(x), header)] if not cbs else []
                done.add((file, at, api)); changed = True
                if forwarded:
                    if name not in wrappers: wrappers[name] = wrappers[api]
                    sites.append((file, at, name, api, f'(forwards {forwarded[0]})'))
                else:
                    for cb in cbs or ['?' + ','.join(a)[:60]]:
                        sites.append((file, at, name, api, cb))
    rows = []
    for file, at, name, api, cb in sorted(sites):
        t = resolve(funcs, byname, file, cb)
        if cb.startswith('(forwards'): rows.append((file, at, name, api, cb, 'wrapper', []))
        elif not t: rows.append((file, at, name, api, cb, 'unresolved', []))
        else:
            path, ind = chain(funcs, byname, t)
            rows.append((file, at, name, api, cb, ' > '.join(path) if path else '-', ind))
    return rows, wrappers


if __name__ == '__main__':
    argv = [a for a in sys.argv[1:] if not a.startswith('--')]
    rows, wrappers = main(argv[0] if argv else '.')
    reach = [r for r in rows if r[5] not in ('-', 'wrapper', 'unresolved')]
    if '--selftest' in sys.argv:
        with tempfile.TemporaryDirectory() as d:
            Path(d, 'src').mkdir()
            Path(d, 'src', 'a.c').write_text(
                'static int ask(int (*coord)(void)) {\n    return coord();\n}\n'
                'static int cb(void *u) {\n    return ask(u);\n}\n'
                'static int f(void *kv) {\n    return efs_kv_scan_prefix(kv, "p", 1, cb, kv);\n}\n')
            planted = [r[5] for r in main(d)[0] if r[4] == 'cb']
        assert planted and 'coord at src/a.c:2' in planted[0], planted
        assert not reach, reach
        print('selftest ok'); sys.exit(0)
    print(f'{len(rows)} scan call sites; {len(reach)} with a static path to a coordinator or Raft wait; '
          f'wrappers: {", ".join(sorted(n for n in wrappers if n not in SCANS + PRIVATE))}')
    for file, at, name, api, cb, path, ind in rows:
        private = wrappers.get(api)
        print(f'{file}:{at}\t{name}\t{api}\t{cb}\t{"private" if private else "live"}\t{path}'
              + (f'\tby hand: {"; ".join(sorted(set(ind)))}' if ind else ''))
