#!/usr/bin/env python3
"""K189 name matrix: two calls that make one name, every ordered pair, the first held inside the server.

Calls: open(O_CREAT|O_EXCL), mknod, mkdir, symlink, link, rename onto the name (the source is a regular file in
another directory). `a` (mount on member 1) is held at a server FIFO, `b` (member 2) makes the same name; `a` is
released once `b` returned, or once the server answered `b` busy. The state is read on a new mount on member 3.

Asserted, for either order of the two calls (they overlap): of link/mkdir/mknod/open/symlink pairs exactly one
succeeds and the other returns EEXIST. rename replaces the name (success) unless the name is a directory (EISDIR); a
call after a successful rename returns EEXIST. The entry is the object of the call that comes last among the
successful ones; the directory lists exactly the expected names, once; the directory's st_nlink is 2 + its
subdirectories; a link source has st_nlink 2 exactly if the name is its link; a rename source is gone exactly if its
rename succeeded. At the end of a run the three replicas are identical.

Shapes (where the name is):
  root          the mount root, LOCAL
  nested        a LOCAL directory below the root, never split
  splitting     a directory that is SPLITTING (its migration held), the name's dir lane in the other Raft group
  split-during  `a` held while the directory is LOCAL, the directory starts to split, then `b`
  hashed        a directory whose split finished (open, mknod, symlink: the log entry carrying the captured parent)
  root-during   as split-during, for the mount root; one new cluster per cell

Hold points of `a`: log/propose = after the lookup, before the log entry; txn = after the lookup, before the
transaction captures anything; captured = after the capture, before PREPARE; prepared = every PREPARE sent, no
decision.

usage: test_k189_name_matrix.py SHAPE... [--part I/N] [--first CALL] [--second CALL] [--families-ab]
       test_k189_name_matrix.py --load ROUNDS SHAPE:FIRST:SECOND...      (no holds; both calls start together, or,
           with K189M_JITTER=N, each after 0 to N-1 lookups of an absent name; K189M_LOAD_S caps each pair)
`make test-long` runs `root nested --families-ab` (36 cells); the rest of the matrix and the loads run by hand.
Needs tests/faults/efsd and efs-fuse. Exit 0: every cell passes except the known open ones (known_open), which still
fail; a load exits 0 only with no wrong round at all.
"""
import argparse
import errno
import os
from pathlib import Path
import random
import shutil
import stat
import sys
import tempfile
import threading
import time
import traceback
import k33_daemons as k
from test_k154_foreign_retry import lane, wait

CALLS = ('creat', 'mknod', 'mkdir', 'symlink', 'link', 'rename')
SHAPES = ('root', 'nested', 'splitting', 'split-during', 'hashed', 'root-during')
SPREAD = ('splitting', 'split-during', 'hashed', 'root-during')
MODE = {'a': 0o640, 'b': 0o604}
PREPARED = 'EFS_FAULT_NAME_HOLD_PREPARED_FILE'
DIR_FINISH = 3


def holds(shape, call):
    plain = call in ('creat', 'mknod', 'symlink')
    if shape == 'hashed' and plain:
        return ('propose',)
    if call == 'link':
        return ('txn', 'captured', 'prepared')
    if call == 'rename':
        return ('captured', 'prepared')
    if shape in ('splitting', 'hashed') or (call == 'mkdir' and shape in ('root', 'root-during')):
        return ('txn', 'captured', 'prepared')
    return ('log',)


def hook(call, kind):
    if kind == 'prepared':
        return PREPARED
    family = {'mkdir': 'MKDIR', 'link': 'LINK', 'rename': 'RENAME'}.get(call, 'CREATE')
    point = 'LOCAL' if (family, kind) == ('CREATE', 'log') else kind.upper()
    return f'EFS_FAULT_{family}_HOLD_{point}_FILE'


HOOKS = sorted({hook(c, h) for s in SHAPES for c in CALLS for h in holds(s, c)})


