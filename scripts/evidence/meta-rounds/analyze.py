#!/usr/bin/env python3
"""Metadata round counter: analysis. usage: analyze.py TREE OUT [SERIES...]
Reads OUT/mr/*.log and OUT/meta.json (run.py). SERIES are names in the `op begin` marks: same, xgroup, sgroup
(direct), rename_same, rename_xgroup, ... (mount). For each: the FUSE requests and client RPCs per operation, the
member steps on the reply path as one sequence table (the most frequent sequence), what runs after the reply, and how
much of the wall time the listed steps cover. `analyze.py TREE OUT conc` summarises the concurrency runs."""
import collections, json, re, statistics, sys
from pathlib import Path

tree, out = Path(sys.argv[1]), Path(sys.argv[2])
want = sys.argv[3:]
meta = json.loads((out / 'meta.json').read_text())
port_member = {int(p): int(i) for i, p in meta['ports'].items()}
pid_member = {int(p): int(i) for i, p in meta['pids'].items()}
leads = collections.defaultdict(list)
for g, m in meta['leaders'].items():
    leads[int(m)].append('G' + g)


def mname(i):
    return 'M%d%s' % (i, ('(leads %s)' % '+'.join(sorted(leads[i]))) if leads[i] else '')


def names(prefix, files):
    t = ''.join((tree / f).read_text() for f in files)
    return {int(v, 0): k for k, v in re.findall(r'\b' + prefix + r'(\w+)\s*=\s*(0x[0-9a-fA-F]+|\d+)', t)} | \
        {int(v, 0): k for k, v in re.findall(r'#define\s+' + prefix + r'(\w+)\s+(0x[0-9a-fA-F]+|\d+)u?\b', t)}


MSG = {k: v for k, v in names('EFS_MSG_', ['include/efs/protocol.h']).items()}
CMD = names('EFS_MD_CMD_', [str(p.relative_to(tree)) for p in (tree / 'include/efs').glob('*.h')])


def cmd(c, sub, count=1):
    n = CMD.get(c, 'cmd%d' % c)
    if n == 'TXN_BATCH':
        return 'TXN_BATCH[%s x%d]' % (CMD.get(sub, sub), count)
    return n


class E:
    __slots__ = ('t', 'tid', 'who', 'kind', 'f', 'text')

    def __init__(self, t, tid, who, text):
        self.t, self.tid, self.who, self.text = t, tid, who, text
        self.kind = text.split(' ', 1)[0]
        self.f = dict(re.findall(r'(\w+)=(\S+)', text))

    def start(self):
        return self.t - int(self.f.get('us', 0)) * 1000


members, clients, driver = collections.defaultdict(list), [], []
for p in (out / 'mr').glob('*.log'):
    prog, pid = p.name.split('.')[0], int(p.name.split('.')[1])
    for line in p.read_text(errors='replace').splitlines():
        a = line.split(' ', 2)
        if len(a) < 3 or not a[0].isdigit():
            continue
        e = E(int(a[0]), int(a[1]), prog, a[2])
        if prog == 'efsd' and pid in pid_member:
            members[(pid_member[pid], e.tid)].append(e)
        elif prog == 'driver' or e.text.startswith('op '):
            driver.append(e)
            if prog != 'driver':
                continue
        else:
            e.who = '%s.%d' % (prog, pid)
            clients.append(e)

# member handler spans: `rx type=T` to the same thread's `send type=T+1`
handlers = []  # (t0, t1, member, type, [events inside], the caller's port)
other = []  # (member, event): steps outside any request (background threads)
for (m, tid), ev in members.items():
    ev.sort(key=lambda e: e.t)
    cur = None
    for e in ev:
        if e.kind == 'rx':
            cur = [e.t, None, m, int(e.f['type']), [], None]
        elif cur and e.kind == 'send' and int(e.f['type']) == cur[3] + 1:
            cur[1], cur[5] = e.t, e.f['peer']
            handlers.append(cur)
            cur = None
        elif cur:
            cur[4].append(e)
        else:
            other.append((m, e))
