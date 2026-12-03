#!/usr/bin/env python3
"""K212 gate: a cached chunk that holds a file's appends is read again without fetching them, and changes are still seen.

Three members on loopback (tests/k33_daemons.py). Mount A (node 1) writes; every chunk it makes holds published partial
writes ("spans"), checked with efs-mgmt raft-getchunks. Mounts on node 2 read.

Count: a mount reads a 64-chunk file with 4 spans a chunk in 4 KiB steps, three times, the third through a new open().
The members' fragment GET count (efs-mgmt io-stats) must rise by less than one per read() in the second and third pass.
Before the change every read() fetched the chunk's spans again: 8 GETs each.

Visibility: mounts Z (a pulled mapping is trusted 0 ms: past its age at every read) and H (600 s: only open() ends
it), both tests/faults/mapttl-client, read a file twice, then A changes it (a further span, a flush of two ranges that
folds the chunk, an append, a truncate and regrow, a truncate and rewrite). Z reads the new bytes on the descriptor it
holds. H reads old or new bytes there, in each 4 KiB, and the new ones after open().
The shared fold overlaps the second of the two writes so its write-through leaves a new base with no spans.
A supplemental exclusive fold keeps the original layout and proves both writes remain unpublished until fsync().

Own bytes: Z holds an unflushed pwrite() in a cached chunk while A writes elsewhere in the chunk (own-span: K203, and
K188's bytes: Z's flush must not store its cached image over A's write) or truncates the file (own-cut: K195, and K188's
size: Z's flush must not bring the old size back). Z reads both; after fsync() every mount reads the same.

Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse.
"""
import hashlib, os, re, shutil, signal, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, EFSD, MGMT, fuse_ok, mgmt  # noqa: E402

TTL_CLIENT = Path(__file__).resolve().parents[1] / 'tests/faults/mapttl-client'
for binary in (EFSD, MGMT, TTL_CLIENT):
    if not binary.exists():
        sys.exit(f'{binary} missing: build it with make')