def valid(first_call, second_call):
    """every (a result, b result, final entry) that one order of the two calls gives"""
    calls, out = {'a': first_call, 'b': second_call}, set()
    for x, y in (('a', 'b'), ('b', 'a')):
        got, entry = {x: 'ok'}, (calls[x], x)
        if calls[y] != 'rename':
            got[y] = 'EEXIST'
        elif entry[0] == 'mkdir':
            got[y] = 'EISDIR'
        else:
            got[y], entry = 'ok', (calls[y], y)
        out.add((got['a'], got['b'], entry))
    return out


class Cluster:
    def __init__(self, shape):
        self.shape, self.n, self.root_names, self.root_extra = shape, 0, set(), 2
        self.work = Path(tempfile.mkdtemp(prefix='efs-k189m-', dir=os.environ.get('TMPDIR')))
        env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
        env['EFS_TRANSPORT'] = 'tcp'
        env.update({h: str(self.work / f'{h}.fifo') for h in HOOKS})
        if shape in SPREAD:
            serve = self.work / 'hold-migration'
            if shape != 'hashed':
                serve.touch()
            env.update(EFS_FAULT_DIR_SPREAD_MIN='4', EFS_FAULT_DIR_SERVE_FILE=str(serve))
        self.c = k.Cluster(self.work, 'c', (1, 2, 3), env)
        self.mounts = []
        try:
            for i in (1, 2, 3):
                self.c.start(i, join=None if i == 1 else 1)
            self.c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
            k.place_leaders(self.c, 1, groups=(0, 2), timeout=15)
            self.a, self.b = self.mount(1, 'a'), self.mount(2, 'b')
        except BaseException:
            self.close(keep=True)
            raise

    def mount(self, node, name):
        m = k.Mount(self.c, node, name)
        self.mounts.append(m)
        return m

    def count(self, text):
        return sum(self.c.log(i).count(text) for i in (1, 2, 3))

    def close(self, keep):
        for m in self.mounts:
            try:
                m.close()
            except Exception as e:
                print('mount close:', e, flush=True)
        self.c.stop_all()
        if keep:
            print('K189M kept the work directory', self.work, flush=True)
        else:
            shutil.rmtree(self.work, ignore_errors=True)