handlers.sort(key=lambda h: h[0])

# client RPC spans: `send type=T` to the same thread's `recv type=T+1`
rpcs = []  # (t0, t1, client, tid, type, member, the client's port)
open_rpc = {}
fuse = []  # (t0, t1, opcode)
fuse_open = {}
for e in sorted(clients, key=lambda e: e.t):
    if e.kind == 'send':
        open_rpc[(e.who, e.tid)] = e
    elif e.kind == 'recv':
        s = open_rpc.pop((e.who, e.tid), None)
        if s and int(e.f['type']) == int(s.f['type']) + 1:
            rpcs.append((s.t, e.t, e.who, e.tid, int(s.f['type']), port_member.get(int(s.f['peer']), 0), s.f['mine']))
    elif e.kind == 'fuse':
        r = re.search(r'unique: (\d+), opcode: (\w+)', e.text)
        if r:
            fuse_open[(e.who, r.group(1))] = (e.t, r.group(2))
            continue
        r = re.search(r'unique: (\d+), (success|error)', e.text)
        if r and (e.who, r.group(1)) in fuse_open:
            t0, opname = fuse_open.pop((e.who, r.group(1)))
            fuse.append((t0, e.t, opname))
rpcs.sort()
fuse.sort()
for key, (t0, opname) in fuse_open.items():  # FORGET has no reply
    fuse.append((t0, t0, opname))
fuse.sort()

ops = collections.defaultdict(list)  # series -> [(begin, end, warm, fields)]
begun = {}
for e in sorted(driver, key=lambda e: e.t):
    a = e.text.split()
    if a[:2] == ['op', 'begin']:
        begun[a[2]] = e
    elif a[:2] == ['op', 'end'] and a[2] in begun:
        b = begun.pop(a[2])
        ops[a[2]].append((b.t, e.t, b.f.get('warm') == '1', b.f))


def within(rows, t0, t1, key=lambda r: r[0]):
    import bisect
    keys = within.cache.get(id(rows))
    if keys is None:
        keys = within.cache[id(rows)] = [key(r) for r in rows]
    return rows[bisect.bisect_left(keys, t0):bisect.bisect_right(keys, t1)]


within.cache = {}
STEPS = ('ri', 'prop', 'wait', 'fwd', 'fsync')


def label(e):
    f = e.f
    if e.kind == 'ri':
        how = ('heartbeat round' if f['role'] == 'leader' else 'asks leader' if f['remote_sent'] != '0'
               else 'shares a request')
        if f['role'] == 'leader' and f['slept'] == '0':
            how = 'covered on first look'
        return 'ReadIndex G%s as %s: %s [%s]' % (f['group'], f['role'], how, f.get('site', '-').split(':')[0])
    if e.kind == 'prop':
        return 'propose G%s %s%s' % (f['group'], cmd(int(f['cmd']), int(f['sub']), int(f['count'])),
                                    ' (forwarded to leader)' if f['forwarded'] == '1' else ' (local append)')
    if e.kind == 'wait':
        return 'wait for apply G%s%s' % (f['group'], '' if f['own'] == '1' else ' (read floor)')
    if e.kind == 'fwd':
        return 'forward to leader G%s: %s' % (f['group'], 'ReadIndex' if f['cmd'] == '0' else
                                              re.sub(r' x\d+\]', ']', cmd(int(f['cmd']), int(f['sub']))))
    if e.kind == 'fsync':
        return 'log fsync for the PREPARE cohort (%s entries)' % f['entries']
    return e.text


