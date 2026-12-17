# K342: a suite run cut after a forced fsync() EIO leaves the file listed, and --readback reads it from the second mount.
# Usage: EFS_STORE_ROOT=... TMPDIR=... python3 cut_readback.py SOURCE_TREE
from pathlib import Path
import os, subprocess, sys, tempfile, time
root = Path(sys.argv[1]); sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k
work = Path(tempfile.mkdtemp(prefix='efs-k342-cut-'))
(work / 'sitecustomize.py').write_text('''
import errno, os, sys, time
a = getattr(sys, 'orig_argv', [])
if '--worker' in a:
    case = a[a.index('--worker') + 1]
    if case == 'truncate_big_o_trunc_honest':
        open(os.environ['K342_SECOND'], 'w').close()
    real = os.fsync
    def fsync(fd):
        n = fd if isinstance(fd, int) else fd.fileno()
        if case == 'truncate_big_ftruncate_honest' and os.readlink('/proc/self/fd/%d' % n).endswith('/big'):
            raise OSError(errno.EIO, 'injected')
        return real(fd)
    os.fsync = fsync
''')
cluster = k.Cluster(work, 'cluster', (1, 2, 3), dict(os.environ))
for n in (1, 2, 3):
    cluster.start(n, join=None if n == 1 else 1, quota='20G')
cluster.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
a = k.Mount(cluster, 1, 'a'); b = k.Mount(cluster, 2, 'b')
suite = [sys.executable, str(root / 'tests/posix/posix_suite.py')]
second, results = work / 'second-started', work / 'r.tsv'
env = dict(os.environ, PYTHONPATH=str(work), K342_SECOND=str(second), EFS_POSIX_READBACK_MNT=str(b.path), POSIX_TEST_SEC='120')
p = subprocess.Popen(suite + [str(a.path), '--filter', 'truncate_big', '--results', str(results)], env=env,
                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
end = time.time() + 300
while not second.exists():
    assert p.poll() is None and time.time() < end, p.communicate()[0]
    time.sleep(0.05)
p.terminate()
out = p.communicate(timeout=60)[0]
owed = Path(str(results) + '.owed')
print('suite exit', p.returncode, 'readback lines in the cut run:', out.count('\nreadback '))
print(results.read_text().strip())
print('owed:', owed.read_text().strip())
r = subprocess.run(suite + ['--readback', str(owed), str(a.path), str(b.path)], capture_output=True, text=True, timeout=300)
print('readback exit', r.returncode, r.stdout.strip(), r.stderr[-500:])
