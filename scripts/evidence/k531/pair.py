#!/usr/bin/env python3
"""K531 on a two-host RDMA pair, client side (run on the client host by pair.sh).
usage: pair.py SEED RUNDIR DRIVES_FILE        env: CLUSTER_UP (epoch the members came up), ROUNDS (5), DRY=1
After the counted rounds: one extra seq round per arm under perf record (not judged), if perf is installed.
Head prints at unmount the highest live ticket count any stream reached (of 4,096; the mark is 4,031): 'far below the
mark' is read from that, per cell. The base build has no such counter.
RUNDIR holds base/efs-fuse (the tree without the fix, with k531_line.patch), head/efs-fuse and k473_load.

Cells, each round both builds, base first in odd rounds and head first in even ones (a drive's state drifts): stuck20, stuck60 (the 1 MiB cell of cost.py, writer 20 s and 60 s, two mounts),
rate (the same writer for 5 s, a stream far below its mark), seq (4 GiB sequential 1 MiB write() and fsync()).
THE BAR, fixed before any figure:
  rate, seq: median head / median base >= 0.97 (wherever no stream is near full).
  stuck20, stuck60: head stuck in 0 rounds. Base stuck in 0 rounds: the red did not show, NOTRUN, not a pass.
  Rates are not compared in a cell where a base round is stuck: a stuck client stores nothing and write()s faster."""
import json, os, re, shutil, statistics, subprocess, sys, time

SEED, RUN, DRIVES = sys.argv[1:4]
DRY = os.environ.get('DRY') == '1'
ROUNDS = int(os.environ.get('ROUNDS', '5'))
CELLS = {'stuck20': 20, 'stuck60': 60, 'rate': 5, 'seq': 0}
MNT = '/tmp/efs/mounts/' + os.path.basename(RUN)
H = os.path.expanduser('~')
env = dict(os.environ, EFS_TRANSPORT='rdma', EFS_RDMA_DEV=os.environ.get('EFS_RDMA_DEV', 'mlx5_0'),
           LD_LIBRARY_PATH=H + '/efs/libfuse/3.18.3/lib', TMPDIR=RUN + '/t')


def cpu(pid):
    f = open('/proc/%d/stat' % pid).read().rsplit(')', 1)[1].split()
    return (int(f[11]) + int(f[12])) / os.sysconf('SC_CLK_TCK')


def mount(arm, at, log):
    os.makedirs(at, exist_ok=True)
    c = subprocess.Popen(['%s/%s/efs-fuse' % (RUN, arm), SEED, at, '-f'], env=env,
                         stdin=subprocess.DEVNULL, stdout=open(log, 'w'), stderr=subprocess.STDOUT)
    for _ in range(300):
        if os.path.ismount(at):
            return c
        time.sleep(0.1)
    raise SystemExit('MOUNT_FAILED ' + log)


def unmount(at, c):
    rc = subprocess.run(['fusermount3', '-u', at], timeout=600).returncode
    return rc, c.wait(timeout=900)


def cell(what, r, arm, profile=False):
    try:
        return run_cell(what, r, arm, profile)
    except BaseException:
        for m in ('/b', '/a'):  # leave no mount behind: pair.sh stops the members only with none left
            if os.path.ismount(MNT + m):
                subprocess.run(['fusermount3', '-u', MNT + m], timeout=600)
        raise


