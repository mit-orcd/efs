#!/usr/bin/env python3
"""D166 C3 cell, NOTRUN until a mount host is free after the gate: both copy holders of a two-copy file (65,536 B)
down, five members. Metadata voters are members 1-3 (group 0) and 2-4 (group 2), so the file is chosen so that
the two holders take at most one voter from each group, and a mkdir with them down shows the quorum is there.

 A. written and closed with all up, both holders stopped: fsync() is EIO and the client log has the stripe's
    `need 2` line; both back: fsync() succeeds and the file reads exactly.
 B. both holders stopped before write(): either write() or fsync() fails with EIO, or both succeed and then
    (a) at once, the files of the generation the metadata names (raft-getchunks: the chunk's obj_gen or its whole-chunk span's gen) are slots 0 and 2, one each on
    two up members, and any other file of the inode on an up member is of another generation, at a member and slot of the
    placement the client's "placing again" line gave up (at most one);
    (b) no time verdict with members down: the time until that other file is gone is printed (watched for WATCH_S).
    A fresh mount reads exactly with the holders still down. Success without that is the defect.
    Judge changed after the first data (Dec 25): it first counted two 64 KiB files and saw three.

C3_KEEP=<dir> copies every member and mount log there, passing or not. C3_BASE=1 skips B's two judges of the files
on disk (C3's layout) and keeps the steps, so the cell runs on a tree from before C3.
C3_OLD=1 stores other bytes in the file first, with B's holders already down, through a mount of their own that
writes again after an EIO, so that they are on live members; B's write() then comes from a fresh mount. C3_NOREWRITE=1: after an EIO, no
second write(); B calls fsync() and close() and says what another mount reads. Either way, a failed run then reads
through other mounts with the holders down, 35 s after their return and after the writer's unmount.
C3_FOUR=1 runs part B alone on four members with 1 and 4 stopped (the one pair that keeps both metadata quorums), a
128 KiB file placed on both, so two healthy members are left. C3_SIZE=<bytes> changes the file's size (with a size
other than 65536 also set C3_BASE=1: B's judge of the files is for 65536). After an EIO, B calls write() and fsync() once more at
once, reports them, and reads with the holders still down; no verdict on that second try.

Run by hand; in no make list until it has run. Skipped (NOTRUN) without FUSE.
"""
import errno, os, re, shutil, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402
import c3_judge as j  # noqa: E402

WATCH_S = 30  # how long case B watches the superseded file; no verdict on it

