#!/usr/bin/env python3
"""K227, an independent witness: what fcntl() record locks report after a partial unlock, at every byte.

  ranges.py run <built tree> <out> <reference dir> [layout ...]    layouts: two (default and one)

Two worker processes, A and B, each its own python3. For every state below, A takes and changes its locks on a new file
(fcntl F_SETLK: lock, unlock, upgrade, downgrade, l_len 0 = to end of file); then B probes bytes 0 to 259 one at a time:
F_GETLK for a write lock and for a read lock of that one byte (what is reported: type, start, length, whether l_pid is
A's), and F_SETLK for each (EAGAIN or granted; a granted lock is released at once). The same states run on a local
file of <reference dir> (tmpfs: /dev/shm) as the POSIX reference; every probe that differs is listed, as a run of
bytes with the same difference. Layout two: A on mount a, B on mount b; one: both on mount a.
EFS_EVIDENCE_PORTS=lo-hi is required; stores are deleted with EFS_RUN_RM. Linux x86_64, FUSE. Python 3.9.
"""
import errno, fcntl, json, os, select, struct, subprocess, sys, time
from pathlib import Path

FLOCK = '@hhqqi0q'
T = {'R': fcntl.F_RDLCK, 'W': fcntl.F_WRLCK, 'U': fcntl.F_UNLCK}
TN = {fcntl.F_RDLCK: 'R', fcntl.F_WRLCK: 'W', fcntl.F_UNLCK: 'U'}
PROBE = 260
STATES = [  # name, [(type, start, length)] taken by A in this order
    ('write 50+100', [('W', 50, 100)]),
    ('write 50+100, unlock head 50+30', [('W', 50, 100), ('U', 50, 30)]),
    ('write 50+100, unlock middle 90+20', [('W', 50, 100), ('U', 90, 20)]),
    ('write 50+100, unlock tail 120+30', [('W', 50, 100), ('U', 120, 30)]),
    ('write 50+100, unlock 40+30 (across the start)', [('W', 50, 100), ('U', 40, 30)]),
    ('write 50+100, unlock 130+40 (across the end)', [('W', 50, 100), ('U', 130, 40)]),
    ('write 50+100, unlock whole 50+100 (control)', [('W', 50, 100), ('U', 50, 100)]),
    ('read 50+100, unlock middle 90+20', [('R', 50, 100), ('U', 90, 20)]),
    ('read 50+100, upgrade part 80+20 to write', [('R', 50, 100), ('W', 80, 20)]),
    ('write 50+100, downgrade part 80+20 to read', [('W', 50, 100), ('R', 80, 20)]),
    ('read 50+100, upgrade whole to write', [('R', 50, 100), ('W', 50, 100)]),
    ('write 50+0 (to end of file)', [('W', 50, 0)]),
    ('write 50+0, unlock tail 100+0', [('W', 50, 0), ('U', 100, 0)]),
    ('write 50+0, unlock middle 100+20', [('W', 50, 0), ('U', 100, 20)]),
    ('write 50+0, unlock head 50+20', [('W', 50, 0), ('U', 50, 20)]),
    ('write 50+50 and 100+50, unlock 90+20 across the seam', [('W', 50, 50), ('W', 100, 50), ('U', 90, 20)]),
    ('read 50+50 and write 100+50', [('R', 50, 50), ('W', 100, 50)]),
]


def word(rc_errno):
    return 'ok' if rc_errno is None else errno.errorcode.get(rc_errno, str(rc_errno))


def getlk(fd, kind, at, n):
    got = fcntl.fcntl(fd, fcntl.F_GETLK, struct.pack(FLOCK, T[kind], 0, at, n, 0))
    ty, _, start, length, pid = struct.unpack(FLOCK, got)
    return [TN.get(ty, str(ty)), start, length, pid]


def setlk(fd, kind, at, n):
    try:
        fcntl.fcntl(fd, fcntl.F_SETLK, struct.pack(FLOCK, T[kind], 0, at, n, 0))
        return None
    except OSError as e:
        return e.errno