if not fuse_ok():
    print('K212 read of an appended file: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)

PAGE, BLK = 4096, 1 << 17
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_') and k != 'EFS_IO_STATS'}
env['EFS_TRANSPORT'] = 'tcp'


def content(seed, n):
    """n bytes, none zero, so a zero in a read is never file content."""
    return hashlib.shake_256(seed.encode()).digest(n).translate(bytes([1] + list(range(1, 256))))


def laid(base, data, at):
    """base with data written at offset at, as a local file system lays it."""
    base = base + bytes(max(0, at - len(base)))
    return base[:at] + data + base[at + len(data):]


def spanned(c, A, name, chunks, spans):
    """A writes the file, then `spans` times 4 KiB into every chunk, each fsync()ed. Returns its bytes."""
    view = content(name, chunks * BLK)
    fd = os.open(A.path / name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    assert os.pwrite(fd, view, 0) == len(view), f'SETUP {name}: write'
    os.fsync(fd)
    for n in range(spans):
        for ci in range(chunks):
            at, data = ci * BLK + (4 * n + 2) * PAGE, content(f'{name} {ci} {n}', PAGE)
            # Put the overlap on the second of the original two writes so
            # that shared write-through actually replaces the middle base.
            if name == 'fold' and ci == 1 and n == 0:
                at = BLK + 20 * PAGE
            assert os.pwrite(fd, data, at) == PAGE, f'SETUP {name}: span write'
            view = laid(view, data, at)
            os.fsync(fd)
    os.close(fd)
    rows = spans_of(c, A.path / name)
    assert rows == [spans] * chunks, f'SETUP {name}: wanted {spans} spans in {chunks} chunks, got {rows}'
    return view


def middle(c, ino):
    out = mgmt(dict(env, EFS_MGMT_CHUNKS='64'), 'raft-getchunks', c.ep(1), str(ino))[1]
    return middle_row(out)


def middle_row(out):
    rows = re.split(r'\n(?= +ci=)', out)
    row, = [r for r in rows if re.match(r' +ci=1 ', r)]
    gen = int(re.search(r' base_gen=(\d+)', row)[1])
    if not gen:
        gen = int(re.search(r' obj_gen=(\d+)', row)[1])
    assert gen, ('missing stored base', row)
    return gen, len(re.findall(r'span off=\d+ len=[1-9]', row))


def spans_of(c, path):
    """The number of live spans in each of the file's chunk rows, as member 1 holds them. A fold leaves the old
    entries listed with len=0."""
    out = mgmt(dict(env, EFS_MGMT_CHUNKS='64'), 'raft-getchunks', c.ep(1), str(os.stat(path).st_ino))[1]
    return [len(re.findall(r'span off=\d+ len=[1-9]', row)) for row in re.split(r'\n(?= +ci=)', out)[1:]]


def pages(fd, n):
    """The first n bytes of the file, 4 KiB a read()."""
    return b''.join(os.pread(fd, PAGE, at) for at in range(0, n, PAGE))


def differ(got, want):
    bad = [i for i, (x, y) in enumerate(zip(got, want)) if x != y]
    where = f', {len(bad)} bytes differ in [{bad[0]}, {bad[-1]}]' if bad else ''
    return f'{len(got)} bytes, want {len(want)}{where}'


def same(name, fd, want):
    """Every read shape against want: 4 KiB steps, then the whole file in one read."""
    for how, got in (('4 KiB reads', pages(fd, len(want) + PAGE)), ('one read', os.pread(fd, len(want) + PAGE, 0))):
        assert got == want, f'{name}: {how}: {differ(got, want)}'


def opened(name, path, want):
    fd = os.open(path, os.O_RDONLY)
    try:
        same(name, fd, want)
    finally:
        os.close(fd)


def gets(c):
    """Fragment GET requests the members have counted. A serving thread may hold back up to 63."""
    total = 0
    for i in (1, 2, 3):
        out = mgmt(env, 'io-stats', c.ep(i))[1]
        found = re.search(r'\bget_chunk +ops=(\d+) ', out)
        assert found, f'SETUP: io-stats of node {i}: {out}'
        total += int(found.group(1))
    return total


def count(c, A, B):
    chunks = 64
    view = spanned(c, A, 'count', chunks, 4)
    reads = len(view) // PAGE
    fd = os.open(B.path / 'count', os.O_RDONLY)
    assert pages(fd, len(view)) == view, 'count: first pass'
    rose = []
    for how in ('same descriptor', 'new open()'):
        if how == 'new open()':
            os.close(fd)
            fd = os.open(B.path / 'count', os.O_RDONLY)
        before = gets(c)
        got = pages(fd, len(view))
        rose.append((how, gets(c) - before))
        assert got == view, f'count, {how}: {differ(got, view)}'
    os.close(fd)
    print(f'count: {reads} read()s a pass, fragment GETs ' + ', '.join(f'{n} ({how})' for how, n in rose), flush=True)
    assert all(n < reads for _, n in rose), f'count: a cached pass fetched again: {rose}'


def finish_change(probe, fd, primary):
    """Retire only this case's observer; cleanup must preserve its data failure."""
    errors = []
    if probe:
        try:
            if probe.poll() is None:
                probe.kill()
            probe.wait(timeout=5)
        except BaseException as exc:
            errors.append(f'fold observer retirement: {exc!r}')
        for pipe in (probe.stdin, probe.stdout):
            if pipe is not None:
                try:
                    pipe.close()
                except BaseException as exc:
                    errors.append(f'fold observer pipe: {exc!r}')
    if fd is not None:
        try:
            os.close(fd)
        except BaseException as exc:
            errors.append(f'fold writer close: {exc!r}')
    if errors:
        if primary:
            print(f'K212 supplemental cleanup failures: {errors}', file=sys.stderr)
        else:
            raise AssertionError(errors)


def changes(name, A, old, c=None):
    """A changes the file as `name` says and close()s it. Returns the new bytes."""
    data = content(name + ' new', PAGE)
    probe = None
    if name in ('fold', 'fold-exclusive'):
        ino = os.stat(A.path / name).st_ino
        before = middle(c, ino)
        assert before[1] == 2
        if name == 'fold-exclusive':
            # Start before opening the writer. Executing the observer with a
            # copy of its descriptor can itself cause FUSE FLUSH on close.
            probe = subprocess.Popen(
                ['/bin/sh', '-c', 'read -r go && exec "$@"', 'observe', str(MGMT),
                 'raft-getchunks', c.ep(1), str(ino)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                env=dict(env, EFS_MGMT_CHUNKS='64'), **k33_daemons.NO_COPY)
    fd = None
    try:
        fd = os.open(A.path / name, os.O_WRONLY)
        if name == 'fold-exclusive':
            k33_daemons.cached(fd)
        if name == 'span':  # beside the two spans of chunk 1: a third one
            os.pwrite(fd, data, BLK + 20 * PAGE)
            new = laid(old, data, BLK + 20 * PAGE)
        elif name in ('fold', 'fold-exclusive'):
            assert os.pwrite(fd, data, BLK + 2 * PAGE) == PAGE
            assert os.pwrite(fd, data, BLK + 20 * PAGE) == PAGE
            new = laid(laid(old, data, BLK + 2 * PAGE), data, BLK + 20 * PAGE)
            if name == 'fold-exclusive':
                # Same original layout and order; neither write may publish
                # in a separate round before the sole holder's fsync.
                text, _ = probe.communicate('go\n', timeout=60)
                assert probe.returncode == 0, (name, probe.returncode, text)
                actual = middle_row(text)
                assert actual == before, (name, 'published before fsync', actual, before)
        elif name == 'append':
            os.pwrite(fd, data, len(old))
            new = old + data
        elif name == 'regrow':
            os.ftruncate(fd, BLK + 6000)
            os.ftruncate(fd, len(old))
            new = old[:BLK + 6000] + bytes(len(old) - BLK - 6000)
        else:  # rewrite
            os.ftruncate(fd, 0)
            new = content(name + ' shorter', BLK + 3 * PAGE)
            assert os.pwrite(fd, new, 0) == len(new)
        os.fsync(fd)
        if name in ('fold', 'fold-exclusive'):
            after = middle(c, ino)
            assert after[0] != before[0] and after[1] == 0, (name, before, after)
    finally:
        finish_change(probe, fd, sys.exc_info()[0] is not None)
    return new


def seen(c, A, Z, H, name):
    if name == 'fold':
        original = spanned(c, A, 'fold-exclusive', 3, 2)
        folded = changes('fold-exclusive', A, original, c)
        assert spans_of(c, A.path / 'fold-exclusive') == [2, 0, 2]
        opened('fold-exclusive', Z.path / 'fold-exclusive', folded)
    old = spanned(c, A, name, 3, 2)
    z, h = os.open(Z.path / name, os.O_RDONLY), os.open(H.path / name, os.O_RDONLY)
    for fd, who in ((z, 'Z'), (h, 'H')):
        for _ in range(2):
            same(f'SETUP {name}: {who} before the change', fd, old)
    new = changes(name, A, old, c)
    if name in ('span', 'fold'):  # the change is what its name says
        rows = spans_of(c, A.path / name)
        assert rows == [2, 3 if name == 'span' else 0, 2], f'SETUP {name}: spans after the change: {rows}'
    same(f'{name}: Z, held descriptor', z, new)
    for at in range(0, max(len(old), len(new)), PAGE):
        got = os.pread(h, PAGE, at)
        assert got in (old[at:at + PAGE], new[at:at + PAGE]), f'{name}: H, held descriptor, at {at}: neither old nor new'
    opened(f'{name}: H, after open()', H.path / name, new)
    opened(f'{name}: Z, after open()', Z.path / name, new)
    same(f'{name}: H, held descriptor after its open()', h, new)
    os.close(z)
    os.close(h)
    print(f'{name}: PASS', flush=True)


def own(c, A, Z, H, name):
    old = spanned(c, A, name, 3, 2)
    z = os.open(Z.path / name, os.O_RDWR)
    for _ in range(2):
        same(f'SETUP {name}: Z before its write', z, old)
    mine, peer = content(name + ' mine', PAGE), content(name + ' peer', PAGE)
    at = BLK + 100
    assert os.pwrite(z, mine, at) == PAGE
    same(f'{name}: Z after its own pwrite()', z, laid(old, mine, at))
    w = os.open(A.path / name, os.O_WRONLY)
    Z.p.send_signal(signal.SIGSTOP)  # A's change lands before Z can publish
    try:
        if name == 'own-span':
            os.pwrite(w, peer, BLK + 20 * PAGE)
            view = laid(laid(old, peer, BLK + 20 * PAGE), mine, at)
        else:  # own-cut: Z's bytes lie below the cut
            os.ftruncate(w, BLK + 3 * PAGE)
            view = laid(old[:BLK + 3 * PAGE], mine, at)
        os.close(w)
    finally:
        Z.p.send_signal(signal.SIGCONT)
    for _ in range(2):
        same(f'{name}: Z beside the change of A', z, view)
    os.fsync(z)
    same(f'{name}: Z after its fsync()', z, view)
    os.close(z)
    for who, m in (('A', A), ('H', H), ('Z', Z)):
        opened(f'{name}: {who} at the end', m.path / name, view)
    print(f'{name}: PASS', flush=True)


work = Path(tempfile.mkdtemp(prefix='efs-k212-', dir=os.environ.get('TMPDIR')))
c = Cluster(work, 'k212', [1, 2, 3], env)
bad = []
try:
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    A, B = Mount(c, 1, 'a'), Mount(c, 2, 'b')
    k33_daemons.FUSE, normal = TTL_CLIENT, k33_daemons.FUSE
    try:
        Z = Mount(c, 2, 'z', env=dict(env, EFS_FAULT_MAP_TTL_MS='0'))
        H = Mount(c, 2, 'h', env=dict(env, EFS_FAULT_MAP_TTL_MS='600000'))
    finally:
        k33_daemons.FUSE = normal
    cases = [lambda: count(c, A, B)]
    cases += [lambda n=n: seen(c, A, Z, H, n) for n in ('span', 'fold', 'append', 'regrow', 'rewrite')]
    cases += [lambda n=n: own(c, A, Z, H, n) for n in ('own-span', 'own-cut')]
    for case in cases:
        try:
            case()
        except AssertionError as e:
            if str(e).startswith('SETUP'):
                raise
            bad.append(str(e))
            print(bad[-1], flush=True)
    for m in (H, Z, B, A):
        m.close()
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
assert not bad, f'K212 FAIL, {len(bad)} of 8 cases:\n' + '\n'.join(bad)
print('K212 read of an appended file: PASS (8 cases)')
