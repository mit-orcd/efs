#!/usr/bin/env python3
"""K290 tail check: rename() completion gaps, eight workers through one mount, one member leading both groups.

arm:   tail.py arm TREE BENCHTREE OUT LABEL     one cluster, one arm; appends one JSON line to OUT/../arms.jsonl
table: tail.py table ARMS_JSONL                 per-arm table, pooled stalls and the verdict

TREE is a built tree (efsd, efs-fuse, efs-mgmt). BENCHTREE is a tree built after probe.py: only its efs-bench is used,
to make mode 0777 directories under the root. Four members on loopback TCP, 2+1, stores under $EFS_STORE_ROOT, member 2
leading both metadata groups, mount through member 1. rename() of a regular file from a directory of group 0 to an
absent name in a directory of group 2: 100 warm-up completions, then 1000 gaps between consecutive completions. With
EFS_MR_DIR set and a probe-built TREE the daemons log their steps there.

PASS RULE (fixed before the first run). An arm counts if every rename() returned 0 and both leaders and terms were the
same before and after it; other arms are discarded and listed. With at least 4 counted pairs, PASS if all three hold:
  R1 median over pairs of (fix median gap / stock median gap) <= 1.10
  R2 median over pairs of (fix p95 gap / stock p95 gap) <= 1.15
  R3 gaps over 40 ms, summed over counted arms: fix <= stock + 2 * sqrt(stock + fix) + 2

Added after one stock smoke arm and before any comparison, reported but not part of the verdict: its median gap was
39 ms, so "over 40 ms" splits ordinary renames in half. `over` counts gaps more than 40 ms above the arm's median.
"""
import json, math, os, re, subprocess, sys, threading, time
from pathlib import Path

WARM, N, WORKERS, STALL_MS = 100, 1000, 8, 40.0


def pct(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, int(len(v) * p / 100))]


