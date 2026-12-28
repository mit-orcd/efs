"""K401/K265 paired rates. rate.py HOST_IP: cluster of the base's efsd over loopback TCP; per cell base and head in turn, order swapped
each round, fresh mount per run. Round 0 is a discarded warm pass."""
import json, os, re, statistics, subprocess, sys, tempfile, time
from pathlib import Path
R, B = Path('/data1/07/k401t'), Path('/data1/07/k401r')
sys.path.insert(0, str(B / 'base/tests'))
import k33_daemons as k  # noqa: E402
k.EFSD, k.MGMT = B / 'base/efsd', B / 'base/efs-mgmt'
env = dict(os.environ, EFS_TRANSPORT='tcp')
work = Path(tempfile.mkdtemp(prefix='rate-', dir=os.environ['TMPDIR']))
c = k.Cluster(work, 'c', [1, 2, 3], env)
BIG, SECS, ROUNDS = 16 << 30, 15, 6
# name, cells.c mode, readers (threads), sixth argument (block, or the stream count, or the stride); 0: none
CELLS = [('seq1', 'seq', 1, 1048576), ('seq32', 'seq', 32, 1048576), ('streams5', 'streams', 1, 5),
         ('stride12', 'stride', 1, 12), ('r4k8', 'rand', 8, 4096), ('r128k1', 'rand', 1, 131072),
         ('r128k32', 'rand', 32, 131072), ('seq8', 'seq', 8, 1048576), ('seq64k1', 'seq', 1, 65536),
         ('r1m8', 'rand1m', 8, 0)]

def leaders():
    return re.search(r'leaders (group0=\S+ group2=\S+)', k.mgmt(env, 'raft-status', c.ep(1))[1])[1]

def gets():
    return sum(int(re.search(r'get_chunk\s+\w+=(\d+)', k.mgmt(env, 'io-stats', c.ep(i))[1])[1]) for i in (1, 2, 3))

def mount(tree, name):
    k.FUSE = B / tree / 'efs-fuse'
    return k.Mount(c, 1, name)

def unmount(m):
    subprocess.run(['fusermount3', '-u', str(m.path)], check=True)
    m.p.wait(timeout=60)

try:
    for i in (1, 2, 3):
        c.start(i, join=1 if i > 1 else None, quota='40G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=120)
    c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    formed = time.monotonic()
    print('leaders after formation', leaders(), flush=True)
    m = mount('base', 'fill')
    subprocess.run([str(R / 'cells'), 'fill', str(m.path / 'big'), str(BIG)], check=True)
    unmount(m)
    time.sleep(max(0, 60 - (time.monotonic() - formed)))
    print('filled; cluster age %.0f s; transport line: %s' % (time.monotonic() - formed,
          next(l for l in (c.dir / 'fill.log').read_text().splitlines() if 'transport' in l)), flush=True)
    res = {}
    for rnd in range(ROUNDS + 1):
        for name, mode, readers, block in CELLS:
            for t in (('base', 'head') if rnd % 2 else ('head', 'base')):
                m = mount(t, f'{name}-{rnd}-{t}')
                g0 = gets()
                args = [str(R / 'cells'), mode, str(m.path / 'big'), str(BIG), str(SECS), str(readers)]
                j = json.loads(subprocess.run(args + ([str(block)] if block else []), check=True, capture_output=True,
                                              text=True).stdout)
                g = gets() - g0
                unmount(m)
                res.setdefault((name, t), []).append((j['gib_s'], g * 65536 / j['bytes']))
                print(json.dumps(dict(leaders=leaders(), round=rnd, cell=name, tree=t, gib_s=j['gib_s'], get_bytes_per_byte=round(g * 65536 / j['bytes'], 3))), flush=True)
    for name, *_ in CELLS:
        b, h = res[name, 'base'][1:], res[name, 'head'][1:]
        ratios = [y[0] / x[0] for x, y in zip(b, h)]
        print('SUM %-8s base %.3f head %.3f GiB/s median ratio %.4f above1 %d/%d min %.3f max %.3f GET-bytes base %.2f head %.2f' % (
            name, statistics.median(x[0] for x in b), statistics.median(x[0] for x in h), statistics.median(ratios),
            sum(r > 1 for r in ratios), len(ratios), min(ratios), max(ratios),
            statistics.median(x[1] for x in b), statistics.median(x[1] for x in h)))
    print('DONE-ok')
finally:
    c.stop_all()
