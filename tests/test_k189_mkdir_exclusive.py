#!/usr/bin/env python3
"""K189: of two creations of one name, one succeeds and the other returns EEXIST.

Three private TCP members, FUSE mounts `a` and `b`, tests/faults/efsd (`make tests/faults/efsd efs-fuse`). Directories
spread above 4 entries and their migration is held (EFS_FAULT_DIR_SERVE_FILE without its .arm file). `a` calls mkdir,
held at a server FIFO; `b` creates the same name; both are released. The state is read on a third mount, on member 3.

  root     mount root, a child placed in the other Raft group (a transaction). `a` is held after it found the name
           absent; `b` makes the directory and a file in it.
  file     the same, `a` held after it read the name's entry and before PREPARE; `b` creates a file with O_EXCL.
  spread   `a` is held in a LOCAL directory before its log entry; the directory starts to split; `b`'s mkdir is held
           after it found the name absent; `a`, then `b`, run on.
  intent   mount root: `b`'s symlink() is held before its log entry; `a`'s mkdir is held with its PREPARE of the name
           pending; the log entry applies under that intent and is answered busy; `a` runs on.
  link     mount root: `a` calls link() instead, held after it found the name absent; `b` creates a file with O_EXCL.

Not in the default set, because it fails today (open; docs/status/2026-11/k189-name-matrix-20261127.md, family C):

  late     mount root: `a`'s transaction is held with the LOCAL layout it read; the root starts to split; `b` mkdirs
           the same name, which now has another key.

usage: test_k189_mkdir_exclusive.py [root] [file] [spread] [intent] [link] [late]   (default: all but `late`, which
needs a run of its own). Exit 0: PASS. In `make test-long`.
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

DEFAULT = ('root', 'file', 'spread', 'intent', 'link')
ALONE = ('late',)
BUSY = -13  # EFS_ERR_BUSY
HOOKS = {'txn': 'EFS_FAULT_MKDIR_HOLD_TXN_FILE', 'captured': 'EFS_FAULT_MKDIR_HOLD_CAPTURED_FILE',
         'log': 'EFS_FAULT_MKDIR_HOLD_LOG_FILE', 'local': 'EFS_FAULT_CREATE_HOLD_LOCAL_FILE',
         'prepared': 'EFS_FAULT_NAME_HOLD_PREPARED_FILE', 'link': 'EFS_FAULT_LINK_HOLD_TXN_FILE'}


def attempt(op):
    try:
        op()
        return 'ok'
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))


class Gates:
    def __init__(self, c, work):
        self.c, self.work, self.writers = c, work, {}

    def path(self, kind):
        return self.work / f'{kind}.fifo'

    def count(self, kind):
        return sum(self.c.log(i).count(f'host-fault: {HOOKS[kind]} held') for i in (1, 2, 3))

    def hold(self, kind, thread):
        """start `thread` and return once it is held at `kind`; later arrivals at that hook pass"""
        before = self.count(kind)
        os.mkfifo(self.path(kind))
        thread.start()
        wait(self.c, f'held at {HOOKS[kind]}', lambda: self.count(kind) > before)
        self.writers[thread] = os.open(self.path(kind), os.O_WRONLY)  # the held reader is now in read()
        self.path(kind).unlink()

    def go(self, thread):
        fd = self.writers.pop(thread)
        os.write(fd, b'1')
        os.close(fd)

    def release(self, thread):
        self.go(thread)
        self.join(thread)

    def join(self, thread):
        thread.join(timeout=60)
        assert not thread.is_alive(), 'a held call did not return'

    def clear(self):
        for fd in self.writers.values():
            os.write(fd, b'1')
            os.close(fd)
        self.writers.clear()
        for kind in HOOKS:
            self.path(kind).unlink(missing_ok=True)


def pick(d, case):
    """a name whose mkdir takes the path the case is about: the Raft group of an inode is the parity of its number"""
    parent = os.stat(d).st_ino
    for j in range(4096):
        name = f'{case}{j}'
        if case == 'spread' and lane(name) % 2 != 1:  # after the split the entry's key is in the other group
            continue
        if case == 'late' and lane(name) == 0:  # lane 0 keeps the directory's own shard: the key must move
            continue
        if case == 'spread':
            return name
        (d / name).mkdir()
        child = os.stat(d / name).st_ino
        (d / name).rmdir()
        if child % 2 != parent % 2:
            return name
    raise AssertionError(f'{case}: no name puts the child in the other group')


def run_case(case, c, a, b, gates):
    logs = lambda: ''.join(c.log(i) for i in (1, 2, 3))
    rel = Path('spread') if case == 'spread' else Path()
    d = a.path / rel
    d.mkdir(exist_ok=True)
    name = pick(d, case)
    seeds = [f'seed{j}' for j in range(4)] if case == 'spread' else []
    for s in seeds:
        (d / s).write_bytes(b'')
    results = {}

    def call(who, op):
        return threading.Thread(target=lambda: results.__setitem__(who, attempt(op)), daemon=True)

    def split():  # the fifth entry starts the split: `spread` holds four seeds, the root of `late` nothing
        for j in range(1 if case == 'spread' else 5):
            (b.path / rel / f'split{j}').write_bytes(b'')

    def exclusive():
        fd = os.open(b.path / rel / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        os.write(fd, b'other')
        os.close(fd)

    def directory():
        (b.path / rel / name).mkdir()

    if case == 'link':
        (a.path / 'linksrc').write_bytes(b'source')
        ta = call('a', lambda: os.link(a.path / 'linksrc', a.path / name))
    else:
        ta = call('a', (a.path / rel / name).mkdir)
    kept = False  # a file was made in the directory the winner got
    if case in ('root', 'file', 'link'):
        gates.hold({'root': 'txn', 'file': 'captured', 'link': 'link'}[case], ta)
        tb = call('b', directory if case == 'root' else exclusive)
        tb.start()
        tb.join(timeout=60)
        assert results.get('b') == 'ok', f'{case}: the second call returned {results.get("b")} while `a` was held'
        if case == 'root':
            (b.path / name / 'inside').write_bytes(b'kept')
            kept = True
        gates.release(ta)
    elif case in ('spread', 'late'):
        gates.hold('log' if case == 'spread' else 'txn', ta)
        split()
        tb = call('b', directory)
        gates.hold('txn', tb)
        gates.release(ta)
        if results.get('a') == 'ok':
            (a.path / rel / name / 'inside').write_bytes(b'kept')
            kept = True
        gates.release(tb)
    else:  # intent
        tb = call('b', lambda: os.symlink('elsewhere', b.path / name))
        gates.hold('local', tb)
        gates.hold('prepared', ta)
        busy = logs().count('host-fault: name busy')
        gates.go(tb)
        wait(c, 'the symlink was answered busy, or returned',
             lambda: logs().count('host-fault: name busy') > busy or not tb.is_alive())
        gates.release(ta)
        gates.join(tb)

    won = sorted(w for w in results if results[w] == 'ok')
    fresh = k.Mount(c, 3, f'fresh-{case}')  # nothing about the name is cached here
    try:
        view = fresh.path / rel
        listing = os.listdir(view)
        dirs = sum((view / n).is_dir() and not (view / n).is_symlink() for n in set(listing))
        nlink = os.stat(view).st_nlink
        kind = 'dir' if (view / name).is_dir() and not (view / name).is_symlink() else \
            'symlink' if (view / name).is_symlink() else 'file'
        inside = attempt(lambda: (view / name / 'inside').read_bytes()) if kept else '-'
        print(f'K189 {case}: a={results.get("a")} b={results.get("b")}; {name} is a {kind}, listed '
              f'{listing.count(name)} time(s), file made inside: {inside}; parent st_nlink {nlink} with {dirs} '
              f'subdirectories', flush=True)
        assert sorted(results.values()) == ['EEXIST', 'ok'], f'{case}: want one success and one EEXIST: {results}'
        assert listing.count(name) == 1 and len(listing) == len(set(listing)), f'{case}: directory holds {listing}'
        assert nlink == 2 + dirs, f'{case}: parent st_nlink {nlink}, want {2 + dirs}'
        if won == ['b'] and case in ('file', 'link'):
            assert kind == 'file' and (view / name).read_bytes() == b'other', f'{case}: {name} is a {kind}'
            if case == 'link':
                assert os.stat(view / 'linksrc').st_nlink == 1, 'link: the source gained a link it has no name for'
        else:
            assert kind == ('symlink' if case == 'intent' and won == ['b'] else 'dir'), f'{case}: {name} is a {kind}'
        if kept:
            assert (view / name / 'inside').read_bytes() == b'kept', f'{case}: the winner\'s file is gone'
        assert set(seeds) <= set(listing), f'{case}: seeds missing from {listing}'
    finally:
        fresh.close()
    # the case really took the branch it is about
    refused = lambda stage: any(f'raft-host: mkdir parent=' in x and f'name={name} rc=-14 ' in x and
                                f'stage={stage} ' in x for x in logs().splitlines())
    if case == 'root':
        assert refused(8), 'root: the held mkdir was not refused where it read the entry'
    if case == 'file':
        assert refused(9), 'file: the held mkdir was not refused at its PREPARE'
    if case == 'spread':
        assert any('raft-host: apply create rc=-14 ' in x and x.endswith(f'name={name}') for x in logs().splitlines()), \
            'spread: no log entry was refused as stale'
    if case == 'intent':
        assert any(f'raft-host: apply create rc={BUSY} ' in x and x.endswith(f'name={name}')
                   for x in logs().splitlines()), 'intent: no log entry was refused as busy'
    print(f'K189 {case} PASS', flush=True)


def main():
    if not k.fuse_ok():
        print('NOTRUN: K189 needs FUSE')
        return 0
    cases = sys.argv[1:] or list(DEFAULT)
    assert set(cases) <= set(DEFAULT + ALONE) and (len(cases) == 1 or not set(cases) & set(ALONE)), __doc__
    work = Path(tempfile.mkdtemp(prefix='efs-k189-', dir=os.environ.get('TMPDIR')))
    serve = work / 'hold-migration'
    serve.touch()
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_DIR_SPREAD_MIN='4', EFS_FAULT_DIR_SERVE_FILE=str(serve))
    env.update({hook: str(work / f'{kind}.fifo') for kind, hook in HOOKS.items()})
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    gates = Gates(c, work)
    failed = []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        a, b = k.Mount(c, 1, 'a'), k.Mount(c, 2, 'b')
        for case in cases:
            try:
                run_case(case, c, a, b, gates)
            except Exception:
                traceback.print_exc()
                failed.append(case)
                print(f'K189 {case} FAIL', flush=True)
            finally:
                gates.clear()
        a.close()
        b.close()
        k.assert_replicas_identical(c)
        print('K189 replicas identical', flush=True)
    finally:
        c.stop_all()
        if failed or sys.exc_info()[0]:
            print('K189 kept the work directory', work, flush=True)
        else:
            shutil.rmtree(work, ignore_errors=True)
    print('K189 mkdir exclusive', 'FAIL ' + ' '.join(failed) if failed else 'PASS', flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
