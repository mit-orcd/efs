#!/usr/bin/env python3
"""1.0.2 slowness guard: the same small-file cells on two built trees, servers and client both from the arm's tree.
Needs EFS_STORE_ROOT, TMPDIR, EFS_MOUNT_ROOT (fcstor). Deletes nothing.

  guard.py series BASE_TREE HEAD_TREE LOGDIR     ten valid pairs of the lengthened cells and six of the others over
                                                 TCP, six of the fsync cells over RDMA (EFS_RDMA_DEV set); more in
                                                 steps of ten, to 40, while a cell is not decided
  GUARD_CELLS=long guard.py series ...           the lengthened cells alone; A/A: the same tree twice
  guard.py run TREE [SCALE]                      one arm (EFS_TRANSPORT tcp or rdma); SCALE shrinks the counts
  GUARD_SCALE=0.05 GUARD_PAIRS=1 guard.py series ...   a dry run of the driver
  guard.py verdict LOGDIR                        the verdict again, from the logs
  guard.py selftest
"""
import hashlib, json, math, os, re, statistics, subprocess, sys, tempfile, time
from pathlib import Path

PAIRS, LONG_PAIRS = 6, 10
# a cell not decided gets further pairs, STEP at a time to CAP; MAX_ROUNDS leaves room for dropped pairs
STEP, CAP, MAX_ROUNDS = 10, 40, 48
# a dry run of the driver shrinks counts and pairs; such a run is no figure and says so
SCALE, DRY_PAIRS = float(os.environ.get('GUARD_SCALE', 1)), int(os.environ.get('GUARD_PAIRS', 0))
ONLY_LONG = os.environ.get('GUARD_CELLS') == 'long'     # the lengthened cells alone, over TCP
QUOTA, AGE, KB4, MiB = '20G', 60, 4096, 1 << 20
OTHERS_MB = 5    # other EFS processes on the host writing more than this during a run drop the pair
# cell: (operation, processes, count per process, passes). A cell's figure is the seconds of its passes added up;
# judge() says what head/base means against the bar of 1.03. Each pass has a fresh set of names (stat: a fresh mount); stat, rename and unlink
# work on create1's sets.
CELLS = [('create1', 'create', 1, 10000, 4), ('create16', 'create', 16, 625, 3), ('stat', 'stat', 1, 10000, 8),
         ('rename', 'rename', 1, 10000, 2), ('unlink', 'unlink', 1, 10000, 4), ('small1', 'small', 1, 8000, 1),
         ('small16', 'small', 16, 1200, 1), ('pwrite', 'pwrite', 1, 5000, 1), ('trunc', 'trunc', 1, 4000, 1)]
FSYNC = ('small1', 'small16', 'pwrite')
LONG = ('create1', 'create16', 'stat', 'rename', 'unlink', 'small1', 'small16')   # ten pairs over TCP
RENAMED, SETS = 2, 4    # rename takes create1's first RENAMED sets; unlink takes all SETS


def cells_of(transport):
    return [c for c in CELLS if (transport == 'tcp' or c[0] in FSYNC) and (c[0] in LONG or not ONLY_LONG)]


def want(transport, cell):
    return DRY_PAIRS or (LONG_PAIRS if transport == 'tcp' and cell in LONG else PAIRS)