class Cell:
    """one directory (or the root), one name, the sources of `a` and `b`"""

    def __init__(self, cl, first, second):
        cl.n += 1
        n = cl.n
        self.cl, self.calls, self.fds = cl, {'a': first, 'b': second}, {}
        shape = cl.shape
        self.rel = Path() if shape in ('root', 'root-during') else Path(f'd{n}')
        base = cl.b.path
        self.src = Path(f's{n}')
        (base / self.src).mkdir()
        cl.root_names.add(str(self.src))
        self.src_ino = {}
        for who, call in self.calls.items():
            if call in ('link', 'rename'):
                p = base / self.src / f'{call}-{who}'
                p.write_bytes(f'{call}-{who}'.encode())
                self.src_ino[who] = os.stat(p).st_ino
        if self.rel.parts:
            (base / self.rel).mkdir()
            cl.root_names.add(str(self.rel))
        self.name = self.pick(n)
        self.expect = set()
        if shape in ('splitting', 'hashed'):
            self.seed(8)
        elif shape == 'split-during':
            self.seed(4)
        if shape == 'hashed':
            ino = os.stat(base / self.rel).st_ino
            done = f'dir step kind={DIR_FINISH} ino={ino} rc=0'
            wait(cl.c, f'split of {self.rel} finished', lambda: cl.count(done) >= 3)
            used = next(x for x in (f'u{j}' for j in range(4096)) if lane(x) == lane(self.name))
            self.touch(used)  # the name's lane is in use: a create of it is one log entry with the captured parent

    def seed(self, count):
        for j in range(count):
            self.touch(f'seed{j}')

    def touch(self, name):
        (self.cl.b.path / self.rel / name).write_bytes(b'')
        self.expect.add(name)

    def pick(self, n):
        base, shape = self.cl.b.path / self.rel, self.cl.shape
        other_child = shape in ('root', 'root-during') and 'mkdir' in self.calls.values()
        parent = os.stat(base).st_ino
        for j in range(4096):
            name = f'n{n}-{j}'
            if shape in ('splitting', 'split-during', 'hashed') and lane(name) % 2 != 1:
                continue  # after the split the entry's key is in the other group
            if shape == 'root-during' and lane(name) == 0:
                continue  # lane 0 keeps the directory's own shard: the key must move
            if other_child:  # a mkdir here runs as a transaction: the new directory is in the other group
                (base / name).mkdir()
                child = os.stat(base / name).st_ino
                (base / name).rmdir()
                if child % 2 == parent % 2:
                    continue
            return name
        raise AssertionError(f'no usable name for {shape}')

    def run_call(self, who, mount, results):
        call = self.calls[who]
        p = mount.path / self.rel / self.name
        source = mount.path / self.src / f'{call}-{who}'

        def op():
            try:
                if call == 'creat':
                    fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, MODE[who])
                    self.fds[who] = fd  # fds stay open: check() asks whether a replaced object lost its link
                    os.write(fd, f'creat-{who}'.encode())
                elif call == 'mknod':
                    os.mknod(p, stat.S_IFREG | MODE[who])
                    self.hold_made(who, p, stat.S_ISREG)
                elif call == 'mkdir':
                    os.mkdir(p, MODE[who])
                elif call == 'symlink':
                    os.symlink(f'symlink-{who}', p)
                    self.hold_made(who, p, stat.S_ISLNK)
                elif call == 'link':
                    os.link(source, p)
                else:
                    self.fds[who] = os.open(source, os.O_RDONLY)
                    os.rename(source, p)
                results[who] = 'ok'
            except OSError as e:
                results[who] = errno.errorcode.get(e.errno, str(e.errno))
        return threading.Thread(target=op, daemon=True)

    def hold_made(self, who, path, kind):
        """keep a descriptor of what mknod/symlink just made, unless the name already holds something else"""
        try:
            fd = os.open(path, os.O_PATH | os.O_NOFOLLOW)
        except OSError:
            return
        st = os.fstat(fd)
        if kind(st.st_mode) and st.st_ino not in self.src_ino.values():
            self.fds[who] = fd
        else:
            os.close(fd)

    def identify(self, path):
        try:
            st = os.lstat(path)
        except OSError as e:
            return (errno.errorcode.get(e.errno, str(e.errno)), '-')
        who = {v: x for x, v in MODE.items()}.get(stat.S_IMODE(st.st_mode), '?')
        if stat.S_ISLNK(st.st_mode):
            call, _, who = os.readlink(path).partition('-')
            return (call, who)
        if stat.S_ISDIR(st.st_mode):
            return ('mkdir', who)
        for x, ino in self.src_ino.items():
            if st.st_ino == ino:
                return (self.calls[x], x)
        if st.st_size == 0:
            return ('mknod', who)
        try:
            call, _, who = path.read_bytes().decode(errors='replace').partition('-')
        except OSError as e:
            return (errno.errorcode.get(e.errno, str(e.errno)), '-')
        return (call, who)

    def check(self, view, results):
        """(what is wrong, as an application on another mount sees it; the shared root's new expectation)"""
        wrong = []
        d = view.path / self.rel
        entry = self.identify(d / self.name)
        got = (results.get('a'), results.get('b'), entry)
        if got not in valid(self.calls['a'], self.calls['b']):
            wrong.append(f'a={got[0]} b={got[1]} entry={entry[0]}-{entry[1]}')
        want = (self.expect if self.rel.parts else self.cl.root_names) | {self.name}
        listing = os.listdir(d)
        if sorted(listing) != sorted(want):
            wrong.append(f'listing missing={sorted(want - set(listing))} extra={sorted(set(listing) - want)}'
                         f' entries={len(listing)}')
        dirs = 0
        for x in set(listing):
            try:
                dirs += stat.S_ISDIR(os.lstat(d / x).st_mode)
            except OSError as e:
                wrong.append(f'listed entry {x}: {errno.errorcode.get(e.errno, e.errno)}')
        nlink = os.stat(d).st_nlink
        extra = 2 if self.rel.parts else self.cl.root_extra
        if nlink - dirs != extra:
            wrong.append(f'parent st_nlink={nlink} subdirectories={dirs}, want {dirs + extra}')
        root = None if self.rel.parts else (set(listing), nlink - dirs)
        for who, fd in self.fds.items():
            call = self.calls[who]
            if results.get(who) == 'ok' and entry != (call, who):  # replaced: POSIX takes its link away
                try:
                    links = os.fstat(fd).st_nlink
                except OSError as e:
                    links = 0 if e.errno in (errno.ENOENT, errno.ESTALE) else errno.errorcode.get(e.errno, e.errno)
                if links != 0:
                    wrong.append(f'replaced {call}-{who} still has st_nlink={links} and no name')
        for who, call in self.calls.items():
            if call not in ('link', 'rename'):
                continue
            p = view.path / self.src / f'{call}-{who}'
            gone = call == 'rename' and results.get(who) == 'ok'
            there = os.path.lexists(p)
            if there == gone:
                wrong.append(f'{call}-{who} source {"still there" if there else "gone"} after {results.get(who)}')
            elif call == 'link':
                links = os.stat(p).st_nlink
                if links != 1 + (entry == ('link', who)):
                    wrong.append(f'link-{who} source st_nlink={links} entry={entry[0]}-{entry[1]}')
        return wrong, root

    def done(self, root):
        """the shared root is one directory for many cells: one cell's loss is reported once"""
        if root:
            self.cl.root_names, self.cl.root_extra = root
        for fd in self.fds.values():
            os.close(fd)
        self.fds.clear()


