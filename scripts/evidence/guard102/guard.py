#!/usr/bin/env python3
"""1.0.2 slowness guard: the same small-file cells on two built trees, servers and client both from the arm's tree.
Needs EFS_STORE_ROOT, TMPDIR, EFS_MOUNT_ROOT (fcstor). Deletes nothing.

  guard.py series BASE_TREE HEAD_TREE LOGDIR     six valid pairs, TCP and (EFS_RDMA_DEV set) the fsync cells over RDMA
  guard.py run TREE [SCALE]                      one arm (EFS_TRANSPORT tcp or rdma); SCALE shrinks the counts
  GUARD_SCALE=0.05 GUARD_PAIRS=1 guard.py series ...   a dry run of the driver
  guard.py verdict LOGDIR                        the verdict again, from the logs
  guard.py selftest
"""
import hashlib, json, os, re, statistics, subprocess, sys, tempfile, time
from pathlib import Path

PAIRS, MAX_ROUNDS = 6, 10
# a dry run of the driver shrinks both; such a run is no figure and says so
SCALE, WANT = float(os.environ.get('GUARD_SCALE', 1)), int(os.environ.get('GUARD_PAIRS', PAIRS))
QUOTA, AGE, KB4, MiB = '20G', 60, 4096, 1 << 20
OTHERS_MB = 5    # other EFS processes on the host writing more than this during a run drop the pair
# cell: (operation, processes, count per process). All timings are seconds; head/base <= 1.03 is "not slower".
CELLS = [('create1', 'create', 1, 10000), ('create16', 'create', 16, 625), ('stat', 'stat', 1, 10000),
         ('rename', 'rename', 1, 10000), ('unlink', 'unlink', 1, 10000), ('small1', 'small', 1, 4000),
         ('small16', 'small', 16, 1000), ('pwrite', 'pwrite', 1, 5000), ('trunc', 'trunc', 1, 4000)]
FSYNC = ('small1', 'small16', 'pwrite')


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
    elif op == 'unlink':
        for p in names:
            os.unlink(str(p) + 'r')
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
    cells = [c for c in CELLS if transport == 'tcp' or c[0] in FSYNC]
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
        b = None
        for cell, op, procs, count in cells:
            n = max(1, int(count * scale))
            # create1's names are what stat, rename and unlink work on; every other cell has its own directory
            d = a.path / ('create1' if op in ('stat', 'rename', 'unlink') else cell)
            d.mkdir(exist_ok=True)
            if op in ('pwrite', 'trunc'):
                with open(d / 'f', 'wb') as f:
                    f.write(b'x' * MiB)
                    os.fsync(f.fileno())
            if op == 'stat':
                b = k.Mount(c, 1, 'r', env=env)
                d = b.path / 'create1'
            sec = timed(op, d, procs, n)
            out['cells'][cell] = sec
            print(f'CELL {cell} {sec:.3f} s ({procs} x {n})', flush=True)
        end = c.leader_placement(1)
        want = {0: c.node_id(1), 2: c.node_id(1)}
        print(f'leaders at end {end}', flush=True)
        if start != want or end != want:
            out['bad'].append(f'leaders {start} -> {end}, wanted {want}')
        for m in [a, b] if b else [a]:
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


def judge(pairs):
    """pairs: [(base_seconds, head_seconds)] of the valid pairs. (verdict, median head/base, ratios)"""
    ratios = [h / b for b, h in pairs]
    if len(ratios) < WANT:
        return 'NOTRUN', None, ratios
    med = statistics.median(ratios)
    if med > 1.03:
        return 'SLOWER', med, ratios
    gain = statistics.median(1 / r for r in ratios) >= 1.03 and sum(r < 1 for r in ratios) >= 5
    return 'GAIN' if gain else 'NOT SLOWER', med, ratios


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
    return pairs[:WANT]


def verdict(logs):
    logs, slower = Path(logs), False
    for transport in ('tcp', 'rdma'):
        pairs = valid_pairs(logs, transport)
        if not list(logs.glob(f'{transport}-*.log')):
            continue
        for cell, *_ in CELLS:
            if transport == 'rdma' and cell not in FSYNC:
                continue
            got = [(x[cell], y[cell]) for x, y in pairs]
            v, med, ratios = judge(got)
            slower |= v != 'NOT SLOWER' and v != 'GAIN'
            base, head = (statistics.median(p[i] for p in got) if got else 0 for i in (0, 1))
            print(f'{transport} {cell}: {v} median head/base {med and f"{med:.3f}"}; base {base:.2f} s, head '
                  f'{head:.2f} s (medians); ratios {" ".join(f"{r:.3f}" for r in ratios)}')
    return slower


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
    dev = os.environ.get('EFS_RDMA_DEV')
    for r in range(1, MAX_ROUNDS + 1):
        todo = [t for t in (['tcp', 'rdma'] if dev else ['tcp']) if len(valid_pairs(logs, t)) < WANT]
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
    print('DRY RUN, no figures' if (SCALE, WANT) != (1, PAIRS) else 'SERIES', 'SLOWER-OR-NOTRUN' if verdict(logs) else 'NOT SLOWER', flush=True)


def written():
    """MB written to the drive under EFS_STORE_ROOT since boot (all writers, ours included)."""
    st = os.stat(os.environ['EFS_STORE_ROOT'])
    f = Path(f'/sys/dev/block/{os.major(st.st_dev)}:{os.minor(st.st_dev)}/stat')
    return int(f.read_text().split()[6]) * 512 / 1e6


def selftest():
    assert judge([(1.0, 1.02)] * 6)[0] == 'NOT SLOWER'
    assert judge([(1.0, 1.04)] * 6)[0] == 'SLOWER'
    assert judge([(1.0, 1.04)] * 3 + [(1.0, 1.0)] * 3)[0] == 'NOT SLOWER'    # median 1.02
    assert judge([(1.0, 0.9)] * 5 + [(1.0, 1.1)])[0] == 'GAIN'
    assert judge([(1.0, 0.9)] * 4 + [(1.0, 1.01)] * 2)[0] == 'NOT SLOWER'    # 4 of 6 is no gain
    assert judge([(1.0, 1.0)] * 5)[0] == 'NOTRUN'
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
