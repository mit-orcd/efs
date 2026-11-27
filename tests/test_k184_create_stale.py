#!/usr/bin/env python3
"""K184: a create the server answers STALE reaches the application as success or its true result, never EIO.

Three private TCP members, two FUSE mounts, tests/faults/efsd (`make tests/faults/efsd efs-fuse`). Directories spread
above 4 entries and their migration is held (EFS_FAULT_DIR_SERVE_FILE without its .arm file), so they stay SPLITTING
and a create on an odd dir lane runs as a transaction. Each case holds one create of mount `a` at a server FIFO, changes
the directory from mount `b`, and releases it.

  moved     held before the submit reads its route, in a LOCAL directory; `b` pushes it into SPLITTING, so the pinned
            dentry shard is wrong for good: the server seals that identity and the client creates under a new one.
  conflict  held after the transaction captured its shard's allocator; `b` creates another name of the same lane, so
            the PREPARE is STALE with nothing recorded: the client resends the same identity.
  same      held at the transaction's entry, after the name was looked up as absent; `b` creates the same name:
            `a` (O_EXCL) gets EEXIST, and `b`'s file and bytes stay.
  split     held in a LOCAL directory after its route was checked, before the log entry; `b` pushes the directory into
            SPLITTING and starts an O_EXCL create of the same name, held after it found the name absent. The old log
            entry writes nothing, `a` succeeds under a new identity and `b` gets EEXIST: one success, one entry.

usage: test_k184_create_stale.py [moved] [conflict] [same] [split]   (default: all). Exit 0: PASS. In `make test-long`.
"""
import errno
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import traceback
import k33_daemons as k
from test_k154_foreign_retry import lane, wait

HOOKS = {'moved': 'EFS_FAULT_CREATE_HOLD_RETAINED_FILE',
         'conflict': 'EFS_FAULT_CREATE_HOLD_CAPTURED_FILE',
         'same': 'EFS_FAULT_CREATE_HOLD_TXN_FILE',
         'split': 'EFS_FAULT_CREATE_HOLD_LOCAL_FILE'}