def split(cell, results):
    """the entries that make the directory start to split, from mount b"""
    def op():
        try:
            for j in range(1 if cell.cl.shape == 'split-during' else 5):
                cell.touch(f'split{j}')
                if not cell.rel.parts:
                    cell.cl.root_names.add(f'split{j}')
            results['split'] = 'ok'
        except OSError as e:
            results['split'] = errno.errorcode.get(e.errno, str(e.errno))
    return threading.Thread(target=op, daemon=True)


def run_cell(cl, first, kind, second):
    """('PASS'|'FAIL'|'NOHOLD'|'HANG', detail)"""
    cell = Cell(cl, first, second)
    env = hook(first, kind)
    gate = cl.work / f'{env}.fifo'
    results, notes, writer = {}, [], None
    ta = cell.run_call('a', cl.a, results)
    tb = cell.run_call('b', cl.b, results)
    ts = split(cell, results)
    held = f'host-fault: {env} held'
    before = cl.count(held)
    os.mkfifo(gate)
    try:
        ta.start()
        wait(cl.c, f'a held at {env}', lambda: cl.count(held) > before or not ta.is_alive())
        if cl.count(held) == before:
            return 'NOHOLD', f'a returned {results.get("a")} without reaching {env}'
        writer = os.open(gate, os.O_WRONLY)  # the held reader is now in read()
        gate.unlink()                        # every later arrival passes
        # only these holds leave something in the store that another call can be refused for
        blocks = kind == 'prepared' or (first, kind) == ('mkdir', 'captured')  # intents; the allocator reservation
        for what, t in (('split', ts), ('b', tb)):
            if what == 'split' and cl.shape not in ('split-during', 'root-during'):
                continue
            busy = cl.count('host-fault: name busy')
            t.start()
            try:
                wait(cl.c, f'{what} returned or was answered busy',
                     lambda: not t.is_alive() or (blocks and cl.count('host-fault: name busy') > busy), 20)
            except AssertionError:
                notes.append(f'{what} did not return while a was held')
            if t.is_alive():
                notes.append(f'{what} waited for a')
    finally:
        gate.unlink(missing_ok=True)
        if writer is not None:
            os.write(writer, b'1')
            os.close(writer)
    for t in (ta, tb, ts):
        if t.ident:
            t.join(timeout=60)
            if t.is_alive():
                return 'HANG', f'a call did not return: {results}'
    if ts.ident and results.get('split') != 'ok':
        notes.append(f'split returned {results.get("split")}')
    view = cl.mount(3, f'v{cl.n}')
    try:
        wrong, root = cell.check(view, results)
        cell.done(root)
    finally:
        view.close()
        cl.mounts.remove(view)
    detail = f'a={results.get("a")} b={results.get("b")}' + ''.join(f'; {x}' for x in wrong + notes)
    return ('FAIL' if wrong else 'PASS'), detail


