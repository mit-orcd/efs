# K531 cost of the trial: ten rounds, devel/trial, order swapped each round, fresh mounts per cell, one cluster.
# usage: cost.py SEED OUTDIR MEMBER_TAG [BUILDS]   BUILDS-devel/efs-fuse and BUILDS-trial/efs-fuse are the arms
#        cost.py summary LOG                       the tables again, from a run's output
# mib: mounts a and b both up and 200 files made before the load. REPORTs/s: the client's own EFS_RPC_PROF counter
# (in plain builds). PUTs/s: fragments the members received.
import os, sys, time, json, re, glob, subprocess, statistics
CELLS = ['mib', 'seq', 'rand1', 'rand8']

def summary(rows):  # every round counts; a stuck one is marked '*' beside its figure
    for what in CELLS:
        by = {(x['round'], x['arm']): x for x in rows if x['cell'] == what}
        rounds = sorted({r for r, _ in by if (r, 'devel') in by and (r, 'trial') in by})
        for key in ('rate', 'puts_per_s', 'reports_per_s', 'cpu_s'):
            pairs = [(by[r, 'devel'], by[r, 'trial']) for r in rounds]
            pairs = [(d, t) for d, t in pairs if key in d and key in t]
            if not pairs: continue
            print('SUM %s %s: trial lower in %d of %d; median devel %.1f trial %.1f' % (what, key,
                  sum(t[key] < d[key] for d, t in pairs), len(pairs),
                  statistics.median(d[key] for d, _ in pairs), statistics.median(t[key] for _, t in pairs)))
            for i, arm in enumerate(('devel', 'trial')):
                print('  %s by round: %s' % (arm, ' '.join('%.1f%s' % (p[i][key], '*' if p[i].get('stuck') else '') for p in pairs)))
    print('STUCK (*): %s' % ([(x['round'], x['arm']) for x in rows if x.get('stuck')] or 'none'))

if sys.argv[1] == 'summary':
    summary([json.loads(l[5:]) for l in open(sys.argv[2]) if l.startswith('CELL ')])
    sys.exit()
SEED, OUT, TAG = sys.argv[1:4]
H = os.path.expanduser('~'); R = H + '/orcd/scratch/efs/k473g-1223'; M = H + '/orcd/scratch/efs/k531-k423'
AB = sys.argv[4] if len(sys.argv) > 4 else R + '/ab'
MNT = '/data1/efs/mounts/' + os.path.basename(OUT) + '/a'
MNTB = MNT[:-1] + 'b'
os.makedirs(OUT, exist_ok=True); os.makedirs(MNT, exist_ok=True); os.makedirs(MNTB, exist_ok=True); os.makedirs('/data1/efs/runs/' + os.path.basename(OUT), exist_ok=True)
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

def reports(log, tag):  # REPORT RPCs so far; the counter line comes at most every 2 s, with an RPC
    time.sleep(2.5)
    os.path.exists('%s/absent-%s' % (MNT, tag))  # a lookup, so the line is printed
    v = re.findall(r'RPC-PROF .* report=(\d+)/', open(log, errors='replace').read())
    assert v, 'no RPC-PROF line in ' + log
    return int(v[-1])

def mount(arm, at, log, extra):
    c = subprocess.Popen(['%s-%s/efs-fuse' % (AB, arm), SEED, at, '-f'], env=dict(env, **extra),
                         stdin=subprocess.DEVNULL, stdout=open(log, 'w'), stderr=subprocess.STDOUT)
    for _ in range(300):
        if os.path.ismount(at): break
        time.sleep(0.1)
    assert os.path.ismount(at), 'MOUNT_FAILED ' + log
    return c

def fio(name, args):
    a = time.time()
    p = subprocess.run(['fio', '--name=' + name, '--filename=%s/%s' % (MNT, name), '--ioengine=psync',
                        '--output-format=json', '--group_reporting'] + args, capture_output=True, text=True, timeout=1800)
    wall = time.time() - a
    if p.returncode: return None, wall, p.stderr[-300:]
    return json.loads(p.stdout[p.stdout.index('{'):])['jobs'][0], wall, ''

def cell(r, arm, what):
    log = '%s/%s-r%d-%s.log' % (OUT, arm, r, what)
    c = mount(arm, MNT, log, {'EFS_RPC_PROF': '1'} if what == 'mib' else {})
    b = mount(arm, MNTB, log[:-4] + '-b.log', {}) if what == 'mib' else None
    res = {'round': r, 'arm': arm, 'cell': what}
    path = '%s/%s-%d-%s' % (MNT, arm, r, what); name = os.path.basename(path)
    if what == 'mib':
        with open(path, 'wb') as f: f.write(os.urandom(1 << 20)); f.flush(); os.fsync(f.fileno())
        cand = '%s/cand-%s-%d' % (MNT, arm, r); os.mkdir(cand)
        for i in range(1, 201): os.close(os.open('%s/%d' % (cand, i), os.O_WRONLY | os.O_CREAT, 0o644))
        p0 = puts(); n0 = reports(log, '%s-%d-0' % (arm, r)); c0 = cpu(c.pid)
        p = subprocess.run([R + '/load', '20', path, path], env=dict(env, K473_BYTES='1048576'),
                           capture_output=True, text=True, timeout=900)
        res['cpu_s'] = cpu(c.pid) - c0
        j = json.loads(p.stdout.strip().splitlines()[-1])
        res['rate'] = j['writes'] / j['seconds']; res['writer_errno'] = j['writer_errno']
        res['reports_per_s'] = (reports(log, '%s-%d-1' % (arm, r)) - n0) / j['seconds']
        res['puts_per_s'] = (puts() - p0) / j['seconds']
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
    if what == 'mib':
        for n in os.listdir(cand): os.unlink(cand + '/' + n)
        os.rmdir(cand)
    u = subprocess.run(['fusermount3', '-u', MNT], timeout=600).returncode
    res['unmount_rc'] = u; res['client_exit'] = c.wait(timeout=900)
    res['log_eio'] = len(re.findall('reply-eio call=ll_(?:flush|fsync)', open(log, errors='replace').read()))
    if b:
        res['unmount_b_rc'] = subprocess.run(['fusermount3', '-u', MNTB], timeout=600).returncode
        b.wait(timeout=900)
    # a plain build prints nothing when the part can no longer be stored: it shows as EIO at flush or an unclean unmount
    res['stuck'] = bool(res['log_eio'] or res['client_exit'])
    print('CELL ' + json.dumps(res), flush=True)
    return res

rows = []
for r in range(1, 11):
    for arm in (('devel', 'trial') if r % 2 else ('trial', 'devel')):
        for what in CELLS:
            rows.append(cell(r, arm, what))
summary(rows)
print('RUN_DONE')
