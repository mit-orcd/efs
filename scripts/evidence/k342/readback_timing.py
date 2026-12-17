# K342: does a forced fsync() EIO's read-back change the next case's timing? Three-node private cluster, two mounts.
# Usage: EFS_STORE_ROOT=... TMPDIR=... python3 readback_timing.py SOURCE_TREE
from pathlib import Path
import os, re, subprocess, sys, tempfile
root = Path(sys.argv[1]); sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k
work = Path(tempfile.mkdtemp(prefix='efs-k342-timing-'))
(work / 'sitecustomize.py').write_text('''
import errno, os, sys, time
a = getattr(sys, 'orig_argv', [])
if '--worker' in a:
    case = a[a.index('--worker') + 1]
    log = os.environ['K342_TIMES']
    def note(what):
        with open(log, 'a') as f:
            f.write('%s %s %.3f\\n' % (what, case, time.time()))
    note('start')
    real_exit, real_fsync = os._exit, os.fsync
    def leave(code):
        note('end')
        real_exit(code)
    def fsync(fd):
        n = fd if isinstance(fd, int) else fd.fileno()
        if case == 'truncate_big_ftruncate_honest' and os.readlink('/proc/self/fd/%d' % n).endswith('/big'):
            note('eio')
            raise OSError(errno.EIO, 'injected')
        return real_fsync(fd)
    os._exit, os.fsync = leave, fsync
''')
cluster = k.Cluster(work, 'cluster', (1, 2, 3), dict(os.environ))
for n in (1, 2, 3):
    cluster.start(n, join=None if n == 1 else 1, quota='20G')
cluster.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
a = k.Mount(cluster, 1, 'a'); b = k.Mount(cluster, 2, 'b')
for round_ in (1, 2, 3, 4, 5, 6):
    for readback in (('on', 'off') if round_ % 2 else ('off', 'on')):
        times = work / f'{readback}{round_}.times'
        env = dict(os.environ, PYTHONPATH=str(work), K342_TIMES=str(times), POSIX_TEST_SEC='120')
        if readback == 'on':
            env['EFS_POSIX_READBACK_MNT'] = str(b.path)
        r = subprocess.run([sys.executable, str(root / 'tests/posix/posix_suite.py'), str(a.path), '--filter',
                            'truncate_big', '--results', str(work / f'{readback}{round_}.tsv')],
                           env=env, capture_output=True, text=True, timeout=600)
        t = {(w, c): float(x) for w, c, x in (l.split() for l in times.read_text().splitlines())}
        first, second = 'truncate_big_ftruncate_honest', 'truncate_big_o_trunc_honest'
        said = [l for l in r.stdout.splitlines() if l.startswith('readback')]
        print('round %d readback=%-3s first=%.2fs second=%.2fs eio_to_second_end=%.1fs %s' % (
            round_, readback, t['end', first] - t['start', first], t['end', second] - t['start', second],
            t['end', second] - t['eio', first],
            ' | '.join(re.sub(r'file=\S+ ', '', l) for l in said) or '(no readback)'))
        for l in r.stdout.splitlines():
            if l.startswith(('FAIL', 'POSIX suite')):
                print('   ', l[:110])
