#!/usr/bin/env python3
"""K521: 4 KiB write() from one process, rising against random offsets, into a new file and over a stored one.
Three members on this host, TCP, plain build (TREE built with `make all efsd`), one mount on member 1; a new cluster
per cell. "old": the file is written in order, fsync()ed and the mount replaced before the measured pass.
--perf records the mount with perf during the measured pass (a separate series: its times are not for the table).
Usage: EFS_STORE_ROOT=<run> TMPDIR=<run>/tmp EFS_MOUNT_ROOT=<mounts> cells.py TREE OUT.jsonl
         [--rounds 3] [--cells new-seq,new-rand,old-seq,old-rand] [--seq-mib 3072] [--rand-mib 256] [--perf]"""
import argparse, json, os, re, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument('tree', type=Path)
p.add_argument('out', type=Path)
p.add_argument('--rounds', type=int, default=3)
p.add_argument('--cells', default='new-seq,new-rand,old-seq,old-rand')
p.add_argument('--seq-mib', type=int, default=3072)
p.add_argument('--rand-mib', type=int, default=256)
p.add_argument('--perf', action='store_true')
a = p.parse_args()
tree, out = a.tree.resolve(), a.out.resolve()
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

k.EFSD = tree / 'efsd'
WL = out.parent / 'wl'
subprocess.run(['cc', '-O2', '-Wall', '-Wextra', '-Werror', str(Path(__file__).with_name('wl.c')), '-o', str(WL)], check=True)
ids = [1, 2, 3]


def iostats(c):
    """ops and bytes of every class, summed over the members"""
    tot = {}
    for i in ids:
        text = subprocess.run([str(tree / 'efs-mgmt'), 'io-stats', c.ep(i)], capture_output=True, text=True, check=True).stdout
        for name, ops, size in re.findall(r'^\s+(\S+)\s+ops=(\d+) bytes=(\d+)', text, re.M):
            t = tot.setdefault(name, [0, 0])
            t[0] += int(ops)
            t[1] += int(size)
    return tot


def cell(name, r):
    state, pattern = name.split('-')
    size = (a.seq_mib if pattern == 'seq' else a.rand_mib) << 20
    work = Path(tempfile.mkdtemp(prefix='efs-k521-', dir=os.environ.get('TMPDIR')))
    env = {x: y for x, y in os.environ.items() if not x.startswith('EFS_TEST_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', ids, env)
    mounts = []

    def mount(tag):
        m = k.Mount(c, 1, tag)
        mounts.append(m)
        return m

    def unmount(m):
        subprocess.run(['fusermount3', '-u', str(m.path)], check=True)
        m.p.wait(timeout=600)
        mounts.remove(m)

    def load(m, order):
        res = subprocess.run([str(WL), str(m.path / 'f'), str(size), order, str(m.p.pid)],
                             capture_output=True, text=True, timeout=1800)
        assert res.returncode == 0, res.stderr
        return json.loads(res.stdout)

    try:
        c.start(1, quota='32G')
        for i in ids[1:]:
            c.start(i, join=1, quota='32G')
        c.wait_voters(ids, lambda n, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=30)
        if state == 'old':
            m = mount('prep')
            load(m, 'seq')
            unmount(m)
        m = mount('m')
        before = iostats(c)
        perf = None
        if a.perf:
            data = out.parent / f'perf-{name}-r{r}.data'
            perf = subprocess.Popen(['perf', 'record', '-F', '499', '-g', '-p', str(m.p.pid), '-o', str(data)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(1)
        row = load(m, pattern)
        if perf:
            perf.send_signal(signal.SIGINT)
            perf.wait(timeout=600)
        after = iostats(c)
        gib = size / 2**30
        row.update(cell=name, round=r, mib=size >> 20, profiled=a.perf,
                   mib_s=round((size >> 20) / row['write_s'], 2),
                   us_per_write=round(row['write_s'] * 1e6 / row['writes'], 1),
                   cpu_s_per_gib=round((row['write_cpu_s'] + row['fsync_cpu_s']) / gib, 2),
                   server={x: [after[x][0] - before.get(x, [0, 0])[0], after[x][1] - before.get(x, [0, 0])[1]]
                           for x in after if after[x][0] > before.get(x, [0, 0])[0]})
        unmount(m)
        return row
    finally:
        for m in list(mounts):
            subprocess.run(['fusermount3', '-u', str(m.path)], check=False)
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


names = a.cells.split(',')
for r in range(a.rounds):
    for name in (names if r % 2 == 0 else names[::-1]):
        row = cell(name, r)
        with open(out, 'a') as f:
            f.write(json.dumps(row) + '\n')
        print(json.dumps(row), flush=True)
print('SERIES-DONE')
