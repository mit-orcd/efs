#!/usr/bin/env python3
"""A member stopped by force in the `reclaim` or `usage-flush` stop phase: what does the next start show?

  run.py patch <copy of a tree>    three measurement edits, then `make tests/faults/efsd` and copy it over efsd
  run.py run <tree> <out> <cell> <victims> <runs>    cell orderly | reclaim | usage-flush; victims "2" or "2,3"
  run.py report <out> ...

One run, on a fresh three-member cluster: write kept and doomed files; make the victims' reclaim deleters stop after
100 deletions (a marker file); overwrite half of the kept files and unlink the doomed ones, so the victims' journals
hold records not carried out; SIGTERM the victims (parked in the cell's phase: exit 3 at the 50 s deadline); look at
their stores; remove the marker, start them, and sample statvfs(), `efs-mgmt status`, `gc-status` and the fragment
files until the victims match member 1; then read the kept files with one non-victim member down.
EFS_EVIDENCE_PORTS=lo-hi required; stores are deleted with EFS_RUN_RM. Linux, FUSE.
"""
import errno, hashlib, json, os, re, struct, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'two-restart'))
import cases as cs
import window as w

KEEP, DOOMED, SMALL = 100, 600, 200
SIZE, SMALL_SIZE = 1 << 20, 4 << 10
HOLD_AFTER, QUOTA = 100, '8G'
KINDS = {0: 'inode', 1: 'segment', 2: 'superseded'}

EDITS = (
    ('src/server/reclaim.c', 'static void *deleter_main(void *arg)\n',
     '/* measurement build: no more work for a deleter while $EFS_FACTS_HOLD exists, after $EFS_FACTS_HOLD_AFTER */\n'
     'static int facts_hold(void)\n{\n'
     '    const char *f = getenv("EFS_FACTS_HOLD"), *n = getenv("EFS_FACTS_HOLD_AFTER");\n'
     '    return f && rj.deleted >= strtoull(n ? n : "0", NULL, 10) && !access(f, F_OK);\n}\n'
     'static void *deleter_main(void *arg)\n'),
    ('src/server/reclaim.c', '        if (!n || rj.hold) {\n',
     '        if (!n || rj.hold || facts_hold()) {\n'),
    ('src/server/reclaim.c', '    pthread_join(rj.bg, NULL);\n',
     '    server_shutdown_fault_park("reclaim"); /* measurement build */\n    pthread_join(rj.bg, NULL);\n'),
    ('src/server/efsd.c', '    server_usage_flush_dirty(s);\n',
     '    server_shutdown_fault_park("usage-flush"); /* measurement build */\n    server_usage_flush_dirty(s);\n'),
)


def patch(tree):
    for name, old, new in EDITS:
        p = tree / name
        s = p.read_text()
        assert s.count(old) == 1, 'not the expected line in %s: %r' % (name, old)
        p.write_text(s.replace(old, new))


def journal(data):
    """Record kinds in one journal segment: 64-byte header, 128-byte records, kind in byte 4."""
    out = {}
    for at in range(64, len(data) - 127, 128):
        if data[at:at + 4] != bytes(4):
            kind = KINDS.get(data[at + 4], str(data[at + 4]))
            out[kind] = out.get(kind, 0) + 1
    return out


def look(c, i):
    """One member's store, from the file system."""
    store = c.dir / ('n%d' % i)
    kinds = {}
    for f in (store / 'meta/gc-journal').glob('*.seg'):
        for k, n in journal(f.read_bytes()).items():
            kinds[k] = kinds.get(k, 0) + n
    usage = store / 'meta/usage.bin'
    raw = usage.read_bytes() if usage.exists() else b''
    segs = store / 'data/segments'
    return {'fragments': K.fragments(store), 'segment_files': sum(len(f) for _, _, f in os.walk(segs)),
            'journal': kinds, 'usage_bin': struct.unpack('<Q', raw[8:16])[0] if len(raw) >= 16 else None,
            'meta_tmp': sorted(str(p.relative_to(store)) for p in (store / 'meta').rglob('*.tmp*'))[:20]}


