# K342: a real mount prints both kinds of put-result line (private three-member cluster, one mount).
# Usage: EFS_STORE_ROOT=... TMPDIR=... [PROOF=DIR] python3 mounted_put_result.py SOURCE_TREE   (exit 1: a line is missing)
# PROOF=DIR also keeps the logs in the seven-mount layout and runs k256/rebuild_after.py on them, to show its counts
# are not zero on real logs (run with EFS_PUT_TICKET_DBG=1).
# One member stopped: PUTs reply late or not at all (per-member line). Two stopped: no ticket is admitted
# (ticket line, with the per-shard REPORT fields; the file fsynced first gives them a publication to show).
from pathlib import Path
import gzip, os, re, signal, subprocess, sys, tempfile, time
root = Path(sys.argv[1]); sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k
work = Path(tempfile.mkdtemp(prefix='efs-k342-mounted-'))
cluster = k.Cluster(work, 'cluster', (1, 2, 3), dict(os.environ))
for n in (1, 2, 3):
    cluster.start(n, join=None if n == 1 else 1, quota='4G')
cluster.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
m = k.Mount(cluster, 1, 'a')
log = cluster.dir / 'a.log'
# A child writes, so a call stuck on a stopped member cannot hang this script.
WRITE = 'import os,sys\nfd=os.open(sys.argv[1],os.O_WRONLY|os.O_CREAT)\nsys.stdin.readline()\nos.write(fd,os.urandom(1<<20));os.fsync(fd)'


def write(name, stopped):
    p = subprocess.Popen([sys.executable, '-c', WRITE, str(m.path / name)], stdin=subprocess.PIPE, text=True,
                         stderr=subprocess.PIPE)
    end = time.monotonic() + 30
    while not (m.path / name).exists():
        assert time.monotonic() < end and p.poll() is None, 'create ' + name
        time.sleep(0.05)
    for n in stopped:
        cluster.procs[n].send_signal(signal.SIGSTOP)
    try:
        err = p.communicate('\n', timeout=60)[1]
    except subprocess.TimeoutExpired:  # an fsync or close still waiting for the stopped members
        err = 'still waiting after 60 s'
    finally:
        for n in stopped:
            cluster.procs[n].send_signal(signal.SIGCONT)
    err = p.communicate(timeout=120)[1] or err
    print(name, 'stopped', stopped, 'writer rc', p.returncode, 'st_ino', os.stat(m.path / name).st_ino, err.strip().splitlines()[-1:])
    cluster.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})


write('published', ())
write('one-stopped', (3,))
write('two-stopped', (2, 3))
if os.environ.get('PROOF'):
    time.sleep(20)  # not a bound: lets the returned members be rebuilt before the logs are read
    out = Path(os.environ['PROOF']); (out / 'proof.d').mkdir(parents=True)
    for f in [log] + [cluster.dir / f'n{n}.log' for n in (1, 2, 3)]:
        name = 'm0.log.gz' if f == log else f.name + '.gz'
        (out / 'proof.d' / name).write_bytes(gzip.compress(f.read_bytes()))
    (out / 'proof.log').write_text(k.mgmt(cluster.env, 'status', cluster.ep(1))[1])
    print(subprocess.run([sys.executable, str(root / 'scripts/evidence/k256/rebuild_after.py'), str(out)],
                         capture_output=True, text=True).stdout)
lines = [x for x in log.read_text(errors='replace').splitlines() if 'put-result ino=' in x]
member = [x for x in lines if re.search(r' n\d+\[sent=', x)]
ticket = [x for x in lines if 'notsent=ticket' in x]
published = [x for x in ticket if re.search(r'applied_ago_ms=\d+', x)]
print('put-result lines %d: per-member %d, ticket %d, ticket with a publication %d' %
      (len(lines), len(member), len(ticket), len(published)))
for x in member[:2] + ticket[:2]:
    print('  ', x[:240])
sys.exit(0 if member and published else 1)