def table(rows):
    short = {'PASS': 'ok', 'FAIL': 'FAIL', 'NOHOLD': 'nohold', 'HANG': 'HANG', 'ERROR': 'ERROR'}
    for shape in SHAPES:
        got = {(f, h, s): v for sh, f, h, s, v in rows if sh == shape}
        if not got:
            continue
        print(f'\nK189M table {shape}: first call (held at) by second call')
        print(f'{"first":18}' + ''.join(f'{x:>9}' for x in CALLS))
        for first in CALLS:
            for kind in holds(shape, first):
                cols = [short.get(got.get((first, kind, x)), '-') for x in CALLS]
                if any(c != '-' for c in cols):
                    print(f'{first + "@" + kind:18}' + ''.join(f'{c:>9}' for c in cols))


def known_open(shape, first, kind, second):
    """the family of a cell that fails today, None for a cell that must pass
    (docs/status/2026-11/k189-name-matrix-20261127.md). C: the directory starts to split during the delayed call, which
    must fail. D: rename(file, name) while the name becomes a directory answers EINVAL, not EISDIR; nothing else may be
    wrong. C?: C when the name's new key is in the other group than the root, which this shape leaves to placement."""
    if shape == 'split-during':
        return 'C' if first in ('link', 'rename') else None
    if shape == 'root-during':
        if first == 'mkdir' and kind == 'prepared' and second in ('creat', 'mknod', 'symlink'):
            return 'C?'
        return 'C' if first in ('link', 'rename') or first == 'mkdir' and (kind == 'txn' or second != 'mkdir') else None
    return 'D' if (first, kind, second) in (('mkdir', 'prepared', 'rename'), ('rename', 'captured', 'mkdir')) else None


# --families-ab (`make test-long`): the root and nested cells that failed before families A and B were built, less the
# three of family D. A: link() delayed before its PREPARE. B: a log create meeting a PREPAREd name.
AB = {shape: {(first, kind): tuple(second.split()) for first, kind, second in rows} for shape, rows in {
    'root': (('mkdir', 'prepared', 'creat mknod symlink'), ('link', 'txn', 'creat mknod mkdir symlink link rename'),
             ('link', 'captured', 'creat mknod symlink'), ('link', 'prepared', 'creat mknod symlink'),
             ('rename', 'prepared', 'creat mknod symlink')),
    'nested': (('link', 'txn', 'creat mknod mkdir symlink link rename'),
               ('link', 'captured', 'creat mknod mkdir symlink'), ('link', 'prepared', 'creat mknod mkdir symlink'),
               ('rename', 'prepared', 'creat mknod mkdir symlink'))}.items()}


def matrix(args):
    todo = [(s, f, h, x) for s in args.shapes for f in CALLS for h in holds(s, f) for x in CALLS
            if (not args.first or f == args.first) and (not args.second or x == args.second)
            and (not args.families_ab or x in AB.get(s, {}).get((f, h), ()))]
    assert todo and (not args.families_ab or args.first or args.second or len(todo) ==
                     sum(len(v) for s in args.shapes for v in AB.get(s, {}).values())), 'a listed cell does not exist'

    i, n = (int(v) for v in args.part.split('/'))
    todo = todo[i - 1::n]
    rows, cl, broken, unexpected, opened = [], None, [], [], 0
    for shape, first, kind, second in todo:
        started = time.monotonic()
        try:
            if cl is None or cl.shape != shape or shape == 'root-during':
                if cl is not None:
                    broken += finish(cl)
                    cl = None
                cl = Cluster(shape)
            verdict, detail = run_cell(cl, first, kind, second)
        except Exception as e:
            traceback.print_exc()
            verdict, detail = 'ERROR', f'{type(e).__name__}: {e}'
        family = known_open(shape, first, kind, second)
        expected = verdict == ('FAIL' if family else 'PASS') or (family == 'C?' and verdict == 'PASS')
        if family == 'D' and ('EINVAL' not in detail or 'st_nlink' in detail):
            expected = False
        rows.append((shape, first, kind, second, verdict))
        if not expected:
            unexpected.append(f'{shape} {first}@{kind} {second} {verdict} (open: {family})')
        opened += family is not None
        print(f'K189M cell {shape} {first}@{kind} {second} {verdict} {time.monotonic() - started:.2f}s {detail}',
              flush=True)
        if verdict in ('HANG', 'ERROR'):  # what is held or half done must not reach the next cell
            broken.append(f'{shape} {first}@{kind} {second} {verdict}')
            if cl is not None:
                cl.close(keep=True)
            cl = None
    if cl is not None:
        broken += finish(cl)
    table(rows)
    counts = {v: sum(r[4] == v for r in rows) for v in ('PASS', 'FAIL', 'NOHOLD', 'HANG', 'ERROR')}
    print(f'K189M cells {len(rows)} {counts} known open {opened} unexpected {len(unexpected)}'
          + (f' run problems {broken}' if broken else ''))
    for line in unexpected:
        print(f'K189M unexpected {line}')
    return 1 if unexpected or broken else 0


