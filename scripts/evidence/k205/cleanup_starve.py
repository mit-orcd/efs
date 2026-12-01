#!/usr/bin/env python3
"""K205: a revoke cleanup step that stays refused at one metadata shard, and what happens to the dead mount's other
append reservations.

Mount A appends to F1 and F2 (inode shards s1 < s2 of one revoke unit: same s // 64, same s % 2), publishes one record
of each, appends a second one and is SIGKILLed with it unpublished. The test-only hold "cleanup <s1>"
(EFS_FAULT_APPEND_HOLD_FILE, tests/faults/efsd) answers A's append cleanup step at shard s1 alone with a certified
"another session's OPEN append" wait. Then, on three loopback members: the operator's `raft-session fence A`, mount B's
O_APPEND write() to F2, a second fence with the hold, a third without it, and `cleanup-leases` and `cleanup-appends` per
shard.

With `natural N` there is no hold: for N rounds a new mount A appends to F1 and publishes, appends to F2 twice with the
second record unpublished, and is killed, while mount B appends to F1 without pause; each round prints the fence's exit
and time and what is left on F2.

Prints what it measures and asserts only the setup, so the same script reads the old and the new behaviour. About 90 s.
Linux with FUSE; EFS_EVIDENCE_PORTS=LOW-HIGH on a shared host; from a built tree:
    make efsd efs-fuse efs-mgmt tests/faults/efsd && python3 scripts/evidence/k205/cleanup_starve.py [natural 20]
"""
import errno
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
from k33_daemons import Cluster, Mount, MGMT, fuse_ok  # noqa: E402

REC = 4096


def body(who, i):
    return (f'{who}{i:06d}'.encode() * 600)[:REC]


def natural(c, env, b, n1, n2, ino, rounds):
    stop, wrote, failed = threading.Event(), [0], []

    def appender():
        while not stop.is_set():
            try:
                fd = os.open(b.path / n1, os.O_WRONLY | os.O_APPEND)
                try:
                    os.write(fd, body('B', wrote[0]))
                    wrote[0] += 1
                finally:
                    os.close(fd)
            except OSError as e:
                failed.append(errno.errorcode[e.errno])

    thread = threading.Thread(target=appender)
    thread.start()
    clean = 0
    try:
        for r in range(rounds):
            a = Mount(c, 1, f'A{r}')
            uuid = re.search(r'session uuid=([0-9a-f]{32})', a.text()).group(1)
            fds = [os.open(a.path / n, os.O_WRONLY | os.O_APPEND) for n in (n1, n2)]
            for fd in fds:
                os.write(fd, body('A', r))
                os.fsync(fd)
            os.write(fds[1], body('A', r))  # unpublished: F2 keeps an OPEN reservation
            before = wrote[0]
            a.closing = True
            a.p.kill()
            a.p.wait()
            t = time.monotonic()
            p = subprocess.run([str(MGMT), 'raft-session', c.ep(1), 'fence', uuid], env=env, capture_output=True,
                               text=True, timeout=180)
            dt = time.monotonic() - t
            q = subprocess.run([str(MGMT), 'raft-append-holders', c.ep(1), str(ino[n2])], env=env,
                               capture_output=True, text=True, timeout=60)
            held = re.search(r'open_rows=(\d+)', q.stdout).group(1)
            clean += p.returncode == 0 and held == '0'
            print(f'round {r + 1}: fence exit {p.returncode} after {dt:.2f} s, F2 open_rows={held}, B appends to F1 '
                  f'during the fence {wrote[0] - before}', flush=True)
            for line in p.stderr.splitlines():
                print('    ' + line)
            a.close()
    finally:
        stop.set()
        thread.join(timeout=120)
    print(f'natural: {clean} of {rounds} rounds cleaned by the first fence; B appended {wrote[0]} records, '
          f'{len(failed)} failed calls {sorted(set(failed))}', flush=True)


