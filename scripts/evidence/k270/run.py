#!/usr/bin/env python3
"""K270/K266: client read CPU and byte ledger on a private three-member 2+1 cluster.

usage: run.py TREE WORK CASE[,CASE...] [--perf]
TREE: a built tree (stock, or one probe.py edited before the build). WORK: a new
directory on local disk; it is created and left for the caller to remove.
Server transport: EFS_TRANSPORT (set it); mount-only settings: MOUNT_<NAME>=V
becomes <NAME>=V in the reading mounts. FILE_MIB (default 1024) per file.
K270_FUSE_B=/path/efs-fuse: alternate the reading mounts between TREE's (A) and that one (B).
Cases: a1 a8 b d4k d512 d1m d4m dun drand c verify. c stops member 3, so name it last.
One JSON line per measurement: CPU from /proc/PID/stat of the mount process,
counter deltas (probe tree only), wall seconds of the reader.
"""
import hashlib, json, os, subprocess, sys, time
from pathlib import Path

tree, work, cases = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3].split(',')
PERF = '--perf' in sys.argv
sys.path.insert(0, str(tree / 'tests'))
sys.path.insert(0, str(Path(__file__).parent))
import k33_daemons                       # noqa: E402
from probe import NAMES                  # noqa: E402

k33_daemons.EFSD = tree / 'efsd'
MIB = 1 << 20
FILE_MIB = int(os.environ.get('FILE_MIB', '1024'))
HZ = os.sysconf('SC_CLK_TCK')
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'MOUNT_', 'K270_'))}
mount_env = dict(env, **{k[6:]: v for k, v in os.environ.items() if k.startswith('MOUNT_')})


def cpu(pid):
    f = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
    return int(f[11]) / HZ, int(f[12]) / HZ


def counters(path):
    data = path.read_bytes() if path.exists() else b''
    return [int.from_bytes(data[i * 8:i * 8 + 8], 'little') for i in range(len(NAMES))]


def dd(path, *args):
    return ['dd', f'if={path}', 'of=/dev/null', 'status=none', *args]


def run(cmds):
    ps = [subprocess.Popen(c) for c in cmds]
    # No timeout here: wait(timeout) polls in steps of up to 50 ms. The caller bounds the run.
    assert all(p.wait() == 0 for p in ps), cmds


RAND = r'''
import os, random, sys
fd = os.open(sys.argv[1], os.O_RDONLY)
os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_RANDOM)
size, r = os.fstat(fd).st_size, random.Random(270)
for _ in range(16384):
    off = r.randrange(0, size - 1000)
    assert len(os.pread(fd, 1000, off)) == 1000
'''

n_mount = 0


def mount():
    global n_mount
    n_mount += 1
    cpath = work / f'counters{n_mount}'
    other = os.environ.get('K270_FUSE_B')   # paired runs: even mounts use TREE, odd ones this efs-fuse
    build = 'B' if other and n_mount % 2 else 'A'
    k33_daemons.FUSE = Path(other) if build == 'B' else tree / 'efs-fuse'
    m = k33_daemons.Mount(c, 1, f'm{n_mount}', env=dict(mount_env, K270_COUNTERS=str(cpath)))
    m.counters, m.build = cpath, build
    return m


def measure(m, label, cmds, bytes_read):
    perf = None
    if PERF:
        data = work / f'{label}.perf'
        perf = subprocess.Popen(['perf', 'record', '-q', '-F', '997', '--call-graph', 'dwarf,16384',
                                 '-p', str(m.p.pid), '-o', str(data)])
        time.sleep(0.5)   # perf attaches before the reader starts
    load = os.getloadavg()[0]
    k0, (u0, s0), t0 = counters(m.counters), cpu(m.p.pid), time.monotonic()
    run(cmds)
    t1, (u1, s1), k1 = time.monotonic(), cpu(m.p.pid), counters(m.counters)
    if perf:
        perf.send_signal(2)
        perf.wait()
    gib = bytes_read / (1 << 30)
    print(json.dumps({'case': label, 'build': m.build, 'bytes': bytes_read, 'wall_s': round(t1 - t0, 3),
                      'user_s': round(u1 - u0, 2), 'sys_s': round(s1 - s0, 2),
                      'user_s_per_gib': round((u1 - u0) / gib, 3), 'sys_s_per_gib': round((s1 - s0) / gib, 3),
                      'load1': load, 'counters': {n: b - a for n, a, b in zip(NAMES, k0, k1) if b != a}}),
          flush=True)


