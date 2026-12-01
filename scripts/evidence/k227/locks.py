#!/usr/bin/env python3
"""K227 and K228, a second witness: fcntl() record locks through a mounted filesystem.

  locks.py run <built tree> <out> <partial|open> <rounds>    three members on loopback TCP, one and two mounts
  locks.py local <dir> <partial|open> <rounds>               the same calls on a local filesystem (the reference)

partial: process A locks bytes 0-99 (F_WRLCK, F_SETLK) of a new file and unlocks a part of it (head, middle, tail, or
the whole range as the control); process B then asks F_SETLK for the pieces 0-24, 25-49, 50-74, 75-99 and for 100-124,
which A never locked, one at a time, releasing each it got.
open: process A holds a write lock on byte 0; process B waits for it in F_SETLKW; once B is seen asleep in fcntl(),
process C on B's mount calls open(), stat(), pread() and pwrite() (the last two on a descriptor opened before B
waited), and process D on the other mount, if there is one, calls open(). Then A unlocks and B's answer is read.
Every process is a separate python3 that makes one call per line it is given. EFS_EVIDENCE_PORTS=lo-hi for `run`;
stores are deleted with EFS_RUN_RM. Linux x86_64.
"""
import errno, fcntl, json, os, select, struct, subprocess, sys, time
from pathlib import Path

FLOCK = '@hhqqi0q'  # struct flock: l_type, l_whence, l_start, l_len, l_pid
TYPES = {'r': fcntl.F_RDLCK, 'w': fcntl.F_WRLCK, 'u': fcntl.F_UNLCK}
SYS_FCNTL = '72'
UNLOCKS = {'head': (0, 50), 'middle': (25, 50), 'tail': (50, 50), 'whole': (0, 100)}
PIECES = (0, 25, 50, 75, 100)


def worker():
    fds = {}
    for text in sys.stdin:
        cmd, *args = json.loads(text)
        start = time.monotonic()
        try:
            if cmd == 'open':
                name, path = args
                fds[name] = os.open(path, os.O_RDWR)
                out = {}
            elif cmd == 'lock':
                name, call, kind, at, n = args
                fcntl.fcntl(fds[name], getattr(fcntl, call), struct.pack(FLOCK, TYPES[kind], 0, at, n, 0))
                out = {}
            elif cmd == 'close':
                os.close(fds.pop(args[0]))
                out = {}
            elif cmd == 'stat':
                out = {'size': os.stat(args[0]).st_size}
            elif cmd == 'pread':
                out = {'bytes': len(os.pread(fds[args[0]], 16, 200))}
            elif cmd == 'pwrite':
                out = {'bytes': os.pwrite(fds[args[0]], b'x' * 16, 200)}
            out['rc'] = 0
        except OSError as e:
            out = {'rc': -1, 'errno': errno.errorcode.get(e.errno, str(e.errno))}
        out['s'] = round(time.monotonic() - start, 3)
        print(json.dumps(out), flush=True)


class Proc:
    def __init__(self):
        self.p = subprocess.Popen([sys.executable, '-u', __file__, 'worker'], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)

    def send(self, *cmd):
        self.p.stdin.write(json.dumps(cmd) + '\n')
        self.p.stdin.flush()

    def answer(self, deadline=180):
        assert select.select([self.p.stdout], [], [], deadline)[0], 'no answer in %d s' % deadline
        text = self.p.stdout.readline()
        assert text, 'a worker ended'
        return json.loads(text)

    def call(self, *cmd):
        self.send(*cmd)
        return self.answer()

    def ok(self, *cmd):
        got = self.call(*cmd)
        assert got['rc'] == 0, (cmd, got)
        return got

    def asleep_in_fcntl(self, deadline=30):
        end = time.monotonic() + deadline
        while time.monotonic() < end:
            base = Path('/proc/%d' % self.p.pid)
            state = (base / 'stat').read_text().rsplit(')', 1)[1].split()[0]
            if state in 'SD' and (base / 'syscall').read_text().split()[0] == SYS_FCNTL:
                return state
            time.sleep(0.01)
        raise AssertionError('the waiter was never seen asleep in fcntl()')

    def close(self):
        self.p.stdin.close()
        try:
            self.p.wait(timeout=60)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()


def word(got):
    return 'ok' if got['rc'] == 0 else got['errno']


def partial(a, b, first, second, n):  # n is unique in the cluster: a new file
    out = {}
    for what, (at, length) in UNLOCKS.items():
        name = 'p-%s-%s' % (what, n)
        (first / name).write_bytes(bytes(256))
        a.ok('open', 'f', str(first / name))
        b.ok('open', 'f', str(second / name))
        a.ok('lock', 'f', 'F_SETLK', 'w', 0, 100)
        held = b.call('lock', 'f', 'F_SETLK', 'w', 0, 100)  # the lock is seen by B at all
        unlock = a.call('lock', 'f', 'F_SETLK', 'u', at, length)
        got = {}
        for p in PIECES:
            got[p] = word(b.call('lock', 'f', 'F_SETLK', 'w', p, 25))
            if got[p] == 'ok':
                b.ok('lock', 'f', 'F_SETLK', 'u', p, 25)
        a.ok('lock', 'f', 'F_SETLK', 'u', 0, 100)  # leave nothing locked: before K226 close() releases nothing
        a.ok('close', 'f')
        b.ok('close', 'f')
        right = {p: 'ok' if p >= 100 or at <= p < at + length else 'EAGAIN' for p in PIECES}
        out[what] = {'before': word(held), 'unlock': word(unlock), 'pieces': got,
                     'as_posix': word(held) == 'EAGAIN' and unlock['rc'] == 0 and got == right}
    return out


