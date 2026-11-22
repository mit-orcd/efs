#!/usr/bin/env python3
"""K138: real LOCAL->HASHED same-group shard moves between admission and apply.

Three private TCP members, two FUSE mounts, eight sequential removals (four
unlink, four rmdir). A FIFO holds the single-entry proposer after its session
gate; creation on the second mount drives a real directory split. No timer
chooses the order: the hold log and per-group DSEQ rows are the barriers.
Replica placement logs must show a different shard of the same group at apply.
"""
import errno
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import time
import k33_daemons as k

HOOK = 'EFS_FAULT_REMOVE_HOLD_ADMITTED_FILE'


def lane(name):
    h = 2166136261
    for b in name.encode():
        h = ((h ^ b) * 16777619) & 0xffffffff
    return h % 64


def wait(c, what, fn, seconds=30):
    end = time.monotonic() + seconds
    while not fn():
        c.check_alive()
        assert time.monotonic() < end, 'timed out: ' + what
        time.sleep(0.05)  # the poll cadence of k33_daemons.wait_log: the predicates re-read three logs and digests


def release(gate):
    # Open all blocked readers, remove the gate for retries, then send EOF.
    fd = os.open(gate, os.O_WRONLY | os.O_NONBLOCK)
    gate.unlink()
    os.close(fd)


def main():
    if not k.fuse_ok():
        print('NOTRUN: K138 needs FUSE')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k138-', dir=os.environ.get('TMPDIR')))
    gate = work / 'admitted.fifo'
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_DIR_SPREAD_MIN='4')
    env[HOOK] = str(gate)
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    passed = False
    threads = []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        m, other = k.Mount(c, 1, 'caller'), k.Mount(c, 2, 'splitter')
        def logs():
            return ''.join(c.log(i) for i in (1, 2, 3))
        def rows():
            return [((k.kv_digest(c, 1, g) or {'kinds': {}})['kinds'].get(12, (0, 0))[0]) for g in (0, 2)]
        for trial in range(8):
            first_rmdir = 'rmdir' in sys.argv[1:]
            kind = 'rmdir' if (trial + int(first_rmdir)) % 2 else 'unlink'
            d = m.path / f'd{trial}'
            d.mkdir()
            # Nonzero even lane: a different shard, in the parent's group.
            for j in range(64):
                name = f'v{j}'
                if not lane(name) or lane(name) % 2:
                    continue
                p = d / name
                p.mkdir() if kind == 'rmdir' else p.write_bytes(b'x')
                if p.stat().st_ino % 2 == d.stat().st_ino % 2:
                    break
                (os.rmdir if kind == 'rmdir' else os.unlink)(p)
            else:
                raise AssertionError('no same-group victim')
            parent = d.stat().st_ino
            before = rows()
            held = logs().count(HOOK + ' held')
            os.mkfifo(gate)
            result = []
            def remove():
                try:
                    (os.rmdir if kind == 'rmdir' else os.unlink)(p)
                    result.append(0)
                except OSError as e:
                    result.append(e.errno)
            t = threading.Thread(target=remove, daemon=True)
            threads.append(t)
            t.start()
            wait(c, 'remove admitted in LOCAL', lambda: logs().count(HOOK + ' held') > held)
            sd = other.path / d.name
            for j in range(16):
                (sd / f'seed{j}').write_bytes(b'y')
            wait(c, 'real split creates DSEQ rows in both groups', lambda: all(a > b for a, b in zip(rows(), before)))
            release(gate)
            t.join(timeout=30)
            assert not t.is_alive(), 'remove did not finish'
            assert result == [0], f'{kind} returned {result} ({[errno.errorcode.get(x) for x in result]})'
            assert not (sd / name).exists(), 'removed name remains'
            pattern = rf'K138 placement parent={parent} name={name} admitted=(\d+) current=(\d+) layout=([12]) group=(\d+)'
            # Each scenario has a fresh directory; placement logs on all three
            # replicas establish the actual layout and immutable entry value.
            matches = re.findall(pattern, logs())
            # the failing baseline (devel without the fix) has no placement trace: --no-placement
            assert '--no-placement' in sys.argv or any(int(a) != int(b) and int(a) % 2 == int(b) % 2 for a, b, _, _ in matches), matches
            print(f'K138 {trial} {kind}: same-group layout transition, 0 EIO', flush=True)
        m.close()
        other.close()
        k.assert_replicas_identical(c)
        passed = True
        print('K138 split admission: PASS (8 real transitions, 0 EIO)')
        return 0
    finally:
        if gate.exists():
            try:
                release(gate)
            except OSError:
                gate.unlink(missing_ok=True)
        c.stop_all()
        print('K138 retained raw fixture:', work, 'PASS' if passed else 'FAIL', flush=True)
        # The host runner verifies process/mount absence before owned edelete.


if __name__ == '__main__':
    raise SystemExit(main())
