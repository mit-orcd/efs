#!/usr/bin/env python3
"""k96-sample.py [MINUTES]: read-only sampler for the K96 test's window inside a gate that someone else runs.

Reads /proc only, writes nothing on the host, starts nothing but itself; every sample goes to stdout as one JSON line.
Run it over ssh as the user who owns the gate: `ssh HOST /usr/bin/python3 - < k96-sample.py > samples.jsonl`.
While no K96 process exists it looks once a second; while one does it samples every 0.1 s: the system (pressure,
load, dirty memory, disk counters) and, per member and writer process, CPU time, run-queue wait, bytes written, and
for every thread that is not idle its name, state and kernel wait channel (in disk wait also the system call and
its file). It ends 3 s after the window, when the
gate it saw has gone, or after MINUTES (default 12)."""
import json, os, sys, time

LIMIT = time.time() + 60 * float(sys.argv[1] if len(sys.argv) > 1 else 12)
ME = os.getuid()
HZ = os.sysconf('SC_CLK_TCK')


def read(p):
    try:
        with open(p, 'rb') as f:
            return f.read().decode('utf-8', 'replace')
    except OSError:
        return ''


def procs():
    k96, gate = {}, False
    for p in os.listdir('/proc'):
        if not p.isdigit():
            continue
        try:
            if os.stat('/proc/' + p).st_uid != ME:
                continue
        except OSError:
            continue
        a = read('/proc/%s/cmdline' % p).replace('\0', ' ').strip()
        if 'make_test_summary' in a:
            gate = True
        if 'test_k96_status_slots_live' in a and 'python' in a:
            k96[p] = ('test', a[-200:])
        elif 'efs-k96-' in a and 'efsd' in a:
            k96[p] = ('member', a[:300])
        elif 'efs-bench' in a and '--size 8M --io-size 64K' in a:
            k96[p] = ('writer', a[-120:])
    return k96, gate


def system():
    d = {'load': read('/proc/loadavg').split()[:4]}
    for r in ('cpu', 'io', 'memory'):
        for line in read('/proc/pressure/' + r).splitlines():
            w = line.split()
            d['psi_%s_%s_us' % (r, w[0])] = int(w[-1].split('=')[1])
    m = dict(l.split(':') for l in read('/proc/meminfo').splitlines())
    d['dirty_kb'] = int(m['Dirty'].split()[0])
    d['writeback_kb'] = int(m['Writeback'].split()[0])
    d['disk'] = {w[2]: [int(x) for x in w[3:]] for w in (l.split() for l in read('/proc/diskstats').splitlines())
                 if w[2] == 'md0' or (w[2].startswith(('sd', 'nvme')) and not w[2][-1:].isdigit())
                 or (w[2].startswith('nvme') and 'p' not in w[2])}
    cpu = read('/proc/stat').split('\n', 1)[0].split()[1:]
    d['cpu_ticks'] = [int(x) for x in cpu]
    return d


def blocked_on(base, t):
    """[syscall number, file behind its first argument] of a thread in disk wait (same user, ptrace_scope 0)."""
    w = read('%s/task/%s/syscall' % (base, t)).split()
    if len(w) < 2 or not w[0].isdigit():
        return []
    try:
        path = os.readlink('%s/fd/%d' % (base, int(w[1], 16)))
    except (OSError, ValueError):
        path = ''
    return [int(w[0]), path]


def one(p):
    base = '/proc/' + p
    io = dict(l.split(': ') for l in read(base + '/io').splitlines() if ': ' in l)
    d = {'write_bytes': int(io.get('write_bytes', 0)), 'syscw': int(io.get('syscw', 0)), 'run_ns': 0, 'wait_ns': 0,
         'threads': 0, 'busy': []}
    try:
        tids = os.listdir(base + '/task')
    except OSError:
        return None
    for t in tids:
        s = read('%s/task/%s/stat' % (base, t))
        if not s:
            continue
        d['threads'] += 1
        sched = read('%s/task/%s/schedstat' % (base, t)).split()
        if sched:
            d['run_ns'] += int(sched[0])
            d['wait_ns'] += int(sched[1])
        state = s.rsplit(') ', 1)[1][0]
        wchan = read('%s/task/%s/wchan' % (base, t))
        # idle shapes: sleeping on a futex, a poll, a timer or the network
        if state in 'RD' or not any(x in wchan for x in ('futex', 'poll', 'nanosleep', 'recv', 'accept', 'wait_woken')):
            d['busy'].append([t, read('%s/task/%s/comm' % (base, t)).strip(), state, wchan] +
                             (blocked_on(base, t) if state == 'D' else []))
    return d


seen = None
print(json.dumps({'start': time.time(), 'ncpu': os.cpu_count(), 'hz': HZ, 'host': os.uname()[1]}), flush=True)
nogate = 0
had_gate = False
known = {}
rescan = 0.0
while time.time() < LIMIT:
    now = time.time()
    if now >= rescan:
        k96, gate = procs()
        for p, (kind, a) in k96.items():
            if p not in known:
                print(json.dumps({'t': now, 'new': p, 'kind': kind, 'cmd': a}), flush=True)
        known = k96
        rescan = now + (0.5 if k96 else 1.0)
        nogate = 0 if gate else nogate + 1
        had_gate = had_gate or gate
    if known:
        seen = now
        sample = {'t': now, 'sys': system(), 'p': {}}
        for p, (kind, _) in known.items():
            d = one(p)
            if d:
                d['kind'] = kind
                sample['p'][p] = d
        print(json.dumps(sample), flush=True)
        time.sleep(0.1)  # measurement tool only: the sampling period
    else:
        if seen and now - seen > 3:
            break
        if had_gate and nogate >= 20:
            break
        if int(now) % 30 == 0:
            print(json.dumps({'t': now, 'idle': True, 'sys': system()}), flush=True)
        time.sleep(1)  # measurement tool only
print(json.dumps({'end': time.time(), 'saw_window': seen is not None, 'gate_left': nogate < 20}), flush=True)
