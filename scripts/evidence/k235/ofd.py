#!/usr/bin/env python3
"""K235, an independent witness: is an open file description lock (fcntl F_OFD_SETLK) released when it should be?

  ofd.py run <built tree> <out> <reference dir> [layout ...]    layouts: two (default) and one

Worker processes A and B are separate python3 processes driven over pipes. B is the prober: after each step it tries
`fcntl(F_SETLK)` for a write lock of one byte at bytes 0, 50, 99 (inside the locked range 0-99) and 100 (outside) and
reports 0 or the errno, and the `F_GETLK` answer for byte 0 (type, start, length, whether l_pid is 0). A step may wait
(0.3 s, 3 s, 10 s probes: a state read, not a fix). Cases:

  close-other   A locks with F_OFD_SETLK on description 1; description 2 of the file stays open in A; A closes fd 1.
  dup           A locks on fd; fd2 = dup(fd); close(fd) (the description lives on); then close(fd2).
  fork          A locks on fd; a child inherits the description; A closes its fd; the child exits.
  exit          A locks on fd and exits without closing.
  sigkill       A locks on fd and is killed with SIGKILL.
  last-close    A locks on its only descriptor of the file and closes it (no other open of the file in A).
  same-process  (control) description 2 of A asks for a conflicting OFD lock: EAGAIN expected on every file system.
  other-mount   (control) B opens the file too and does not lock; B's own write lock must conflict with A's while held.

The same steps run on a file of <reference dir> (tmpfs) as the POSIX/Linux reference; every probe that differs is
listed. Layout two: A on mount a, B on mount b; one: both on mount a. EFS_EVIDENCE_PORTS=lo-hi is required.
Linux x86_64, FUSE, Python 3.9. F_OFD_SETLK is 37, F_OFD_GETLK 36.
"""
import errno, fcntl, json, os, select, signal, struct, subprocess, sys, time
from pathlib import Path

FLOCK = '@hhqqi0q'
OFD_SETLK = getattr(fcntl, 'F_OFD_SETLK', 37)
T = {'R': fcntl.F_RDLCK, 'W': fcntl.F_WRLCK, 'U': fcntl.F_UNLCK}
TN = {fcntl.F_RDLCK: 'R', fcntl.F_WRLCK: 'W', fcntl.F_UNLCK: 'U'}
BYTES = (0, 50, 99, 100)
WAITS = (0.3, 3.0, 10.0)


def errw(e):
    return 'ok' if e is None else errno.errorcode.get(e, str(e))


def setlk(fd, cmd, kind, at, n):
    try:
        fcntl.fcntl(fd, cmd, struct.pack(FLOCK, T[kind], 0, at, n, 0))
        return None
    except OSError as e:
        return e.errno


def worker():
    fds, kids = {}, []
    print(json.dumps({'pid': os.getpid()}), flush=True)
    for text in sys.stdin:
        cmd, *a = json.loads(text)
        out = {}
        try:
            if cmd == 'open':
                fds[a[0]] = os.open(a[1], os.O_RDWR)
            elif cmd == 'ofd':          # id, kind, start, len
                out['rc'] = errw(setlk(fds[a[0]], OFD_SETLK, a[1], a[2], a[3]))
            elif cmd == 'dup':
                fds[a[1]] = os.dup(fds[a[0]])
            elif cmd == 'close':
                os.close(fds.pop(a[0]))
            elif cmd == 'fork':         # the child keeps copies of every descriptor until told to go
                r, w = os.pipe()
                pid = os.fork()
                if pid == 0:
                    os.close(w)
                    os.read(r, 1)
                    os._exit(0)
                os.close(r)
                kids.append((pid, w))
            elif cmd == 'child-exit':
                pid, w = kids.pop()
                os.close(w)
                os.waitpid(pid, 0)
            elif cmd == 'probe':
                rows = {}
                for x in BYTES:
                    rows['setlk%d' % x] = errw(setlk(fds[a[0]], fcntl.F_SETLK, 'W', x, 1))
                    if rows['setlk%d' % x] == 'ok':
                        setlk(fds[a[0]], fcntl.F_SETLK, 'U', x, 1)
                got = fcntl.fcntl(fds[a[0]], fcntl.F_GETLK, struct.pack(FLOCK, T['W'], 0, 0, 1, 0))
                ty, _, st, ln, pid = struct.unpack(FLOCK, got)
                rows['getlk0'] = [TN.get(ty, str(ty)), st, ln, 'pid0' if pid == 0 else 'pid']
                out['rows'] = rows
            elif cmd == 'exit':
                print(json.dumps({}), flush=True)
                os._exit(0)
        except OSError as e:
            out = {'error': errno.errorcode.get(e.errno, str(e.errno))}
        print(json.dumps(out), flush=True)


class Proc:
    def __init__(self):
        self.p = subprocess.Popen([sys.executable, '-u', __file__, 'worker'], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, universal_newlines=True)
        self.pid = json.loads(self.p.stdout.readline())['pid']

    def call(self, *cmd):
        self.p.stdin.write(json.dumps(cmd) + '\n')
        self.p.stdin.flush()
        assert select.select([self.p.stdout], [], [], 120)[0], 'no answer to %s' % (cmd,)
        return json.loads(self.p.stdout.readline())

    def kill(self):
        os.kill(self.pid, signal.SIGKILL)
        self.p.wait()

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=30)
        except Exception:
            self.p.kill()
            self.p.wait()


