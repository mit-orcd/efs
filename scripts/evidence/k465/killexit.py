"""How long a killed process takes to exit while one member is frozen. One freeze per call. Run from a built tree."""
import os, signal, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons as k

victim = int(sys.argv[1])
work = Path(tempfile.mkdtemp(prefix='efs-kx-', dir=os.environ['TMPDIR']))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp')
ops = {'stat': 'os.stat(p)', 'open': 'os.close(os.open(p, os.O_RDONLY))', 'chmod': 'os.chmod(p, 0o640)',
       'listdir': 'os.listdir(d)', 'read': 'open(p, "rb").read()', 'create': 'open(p + "n", "wb").close()',
       'write+fsync': 'f = os.open(p, os.O_WRONLY); os.write(f, b"y" * 65536); os.fsync(f)'}
c = k.Cluster(work, 'c', (1, 2, 3), env)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='16G')
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=15)
    m = k.Mount(c, 1, 'mntA')
    (m.path / 'd').mkdir()
    for n in ops:
        (m.path / 'd' / ('f-' + n)).write_bytes(b'x' * 65536)
    for n, code in ops.items():
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        child = subprocess.Popen([sys.executable, '-c', 'import os,sys\np,d=sys.argv[1:3]\nsys.stdin.readline()\n' +
                                  code.replace('; ', '\n') + '\n', str(m.path / 'd' / ('f-' + n)), str(m.path / 'd')],
                                 stdin=subprocess.PIPE)
        time.sleep(0.5)
        c.procs[victim].send_signal(signal.SIGSTOP)
        child.stdin.write(b'go\n'); child.stdin.flush()
        time.sleep(1.0)
        done = child.poll() is not None
        t = time.monotonic()
        child.kill()
        child.wait(timeout=120)
        took = time.monotonic() - t
        c.procs[victim].send_signal(signal.SIGCONT)
        print('KILL %-12s member=%d %s exit-after-kill=%.2f s' % (n, victim, 'call-had-returned' if done else 'was-waiting', took), flush=True)
        time.sleep(35)
finally:
    c.procs[victim].send_signal(signal.SIGCONT)
    c.stop_all()