if not k.fuse_ok():
    print('C3 both holders: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)
FOUR = os.environ.get('C3_FOUR')
THREE = os.environ.get('C3_THREE')   # K585 cell: two of three stopped
PART_B = os.environ.get('C3_PART_B')  # K585 cell: part B alone on five
ALL = [1, 2, 3] if THREE else [1, 2, 3, 4] if FOUR else [1, 2, 3, 4, 5]
work = Path(tempfile.mkdtemp(prefix='efs-c3t-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
c = k.Cluster(work, 'c', ALL, env)
data = k.payload('two', int(os.environ.get('C3_SIZE') or (131072 if FOUR else 65536)))
serial = 0


def mount(member):
    global serial
    serial += 1
    return k.Mount(c, member, f'm{serial}', env=env)


def pick(ids, name):
    """A new empty file whose two copy holders keep both metadata quorums: (slot members, its path name)."""
    member = {node: i for i, node in enumerate(ids, 1)}
    for n in range(64):
        m = mount(1)
        open(m.path / f'{name}{n}', 'wb').close()
        at = [member[x] for x in j.place_wide(ids, os.stat(m.path / f'{name}{n}').st_ino, 0)]
        m.close()
        if THREE:
            return [2, 1, 3], f'{name}{n}'
        if FOUR:  # "holders" = the two stopped members 1 and 4, both among the chunk's three; mount on 2
            if {1, 4} <= set(at):
                return [1, 2, 4], f'{name}{n}'
            continue
        down = {at[0], at[2]}
        if len(down & {1, 2, 3}) < 2 and len(down & {2, 3, 4}) < 2:
            return at, f'{name}{n}'
    raise AssertionError('fixture: no placement in 64 files keeps both quorums')


def lose(m, at, tag):
    c.stop(at[0])
    c.stop(at[2])
    if not THREE:
        (m.path / f'dir-{tag}').mkdir()  # the control: metadata still commits


def back(at):
    for i in (at[0], at[2]):
        c.restart(i)
    c.wait_members(ALL, len(ALL))


def read(member, name):
    m = mount(member)
    try:
        return (m.path / name).read_bytes()
    finally:
        m.close()


try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    for i, seed in ((4, 2), (5, 3))[:max(0, len(ALL) - 3)]:
        c.start(i, join=seed)
        c.wait_log(i, rf'raft-host: up raft_id={i - 1} n={i} formed', timeout=60)
        c.wait_members(ALL[:i], i)
    c.wait_voters(ALL, lambda i, v: k.voters_ok(i, v, len(ALL)))
    ids = [c.node_id(i) for i in ALL]

    if not (FOUR or THREE or PART_B):
        # A
        at, name = pick(ids, 'a')
        m = mount(at[1])
        with open(m.path / name, 'wb') as f:
            f.write(data)
        ino = os.stat(m.path / name).st_ino
        fd = os.open(m.path / name, os.O_RDWR)
        lose(m, at, 'a')
        try:
            os.fsync(fd)
            raise AssertionError('A: fsync succeeded with both copy holders down')
        except OSError as e:
            assert e.errno == errno.EIO, f'A: errno {e.errno}'
        assert re.search(rf'fsync ino={ino} chunk=0 .*durable; need 2', m.text()), m.text()[-3000:]
        back(at)
        end = time.time() + 60
        while True:
            try:
                os.fsync(fd)
                break
            except OSError:
                assert time.time() < end, 'A: fsync still fails with both back'
                time.sleep(0.5)
        os.close(fd)
        m.close()
        assert read(1, name) == data, 'A: read after the return'
        print('A both copy holders down after the write: fsync EIO (need 2), then 0 and exact PASS', flush=True)

    # B
    at, name = pick(ids, 'b')
    m = mount(at[1])
    ino = os.stat(m.path / name).st_ino
    fd = os.open(m.path / name, os.O_RDWR)
    lose(m, at, 'b')
    old = k.payload('old', len(data)) if os.environ.get('C3_OLD') else b''
    if old:
        os.close(fd)
        first = mount(at[1])
        fd = os.open(first.path / name, os.O_RDWR)
        for last in (False, True):
            try:
                assert os.pwrite(fd, old, 0) == len(old)
                os.fsync(fd)
                break
            except OSError as e:
                print(f'B storing the old bytes: errno {e.errno}', flush=True)
                assert not last, 'fixture: the old bytes were not stored'
        os.close(fd)
        first.close()
        assert read(3, name) == old, 'fixture: the old bytes do not read back with the holders down'
        m.close()
        m = mount(at[1])
        fd = os.open(m.path / name, os.O_RDWR)
    print(f'B ino {ino} stopped members {at[0]},{at[2]}; mount on {at[1]}', flush=True)
    failed = None

    def seen(label, member):
        """What a mount of its own on `member` reads in the file."""
        try:
            got = read(member, name)
        except OSError as e:
            print(f'B read {label}: errno {e.errno}', flush=True)
            return
        kind = ('new' if got == data else 'old' if old and got == old else 'empty' if not got else
                'zeros' if not any(got) else 'OTHER')
        print(f'B read {label}: {kind} ({len(got)} B)', flush=True)

    def call(label, f, *args):
        t = time.monotonic()
        print(f'B {time.strftime("%H:%M:%S")} {label} ...', flush=True)
        try:
            got = f(*args)
        except OSError as e:
            print(f'B {label} = -1 errno {e.errno} after {time.monotonic() - t:.3f} s', flush=True)
            raise
        print(f'B {label} = {got or 0} after {time.monotonic() - t:.3f} s', flush=True)
        return got

    try:
        assert call('write', os.write, fd, data) == len(data), 'B: short write'
        call('fsync', os.fsync, fd)
    except OSError as e:
        failed = e.errno
    # K585: did the first upload include both stopped members? From the client's own lines for this file.
    lines = re.findall(rf'put_fragments ino={ino} chunk=0.*', m.text())
    down_ids = [c.node_id(i) for i in (at[0], at[2])]
    both = any(re.search(r'only 1/3 peers live', l) or
               ((x := re.search(r'nodes=(\d+),(\d+),(\d+)', l)) and set(down_ids) <= set(map(int, x.groups()))) or
               ((x := re.search(r'mask ([0-9a-f]+)', l)) and bin(int(x[1], 16)).count('1') >= 2)
               for l in lines)
    for l in lines[:4]:
        print(f'B client: {l[:200]}', flush=True)
    print(f'B first placement held both stopped members: {"yes" if both else "NO (run is NOTRUN)"}', flush=True)
    if failed is None and (os.environ.get('C3_BASE') or FOUR or THREE):
        assert read(at[1], name) == data, 'B: fsync 0 but the read differs with the holders down'
        print('B holders down before the write: fsync 0, exact PASS', flush=True)
    elif failed is None:
        t0 = time.monotonic()
        down = {ids[at[0] - 1], ids[at[2] - 1]}

        def up_files():
            got, gens = j.stored(c, ids, ino)
            return [(node, slot, int(g, 16)) for (node, _, ci, slot, size), gs in gens.items()
                    if node not in down and size == 65536 for g in gs]

        files = up_files()  # listed first: the metadata read below takes time the reclaim also has
        for i in (at[1], 0, 1, 2, 3, 4):
            if i + 1 in c.procs:
                out = k.mgmt(dict(c.env, EFS_MGMT_CHUNKS='64'), 'raft-getchunks', c.ep(i + 1), str(ino))[1]
                if 'raft-getchunks status=0' in out:
                    break
        # the whole-chunk overwrite is published as a span over a stub base (obj_gen 0), so take both
        named = re.findall(r'^\s+ci=0 .* obj_gen=(\d+) |^\s+span off=0 len=65536 gen=(\d+) ', out, re.M)
        cur = {int(a or b) for a, b in named} - {0}
        assert len(cur) == 1, f'B: metadata names no single generation: {out}'
        cur = cur.pop()
        mine = sorted((node, slot) for node, slot, g in files if g == cur)
        other = [x for x in files if x[2] != cur]
        assert [sl for _, sl in sorted(mine, key=lambda x: x[1])] == [0, 2] and len({n for n, _ in mine}) == 2, \
            f'B: fsync 0 but the current generation {cur:x} is on {mine}; all {files}'
        gave_up = re.findall(rf'put_fragments ino={ino} chunk=0: member\(s\) (\d+),(\d+),(\d+) unreachable', m.text())
        failed_at = {(int(n), sl) for line in gave_up for sl, n in enumerate(line)}
        assert len(other) <= 1 and all(x[:2] in failed_at for x in other), \
            f'B: unexplained files {other}; current {mine}; given-up placements {gave_up}'
        held = sorted(n for n, _ in mine)
        print(f'B (a) current generation {cur:x} on (node,slot) {mine}; other files {[x[:2] for x in other]}', flush=True)
        while any(g != cur for _, _, g in up_files()) and time.monotonic() - t0 < WATCH_S:
            time.sleep(0.05)
        left = any(g != cur for _, _, g in up_files())
        print(f'B (b) superseded file {"still there" if left else "gone"} {time.monotonic() - t0:.2f} s after fsync '
              f'(there at first listing: {bool(other)}; members down, no time verdict)', flush=True)
        assert read(at[1], name) == data, 'B: fsync 0 but the read differs with the holders down'
        print(f'B holders down before the write: fsync 0, copies on nodes {held}, exact PASS', flush=True)
    else:
        assert failed == errno.EIO, f'B: errno {failed}'
        if os.environ.get('C3_SHORT'):
            pass
        elif os.environ.get('C3_NOREWRITE'):
            for label, f in (('fsync', os.fsync), ('close', os.close)):
                try:
                    call(f'after {label}', f, fd)
                except OSError:
                    pass
        else:
            try:  # at once, same descriptor, holders still down
                call('retry write', os.pwrite, fd, data, 0)
                call('retry fsync', os.fsync, fd)
                call('retry close', os.close, fd)
            except OSError as e:
                print(f'B retry ended: errno {e.errno}', flush=True)
        if not os.environ.get('C3_SHORT'):
            seen('holders down', 3)
        print('B holders down before the write: refused with EIO PASS', flush=True)
    if os.environ.get('C3_SHORT'):
        try:
            call('close', os.close, fd)
        except OSError:
            pass
        m.close()
        raise SystemExit(0)
    back(at)
    try:
        call('close', os.close, fd)
    except OSError:
        pass
    if failed is not None:
        time.sleep(35)  # past the 30 s down-mark: anything the writer still holds has had its turn
        seen('35 s after the return', 1)
        m.close()
        seen('after the writer unmounted', 1)
    m.close()
finally:
    c.stop_all()
    if keep := os.environ.get('C3_KEEP'):
        os.makedirs(keep, exist_ok=True)
        for f in [c.dir / f'n{i}.log' for i in ALL] + [Path(p) for p in c.mount_logs]:
            if f.exists():
                shutil.copy(f, keep)
    shutil.rmtree(work, ignore_errors=True)
print('C3 both holders: PASS')