def blocked_open(a, b, c, d, holder, waiter, other, n):
    name = 'o-%s' % n
    (holder / name).write_bytes(bytes(256))
    a.ok('open', 'f', str(holder / name))
    b.ok('open', 'f', str(waiter / name))
    c.ok('open', 'early', str(waiter / name))
    a.ok('lock', 'f', 'F_SETLK', 'w', 0, 1)
    b.send('lock', 'f', 'F_SETLKW', 'w', 0, 1)
    out = {'waiter_state': b.asleep_in_fcntl()}
    out['stat'] = c.call('stat', str(waiter / name))
    out['pread'] = c.call('pread', 'early')
    out['pwrite'] = c.call('pwrite', 'early')
    if other:
        out['open_other_mount'] = d.call('open', 'g', str(other / name))
        if out['open_other_mount']['rc'] == 0:
            d.ok('close', 'g')
    out['open_waiter_mount'] = c.call('open', 'late', str(waiter / name))
    out['waiter_still_blocked'] = not select.select([b.p.stdout], [], [], 0)[0]
    out['unlock'] = a.call('lock', 'f', 'F_SETLK', 'u', 0, 1)
    out['waiter'] = b.answer()
    if out['open_waiter_mount']['rc'] == 0:
        c.ok('close', 'late')
    c.ok('close', 'early')
    if out['waiter']['rc'] == 0:
        b.ok('lock', 'f', 'F_SETLK', 'u', 0, 1)
    a.ok('close', 'f')
    b.ok('close', 'f')
    return out


def series(mode, mounts, rounds, record, tag):
    """mounts: (holder's, waiter's or B's, the third party's other mount or None)."""
    procs = [Proc() for _ in range(4)]
    try:
        for r in range(rounds):
            n = '%s-%d' % (tag, r)
            if mode == 'partial':
                got = partial(procs[0], procs[1], mounts[0], mounts[1], n)
            else:
                got = blocked_open(*procs, mounts[0], mounts[1], mounts[2], n)
            record.append(got)
            print('round', r, json.dumps(got), flush=True)
    finally:
        for p in procs:
            p.close()


def summary(mode, rounds):
    out = []
    if mode == 'partial':
        for what in UNLOCKS:
            got = [r[what] for r in rounds]
            shapes = {}
            for g in got:
                key = 'before %s, unlock %s, then %s' % (g['before'], g['unlock'], ' '.join(
                    '%s:%s' % (p, v) for p, v in g['pieces'].items()))
                shapes[key] = shapes.get(key, 0) + 1
            out.append('  unlock %-6s as POSIX %d of %d; %s' % (
                what, sum(g['as_posix'] for g in got), len(got), '; '.join('%d x [%s]' % (v, k)
                                                                          for k, v in shapes.items())))
    else:
        for call in ('open_waiter_mount', 'open_other_mount', 'stat', 'pread', 'pwrite', 'waiter'):
            got = [r[call] for r in rounds if call in r]
            if not got:
                continue
            words = {}
            for g in got:
                words[word(g)] = words.get(word(g), 0) + 1
            out.append('  %-18s %s; %.3f to %.3f s' % (call, ', '.join(
                '%s %d of %d' % (k, v, len(got)) for k, v in words.items()),
                min(g['s'] for g in got), max(g['s'] for g in got)))
        out.append('  waiter still blocked after the calls: %d of %d' % (
            sum(r['waiter_still_blocked'] for r in rounds), len(rounds)))
    return '\n'.join(out)


def main():
    if sys.argv[1] == 'worker':
        return worker()
    kind, where, out = sys.argv[1], Path(sys.argv[2]).resolve(), None
    if kind == 'local':
        mode, rounds = sys.argv[3], int(sys.argv[4])
        record = []
        series(mode, (where, where, None), rounds, record, 'local')
        print('local %s: %d rounds\n%s' % (mode, len(record), summary(mode, record)))
        return
    assert kind == 'run' and 'EFS_EVIDENCE_PORTS' in os.environ
    out, mode, rounds = Path(sys.argv[3]).resolve(), sys.argv[4], int(sys.argv[5])
    assert mode in ('partial', 'open')
    for sub in ('tests', 'scripts/evidence/two-restart'):
        sys.path.insert(0, str(where / sub))
    import k33_daemons as K
    import window as w
    assert K.fuse_ok(), 'FUSE unavailable'
    out.mkdir(parents=True)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    K.EFSD = where / 'efsd'
    result = {'mode': mode, 'mounts': {}}
    work, c = w.cluster(K, where, env, '2G')
    mounts = []
    try:
        mounts = [K.Mount(c, 1, 'mnta'), K.Mount(c, 2, 'mntb')]
        one, two = mounts[0].path, mounts[1].path
        # one mount: every process on mount a. two mounts, partial: A on a, B on b; open: A and D on b, B and C on a
        for label, trio in (('one mount', (one, one, None)),
                            ('two mounts', (one, two, None) if mode == 'partial' else (two, one, two))):
            record = result['mounts'].setdefault(label, [])
            series(mode, trio, rounds, record, label.split()[0])
            (out / 'result.json').write_text(json.dumps(result, indent=1))
    finally:
        for m in mounts:
            m.close()
        w.finish(c, work, out)
        (out / 'result.json').write_text(json.dumps(result, indent=1))
        for label, record in result['mounts'].items():
            print('%s %s: %d of %d rounds\n%s' % (mode, label, len(record), rounds,
                                                 summary(mode, record) if record else ''), flush=True)


if __name__ == '__main__':
    main()
