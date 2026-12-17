# K342: how many put-result lines a healthy private three-node cluster prints under the POSIX suite
# (two mounts, read-back on). Usage: EFS_STORE_ROOT=... TMPDIR=... python3 healthy_put_result.py SOURCE_TREE
from pathlib import Path
import collections, os, re, subprocess, sys, tempfile
root = Path(sys.argv[1]); sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k
work = Path(tempfile.mkdtemp(prefix='efs-k342-healthy-'))
cluster = k.Cluster(work, 'cluster', (1, 2, 3), dict(os.environ))
for n in (1, 2, 3):
    cluster.start(n, join=None if n == 1 else 1, quota='8G')
cluster.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
a = k.Mount(cluster, 1, 'a'); b = k.Mount(cluster, 2, 'b')
env = dict(os.environ, EFS_POSIX_READBACK_MNT=str(b.path), POSIX_TEST_SEC='60')
r = subprocess.run([sys.executable, str(root / 'tests/posix/posix_suite.py'), str(a.path), '--results', str(work / 'r.tsv')],
                   env=env, capture_output=True, text=True, timeout=1500)
print('\n'.join(l for l in r.stdout.splitlines() if re.match(r'POSIX suite|FAIL|readback', l)))
for m in ('a', 'b'):
    lines = [l for l in (cluster.dir / f'{m}.log').read_text(errors='replace').splitlines() if 'put-result ' in l]  # the mount log stamps each line
    print('mount', m, 'put-result lines', len(lines))
    for key, n in collections.Counter(re.sub(r'(ino|ci|seq|ms|lock_ms)=\d+ ?', '', l[l.index('put-result '):])[:110] for l in lines).most_common(10):
        print('  ', n, key)