def run_cell(what, r, arm, profile):
    if DRY:
        print('DRY cell %s round %d %s: mount %s/%s/efs-fuse %s on %s/a%s' % (
            what, r, arm, RUN, arm, SEED, MNT, ' and b' if what != 'seq' else ''), flush=True)
        return {'cell': what, 'round': r, 'arm': arm}
    log = '%s/out/%s-r%d-%s.log' % (RUN, what, r, arm)
    res = {'cell': what, 'round': r, 'arm': arm, 't0': time.time(), 'age_s': time.time() - float(os.environ['CLUSTER_UP'])}
    a, b = MNT + '/a', MNT + '/b'
    c = mount(arm, a, log)
    cb = mount(arm, b, log[:-4] + '-b.log') if what != 'seq' else None
    path = '%s/%s-%d-%s' % (a, what, r, arm)
    cand = path + '.d'
    if what != 'seq':
        with open(path, 'wb') as f:
            f.write(os.urandom(1 << 20)); f.flush(); os.fsync(f.fileno())
        os.mkdir(cand)
        for i in range(200):
            os.close(os.open('%s/%d' % (cand, i), os.O_WRONLY | os.O_CREAT, 0o644))
    perf = None
    if profile:
        perf = subprocess.Popen(['perf', 'record', '-o', log + '.perf', '-p', str(c.pid)], stdout=subprocess.DEVNULL,
                                stderr=open(log + '.perf.err', 'w'))
    c0, t = cpu(c.pid), time.time()
    if what == 'seq':
        p = subprocess.run(['dd', 'if=/dev/zero', 'of=' + path, 'bs=1M', 'count=4096', 'conv=fsync'],
                           capture_output=True, text=True, timeout=1800)
        res['errno'] = p.returncode
        res['rate'], res['unit'] = 4096 / (time.time() - t), 'MiB/s'
    else:
        p = subprocess.run([RUN + '/k473_load', str(CELLS[what]), path, path], env=dict(env, K473_BYTES='1048576'),
                           capture_output=True, text=True, timeout=900)
        j = json.loads(p.stdout.strip().splitlines()[-1])
        res['errno'] = j['writer_errno']
        res['pwrites'] = j['writes']
        res['rate'], res['unit'] = j['writes'] / j['seconds'], 'pwrite/s'
    res['cpu_s'] = cpu(c.pid) - c0
    if perf:
        perf.send_signal(2); perf.wait(timeout=60)
        rep = subprocess.run(['perf', 'report', '--no-children', '-i', log + '.perf'], capture_output=True, text=True)
        res['perf'] = [l.strip() for l in rep.stdout.splitlines() if re.search('stream_at|stream_crowded|ledger_add', l)]
    try:
        os.unlink(path)
    except OSError as x:
        res['unlink_errno'] = x.errno
    if what != 'seq':
        for n in os.listdir(cand):
            os.unlink(cand + '/' + n)
        os.rmdir(cand)
        unmount(b, cb)
    res['unmount_rc'], res['client_exit'] = unmount(a, c)
    text = open(log, errors='replace').read()
    assert 'rdma on ' in text, 'the mount did not use RDMA: ' + log
    res['log_eio'] = len(re.findall('reply-eio call=ll_(?:flush|fsync)', text))
    res['stream_full_lines'] = text.count('put-stream-full')
    peaks = [int(n) for l in (log, log[:-4] + '-b.log') if os.path.exists(l)
             for n in re.findall(r'put stream peak: (\d+)', open(l, errors='replace').read())]
    res['stream_peak'] = max(peaks, default=None)
    res['walks'] = [tuple(map(int, m)) for l in (log, log[:-4] + '-b.log') if os.path.exists(l)
                    for m in re.findall(r'(\d+) head walks of (\d+) entries in (\d+) ms', open(l, errors='replace').read())]
    res['stuck'] = bool(res['log_eio'] or res['client_exit'] or res['stream_full_lines'])
    res['t1'] = time.time()
    print('CELL ' + json.dumps(res), flush=True)
    return res


def drives(rows):
    """Per cell: MiB written to the member drives, MiB the three efsd wrote (the rest is others') and their PUTs."""
    s = [tuple(map(float, l.split())) for l in open(DRIVES) if len(l.split()) == 4]
    for x in rows:
        w = [p for p in s if x['t0'] - 1 <= p[0] <= x['t1'] + 1]
        if len(w) < 2:
            print('DRIVES %s r%d %s: no samples' % (x['cell'], x['round'], x['arm']))
            continue
        dev, own = (w[-1][1] - w[0][1]) / 2048, (w[-1][2] - w[0][2]) / 1048576
        print('DRIVES %s r%d %s: age %.0f s, drives %.0f MiB, efsd %.0f MiB, other %.0f MiB, puts %d' % (
            x['cell'], x['round'], x['arm'], x['age_s'], dev, own, dev - own, w[-1][3] - w[0][3]))


def verdict(rows):
    for what in CELLS:
        by = {arm: [x for x in rows if x['cell'] == what and x['arm'] == arm] for arm in ('base', 'head')}
        stuck = {arm: sum(x['stuck'] for x in v) for arm, v in by.items()}
        med = {arm: statistics.median(x['rate'] for x in v) for arm, v in by.items()}
        ratio = med['head'] / med['base']
        if any(x['stream_peak'] is None for x in by['head']):
            v = 'FAIL (a head cell printed no stream peak)'
        elif what.startswith('stuck'):
            v = 'FAIL' if stuck['head'] else 'NOTRUN (base never stuck)' if not stuck['base'] else 'PASS'
        else:
            v = 'NOTRUN (a round is stuck)' if stuck['base'] or stuck['head'] else 'PASS' if ratio >= 0.97 else 'FAIL'
        print('PEAK %s: head highest live tickets of a stream, by round: %s' % (what, ' '.join(str(x['stream_peak']) for x in by['head'])))
        print('WALKS %s: head walks/entries read/ms in them, by round: %s' % (what, ' '.join('%d/%d/%d' % tuple(sum(c) for c in zip((0, 0, 0), *x['walks'])) for x in by['head'])))
        print('VERDICT %s %s: stuck base %d head %d of %d; median base %.1f head %.1f %s (ratio %.3f); by round %s' % (
            what, v, stuck['base'], stuck['head'], len(by['head']), med['base'], med['head'], by['head'][0]['unit'], ratio,
            ' '.join('%.0f/%.0f' % (p['rate'], q['rate']) for p, q in zip(by['base'], by['head']))))


if not DRY:
    os.makedirs(RUN + '/out', exist_ok=True); os.makedirs(RUN + '/t', exist_ok=True)
    time.sleep(max(0, 61 - (time.time() - float(os.environ['CLUSTER_UP']))))  # the cell condition: cluster age over 60 s
rows = [cell(what, r, arm) for what in CELLS for r in range(1, ROUNDS + 1)
        for arm in (('base', 'head') if r % 2 else ('head', 'base'))]
if not DRY:
    drives(rows)
    verdict(rows)
    if shutil.which('perf'):
        for arm in ('base', 'head'):
            cell('seq', 0, arm, profile=True)
    else:
        print('PERF NOTRUN: no perf on this host')
print('RUN_DONE %d cells' % len(rows))