def parse_gc(text):
    got = dict(re.findall(r'\b(reclaim_state|journal_records|reclaim_pending_bytes|reclaim_credited_bytes|'
                          r'reclaim_accepted|reclaim_deleted|reclaim_retired|data_usage_bytes)=(\S+)', text))
    return {k: v if k == 'reclaim_state' else int(v) for k, v in got.items()}


def parse_status(text):
    used = {int(n): int(u) for n, u in
            re.findall(r'node (\d+): [^\n]*\n\s+bytes: used=(\d+)', text)}
    m = re.search(r'Usable bytes: used=(\d+) free=(\d+) capacity=(\d+)', text)
    return {'used': used, 'usable': [int(x) for x in m.groups()] if m else None}


def sample(c, mnt, up, base):
    s = {'t': round(time.monotonic() - base, 2), 'gc': {}, 'fragments': {}}
    for i in up:
        rc, text = K.mgmt(c.env, 'gc-status', c.ep(i))
        s['gc'][i] = parse_gc(text) if rc == 0 else {'rc': rc}
    for i in (1, 2, 3):
        s['fragments'][i] = K.fragments(c.dir / ('n%d' % i))
    rc, text = K.mgmt(c.env, 'status', c.ep(up[0]))
    s['status'] = parse_status(text) if rc == 0 else {'rc': rc}
    v = os.statvfs(mnt)
    s['statvfs'] = {'blocks': v.f_blocks, 'bfree': v.f_bfree, 'bavail': v.f_bavail, 'frsize': v.f_frsize}
    d = w.degraded(K, c) if 1 in up else None
    s['degraded'] = d[0] if d else None
    return s


def drained(s):
    return all(g.get('journal_records') == 0 and g.get('reclaim_pending_bytes') == 0 for g in s['gc'].values())


def until(what, deadline, fn):
    end = time.monotonic() + deadline
    while True:
        got = fn()
        if got is not None:
            return got
        assert time.monotonic() < end, 'not seen within %d s: %s' % (deadline, what)
        time.sleep(1)


def write(path, data, flags=os.O_CREAT | os.O_EXCL):
    fd = os.open(path, os.O_WRONLY | flags, 0o644)
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]
    os.fsync(fd)
    os.close(fd)


def content(seed, name, version=0):
    return K.payload('%s %s %d' % (seed, name, version), SMALL_SIZE if name[0] == 's' else SIZE)


def read_all(mnt, expect):
    """{name: what is wrong} for the kept files; empty when every size and byte is right."""
    bad = {}
    for name, digest in expect.items():
        try:
            data = (mnt / name).read_bytes()
            size = (mnt / name).stat().st_size
            if size != len(content('x', name)) or hashlib.sha256(data).hexdigest() != digest:
                bad[name] = 'size %d, %d bytes read, digest differs or size wrong' % (size, len(data))
        except OSError as e:
            bad[name] = errno.errorcode.get(e.errno, str(e.errno))
    return bad


