# K531 cost of the trial: ten rounds, devel/trial, order swapped each round, a fresh mount per cell.
# usage: cost.py SEED OUTDIR MEMBER_TAG
import os, sys, time, json, re, glob, subprocess, statistics
SEED, OUT, TAG = sys.argv[1:4]
H = os.path.expanduser('~'); R = H + '/orcd/scratch/efs/k473g-1223'; M = H + '/orcd/scratch/efs/k531-k423'
MNT = '/data1/efs/mounts/' + os.path.basename(OUT) + '/a'
os.makedirs(OUT, exist_ok=True); os.makedirs(MNT, exist_ok=True); os.makedirs('/data1/efs/runs/' + os.path.basename(OUT), exist_ok=True)
env = dict(os.environ, EFS_TRANSPORT='rdma', EFS_RDMA_DEV='mlx5_0', TMPDIR='/data1/efs/runs/' + os.path.basename(OUT), LD_LIBRARY_PATH=H + '/efs/libfuse/3.18.3/lib')
HZ = os.sysconf('SC_CLK_TCK')

def puts():  # sum of the members' cumulative PUT counters (printed every 5 s)
    time.sleep(11); total = 0
    for i in range(3):
        t = open('%s/efsd%d%s.log' % (R, i, TAG), errors='replace').read()
        v = re.findall(r'iostats:.* put ops=(\d+)', t)
        total += int(v[-1]) if v else 0
    return total

def cpu(pid):
    f = open('/proc/%d/stat' % pid).read().rsplit(')', 1)[1].split()
    return (int(f[11]) + int(f[12])) / HZ

def fio(name, args):
    a = time.time()
    p = subprocess.run(['fio', '--name=' + name, '--filename=%s/%s' % (MNT, name), '--ioengine=psync',
                        '--output-format=json', '--group_reporting'] + args, capture_output=True, text=True, timeout=1800)
    wall = time.time() - a
    if p.returncode: return None, wall, p.stderr[-300:]
    return json.loads(p.stdout[p.stdout.index('{'):])['jobs'][0], wall, ''

def cell(r, arm, what):
    log = '%s/%s-r%d-%s.log' % (OUT, arm, r, what)
    c = subprocess.Popen(['%s/ab-%s/efs-fuse' % (R, arm), SEED, MNT, '-f'], env=env,
                         stdin=subprocess.DEVNULL, stdout=open(log, 'w'), stderr=subprocess.STDOUT)
    for _ in range(300):
        if os.path.ismount(MNT): break
        time.sleep(0.1)
    assert os.path.ismount(MNT), 'MOUNT_FAILED ' + log
    res = {'round': r, 'arm': arm, 'cell': what}
    path = '%s/%s-%d-%s' % (MNT, arm, r, what); name = os.path.basename(path)
    if what == 'mib':
        with open(path, 'wb') as f: f.write(os.urandom(1 << 20)); f.flush(); os.fsync(f.fileno())
        p0 = puts(); c0 = cpu(c.pid)
        p = subprocess.run([R + '/load', '20', path, path], env=dict(env, K473_BYTES='1048576'),
                           capture_output=True, text=True, timeout=900)
        res['cpu_s'] = cpu(c.pid) - c0
        j = json.loads(p.stdout.strip().splitlines()[-1])
        res['rate'] = j['writes'] / j['seconds']; res['writer_errno'] = j['writer_errno']
        res['puts_per_s'] = (puts() - p0) / j['seconds']
        res['stuck'] = 'k473-stream shard=' in open(log, errors='replace').read()
    else:
        if what == 'seq':
            args = ['--rw=write', '--bs=1m', '--size=4g', '--end_fsync=1']
        else:
            j, _, e = fio(name, ['--rw=write', '--bs=1m', '--size=1g', '--end_fsync=1'])  # the 1 GiB file, not timed
            assert j, e
            args = ['--rw=randwrite', '--bs=4k', '--size=1g', '--time_based', '--runtime=20', '--end_fsync=1',
                    '--numjobs=' + what[4:]]
        c0 = cpu(c.pid)
        j, wall, e = fio(name, args)
        res['cpu_s'] = cpu(c.pid) - c0; res['wall_s'] = wall; res['error'] = e
        if j:
            res['rate'] = (4096 / wall) if what == 'seq' else j['write']['total_ios'] / wall  # MiB/s, or pwrite/s
    try: os.unlink(path)
    except OSError as x: res['unlink_errno'] = x.errno
    u = subprocess.run(['fusermount3', '-u', MNT], timeout=600).returncode
    res['unmount_rc'] = u; res['client_exit'] = c.wait(timeout=900)
    res['log_eio'] = len(re.findall('reply-eio call=ll_(?:flush|fsync)', open(log, errors='replace').read()))
    print('CELL ' + json.dumps(res), flush=True)
    return res

CELLS = ['mib', 'seq', 'rand1', 'rand8']; rows = []
for r in range(1, 11):
    for arm in (('devel', 'trial') if r % 2 else ('trial', 'devel')):
        for what in CELLS:
            rows.append(cell(r, arm, what))
for what in CELLS:
    for key in ('rate', 'puts_per_s', 'cpu_s'):
        by = {(x['round'], x['arm']): x for x in rows if x['cell'] == what}
        pairs = [(by[r, 'devel'], by[r, 'trial']) for r in range(1, 11)]
        pairs = [(d, t) for d, t in pairs if key in d and key in t and not d.get('stuck') and not t.get('stuck')]
        if not pairs: continue
        print('SUM %s %s: trial lower in %d of %d; median devel %.1f trial %.1f' % (what, key,
              sum(t[key] < d[key] for d, t in pairs), len(pairs),
              statistics.median(d[key] for d, _ in pairs), statistics.median(t[key] for _, t in pairs)))
print('RUN_DONE')
