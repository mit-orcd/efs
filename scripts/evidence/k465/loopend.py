"""Time from SIGKILL (1 s after the call starts) to the process's exit, where the request only loops.
argv: noquorum | busy | cap. Run from a tree patched by loopend_patch.py (client BUSY hook, server cap 128)."""
import os, select, signal, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons as k

case = sys.argv[1]
work = Path(tempfile.mkdtemp(prefix='efs-le-', dir=os.environ['TMPDIR']))
busyfile = work / 'busy'
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp', EFS_M_BUSY=str(busyfile))
ops = {'stat': 'os.stat(p)', 'open': 'os.close(os.open(p, os.O_RDONLY))', 'chmod': 'os.chmod(p, 0o640)',
       'listdir': 'os.listdir(d)', 'read': 'open(p, "rb").read()', 'create': 'open(p + "n", "wb").close()',
       'mkdir': 'os.mkdir(p + "x")'}
full = threading.Event(); over = threading.Event()

def fill(addr):
    host, port = addr.rsplit(':', 1)
    socks = []
    while not over.is_set():
        for s in select.select(socks, [], [], 0)[0] if socks else []:
            try: dead = not s.recv(4096)
            except OSError: dead = True
            if dead: socks.remove(s); s.close()
        s = socket.create_connection((host, int(port)), timeout=5)
        if select.select([s], [], [], 0.05)[0]:
            s.close(); full.set(); time.sleep(0.01)
        else:
            socks.append(s)
    for s in socks: s.close()

c = k.Cluster(work, 'c', (1, 2, 3), env)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='16G')
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=15)
    a = k.Mount(c, 1, 'mntA')
    (a.path / 'd').mkdir()
    for n in ops:
        (a.path / 'd' / ('f-' + n)).write_bytes(b'x' * 65536)
    m = a
    if case == 'noquorum':
        c.stop(2); c.stop(3)
    elif case == 'busy':
        busyfile.touch()
    else:
        t = threading.Thread(target=fill, args=(c.ep(3),), daemon=True); t.start()
        assert full.wait(30), 'member 3 never reached its cap'
        m = k.Mount(c, 1, 'mntB')
    for n, code in ops.items():
        child = subprocess.Popen([sys.executable, '-c', 'import os,sys\np,d=sys.argv[1:3]\nsys.stdin.readline()\n' +
                                  code + '\n', str(m.path / 'd' / ('f-' + n)), str(m.path / 'd')],
                                 stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        time.sleep(0.5)
        t0 = time.monotonic(); child.stdin.write(b'go\n'); child.stdin.flush()
        time.sleep(1.0)
        done = child.poll()
        k0 = time.monotonic(); child.kill(); child.wait(timeout=200)
        err = child.stderr.read().decode().strip().split('\n')[-1][:80]
        print('LOOP %-9s %-8s %s exit-after-kill=%.2f s %s' %
              (case, n, 'was-waiting' if done is None else 'returned-rc=%d' % done,
               time.monotonic() - k0, err), flush=True)
finally:
    over.set(); busyfile.unlink(missing_ok=True)
    c.stop_all()