def worker(op, d, k, n):
    d = Path(d)
    names = [d / f'e{k}-{i}' for i in range(n)]
    data = b'z' * KB4
    fd = os.open(d / 'f', os.O_WRONLY) if op in ('pwrite', 'trunc') else None
    print('ready', flush=True)
    assert sys.stdin.readline() == 'go\n'
    t0 = time.monotonic()
    if op == 'create':
        for p in names:
            os.close(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
    elif op == 'stat':
        for p in names:
            os.stat(p)
    elif op == 'rename':
        for p in names:
            os.rename(p, str(p) + 'r')
    elif op in ('unlink', 'unlinkr'):
        for p in names:
            os.unlink(str(p) + 'r' if op == 'unlinkr' else p)
    elif op == 'small':
        for p in names:
            f = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            assert os.write(f, data) == KB4
            os.fsync(f)
            os.close(f)
    elif op == 'pwrite':
        for i in range(n):
            assert os.pwrite(fd, data, (i % (MiB // KB4)) * KB4) == KB4
            os.fsync(fd)
    elif op == 'trunc':
        for _ in range(n):
            os.ftruncate(fd, MiB // 2)
            os.ftruncate(fd, MiB)
    print(f'done {t0} {time.monotonic()}', flush=True)


def timed(op, d, procs, n):
    ps = [subprocess.Popen([sys.executable, __file__, 'worker', op, str(d), str(k), str(n)], text=True,
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, close_fds=False) for k in range(procs)]
    try:
        for p in ps:
            assert p.stdout.readline() == 'ready\n', f'{op}: a worker did not start'
        for p in ps:
            p.stdin.write('go\n')
            p.stdin.flush()
        ts = []
        for p in ps:
            out = p.communicate(timeout=900)[0].split()
            assert p.returncode == 0 and out[:1] == ['done'], f'{op}: worker exit {p.returncode} {out}'
            ts.append((float(out[1]), float(out[2])))
    finally:
        for p in ps:
            if p.poll() is None:
                p.kill()
    return max(t[1] for t in ts) - min(t[0] for t in ts)


def transport_ok(text, transport, dev):
    if transport == 'tcp':
        return 'transport tcp (EFS_TRANSPORT=tcp)' in text
    return bool(re.search(rf'transport rdma: rdma on {re.escape(dev)} ', text))


def run(tree, scale=SCALE):
    tree = Path(tree).resolve()
    os.chdir(tree)
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons as k
    k.EFSD = k.root / 'efsd'      # the product daemon, not tests/faults/efsd
    assert k.root == tree
    transport, dev = os.environ.get('EFS_TRANSPORT') or 'tcp', os.environ.get('EFS_RDMA_DEV', '')
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    c = k.Cluster(Path(tempfile.mkdtemp(prefix='g-', dir=os.environ.get('TMPDIR'))), 'c', [1, 2, 3], env)
    out = {'tree': tree.name, 'transport': transport, 'cells': {}, 'bad': []}
    try:
        born = time.monotonic()
        c.start(1, quota=QUOTA)
        c.start(2, join=1, quota=QUOTA)
        c.start(3, join=1, quota=QUOTA)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        k.place_leaders(c, 1)
        a = k.Mount(c, 1, 'a', env=env)
        for name, p in (('efsd', c.procs[1]), ('efs-fuse', a.p)):
            exe = Path(os.readlink(f'/proc/{p.pid}/exe'))
            print(f'binary {name} {exe} sha256 {hashlib.sha256(exe.read_bytes()).hexdigest()[:16]}', flush=True)
        time.sleep(max(0, AGE - (time.monotonic() - born)))
        start = c.leader_placement(1)
        print(f'cluster age {time.monotonic() - born:.0f} s, leaders {start}', flush=True)
        mounts = [a]
        for cell, op, procs, count, passes in cells_of(transport):
            n, sec = max(1, int(count * scale)), 0
            for s in range(passes):
                how = op
                if op in ('create', 'small', 'pwrite', 'trunc'):
                    d = a.path / f'{cell}-{s}'
                    d.mkdir()
                elif op == 'stat':
                    mounts.append(k.Mount(c, 1, f'r{s}', env=env))     # no cache of an earlier pass answers
                    d = mounts[-1].path / f'create1-{s % SETS}'
                else:
                    d = a.path / f'create1-{s}'
                    how = 'unlinkr' if op == 'unlink' and s < RENAMED else op
                if op in ('pwrite', 'trunc'):
                    with open(d / 'f', 'wb') as f:
                        f.write(b'x' * MiB)
                        os.fsync(f.fileno())
                sec += timed(how, d, procs, n)
            out['cells'][cell] = sec
            print(f'CELL {cell} {sec:.3f} s ({passes} x {procs} x {n})', flush=True)
        end = c.leader_placement(1)
        want = {0: c.node_id(1), 2: c.node_id(1)}
        print(f'leaders at end {end}', flush=True)
        if start != want or end != want:
            out['bad'].append(f'leaders {start} -> {end}, wanted {want}')
        for m in mounts:
            if not transport_ok(m.text(), transport, dev):
                out['bad'].append(f'mount {m.path.name}: no {transport} transport line')
        for i in (1, 2, 3):
            if not transport_ok(c.log(i), transport, dev):
                out['bad'].append(f'member {i}: no {transport} transport line')
        for line in sorted(set(re.findall(r'^.*(?:transport |RDMA transport up).*$', a.text(), re.M)))[:4]:
            print(f'mount said: {line}', flush=True)
    finally:
        c.stop_all()
    print('RESULT ' + json.dumps(out), flush=True)


def interval(ratios):
    """(low, high): the order statistics that hold the median with at least 95 %; None below six ratios."""
    x, n, k = sorted(ratios), len(ratios), 0
    while 2 * sum(math.comb(n, i) for i in range(k + 1)) <= 0.05 * 2 ** n:
        k += 1
    return (x[k - 1], x[n - k]) if k else None


def judge(pairs, need=PAIRS):
    """pairs: [(base_seconds, head_seconds)] of the valid pairs. (verdict, median head/base, ratios)
    Passes when the upper end of the median's interval is at most 1.03, fails when the lower end is above it."""
    ratios = [h / b for b, h in pairs]
    if len(ratios) < need:
        return 'NOTRUN', None, ratios
    med, ends = statistics.median(ratios), interval(ratios)
    if ends and ends[0] > 1.03:
        return 'SLOWER', med, ratios
    if not ends or ends[1] > 1.03:
        return 'NOT DECIDED', med, ratios
    gain = statistics.median(1 / r for r in ratios) >= 1.03 and sum(r < 1 for r in ratios) >= len(ratios) * 5 / 6
    return 'GAIN' if gain else 'NOT SLOWER', med, ratios


def steps(first):
    return [DRY_PAIRS] if DRY_PAIRS else [*range(first, CAP, STEP), CAP]


def settle(pairs, first):
    """judge() at the first step that decides; the pairs are looked at only at the steps."""
    got = judge(pairs[:first], first)
    for n in steps(first)[1:]:
        if got[0] != 'NOT DECIDED' or len(pairs) < n:
            break
        got = judge(pairs[:n], n)
    return got


def cell_pairs(pairs, cell):
    return [(x[cell], y[cell]) for x, y in pairs]


def unsettled(logs, transport):
    """Does a cell of this transport still want a pair?"""
    pairs = valid_pairs(logs, transport)
    for cell, *_ in cells_of(transport):
        first = want(transport, cell)
        v = settle(cell_pairs(pairs, cell), first)[0]
        if v == 'NOTRUN' or v == 'NOT DECIDED' and len(pairs) < steps(first)[-1]:
            return True
    return False


def result(log):
    if not log.exists():
        return None
    m = re.findall(r'^RESULT (.*)$', log.read_text(errors='replace'), re.M)
    return json.loads(m[-1]) if m else None


def valid_pairs(logs, transport):
    pairs = []
    for r in range(1, MAX_ROUNDS + 1):
        x, y = (result(logs / f'{transport}-{r}-{arm}.log') for arm in ('base', 'head'))
        if x and y and not x['bad'] and not y['bad']:
            pairs.append((x['cells'], y['cells']))
    return pairs


def verdict(logs):
    logs, failed = Path(logs), False
    for transport in ('tcp', 'rdma'):
        pairs = valid_pairs(logs, transport)
        if not list(logs.glob(f'{transport}-*.log')):
            continue
        for cell, *_ in cells_of(transport):
            v, med, ratios = settle(cell_pairs(pairs, cell), want(transport, cell))
            got = cell_pairs(pairs, cell)[:len(ratios)]
            failed |= v != 'NOT SLOWER' and v != 'GAIN'
            ends = interval(ratios) if med else None
            base, head = (statistics.median(p[i] for p in got) if got else 0 for i in (0, 1))
            print(f'{transport} {cell}: {v} median head/base {med and f"{med:.3f}"}, 95 % '
                  f'{ends and f"{ends[0]:.3f} to {ends[1]:.3f}"}, {len(ratios)} pairs; base {base:.2f} s, head '
                  f'{head:.2f} s (medians); ratios {" ".join(f"{r:.3f}" for r in ratios)}')
    return failed


def others(mine):
    """{pid: (CPU s, MB written)} of EFS processes that are not this series' (a live cluster on the host)."""
    got = {}
    for p in Path('/proc').glob('[0-9]*'):
        try:
            cmd = (p / 'cmdline').read_bytes().replace(b'\0', b' ').decode(errors='replace')
            if mine in cmd or not re.search(r'efsd|efs-fuse|orcd-mini', cmd):
                continue
            stat = (p / 'stat').read_text().rsplit(')', 1)[1].split()
            cpu = (int(stat[11]) + int(stat[12])) / os.sysconf('SC_CLK_TCK')
        except OSError:
            continue
        try:
            mb = int(re.search(r'^write_bytes: (\d+)', (p / 'io').read_text(), re.M)[1]) / 1e6
        except OSError:
            mb = float('nan')      # another user's process: printed as nan, judged by the drive's idle read
        got[p.name] = (cpu, mb)
    return got


def series(base, head, logs):
    logs = Path(logs)
    logs.mkdir(parents=True, exist_ok=True)
    dev = None if ONLY_LONG else os.environ.get('EFS_RDMA_DEV')
    for r in range(1, MAX_ROUNDS + 1):
        todo = [t for t in (['tcp', 'rdma'] if dev else ['tcp']) if unsettled(logs, t)]
        if not todo:
            break
        for transport in todo:
            for arm in ('base', 'head') if r % 2 else ('head', 'base'):
                log = logs / f'{transport}-{r}-{arm}.log'
                assert not log.exists(), f'{log}: a new series needs a new log directory'
                mine = str(Path(base).resolve().parent)
                before, wrote, t0 = others(mine), written(), time.monotonic()
                with open(log, 'w') as f:
                    try:
                        rc = subprocess.run([sys.executable, __file__, 'run', base if arm == 'base' else head],
                                            env=dict(os.environ, EFS_TRANSPORT=transport), stdout=f,
                                            stderr=subprocess.STDOUT, timeout=1800, close_fds=False).returncode
                    except subprocess.TimeoutExpired:
                        rc = 'timeout'
                after = others(mine)
                cpu, mb = (sum(after[p][i] - before.get(p, (0, 0))[i] for p in after) for i in (0, 1))
                got = result(log)
                if got and mb > OTHERS_MB:
                    got['bad'].append(f'other EFS processes wrote {mb:.0f} MB')
                    with open(log, 'a') as f:
                        print('RESULT ' + json.dumps(got), file=f)
                print(f'round {r} {transport} {arm}: rc={rc} {time.monotonic() - t0:.0f} s, drive wrote '
                      f'{written() - wrote:.0f} MB, load {os.getloadavg()[0]:.1f}, '
                      f'others: {len(after)} processes, {cpu:.1f} CPU s, {mb:.1f} MB, '
                      f'{"no RESULT" if not got else got["bad"] or "valid"}', flush=True)
    print('DRY RUN, no figures' if SCALE != 1 or DRY_PAIRS else 'SERIES', 'NOT PASSED' if verdict(logs) else 'NOT SLOWER', flush=True)


def written():
    """MB written to the drive under EFS_STORE_ROOT since boot (all writers, ours included)."""
    st = os.stat(os.environ['EFS_STORE_ROOT'])
    f = Path(f'/sys/dev/block/{os.major(st.st_dev)}:{os.minor(st.st_dev)}/stat')
    return int(f.read_text().split()[6]) * 512 / 1e6


def selftest():
    assert interval(range(1, 11)) == (2, 9) and interval(range(1, 41)) == (14, 27) and interval(range(5)) is None
    assert judge([(1.0, 1.02)] * 6)[0] == 'NOT SLOWER'
    assert judge([(1.0, 1.04)] * 6)[0] == 'SLOWER'
    assert judge([(1.0, 0.9)] * 6)[0] == 'GAIN'
    assert judge([(1.0, 0.9)] * 5 + [(1.0, 1.1)])[0] == 'NOT DECIDED'    # six pairs: one over the bar is enough
    assert judge([(1.0, 1.0)] * 5)[0] == 'NOTRUN'
    assert judge([(1.0, 1.0)] * 9, 10)[0] == 'NOTRUN'
    assert judge([(1.0, 1.0)] * 9 + [(1.0, 1.5)], 10)[0] == 'NOT SLOWER'
    open10 = [(1.0, 1.0)] * 8 + [(1.0, 1.5)] * 2
    assert judge(open10, 10)[0] == 'NOT DECIDED'
    if not DRY_PAIRS:
        assert steps(10) == [10, 20, 30, 40] and steps(6) == [6, 16, 26, 36, 40]
        assert len(settle(open10 + [(1.0, 1.0)] * 9, 10)[2]) == 10           # 19 pairs: no look between steps
        assert settle(open10 + [(1.0, 1.0)] * 10, 10)[0] == 'NOT SLOWER'
    assert (want('tcp', 'stat'), want('tcp', 'trunc'), want('rdma', 'small1')) == (10, 6, 6) or DRY_PAIRS
    assert transport_ok('efsd: transport rdma: rdma on mlx5_2 (TCP carries setup)', 'rdma', 'mlx5_2')
    assert not transport_ok('efsd: transport auto: tcp (no usable RDMA device)', 'rdma', 'mlx5_2')
    with tempfile.TemporaryDirectory() as d:
        for r in range(1, 8):
            for arm in ('base', 'head'):
                bad = ['leaders moved'] if (r, arm) == (2, 'head') else []
                (Path(d) / f'tcp-{r}-{arm}.log').write_text('RESULT ' + json.dumps({'cells': {'x': r}, 'bad': bad}))
        got = valid_pairs(Path(d), 'tcp')
        assert [x['x'] for x, _ in got] == [1, 3, 4, 5, 6, 7], got               # the unplaced pair is not counted
    print('selftest: PASS')


if __name__ == '__main__':
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == 'worker':
        worker(args[0], args[1], int(args[2]), int(args[3]))
    elif cmd == 'run':
        run(args[0], *map(float, args[1:]))
    elif cmd == 'series':
        series(*args)
    elif cmd == 'verdict':
        sys.exit(1 if verdict(args[0]) else 0)
    else:
        selftest()