class Out:
    """A request this handler thread sent to another member: `send type=T` to its `recv type=T+1`."""
    kind = 'out'

    def __init__(self, s, r):
        self.t0, self.t, self.type = s.t, r.t, int(s.f['type'])
        self.member, self.port = port_member.get(int(s.f['peer']), 0), s.f['mine']
        self.f = {'us': str((r.t - s.t) // 1000)}

    def start(self):
        return self.t0


def outbound(h):
    res, sent = [], None
    for e in h[4]:
        if e.kind == 'send':
            sent = e
        elif e.kind == 'recv' and sent and int(e.f['type']) == int(sent.f['type']) + 1:
            res.append(Out(sent, e))
            sent = None
    return res


def remote(o):
    for r in within(handlers, o.t0, o.t):
        if r[2] == o.member and r[3] == o.type and r[5] == o.port and r[1] <= o.t:
            return r


def tree_steps(h):
    """The handler's steps as (depth, event), nested ones under the step that contains them."""
    ev = sorted([e for e in h[4] if e.kind in STEPS] + outbound(h), key=lambda e: (e.start(), -e.t))
    stack, res = [], []
    for e in ev:
        while stack and e.start() >= stack[-1].t:
            stack.pop()
        res.append((len(stack), e))
        stack.append(e)
    return res


def expand(h, depth, sig, times, counts, spans):
    """Append the handler's steps, following requests to other members into their handlers. spans: the intervals
    some listed step accounts for."""
    for d, s in tree_steps(h):
        if s.kind == 'out':
            text = 'request to %s: %s%s' % (mname(s.member), MSG.get(s.type, s.type),
                                            ' (whole operation forwarded)' if s.type not in (95,) else '')
        else:
            text = label(s)
        sig.append((depth + d, text))
        times.append(int(s.f['us']))
        counts[text] += 1
        r = remote(s) if s.kind == 'out' else None
        if r:
            sig.append((depth + d + 1, '%s handler' % mname(r[2])))
            times.append((r[1] - r[0]) // 1000)
            expand(r, depth + d + 2, sig, times, counts, spans if d == 0 and s.type != 95 else [])
        if d == 0 and not (r and s.type != 95):
            spans.append((s.start(), s.t))
    for e in h[4]:
        if e.kind in ('lockwait', 'inode-rc', 'verdict'):
            counts[e.kind + ' ' + ' '.join('%s=%s' % kv for kv in e.f.items() if kv[0] in ('rc', 'fn'))] += 1


def covered(spans, t0, t1):
    total, end = 0, t0
    for a, b in sorted(spans):
        a, b = max(a, end), min(b, t1)
        if b > a:
            total += b - a
            end = b
    return total


def med(v):
    return statistics.median(v) if v else 0


def series(name):
    rows = [o for o in ops[name] if not o[2]]
    if not rows:
        return
    print('\n## %s (%d operations after warm-up)' % (name, len(rows)))
    wall = [(e - b) / 1e6 for b, e, _, _ in rows]
    print('wall ms: p50 %.3f, mean %.3f, p95 %.3f' % (med(wall), statistics.mean(wall), sorted(wall)[len(wall) * 95 // 100]))
    cg = collections.Counter(f.get('cg') for _, _, _, f in rows)
    print('moved inode group (cg): %s' % dict(cg))
    fcount, rcount, sigs, after, counts = (collections.Counter(), collections.Counter(), collections.defaultdict(list),
                                           collections.Counter(), collections.Counter())
    sum_wall = sum_rpc = sum_handler = sum_steps = sum_fuse = 0
    for b, e, _, _ in rows:
        sum_wall += e - b
        for t0, t1, opname in within(fuse, b, e):
            fcount[opname] += 1
        mine = [r for r in within(rpcs, b, e) if r[1] <= e + 200000]
        sum_rpc += covered([(r[0], r[1]) for r in mine], b, e)
        sum_fuse += covered([(t0, t1) for t0, t1, _ in within(fuse, b, e)], b, e)
        used, hspans, sspans, sig, times = set(), [], [], [], []
        busy_until = 0
        for t0, t1, who, tid, typ, m, port in mine:
            req = 'client -> %s %s' % (mname(m), MSG.get(typ, typ))
            rcount[req] += 1
            sig.append((0, req + (' (parallel: sent before the previous reply)' if t0 < busy_until else '')))
            busy_until = max(busy_until, t1)
            times.append((t1 - t0) / 1e3)
            for h in within(handlers, t0, t1):
                if h[2] == m and h[3] == typ and h[5] == port and h[1] <= t1 and id(h) not in used:
                    used.add(id(h))
                    hspans.append((h[0], h[1]))
                    sig.append((1, '%s handler' % mname(m)))
                    times.append((h[1] - h[0]) / 1e3)
                    expand(h, 2, sig, times, counts, sspans)
                    break
        sum_handler += covered(hspans, b, e)
        sum_steps += covered(sspans, b, e)
        sigs[tuple(sig)].append(times)
        # after the reply: proposals anywhere until 15 ms after the call returned
        for (m, tid), ev in members.items():
            for s in within(ev, e, e + 15_000_000, key=lambda x: x.t):
                if s.kind == 'prop' and s.start() >= e:
                    after['%s %s' % (mname(m), label(s))] += 1
    n = len(rows)
    if fcount:
        print('\nFUSE requests per operation: ' + ', '.join('%s %.2f' % (k, v / n) for k, v in fcount.most_common()))
    print('\nclient RPCs per operation:')
    for k, v in rcount.most_common():
        print('  %.2f  %s' % (v / n, k))
    print('\nmember steps per operation (all handlers the operation waited for):')
    for k, v in counts.most_common():
        if v / n >= 0.02:
            print('  %.2f  %s' % (v / n, k))
    ranked = sorted(sigs.items(), key=lambda kv: -len(kv[1]))
    sig, samples = ranked[0]
    print('\nsequence table: the most frequent order, %d of %d operations (%d distinct orders)' % (len(samples), n, len(ranked)))
    print('| # | step (indent: inside the step above) | median us |\n|---|---|---|')
    for i, (d, text) in enumerate(sig):
        print('| %d | %s%s | %d |' % (i + 1, '· ' * d, text, med([s[i] for s in samples])))
    print('\nstarted after the call returned (proposals per operation):')
    for k, v in after.most_common(8):
        if v / n >= 0.02:
            print('  %.2f  %s' % (v / n, k))
    w = sum_wall
    if sum_fuse:
        print('\nin the mount: inside FUSE requests %.0f%% (of the wall time; FUSE time outside any RPC %.0f%%), '
              'kernel and system call outside FUSE requests %.0f%%' % (100 * sum_fuse / w, 100 * (sum_fuse - sum_rpc) / w,
                                                                      100 * (w - sum_fuse) / w))
    print('\ncoverage of wall time: in client RPCs %.0f%% (member handlers %.0f%%, of which listed steps %.0f%%); '
          'outside any RPC %.0f%%; RPC transport and queueing %.0f%%; handler time in no listed step %.0f%%' % (
              100 * sum_rpc / w, 100 * sum_handler / w, 100 * sum_steps / w, 100 * (w - sum_rpc) / w,
              100 * (sum_rpc - sum_handler) / w, 100 * (sum_handler - sum_steps) / w))


RENAME = 87


def conc():
    marks = [e for e in driver if e.text.startswith('conc ')]
    for m_ in marks:
        a = m_.text.split()
        op, workers, t0, t1 = a[1], int(m_.f['workers']), int(m_.f['start']), int(m_.f['end'])
        received = [h for h in within(handlers, t0, t1) if h[3] == RENAME]
        hs = [h for h in received if not any(o.type == RENAME for o in outbound(h))]
        done = [h for h in hs if not any(e.kind == 'inode-rc' for e in h[4])]
        n = 400 * workers
        wall = (t1 - t0) / 1e9
        print('\n## %s workers=%d: %d renames in %.2f s = %.0f/s%s' % (op, workers, n, wall, n / wall,
              ' (some worker started late)' if m_.f['late'] == '1' else ''))
        print('rename handlers per rename: %.3f run it (%.3f without an error code), %.3f only forward it' % (
              len(hs) / n, len(done) / n, (len(received) - len(hs)) / n))
        for mem in sorted({h[2] for h in hs}):
            mh = [h for h in hs if h[2] == mem]
            marks_ = sorted([(h[0], 1) for h in mh] + [(h[1], -1) for h in mh])
            cur = peak = 0
            for _, d in marks_:
                cur += d
                peak = max(peak, cur)
            d = [(h[1] - h[0]) / 1e6 for h in mh]
            print('%s: %d rename handlers, in flight: mean %.2f, peak %d; handler ms p50 %.2f mean %.2f' % (
                mname(mem), len(mh), sum(d) / 1e3 / wall, peak, med(d), statistics.mean(d)))
        tot = collections.defaultdict(float)
        cnt = collections.Counter()
        for h in hs:
            for depth, s in tree_steps(h):
                if depth == 0 and s.kind != 'out':
                    k = re.sub(r' \[.*|: (heartbeat round|covered on first look|asks leader|shares a request)', '', label(s))
                    k = re.sub(r' x\d+\]', ']', k)
                    tot[k] += int(s.f['us']) / 1e3
                    cnt[k] += 1
        print('top-level steps in the handler, per rename: count, mean ms')
        for k, v in sorted(tot.items(), key=lambda kv: -kv[1]):
            print('  %.2f  %6.2f  %s' % (cnt[k] / n, v / n, k))
        c = collections.Counter()
        lock = collections.defaultdict(float)
        for (mem, tid), ev in members.items():
            for s in within(ev, t0, t1, key=lambda x: x.t):
                if s.kind == 'lockwait':
                    lock[(mem, s.f['fn'], s.f['m'])] += int(s.f['us']) / 1e3
                    c['lockwait'] += 1
                elif s.kind in ('inode-rc', 'verdict'):
                    c[s.kind + ' rc=' + s.f['rc']] += 1
                elif s.kind == 'ri-round':
                    c['ReadIndex heartbeat rounds started'] += 1
                elif s.kind == 'ri':
                    c['ReadIndex calls'] += 1
        c['client retry pauses'] = sum(1 for e in within(sorted_clients, t0, t1, key=lambda x: x.t) if e.kind == 'client-pause')
        print('per rename: ' + ', '.join('%s %.3f' % (k, v / n) for k, v in sorted(c.items())))
        print('mutex waits of 20 us or more, ms per rename (all member threads): total %.3f' % (sum(lock.values()) / n))
        for (mem, fn, mx), v in sorted(lock.items(), key=lambda kv: -kv[1])[:5]:
            print('  %.3f  M%d %s %s' % (v / n, mem, fn, mx))
        parts = collections.defaultdict(list)
        for h in hs:
            for o in outbound(h):
                r = remote(o)
                if r:
                    inner = 'ReadIndex' if any(e.kind == 'ri' for e in r[4]) and not any(e.kind == 'prop' for e in r[4]) else 'proposal'
                    parts[inner].append(((r[0] - o.t0) / 1e6, (r[1] - r[0]) / 1e6, (o.t - r[1]) / 1e6))
        for k, v in sorted(parts.items()):
            print('requests to the other leader (%s): %.2f per rename; mean ms before it starts there %.3f, there %.3f, reply back %.3f' % (
                k, len(v) / n, *(statistics.mean(x[i] for x in v) for i in range(3))))
        # time from the client's send to the member starting the handler
        mine = [r for r in within(rpcs, t0, t1) if r[4] == RENAME]
        gaps, used = [], set()
        for r in mine:
            for h in within(received, r[0], r[1]):
                if h[2] == r[5] and h[5] == r[6] and h[1] <= r[1] and id(h) not in used:
                    used.add(id(h))
                    gaps.append(((h[0] - r[0]) / 1e6, (r[1] - h[1]) / 1e6, (r[1] - r[0]) / 1e6))
                    break
        if gaps:
            print('client rename RPC ms p50 %.2f; send to handler start p50 %.3f; reply send to client recv p50 %.3f' % (
                med([g[2] for g in gaps]), med([g[0] for g in gaps]), med([g[1] for g in gaps])))


sorted_clients = sorted(clients, key=lambda e: e.t)
print('placement %s, leaders %s (group: member)' % (meta['placement'], meta['leaders']))
for s in want or [k for k in ops]:
    if s == 'conc':
        conc()
    else:
        series(s)