work.mkdir()
c = k33_daemons.Cluster(work, 'c', [1, 2, 3], env)
try:
    c.start(1, quota='60G')
    for i in (2, 3):
        c.start(i, join=1, quota='60G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=60)
    seed = work / 'seed'
    with open(seed, 'wb') as f:
        for _ in range(FILE_MIB):
            f.write(os.urandom(MIB))
    w = mount()
    nfiles = 8 if 'a8' in cases else 4
    for i in range(nfiles):
        run([['dd', f'if={seed}', f'of={w.path}/f{i}', 'bs=1M', 'status=none', 'conv=fsync']])
    w.close()
    size = FILE_MIB * MIB
    for case in cases:
        m = mount()
        f = [str(m.path / f'f{i}') for i in range(nfiles)]
        if case == 'a1':
            measure(m, case, [dd(f[0], 'bs=1M')], size)
        elif case == 'a8':
            measure(m, case, [dd(p, 'bs=1M') for p in f], size * nfiles)
        elif case == 'b':
            # 64 MiB stays in the decoded cache; a 256 MiB span was refetched whole on every pass.
            span = min(64, FILE_MIB)
            run([dd(f[1], 'bs=1M', f'count={span}')])
            measure(m, case, [['sh', '-c', f'i=0; while [ $i -lt 32 ]; do dd if={f[1]} of=/dev/null bs=1M '
                                           f'count={span} status=none || exit 1; i=$((i+1)); done']], 32 * span * MIB)
        elif case == 'd512':
            measure(m, case, [dd(f[0], 'bs=512k', 'iflag=direct')], size)
        elif case == 'd4k':
            n = min(64, FILE_MIB) * 256
            measure(m, case, [dd(f[2], 'bs=4k', f'count={n}', 'iflag=direct')], n * 4096)
        elif case == 'dun':
            n = min(512, FILE_MIB - 1)
            measure(m, case, [dd(f[2], 'bs=1M', f'count={n}', 'skip=4096', 'iflag=direct,skip_bytes')], n * MIB)
        elif case == 'drand':
            measure(m, case, [[sys.executable, '-c', RAND, f[2]]], 16384 * 1000)
        elif case in ('d4m', 'd1m'):
            bs = 4 if case == 'd4m' else 1
            measure(m, case, [dd(f[0], f'bs={bs}M', 'iflag=direct')], size)
        elif case == 'c':
            m.close()
            c.expect_exit(3)
            c.stop(3)
            m = mount()
            run([dd(m.path / 'f3', 'bs=1M', 'count=16')])   # down-mark and any election settle
            measure(m, case, [dd(m.path / 'f0', 'bs=1M')], size)
        elif case == 'verify':
            want = hashlib.sha256(seed.read_bytes()).hexdigest()
            for p in f:
                got = hashlib.sha256()
                with open(p, 'rb') as r:
                    for block in iter(lambda: r.read(MIB), b''):
                        got.update(block)
                assert got.hexdigest() == want, p
            print(json.dumps({'case': 'verify', 'files': nfiles, 'sha256': 'match'}), flush=True)
        else:
            raise SystemExit(f'unknown case {case}')
        print(*sorted({x for x in m.text().splitlines() if 'k270:' in x}), file=sys.stderr)
        said = [x for x in m.text().splitlines() if 'transport' in x]
        print('  mount:', len(said), 'transport lines; first:', said[0] if said else None, file=sys.stderr)
        m.close()
finally:
    c.stop_all()
    (work / 'seed').unlink(missing_ok=True)