def worker():
    fds = {}
    print(json.dumps({'pid': os.getpid()}), flush=True)
    for text in sys.stdin:
        cmd, *args = json.loads(text)
        try:
            if cmd == 'open':
                fds[args[0]] = os.open(args[1], os.O_RDWR)
                out = {}
            elif cmd == 'lock':
                out = {'rc': word(setlk(fds[args[0]], args[1], args[2], args[3]))}
            elif cmd == 'probe':
                fd, rows = fds[args[0]], []
                for x in range(PROBE):
                    row = [x]
                    for kind in ('W', 'R'):
                        row.append(getlk(fd, kind, x, 1))
                    for kind in ('W', 'R'):
                        e = setlk(fd, kind, x, 1)
                        row.append(word(e))
                        if e is None:
                            setlk(fd, 'U', x, 1)
                    rows.append(row)
                out = {'rows': rows}
            elif cmd == 'close':
                setlk(fds[args[0]], 'U', 0, 0)
                os.close(fds.pop(args[0]))
                out = {}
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
        assert select.select([self.p.stdout], [], [], 300)[0], 'no answer'
        return json.loads(self.p.stdout.readline())

    def close(self):
        self.p.stdin.close()
        try:
            self.p.wait(timeout=60)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()


def run_states(dir_a, dir_b, tag):
    a, b = Proc(), Proc()
    result = {}
    try:
        for i, (name, ops) in enumerate(STATES):
            fname = '%s-s%02d' % (tag, i)
            (dir_a / fname).write_bytes(bytes(256))
            a.call('open', 'f', str(dir_a / fname))
            b.call('open', 'f', str(dir_b / fname))
            rcs = [a.call('lock', 'f', k, s, n).get('rc', 'error') for k, s, n in ops]
            rows = b.call('probe', 'f')['rows']
            a.call('close', 'f')
            b.call('close', 'f')
            for row in rows:  # l_pid: whether it is A's; an unlocked answer carries none
                for j in (1, 2):
                    pid = row[j][3]
                    row[j][3] = None if row[j][0] == 'U' else ('A' if pid == a.pid else ('0' if pid == 0 else 'other %d' % pid))
            result[name] = {'ops': rcs, 'rows': rows}
    finally:
        a.close(); b.close()
    return result


def runs(rows):  # consecutive bytes with the same (kind, ref, got) difference
    out, prev = [], None
    for x, key in rows:
        if prev and prev[2] == key and prev[1] == x - 1:
            prev[1] = x
        else:
            prev = [x, x, key]
            out.append(prev)
    return out


def compare(ref, got, label):
    lines, total, diffs = [], 0, 0
    for name, _ in STATES:
        r, g = ref[name], got[name]
        d = []
        if r['ops'] != g['ops']:
            d.append('  A ops: reference %s, EFS %s' % (r['ops'], g['ops']))
        per = {}
        for rr, gg in zip(r['rows'], g['rows']):
            assert rr[0] == gg[0]
            for j, kind in ((1, 'GETLK write probe'), (2, 'GETLK read probe'), (3, 'SETLK write probe'), (4, 'SETLK read probe')):
                total += 1
                if rr[j] != gg[j]:
                    diffs += 1
                    per.setdefault(kind, []).append((rr[0], (json.dumps(rr[j]), json.dumps(gg[j]))))
        for kind, rows in per.items():
            for lo, hi, (rv, gv) in runs(rows):
                d.append('  byte %s %s: reference %s, EFS %s' % (lo if lo == hi else '%d-%d' % (lo, hi), kind, rv, gv))
        lines.append('%s %s: %s' % (label, name, 'same as the reference at all %d probes' % (4 * PROBE) if not d else
                                    '%d differing lines' % len(d)))
        lines.extend(d)
    lines.append('%s: %d of %d probes differ from the reference' % (label, diffs, total))
    return lines, diffs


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
    ref = run_states(refdir, refdir, 'ref')
    (out / 'reference.json').write_text(json.dumps(ref, indent=1))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    K.EFSD, K.FUSE = where / 'efsd', where / 'efs-fuse'
    work, c = w.cluster(K, where, env, '2G')
    mounts, report = [], []
    try:
        mounts = [K.Mount(c, 1, 'mnta'), K.Mount(c, 2, 'mntb')]
        for layout in layouts:
            got = run_states(mounts[0].path, mounts[1].path if layout == 'two' else mounts[0].path, layout)
            (out / ('efs-%s.json' % layout)).write_text(json.dumps(got, indent=1))
            lines, _ = compare(ref, got, 'layout %s' % layout)
            report += lines
    finally:
        for m in mounts:
            m.close()
        w.finish(c, work, out)
        (out / 'report.txt').write_text('\n'.join(report) + '\n')
        print('\n'.join(report))


if __name__ == '__main__':
    main()