def probes(b, label, out):
    for w in WAITS:
        time.sleep(w if w == WAITS[0] else w - prev[0])
        prev[0] = w
        out['%s @%gs' % (label, w)] = b.call('probe', 'fb')['rows']


prev = [0]


def case(name, dir_a, dir_b, tag):
    """Returns {probe label: rows}."""
    path_a, path_b = dir_a / ('%s-%s' % (tag, name)), dir_b / ('%s-%s' % (tag, name))
    path_a.write_bytes(bytes(256))
    a, b = Proc(), Proc()
    res = {}
    try:
        b.call('open', 'fb', str(path_b))
        a.call('open', 'f1', str(path_a))
        res['lock'] = a.call('ofd', 'f1', 'W', 0, 100).get('rc')
        res['before'] = b.call('probe', 'fb')['rows']        # the lock is held: bytes 0-99 refused
        def after(label):
            prev[0] = 0
            probes(b, label, res)
        if name == 'close-other':
            a.call('open', 'f2', str(path_a))
            a.call('close', 'f1')
            after('f1 closed, f2 open')
        elif name == 'dup':
            a.call('dup', 'f1', 'f1b')
            a.call('close', 'f1')
            res['after close(fd), dup open'] = b.call('probe', 'fb')['rows']
            a.call('close', 'f1b')
            after('dup closed too')
        elif name == 'fork':
            a.call('fork')
            a.call('close', 'f1')
            res['after parent close, child holds'] = b.call('probe', 'fb')['rows']
            a.call('child-exit')
            after('child exited')
        elif name == 'exit':
            a.call('exit')
            a.p.wait()
            after('A exited')
        elif name == 'sigkill':
            a.kill()
            after('A killed')
        elif name == 'last-close':
            a.call('close', 'f1')
            after('only fd closed')
        elif name == 'same-process':
            a.call('open', 'f2', str(path_a))
            res['second description asks'] = a.call('ofd', 'f2', 'W', 0, 100).get('rc')
            res['second description asks, overlap 50'] = a.call('ofd', 'f2', 'W', 50, 10).get('rc')
            res['second description asks, outside'] = a.call('ofd', 'f2', 'W', 200, 10).get('rc')
        elif name == 'other-mount':
            pass  # the `before` probe is the case
    finally:
        a.close(); b.close()
    return res


CASES = ['close-other', 'dup', 'fork', 'exit', 'sigkill', 'last-close', 'same-process', 'other-mount']


def run_all(dir_a, dir_b, tag):
    out = {}
    for c in CASES:
        out[c] = case(c, dir_a, dir_b, tag)
    return out


def compare(ref, got, label):
    lines, diffs, total = [], 0, 0
    for c in CASES:
        d = []
        for key in ref[c]:
            total += 1
            if ref[c][key] != got[c].get(key):
                diffs += 1
                if isinstance(ref[c][key], dict):
                    for k in ref[c][key]:
                        if ref[c][key][k] != got[c][key].get(k):
                            d.append('  %s / %s: reference %s, EFS %s' % (key, k, ref[c][key][k], got[c][key].get(k)))
                else:
                    d.append('  %s: reference %s, EFS %s' % (key, ref[c][key], got[c].get(key)))
        lines.append('%s %s: %s' % (label, c, 'same as the reference at all %d probe sets' % len(ref[c]) if not d else
                                    '%d probe sets differ' % sum(1 for x in ref[c] if ref[c][x] != got[c].get(x))))
        lines.extend(d)
    lines.append('%s: %d of %d probe sets differ from the reference' % (label, diffs, total))
    return lines


def main():
    if sys.argv[1] == 'worker':
        return worker()
    assert sys.argv[1] == 'run' and 'EFS_EVIDENCE_PORTS' in os.environ
    where, out, refdir = Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve(), Path(sys.argv[4])
    layouts = sys.argv[5:] or ['two', 'one']
    for sub in ('tests', 'scripts/evidence/two-restart'):
        sys.path.insert(0, str(where / sub))
    import k33_daemons as K
    import window as w
    assert K.fuse_ok(), 'FUSE unavailable'
    out.mkdir(parents=True)
    refdir.mkdir(parents=True, exist_ok=True)
    ref = run_all(refdir, refdir, 'ref')
    (out / 'reference.json').write_text(json.dumps(ref, indent=1))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    K.EFSD, K.FUSE = where / 'efsd', where / 'efs-fuse'
    work, c = w.cluster(K, where, env, '2G')
    mounts, report = [], []
    try:
        mounts = [K.Mount(c, 1, 'mnta'), K.Mount(c, 2, 'mntb')]
        for layout in layouts:
            got = run_all(mounts[0].path, mounts[1].path if layout == 'two' else mounts[0].path, layout)
            (out / ('efs-%s.json' % layout)).write_text(json.dumps(got, indent=1))
            report += compare(ref, got, 'layout %s' % layout)
    finally:
        for m in mounts:
            m.close()
        w.finish(c, work, out)
        (out / 'report.txt').write_text('\n'.join(report) + '\n')
        print('\n'.join(report))


if __name__ == '__main__':
    main()