def one(c, mnt, cell, victims, res):
    seed = res['seed']
    keep = ['k%04d' % n for n in range(KEEP)] + ['s-keep%04d' % n for n in range(SMALL // 4)]
    doomed = ['d%04d' % n for n in range(DOOMED)] + ['s-dead%04d' % n for n in range(SMALL)]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda n: write(mnt / n, content(seed, n)), keep + doomed))
    expect = {n: hashlib.sha256(content(seed, n)).hexdigest() for n in keep}
    base = time.monotonic()
    members = [1, 2, 3]
    quiet = []

    def settled():
        s = sample(c, mnt, members, base)
        quiet.append((drained(s), s['fragments']))
        return s if len(quiet) > 4 and all(q == (True, s['fragments']) for q in quiet[-5:]) else None
    res['written'] = until('a quiet cluster after the writes', 240, settled)
    for v in victims:
        (c.dir / ('hold-%d' % v)).touch()
    over = keep[:KEEP // 2]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda n: write(mnt / n, content(seed, n, 1), 0), over))
        list(pool.map(lambda n: os.unlink(mnt / n), doomed))
    expect.update({n: hashlib.sha256(content(seed, n, 1)).hexdigest() for n in over})
    seen = []

    def pending():
        s = sample(c, mnt, members, base)
        seen.append([s['gc'][v].get('journal_records', 0) for v in victims] + [s['fragments'][1]])
        return s if len(seen) > 9 and all(x == seen[-1] for x in seen[-10:]) and min(seen[-1][:-1]) > 0 else None
    res['before_stop'] = until('records pending on every victim, nothing moving for 10 s', 240, pending)
    res['stops'] = [cs.shut(c, v) for v in victims]
    for s in res['stops']:
        line = ' '.join(s['said'])
        if cell == 'orderly':
            assert s['rc'] == 0, 'the control stop did not end 0: %r' % s
        else:
            assert s['rc'] == 3 and ('phase=%s ' % cell) in line, 'not forced in %s: %r' % (cell, s)
    res['stopped'] = {v: look(c, v) for v in victims}
    if cell == 'usage-flush':  # is the file read at all? a value no start could report by chance
        for v in victims:
            p = c.dir / ('n%d' % v) / 'meta/usage.bin'
            p.write_bytes(p.read_bytes()[:8] + struct.pack('<Q', 1 << 50))
        res['scribbled'] = 1 << 50
    for v in victims:
        (c.dir / ('hold-%d' % v)).unlink()
    time.sleep(10)  # the length of the outage
    for v in victims:
        c.start(v, join=1, quota=QUOTA, extra_env={'EFS_FACTS_HOLD': str(c.dir / ('hold-%d' % v))})
    cs.all_answer(K, c)
    t0 = time.monotonic()
    res['after'] = []

    def converged():
        s = sample(c, mnt, members, t0)
        res['after'].append(s)
        same = len(set(s['fragments'].values())) == 1
        return s if same and drained(s) else None
    try:
        until('journals empty and the same fragment count on all three', 180, converged)
        res['converged_s'] = res['after'][-1]['t']
    except AssertionError as e:
        res['converged_s'], res['not_converged'] = None, str(e)
    time.sleep(7)  # statvfs() answers from a member reply up to 5 s old
    res['final'] = sample(c, mnt, members, t0)
    res['starts'] = {}
    for v in victims:
        text = w.last_start(c, v)
        res['starts'][v] = {
            'replayed': re.findall(r'reclaim: journal epoch=\S+ segments=(\d+) records=(\d+) replayed', text),
            'verification_failed': 'journal verification FAILED' in text,
            'recovery': 'recovery: started after an unclean stop' in text,
            'inventory': re.findall(r'storage-inventory: .*used=(\d+)', text)}
    res['stores'] = {v: look(c, v) for v in (1, 2, 3)}
    res['doomed_present'] = [n for n in doomed if os.path.lexists(mnt / n)][:10]
    res['read_all_up'] = read_all(mnt, expect)
    down = 3 if 3 not in victims else 1
    res['read_down'] = {'member_down': down}
    res['read_down']['stop'] = cs.shut(c, down)
    other = K.Mount(c, victims[0], 'mntr%d' % res['n'])
    try:
        res['read_down']['bad'] = read_all(other.path, expect)
        res['read_down']['files'] = len(expect)
    finally:
        other.close()
    c.start(down, join=None if down == 1 else 1, quota=QUOTA)


def line(cell, victims, res):
    if res['verdict'] != 'RUN':
        return '%s %s run %d NOTRUN %s' % (cell, victims, res['n'], res.get('error', '')[:300])
    b, f = res['before_stop'], res['final']
    out = ['%s victims=%s run %d' % (cell, victims, res['n']),
           'exit %s' % [s['rc'] for s in res['stops']],
           'pending records %s' % [b['gc'][v]['journal_records'] for v in b['gc'] if int(v) in victims],
           'replayed %s' % [s['replayed'] for s in res['starts'].values()],
           'recovery %d' % sum(s['recovery'] for s in res['starts'].values()),
           'journal failed %d' % sum(s['verification_failed'] for s in res['starts'].values()),
           'converged %s s' % res['converged_s'],
           'fragments %s' % list(f['fragments'].values()),
           'used %s' % list(f['status']['used'].values()),
           'doomed present %d' % len(res['doomed_present']),
           'bad reads %d all up, %d of %d with member %d down' % (
               len(res['read_all_up']), len(res['read_down']['bad']), res['read_down']['files'],
               res['read_down']['member_down'])]
    return '; '.join(out)


def run(tree, out, cell, victims, runs):
    assert cell in ('orderly', 'reclaim', 'usage-flush') and victims and 1 not in victims
    result = {'cell': cell, 'victims': victims, 'runs': []}
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_FACTS_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    for n in range(1, runs + 1):
        res = {'n': n, 'verdict': 'NOTRUN', 'seed': os.urandom(8).hex()}
        result['runs'].append(res)
        work, c = w.cluster(K, tree, env, QUOTA)
        try:
            # the victims run the whole first life with the marker's name and, in a forced cell, the park
            for v in victims:
                cs.shut(c, v)
                extra = {'EFS_FACTS_HOLD': str(c.dir / ('hold-%d' % v)), 'EFS_FACTS_HOLD_AFTER': str(HOLD_AFTER)}
                if cell != 'orderly':
                    extra['EFS_FAULT_SHUTDOWN_PARK'] = cell
                c.start(v, join=1, quota=QUOTA, extra_env=extra)
            cs.all_answer(K, c)
            c.wait_voters((1, 2, 3), w.VOTERS)
            mount = K.Mount(c, 1, 'mnta')
            one(c, mount.path, cell, victims, res)
            res['verdict'] = 'RUN'
        except Exception as e:
            res['error'] = repr(e)[-3000:]
        finally:
            w.finish(c, work, out)
        (out / 'result.json').write_text(json.dumps(result, indent=1))
        print(line(cell, victims, res), flush=True)
    print('DONE', sum(x['verdict'] == 'RUN' for x in result['runs']), 'of', runs, 'runs completed', flush=True)


def selftest():
    seg = bytes(64) + b'RRE2' + bytes([2]) + bytes(123) + b'RRE2' + bytes(124) + bytes(128)
    assert journal(seg) == {'superseded': 1, 'inode': 1}, journal(seg)
    assert parse_gc('reclaim_state=ok journal_records=7 x=1') == {'reclaim_state': 'ok', 'journal_records': 7}
    got = parse_status('  node 2: a:1  up  used=1 B\n      bytes: used=5 quota=9\nUsable bytes: used=1 free=2 capacity=3')
    assert got == {'used': {2: 5}, 'usable': [1, 2, 3]}, got


def main():
    global K
    selftest()
    mode, args = sys.argv[1], sys.argv[2:]
    if mode == 'patch':
        return patch(Path(args[0]).resolve())
    if mode == 'report':
        for a in args:
            got = json.loads((Path(a) / 'result.json').read_text())
            for res in got['runs']:
                print(line(got['cell'], got['victims'], res))
        return
    assert mode == 'run' and 'EFS_EVIDENCE_PORTS' in os.environ
    tree, out = Path(args[0]).resolve(), Path(args[1]).resolve()
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons as K
    K.EFSD = tree / 'efsd'  # must be the fault-hook build of a patched copy, copied over efsd
    assert K.fuse_ok(), 'FUSE unavailable'
    out.mkdir(parents=True)
    run(tree, out, args[2], [int(x) for x in args[3].split(',')], int(args[4]))


K = None

if __name__ == '__main__':
    main()