def arm(tree, benchtree, out, label):
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons as k
    k.EFSD, k.FUSE, k.MGMT = tree / 'efsd', tree / 'efs-fuse', tree / 'efs-mgmt'
    out.mkdir(parents=True)
    env = dict(os.environ, EFS_TRANSPORT='tcp')
    c = k.Cluster(out, 'c', [1, 2, 3, 4], env)

    def leaders():
        c.leader_placement(1)
        _, text = k.mgmt(env, 'status', c.ep(1))
        led = {}
        for nid, rest in re.findall(r'^\s+node (\d+): leads (.*)$', text, re.M):
            for g, term in re.findall(r'group (\d+) \(term (\d+)\)', rest):
                led[g] = [int(nid), int(term)]
        return led

    try:
        c.start(1, quota='4G')
        for i in (2, 3, 4):
            c.start(i, join=1, quota='4G')
        for i in (1, 2, 3, 4):
            c.wait_log(i, r'raft-host: formed: 4 members', timeout=180)
        k.place_leaders(c, 2, groups=(0,))
        k.place_leaders(c, 2, groups=(2,))
        time.sleep(5)
        made = subprocess.run([str(benchtree / 'efs-bench'), c.ep(1), '--meta', '--phases', 'rename', '--id', '1'],
                              env=dict(env, EFS_MR_OP='dirs', EFS_MR_N='0', EFS_MR_DIR=''), capture_output=True,
                              text=True, timeout=120, check=True).stdout
        m = k.Mount(c, 1, 'm', env=env)
        a = x = None
        for line in made.splitlines():
            if line.startswith('MR_DIR '):
                _, name, ino = line.split()
                if int(ino) & 1:  # odd inode: group 0
                    a = a or m.path / name
                else:
                    x = x or m.path / name
        total = WARM + N + 1
        errors = []

        def run(fn):
            def worker(w):
                for i in range(w, total, WORKERS):
                    try:
                        fn(i)
                    except OSError as e:
                        errors.append('%d: %s' % (i, e))
            ts = [threading.Thread(target=worker, args=(w,)) for w in range(WORKERS)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()

        run(lambda i: os.close(os.open(a / ('f%d' % i), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)))
        assert not errors, errors[:3]
        time.sleep(5)
        before, load0 = leaders(), os.getloadavg()[0]
        done = []

        def rename(i):
            t = time.monotonic_ns()
            os.rename(a / ('f%d' % i), x / ('g%d' % i))
            done.append((time.monotonic_ns(), t))

        wall = time.strftime('%H:%M:%S')
        run(rename)
        after, load1 = leaders(), os.getloadavg()[0]
        done.sort()
        ends = [e for e, _ in done[WARM:]]
        gaps = [(b - a_) / 1e6 for a_, b in zip(ends, ends[1:])]
        lat = [(e - s) / 1e6 for e, s in done[WARM:]]
        stalls = [g for g in gaps if g > STALL_MS]
        over = [g for g in gaps if g > pct(gaps, 50) + STALL_MS]
        row = dict(label=label, tree=tree.name, wall=wall, n=len(gaps), errors=len(errors), leaders_before=before,
                   leaders_after=after, load=[round(load0, 1), round(load1, 1)],
                   gap_median=round(pct(gaps, 50), 2), gap_p95=round(pct(gaps, 95), 2), gap_max=round(max(gaps), 1),
                   stalls=len(stalls), stall_sum_ms=round(sum(stalls)), over=len(over), lat_p50=round(pct(lat, 50), 1),
                   lat_p95=round(pct(lat, 95), 1))
        row['counted'] = (not errors and before == after and len(before) == 2 and
                          before['0'][0] == before['2'][0] and len(gaps) >= N)
        (out / 'done.json').write_text(json.dumps(done))
        print(json.dumps(row), flush=True)
        with open(out.parent / 'arms.jsonl', 'a') as f:
            print(json.dumps(row), file=f)
        if errors:
            print(errors[:5])
        m.close()
    finally:
        c.stop_all()


def table(path):
    rows = [json.loads(l) for l in open(path)]
    print('| arm | load | median gap ms | p95 gap ms | max gap ms | gaps > 40 ms | their sum ms | gaps > median + 40 ms | latency p50/p95 ms | counted |')
    print('|---|---|---|---|---|---|---|---|---|---|')
    for r in rows:
        print('| %s | %s to %s | %.2f | %.2f | %.1f | %d | %d | %d | %.1f / %.1f | %s |' % (
            r['label'], *r['load'], r['gap_median'], r['gap_p95'], r['gap_max'], r['stalls'], r['stall_sum_ms'], r['over'],
            r['lat_p50'], r['lat_p95'], 'yes' if r['counted'] else 'NO'))
    by = {}
    for r in rows:
        if r['counted']:
            build, pair = r['label'].split('-')[:2]
            by.setdefault(pair, {})[build] = r
    pairs = [p for p in by.values() if len(p) == 2]
    med = sorted(p['fix']['gap_median'] / p['stock']['gap_median'] for p in pairs)
    p95 = sorted(p['fix']['gap_p95'] / p['stock']['gap_p95'] for p in pairs)
    mid = lambda v: (v[(len(v) - 1) // 2] + v[len(v) // 2]) / 2
    tot = {b: sum(p[b]['stalls'] for p in pairs) for b in ('stock', 'fix')}
    n = {b: sum(p[b]['n'] for p in pairs) for b in ('stock', 'fix')}
    r1, r2 = mid(med) <= 1.10, mid(p95) <= 1.15
    limit = tot['stock'] + 2 * math.sqrt(tot['stock'] + tot['fix']) + 2
    r3 = tot['fix'] <= limit
    print('\ncounted pairs %d' % len(pairs))
    for b in ('stock', 'fix'):
        print('%s: %d gaps > median + 40 ms (not in the verdict)' % (b, sum(p[b]['over'] for p in pairs)))
        print('%s: %d gaps > 40 ms in %d (%.2f per 1000)' % (b, tot[b], n[b], 1000 * tot[b] / n[b]))
    print('R1 median-gap ratio %.3f (pairs %s) <= 1.10: %s' % (mid(med), ' '.join('%.2f' % v for v in med), r1))
    print('R2 p95-gap ratio %.3f (pairs %s) <= 1.15: %s' % (mid(p95), ' '.join('%.2f' % v for v in p95), r2))
    print('R3 fix stalls %d <= %.1f: %s' % (tot['fix'], limit, r3))
    print('VERDICT:', 'PASS' if len(pairs) >= 4 and r1 and r2 and r3 else 'FAIL')


if sys.argv[1] == 'arm':
    arm(*(Path(a).resolve() for a in sys.argv[2:5]), sys.argv[5])
else:
    table(sys.argv[2])
