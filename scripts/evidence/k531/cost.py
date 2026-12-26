# K531 cost of the trial: ten rounds, devel/trial, order swapped each round, fresh mounts per cell, one cluster.
# usage: cost.py SEED OUTDIR MEMBER_TAG [BUILDS]   BUILDS-devel/efs-fuse and BUILDS-trial/efs-fuse are the arms
#        cost.py summary LOG                       the tables again, from a run's output
# mib: mounts a and b both up and 200 files made before the load. REPORTs/s: the client's own EFS_RPC_PROF counter
# (in plain builds). PUTs/s: fragments the members received; sent_per_byte: their bytes over the bytes the program
# wrote (mib and seq; 1.5 is 2+1 parity with nothing sent twice). sends_per_image (mib): uploads the members received,
# three fragments each, over the 128 KiB images write() made. K531_CELLS=mib,seq runs those two only.
# The members' counters are per thread, published at 64 operations or when the thread ends (iostats.c): while a mount
# is up they may be low by up to 63 a connection. So both readings are taken with nothing mounted (exact, by reading;
# devel's seq sent_per_byte reading 1.5 checks it), and they cover the whole cell: mib's 1 MiB setup file (24
# fragments, taken out below) and what the unmount sends.
import os, sys, time, json, re, glob, subprocess, statistics
CELLS = os.environ.get('K531_CELLS', 'mib,seq,rand1,rand8').split(',')

def summary(rows):  # every round counts; a stuck one is marked '*' beside its figure
    for what in CELLS:
        by = {(x['round'], x['arm']): x for x in rows if x['cell'] == what}
        rounds = sorted({r for r, _ in by if (r, 'devel') in by and (r, 'trial') in by})
        for key in ('rate', 'puts_per_s', 'sent_per_byte', 'sends_per_image', 'wall_s', 'reports_per_s', 'cpu_s'):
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
# R: the tree with the member logs (members.sh's K531_TREE). DATA: /data1/NN/<run> on this client, its slot mounted.
# Mounts are under /tmp/efs/mounts/<run>, as on fcstor003-006.
H = os.path.expanduser('~'); R = os.environ['K531_TREE']; DATA = os.environ['K531_DATA']
AB = sys.argv[4] if len(sys.argv) > 4 else R + '/ab'
assert re.fullmatch(r'/data1/\d\d/[A-Za-z0-9._-]+', DATA) and os.path.ismount(os.path.dirname(DATA)), 'bad K531_DATA ' + DATA
MNT = '/tmp/efs/mounts/' + os.path.basename(DATA) + '/a'
MNTB = MNT[:-1] + 'b'
os.makedirs(OUT, exist_ok=True); os.makedirs(MNT, exist_ok=True); os.makedirs(MNTB, exist_ok=True); os.makedirs(DATA + '/tmp', exist_ok=True)
env = dict(os.environ, EFS_TRANSPORT='rdma', EFS_RDMA_DEV='mlx5_0', TMPDIR=DATA + '/tmp', LD_LIBRARY_PATH=H + '/efs/libfuse/3.18.3/lib')
HZ = os.sysconf('SC_CLK_TCK')

def puts():  # (ops, bytes): the members' cumulative PUT counters, summed (printed every 5 s)
    time.sleep(11); total = bytes_ = 0
    for i in range(3):
        t = open('%s/efsd%d%s.log' % (R, i, TAG), errors='replace').read()
        v = re.findall(r'iostats:.* put ops=(\d+) bytes=(\d+)', t)
        if v: total += int(v[-1][0]); bytes_ += int(v[-1][1])
    return total, bytes_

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
    p0 = puts() if what in ('mib', 'seq') else None  # nothing is mounted
    c = mount(arm, MNT, log, {'EFS_RPC_PROF': '1'} if what == 'mib' else {})
    b = mount(arm, MNTB, log[:-4] + '-b.log', {}) if what == 'mib' else None
    res = {'round': r, 'arm': arm, 'cell': what}
    path = '%s/%s-%d-%s' % (MNT, arm, r, what); name = os.path.basename(path)
    if what == 'mib':
        with open(path, 'wb') as f: f.write(os.urandom(1 << 20)); f.flush(); os.fsync(f.fileno())
        cand = '%s/cand-%s-%d' % (MNT, arm, r); os.mkdir(cand)
        for i in range(1, 201): os.close(os.open('%s/%d' % (cand, i), os.O_WRONLY | os.O_CREAT, 0o644))
        n0 = reports(log, '%s-%d-0' % (arm, r)); c0 = cpu(c.pid)
        p = subprocess.run([R + '/load', '20', path, path], env=dict(env, K473_BYTES='1048576'),
                           capture_output=True, text=True, timeout=900)
        res['cpu_s'] = cpu(c.pid) - c0
        j = json.loads(p.stdout.strip().splitlines()[-1])
        res['rate'] = j['writes'] / j['seconds']; res['writer_errno'] = j['writer_errno']
        res['reports_per_s'] = (reports(log, '%s-%d-1' % (arm, r)) - n0) / j['seconds']
        res['writes'] = j['writes']; res['seconds'] = j['seconds']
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
    if what == 'mib':
        p1 = puts(); ops = p1[0] - p0[0] - 24  # the setup file: 8 images of 3 fragments
        res['puts_per_s'] = ops / res['seconds']
        res['sent_per_byte'] = (p1[1] - p0[1]) / ((res['writes'] + 1) << 20)
        res['sends_per_image'] = ops / 3 / (res['writes'] * 8)
    elif what == 'seq' and res['error'] == '':
        res['sent_per_byte'] = (puts()[1] - p0[1]) / (4 << 30)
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