def run_case(case, c, a, b, gate):
    logs = lambda: ''.join(c.log(i) for i in (1, 2, 3))
    d = a.path / case
    d.mkdir()
    seeds = [f'seed{j}' for j in range(4 if case in ('moved', 'split') else 5)]  # 5 entries > 4: SPLITTING
    for s in seeds:
        (d / s).write_bytes(b'')
    # a lane other than 0 moves the dentry shard at the split; an odd lane puts it in the other Raft group
    names = [f't{j}' for j in range(4096)]
    target = next(n for n in names if lane(n) % 2 == 1)
    other = {'moved': ['spread0', 'spread1'],
             'conflict': [next(n for n in names if n != target and lane(n) == lane(target))],
             'same': [target],
             'split': ['spread0']}[case]
    held = f'host-fault: {HOOKS[case]} held'
    os.mkfifo(gate)
    result, writer, rival_result, rival_writer = [], None, [], None
    rival_gate = gate.with_name('same.fifo')  # split only: the rival is held at the transaction's entry

    def attempt(op):
        try:
            op()
            return 'ok'
        except OSError as e:
            return errno.errorcode.get(e.errno, str(e.errno))

    def exclusive(path, data):
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        os.write(fd, data)
        os.close(fd)

    t = threading.Thread(target=lambda: result.append(attempt(lambda: exclusive(d / target, b'mine'))), daemon=True)
    rival = threading.Thread(target=lambda: rival_result.append(
        attempt(lambda: exclusive(b.path / case / target, b'other'))), daemon=True)
    try:
        t.start()
        wait(c, f'{case}: the create is held', lambda: held in logs())
        writer = os.open(gate, os.O_WRONLY)  # the held reader is now in read()
        gate.unlink()                        # every later create passes
        for n in other:
            (b.path / case / n).write_bytes(b'other')
        if case == 'split':
            os.mkfifo(rival_gate)
            rival.start()
            wait(c, 'split: the rival create is held', lambda: f"host-fault: {HOOKS['same']} held" in logs())
            rival_writer = os.open(rival_gate, os.O_WRONLY)
            rival_gate.unlink()
        assert t.is_alive() and not result, f'{case}: the held create returned early: {result}'
    finally:
        gate.unlink(missing_ok=True)
        if writer is not None:
            os.write(writer, b'1')
            os.close(writer)
        if rival_writer is not None:
            t.join(timeout=60)  # the held create finishes while the rival is still held
            os.write(rival_writer, b'1')
            os.close(rival_writer)
            rival.join(timeout=60)
        if case == 'split':
            rival_gate.unlink(missing_ok=True)
    t.join(timeout=60)
    assert not t.is_alive() and not rival.is_alive(), f'{case}: a create did not return'
    after = {}
    if case == 'moved':
        # The mount keeps working. An abandoned identity stays the oldest in the client's 16-slot receipt window, so
        # later operations answer EBUSY only once they have used up the window (unfixed: the sixth later create).
        for name in [f'after{j}' for j in range(17)] + ['after-dir']:
            path = d / name
            after[name] = attempt(path.mkdir if name == 'after-dir' else lambda: path.write_bytes(b''))
            if after[name] != 'ok':
                break
        print(f'K184 moved: create -> {result}, then {list(after.values()).count("ok")} of 18 later operations on '
              f'the same mount ok, last {list(after.items())[-1]}', flush=True)
    listing = sorted(os.listdir(b.path / case))
    want = sorted(set(seeds + other + [target] + list(after)))
    expect = 'EEXIST' if case == 'same' else 'ok'
    content = (b.path / case / target).read_bytes() if target in listing else None
    if case == 'split':
        print(f'K184 split: two O_EXCL creates -> {result} and {rival_result}, {listing.count(target)} entries listed',
              flush=True)
    assert result == [expect], f'{case}: create returned {result}, want {expect} (content now {content!r})'
    blocked = {n: v for n, v in after.items() if v != 'ok'}
    assert not blocked, f'{case}: the mount answered {blocked} afterwards'
    if case == 'split':
        assert rival_result == ['EEXIST'], \
            f'split: the second O_EXCL create returned {rival_result}, want EEXIST (content now {content!r})'
    assert listing == want, f'{case}: directory holds {listing}, want {want}'
    assert content == (b'other' if case == 'same' else b'mine'), f'{case}: {target} holds {content!r}'
    inos = [os.stat(b.path / case / n).st_ino for n in listing]
    assert len(set(inos)) == len(inos), f'{case}: two names share an inode: {list(zip(listing, inos))}'
    # the case really took the answer it is about
    if case == 'moved':
        assert 'create-retained route moved' in logs(), 'moved: the submit never met a moved route'
    if case == 'conflict':
        assert 'rc=-14 probe=0' in a.text(), 'conflict: the submit was never answered STALE'
    if case == 'split':
        assert 'raft-host: apply create rc=-14' in logs(), 'split: no log entry was refused as stale'
    print(f'K184 {case}: create -> {result[0]}, {len(listing)} names, one each PASS', flush=True)


def main():
    if not k.fuse_ok():
        print('NOTRUN: K184 needs FUSE')
        return 0
    cases = sys.argv[1:] or list(HOOKS)
    work = Path(tempfile.mkdtemp(prefix='efs-k184-', dir=os.environ.get('TMPDIR')))
    serve = work / 'hold-migration'
    serve.touch()
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_DIR_SPREAD_MIN='4', EFS_FAULT_DIR_SERVE_FILE=str(serve))
    env.update({hook: str(work / f'{case}.fifo') for case, hook in HOOKS.items()})
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    failed = []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        a = k.Mount(c, 1, 'a', env=dict(c.env, EFS_OPID_TRACE='1'))
        b = k.Mount(c, 2, 'b')
        for case in cases:
            try:
                run_case(case, c, a, b, work / f'{case}.fifo')
            except Exception:
                traceback.print_exc()
                failed.append(case)
                print(f'K184 {case} FAIL', flush=True)
        a.close()
        b.close()
        if not failed:
            k.assert_replicas_identical(c)
    finally:
        c.stop_all()
        if failed or sys.exc_info()[0]:
            print('K184 kept the work directory', work, flush=True)
        else:
            shutil.rmtree(work, ignore_errors=True)
    print('K184 create STALE', 'FAIL ' + ' '.join(failed) if failed else 'PASS', flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