def finish(cl):
    try:
        for m in list(cl.mounts):
            m.close()
            cl.mounts.remove(m)
        k.assert_replicas_identical(cl.c)
        print(f'K189M {cl.shape} replicas identical', flush=True)
        cl.close(keep=False)
        return []
    except Exception as e:
        traceback.print_exc()
        cl.close(keep=True)
        return [f'{cl.shape} replicas: {e}']


def load(rounds, pairs):
    """no holds: both calls start together; counts the rounds an application sees as wrong"""
    status, cl = 0, None
    jitter = int(os.environ.get('K189M_JITTER', '1'))
    for pair in pairs:
        shape, first, second = pair.split(':')
        assert shape in SHAPES[:-1] and {first, second} <= set(CALLS), pair
        if cl is not None and cl.shape != shape:
            status |= bool(finish(cl))
            cl = None
        cl = cl or Cluster(shape)
        view = cl.mount(3, f'v-load-{cl.n}')
        bad, seen, done, end = 0, {}, 0, time.monotonic() + float(os.environ.get('K189M_LOAD_S', '40'))
        while done < rounds and time.monotonic() < end:
            cell = Cell(cl, first, second)
            results = {}
            gate = threading.Barrier(3 if shape == 'split-during' else 2)

            def start(t, mount=None):
                before = random.randrange(jitter) if mount else 0

                def run():
                    gate.wait()
                    for _ in range(before):  # server round trips, so the two calls meet at every relative phase
                        os.path.lexists(mount.path / cell.rel / 'nobody')
                    t.start()
                    t.join()
                return threading.Thread(target=run, daemon=True)

            ts = [start(cell.run_call(x, m, results), m) for x, m in (('a', cl.a), ('b', cl.b))]
            if shape == 'split-during':
                ts.append(start(split(cell, results)))
            for t in ts:
                t.start()
            for t in ts:
                t.join(timeout=60)
                assert not t.is_alive(), f'{pair}: a call did not return'
            wrong, root = cell.check(view, results)
            if wrong:  # this mount is reused between rounds: only a new mount's reading counts
                fresh = cl.mount(3, f'v-again-{cl.n}')
                wrong, root = cell.check(fresh, results)
                fresh.close()
                cl.mounts.remove(fresh)
            cell.done(root)
            done += 1
            if wrong:
                bad += 1
                key = wrong[0]
                seen[key] = seen.get(key, 0) + 1
        view.close()
        cl.mounts.remove(view)
        print(f'K189M load {pair} rounds {done} wrong {bad} {seen}', flush=True)
        status |= bool(bad)
    if cl is not None:
        status |= bool(finish(cl))
    return status


def main():
    ap = argparse.ArgumentParser(usage=__doc__)
    ap.add_argument('shapes', nargs='+')
    ap.add_argument('--part', default='1/1')
    ap.add_argument('--first', choices=CALLS)
    ap.add_argument('--second', choices=CALLS)
    ap.add_argument('--families-ab', action='store_true')
    ap.add_argument('--load', type=int, metavar='ROUNDS')
    args = ap.parse_args()
    if not k.fuse_ok():
        print('NOTRUN: K189 name matrix needs FUSE')
        return 0
    os.umask(0)
    if args.load:
        return load(args.load, args.shapes)
    assert set(args.shapes) <= set(SHAPES), SHAPES
    return matrix(args)


if __name__ == '__main__':
    raise SystemExit(main())
