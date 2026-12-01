#!/usr/bin/env python3
"""k96-windows.py SAMPLES...: per captured K96 window: phase seconds, the members' bytes against md0's, CPU busy,
and where the members' threads in disk wait were (system call and file class, average threads per sample)."""
import collections, json, re, sys
CALL = {0: 'read', 1: 'write', 17: 'pread', 18: 'pwrite', 20: 'writev', 74: 'fsync', 75: 'fdatasync', 277: 'sync_file_range',
        306: 'syncfs', 296: 'pwritev', 2: 'open', 257: 'openat', 82: 'rename', 264: 'renameat', 316: 'renameat2',
        87: 'unlink', 263: 'unlinkat', 83: 'mkdir', 258: 'mkdirat', 285: 'fallocate', 77: 'ftruncate'}


def cls(path):
    m = re.search(r'/n\d/(.*)$', path)
    if not m:
        return 'other'
    p = m.group(1)
    for key in ('data/exports', 'mdraft/log', 'mdraft/kv', 'meta/put-stream', 'meta/put-session', 'meta', 'mdraft'):
        if p.startswith(key):
            return key
    return p.split('/')[0]


for f in sys.argv[1:]:
    L = [json.loads(l) for l in open(f)]
    S = [l for l in L if 'p' in l]
    t0 = S[0]['t']
    w = [s['t'] - t0 for s in S if any(d['kind'] == 'writer' for d in s['p'].values())]
    if not w:
        print(f, 'no writers'); continue
    a, b = w[0], w[-1]
    W = [s for s in S if a <= s['t'] - t0 <= b]
    x, y = W[0]['sys'], W[-1]['sys']
    dt = W[-1]['t'] - W[0]['t']
    mb = 0
    first, last = {}, {}
    for s in W:
        for p, d in s['p'].items():
            if d['kind'] == 'member':
                first.setdefault(p, d); last[p] = d
    wb = sum(last[p]['write_bytes'] - first[p]['write_bytes'] for p in first) / 1e6
    cpu = sum(last[p]['run_ns'] - first[p]['run_ns'] for p in first) / 1e9
    d = [j - i for i, j in zip(x['disk']['md0'], y['disk']['md0'])]
    c = [j - i for i, j in zip(x['cpu_ticks'], y['cpu_ticks'])]
    print('%s: total %.1f s, before writers %.2f, writers %.2f, after %.2f' % (
        f.rsplit('/', 1)[-1], S[-1]['t'] - t0, a, b - a, S[-1]['t'] - t0 - b))
    print('  writers: members wrote %.0f MB (%.0f MB/s), md0 %.0f MB (%.0f MB/s), md0 busy %.0f%%, host cpu %.0f%%, '
          'members cpu %.1f s, load %s' % (wb, wb / dt, d[6] / 2048 * 1.048576, d[6] / 2048 * 1.048576 / dt,
          d[9] / dt / 10, 100 * (1 - (c[3] + c[4]) / sum(c[:8])), cpu, y['load'][0]))
    wait = collections.Counter()
    for s in W:
        for dd in s['p'].values():
            if dd['kind'] == 'member':
                for t in dd['busy']:
                    if t[2] == 'D':
                        wait[(CALL.get(t[4], str(t[4])), cls(t[5])) if len(t) > 4 else ('?', t[3])] += 1
    print('  member threads in disk wait: %.1f average' % (sum(wait.values()) / len(W)))
    for k, n in wait.most_common(8):
        print('    %5.2f  %s %s' % ((n / len(W),) + k))