def main():
    if not fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3, /dev/fuse, efs-fuse)')
        return 1
    work = Path(tempfile.mkdtemp(prefix='efs-k205-starve-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    hold = work / 'hold'
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_APPEND_HOLD_FILE=str(hold))
    c = Cluster(work, 'c', [1, 2, 3], env)
    done = False
    try:
        c.start(1)
        c.start(2, join=1)
        c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members', timeout=60)
        c.wait_members([1, 2, 3], 3)
        b = Mount(c, 2, 'B')
        units, pair = {}, None
        for n in range(2000):
            (b.path / f'd{n}').mkdir()  # a file takes its directory's shard
            name = f'd{n}/f'
            (b.path / name).touch()
            shard = (b.path / name).stat().st_ino & 0xFFF
            other = units.setdefault((shard // 64, shard % 2), (shard, name))
            if other[0] != shard:
                pair = sorted([other, (shard, name)])
                break
        assert pair, f'no two files in one unit; shards seen: {sorted(v[0] for v in units.values())[:20]}'
        (s1, n1), (s2, n2) = pair
        ino = {n: (b.path / n).stat().st_ino for n in (n1, n2)}
        if sys.argv[1:2] == ['natural']:
            natural(c, env, b, n1, n2, ino, int(sys.argv[2]))
            done = True
            return 0
        print(f'inodes F1={ino[n1]} F2={ino[n2]}', flush=True)
        a = Mount(c, 1, 'A')
        uuid = re.search(r'session uuid=([0-9a-f]{32})', a.text()).group(1)
        fds = [os.open(a.path / n, os.O_WRONLY | os.O_APPEND) for n in (n1, n2)]
        for fd in fds:
            os.write(fd, body('A', 0))
        for fd in fds:
            os.fsync(fd)
        for fd in fds:
            os.write(fd, body('A', 1))
        a.closing = True
        a.p.kill()
        a.p.wait()
        print(f'F1={n1} shard {s1}, F2={n2} shard {s2}; A={uuid} killed with one unpublished record on each', flush=True)

        def run(*args):
            t = time.monotonic()
            p = subprocess.run([str(MGMT), *args], env=env, capture_output=True, text=True, timeout=180)
            return p.returncode, (p.stderr + p.stdout).strip(), time.monotonic() - t

        def holders(label):
            for n in (n1, n2):
                rc, out, _ = run('raft-append-holders', c.ep(1), str(ino[n]))
                assert rc == 0, out
                m = re.search(r'holders=(\d+) more=\d+ open_rows=(\d+)', out)
                e = re.search(r'holder uuid=[0-9a-f]{32} epoch=(\d+)', out)
                print(f'  [{label}] {"F1" if n == n1 else "F2"}: holders={m.group(1)} open_rows={m.group(2)}'
                      + (f' epoch={e.group(1)}' if e else ''), flush=True)

        def fence(label):
            rc, out, dt = run('raft-session', c.ep(1), 'fence', uuid)
            print(f'{label}: exit {rc} after {dt:.1f} s', flush=True)
            for line in out.splitlines():
                print('    ' + line)
            return out

        def append_b(label, n, who):
            before = len(b.text())
            t = time.monotonic()
            fd = os.open(b.path / n, os.O_WRONLY | os.O_APPEND)
            try:
                got = f'returned {os.write(fd, body("B", who))}'
            except OSError as e:
                got = f'{errno.errorcode[e.errno]}'
            finally:
                try:
                    os.close(fd)
                except OSError as e:
                    got += f', close() {errno.errorcode[e.errno]}'
            print(f'{label}: B write(O_APPEND) on {"F1" if n == n1 else "F2"} {got} after '
                  f'{time.monotonic() - t:.1f} s', flush=True)
            for line in b.text()[before:].splitlines():
                if 'append-foreign-open' in line:
                    print('    ' + line[line.index('append-foreign-open'):])

        holders('before the fence')
        hold.write_text(f'cleanup {s1}\n')
        out = fence('first fence, F1 shard held')
        m = re.search(r'session cleanup incomplete: epoch=(\d+) shard=(\d+)', out)
        old = m.group(1) if m else None
        holders('after the first fence')
        append_b('after the first fence', n2, 1)
        fence('second fence, F1 shard still held')
        holders('after the second fence')
        hold.unlink()
        fence('third fence, hold released')
        holders('after the third fence')
        append_b('after the third fence', n2, 2)
        if old:
            for s in (s2, s1):
                for op in ('cleanup-leases', 'cleanup-appends'):
                    rc, out, dt = run('raft-session', c.ep(1), op, uuid, old, str(s))
                    print(f'{op} epoch {old} shard {s}: exit {rc} after {dt:.1f} s | {out}', flush=True)
                    holders(f'after {op} shard {s}')
        append_b('at the end', n2, 3)
        append_b('at the end', n1, 4)
        for n in (n1, n2):
            data = (b.path / n).read_bytes()
            print(f'{"F1" if n == n1 else "F2"}: size {len(data)}, records '
                  f'{[data[i:i + 7].decode(errors="replace") for i in range(0, len(data), REC)]}')
        done = True
        return 0
    finally:
        c.stop_all()
        if done:
            shutil.rmtree(work, ignore_errors=True)
        else:
            print(f'kept {work}', flush=True)


if __name__ == '__main__':
    sys.exit(main())
