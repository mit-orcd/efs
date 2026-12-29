#!/usr/bin/env python3
"""The upgrade from the released 1.0.1 on files: three members, one mount, 1.0.1's binaries, then this tree's.

  files.py OLD_TREE [clean]   OLD_TREE: 1.0.1 built with `make all tests/faults/efsd`; this tree with `make all`.

clean: the stop as the notes give it (unmount, then each member in turn, each orderly), no hold, no unlinked file;
no member may then say it stopped uncleanly. Before 1.0.1 stops, the rows of the late truncate's sweep are waited for
(no TRUNC_PENDING, no GC row), and what changed meanwhile and across the upgrade is listed key by key with its inode.

1.0.1 writes whole chunks, small appends, a shrunk and extended file, hard links and holds an unlinked file open.
Members 3 and 2 then stop applying one Raft group each (K136 hook) while namespace operations go on, so their logs hold
entries that apply only after the start. The mount and members 2 and 3 are killed, member 1 stopped, all three started
with this tree. Then: every member's rows, every file's stat and checksum, the unlinked file, new writes, a second
start, and what 1.0.1 does on the stores afterwards (observed, no verdict). Transport and device from the environment.
Needs EFS_STORE_ROOT, EFS_MOUNT_ROOT. A failed run keeps its directory. With K549_AGENTS and K549_IPS the three members
run on their own hosts (remote.py); EFS_STORE_ROOT and TMPDIR then name shared directories that hold logs only."""
import hashlib, os, re, subprocess, sys, tempfile, time
from pathlib import Path

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k

HOSTS = None
if os.environ.get('K549_AGENTS'):
    import remote
    remote.attach(k)
    HOSTS = remote.IPS

old = Path(sys.argv[1]).resolve()
CLEAN = 'clean' in sys.argv[2:]
BINS = {'1.0.1': (old / ('efsd' if CLEAN else 'tests/faults/efsd'), old / 'efs-mgmt', old / 'efs-fuse'),
        '1.0.2': (root / 'efsd', root / 'efs-mgmt', root / 'efs-fuse')}
FAILED = []
NOTRUN = []


def use(v):
    k.EFSD, k.MGMT, k.FUSE = BINS[v]
    print(f'--- {v} binaries', flush=True)


def cell(name, ok, said=''):
    print(f'CELL {name}: {"PASS" if ok else "FAIL"} {said}', flush=True)
    if not ok:
        FAILED.append(name)


def up(extra=lambda i: None):
    for i in (1, 2, 3):
        c.start(i, join=1 if i > 1 else None, quota='4G', extra_env=extra(i))
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: up ', timeout=300)
    c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)}, timeout=300)


def down():
    for i in list(c.procs):
        c.stop(i)


def digests(i):
    return {g: k.kv_digest(c, i, g) for g in (0, 2)}


def write(path, data, flags=os.O_CREAT | os.O_WRONLY, at=None):
    fd = os.open(path, flags, 0o644)
    try:
        assert (os.write(fd, data) if at is None else os.pwrite(fd, data, at)) == len(data)
        os.fsync(fd)
    finally:
        os.close(fd)


def body(tag, n):
    seed = hashlib.sha256(tag.encode()).digest()
    return (seed * (n // len(seed) + 1))[:n]


def snapshot(top):
    out = {}
    for d, subs, files in os.walk(top):
        for n in sorted(subs) + sorted(files):
            p = Path(d) / n
            s = os.lstat(p)
            out[str(p.relative_to(top))] = (s.st_ino, s.st_mode, s.st_nlink, s.st_size if p.is_file() else 0,
                                            s.st_mtime_ns, s.st_ctime_ns,
                                            hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else '')
    return out


def fragments(ino):
    """Fragment files of one inode on the three members' drives."""
    if HOSTS:
        return remote.fragments(c.dir, ino)
    s = f'{ino:020d}'
    part = '/' + '/'.join(s[i:i + 4] for i in range(0, 20, 4)) + '/'
    return sum(part in str(p) for i in (1, 2, 3) for p in (c.dir / f'n{i}' / 'data').rglob('*') if p.is_file())


def differing(a, b):
    return {g: sorted(x for x in set(a[g]['kinds']) | set(b[g]['kinds']) if a[g]['kinds'].get(x) != b[g]['kinds'].get(x))
            for g in (0, 2)}


SWEEP_KINDS = (4, 5, 21, 24, 48)  # chunk, lane, GC, content fence, truncate pending


def keys(i):
    """{(group, kind, keyhex): value hash} of the sweep's kinds on member i."""
    out = {}
    for g in (0, 2):
        for kind in SWEEP_KINDS:
            after = ''
            while True:
                d = k.kv_digest(c, i, g, kind, after)
                out.update({(g, kind, key): v for key, v in d['listed']})
                if not d['more']:
                    break
                after = d['listed'][-1][0]
    return out


def changed(label, a, b, names):
    """Say every key that differs and whose inode it names; a cell that fails on a key of any other file."""
    other = []
    for x in sorted(set(a) | set(b)):
        if a.get(x) == b.get(x):
            continue
        who = sorted(n for n, ino in names.items() if f'{ino:016x}' in x[2])
        what = 'new' if x not in a else 'gone' if x not in b else 'other value'
        print(f'  {label}: group {x[0]} kind {x[1]} {what} key {x[2]} of {who}', flush=True)
        if who != ['w512k']:
            other.append((x, who))
    cell(f'{label}-only-the-truncated-file', not other, str(other[:3]) if other else '')


# 1.0.1's packer takes a small file once it is 60 s old, which moves its rows: the digest is only comparable with 1.0.2's
# if nothing is packed after it. K549_OLD_ORDER=1 (the proof of that) neither waits nor looks.
OLD_ORDER = os.environ.get('K549_OLD_ORDER') == '1'


def packed():
    """The last packed_total in each member's current log; a pass prints one only when it packed something."""
    return [(re.findall(r'packed_total=(\d+)', c.last_run(i)) or ['0'])[-1] for i in (1, 2, 3)]


def wait_packer(quiet=70, limit=300):
    t0 = since = time.monotonic()
    was = packed()
    while time.monotonic() - since < quiet:
        assert time.monotonic() - t0 < limit, f'NOTRUN: the packer did not stand still in {limit} s: {packed()}'
        time.sleep(2)
        if packed() != was:
            was, since = packed(), time.monotonic()
    print(f'packer quiet for {quiet} s, after {time.monotonic() - t0:.0f} s: packed_total {was}', flush=True)


def check_files(label, want):
    m = k.Mount(c, 2, f'm{label}')
    got = snapshot(m.path)
    bad = sorted(n for n in set(want) | set(got) if want.get(n) != got.get(n))
    cell(f'{label}-files', not bad, f'{len(want)} names: inode, mode, links, size, mtime, ctime, sha256; differ: '
         + (str({n: (want.get(n), got.get(n)) for n in bad[:3]}) if bad else 'none'))
    m.close()


# The holder of the unlinked file is its own process: an fd of this one on the mount would stall its later children.
HOLD = ('import os,sys,time\n'
        'fd = os.open(sys.argv[1], os.O_CREAT | os.O_RDWR, 0o644)\n'
        'os.write(fd, b"u" * 1048576); os.fsync(fd); print(os.fstat(fd).st_ino, flush=True)\n'
        'os.unlink(sys.argv[1]); print("unlinked", flush=True); time.sleep(3600)\n')

work = Path(tempfile.mkdtemp(prefix='efs-up-'))
env = {a: b for a, b in os.environ.items() if not a.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = k.run_transport(env)
c = k.Cluster(work, 'u', [1, 2, 3], env, hosts=HOSTS)
for i in (2, 3):    # there from the start: another host sees a changed shared file at open, a new one only later
    (work / f'hold{i}').write_text('-1')
holder, ok = None, False
try:
    use('1.0.1')
    up(lambda i: None if CLEAN else {'EFS_FAULT_GROUP_APPLY_FILE': str(work / f'hold{i}')})
    k.place_leaders(c, 1)
    m = k.Mount(c, 1, 'm')
    top = m.path
    for name, n in (('w128k', 131072), ('w512k', 524288), ('w8m', 8 << 20), ('odd', 12345)):
        write(top / name, body(name, n))
    for n in range(300):
        write(top / 'app', body(str(n), 137), os.O_CREAT | os.O_WRONLY | os.O_APPEND)
    write(top / 'se', body('se', 1 << 20))
    os.truncate(top / 'se', 100000)
    os.truncate(top / 'se', 300000)
    write(top / 'se', b'tail', at=400000)
    write(top / 'h', body('h', 65536))
    os.link(top / 'h', top / 'h2')
    os.mkdir(top / 'd')
    os.link(top / 'h', top / 'd' / 'h3')
    if not OLD_ORDER:
        wait_packer()
    uino = 0
    if not CLEAN:
        holder = subprocess.Popen([sys.executable, '-c', HOLD, str(top / 'unlinked')], stdout=subprocess.PIPE, text=True)
        uino = int(holder.stdout.readline())
        assert holder.stdout.readline().strip() == 'unlinked'
    time.sleep(3)
    if not CLEAN:
        (work / 'hold3').write_text('0')
        (work / 'hold2').write_text('2')
    time.sleep(10 if HOSTS else 1)     # a shared file is seen on another host after its cache ages
    for n in range(200):
        (top / 'd' / f'late{n}').touch()
    os.rename(top / 'odd', top / 'd' / 'odd-moved')
    os.chmod(top / 'w128k', 0o600)
    os.truncate(top / 'w512k', 200000)
    write(top / 'odd-late', body('odd-late', 12345))    # small and young: it crosses unpacked
    early = keys(1)
    want = snapshot(top)
    names = {n: v[0] for n, v in want.items()}
    end = time.monotonic() + 120
    while any(d['kinds'].get(x, (0,))[0] for d in digests(1).values() for x in (21, 48)) and time.monotonic() < end:
        time.sleep(2)
    time.sleep(5)
    rows, late = digests(1), keys(1)
    at_digest = packed()
    print(f'packed_total at the digest {at_digest}', flush=True)
    time.sleep(float(os.environ.get('K549_DELAY', 0)))    # proof only: a slow run between the digest and the stop
    pending = {(g, x): rows[g]['kinds'].get(x, (0,))[0] for g in (0, 2) for x in (21, 48)}
    cell('sweep-done-before-stop', not any(pending.values()), f'GC and truncate-pending rows (group, kind): {pending}')
    changed('sweep-under-1.0.1', early, late, names)
    if not CLEAN:
        behind = {(i, g): (k.kv_position(c, i, g)[0], rows[g]['applied']) for i, g in ((3, 0), (2, 2))}
        print('applied on the held member and on member 1:', behind, flush=True)
        cell('unapplied-before-stop', all(a < b for a, b in behind.values()), str(behind))
    print('transport:', sorted(set(re.findall(r'(?:efsd|efs-fuse): transport .*', c.log(1) + m.text()))), flush=True)
    if CLEAN:
        m.close()
        for i in (3, 2, 1):
            c.stop(i)
            outcome = sorted((c.dir / f'n{i}').rglob('efsd.exit'))
            text = outcome[0].read_text().split() if outcome else ['no log/efsd.exit']
            cell(f'stop-orderly-n{i}', 'outcome=orderly' in text and 'rc=0' in text, ' '.join(text))
    else:
        print('unlinked inode', uino, 'fragment files', fragments(uino), flush=True)
        dead = m
        c.mounts.remove(m)
        m.p.kill()
        m.p.wait(60)
        holder.kill()
        holder.wait(60)
        subprocess.run([k.tool('fusermount3'), '-u', str(top)], check=True)
        for i in (2, 3):
            c.expect_exit(i)
            c.procs[i].kill()
            c.procs.pop(i).wait(60)
        c.stop(1)

    at_stop = packed()
    use('1.0.2')
    for i in (2, 3):
        (work / f'hold{i}').unlink(missing_ok=True)
    t0 = time.monotonic()
    up()
    print(f'1.0.2 up after {time.monotonic() - t0:.1f} s', flush=True)
    for i in (1, 2, 3):
        for x in c.last_run(i).splitlines():
            if re.search(r'first start|recovery: (started|verified)|reclaim: recovery|missing or damaged|INCOMPATIBLE|halt', x):
                print(f'  n{i}: {x[:220]}', flush=True)
    k.assert_replicas_identical(c, nodes=[1, 2, 3], timeout=300)
    cell('rows-members-equal', True, 'the three members hold the same rows in both groups')
    now = digests(1)
    for g in (0, 2):
        print(f'group {g} keys {rows[g]["keys"]} under 1.0.1, {now[g]["keys"]} under 1.0.2; kinds (count, before, after):',
              {x: (rows[g]['kinds'].get(x, (0,))[0], now[g]['kinds'].get(x, (0,))[0])
               for x in differing(rows, now)[g]}, flush=True)
    after_keys, at_102 = keys(1), packed()
    if not OLD_ORDER and (at_stop != at_digest or at_102 != ['0', '0', '0']):
        NOTRUN.append(f'packed after the digest: packed_total at the digest {at_digest}, at the stop {at_stop}, '
                      f'under 1.0.2 {at_102}')
        print('CELL across-the-upgrade-only-the-truncated-file: NOTRUN', NOTRUN[0], flush=True)
    else:
        changed('across-the-upgrade', late, after_keys, names)
    if CLEAN:
        said = [f'n{i}: {x[:200]}' for i in (1, 2, 3) for x in c.last_run(i).splitlines()
                if re.search(r'unclean stop|recovery uncertain|missing or damaged', x)]
        cell('no-unclean-stop-line', not said, str(said[:3]))
    check_files('start1', want)
    print('unlinked inode fragment files after the start', fragments(uino) if uino else 'n/a', flush=True)

    m = k.Mount(c, 1, 'w')
    new = body('post', 4 << 20)
    write(m.path / 'post', new)
    before = (m.path / 'app').read_bytes()
    write(m.path / 'app', b'after', os.O_WRONLY | os.O_APPEND)
    os.link(m.path / 'post', m.path / 'd' / 'post2')
    os.truncate(m.path / 'se', 50)
    r = k.Mount(c, 2, 'r')
    cell('writes-after-upgrade', (r.path / 'post').read_bytes() == new and (r.path / 'app').read_bytes() == before + b'after'
         and (r.path / 'd' / 'post2').stat().st_nlink == 2 and (r.path / 'se').stat().st_size == 50,
         'new 4 MiB file, append, hard link, shrink, read through member 2')
    if uino:
        k.fence_exited_mount(c, dead)
    end, t0 = time.monotonic() + 240, time.monotonic()
    while uino and fragments(uino) and time.monotonic() < end:
        time.sleep(5)
    if uino:
        print(f'unlinked inode fragment files {fragments(uino)} after {time.monotonic() - t0:.0f} s more', flush=True)
        cell('unlinked-name-absent', not (r.path / 'unlinked').exists())
        cell('unlinked-space-freed-after-fence', not fragments(uino), f'of inode {uino}: {fragments(uino)}')
    r.close()
    m.close()
    m = k.Mount(c, 1, 's')
    want = snapshot(m.path)
    m.close()
    down()

    up()
    said = [f'n{i}: {x[:200]}' for i in (1, 2, 3) for x in c.last_run(i).splitlines()
            if re.search(r'first start|missing or damaged|recovery uncertain|INCOMPATIBLE|halt', x)]
    cell('second-start-quiet', not said, str(said[:4]) if said else 'no take-over, rebuild or halt line')
    k.assert_replicas_identical(c, nodes=[1, 2, 3], timeout=300)
    check_files('start2', want)
    down()

    use('1.0.1')
    for i in (1, 2, 3):  # each on its own store, by endpoint: a joiner would only wait for a seed that left
        c.start(i, quota='4G', init=False)
        c.expect_exit(i)
    time.sleep(30)
    for i in (1, 2, 3):
        said = [x[:220] for x in c.last_run(i).splitlines()
                if re.search(r'INCOMPATIBLE|refus|unsupported|not readable|EFSDUR|identity|raft-host: up', x)]
        print(f'1.0.1 AFTERWARDS member {i}: alive={c.alive(i)} exit={c.procs[i].poll()} said={said[:4]}', flush=True)
    down()
    use('1.0.2')
    up()
    k.assert_replicas_identical(c, nodes=[1, 2, 3], timeout=300)
    check_files('after-101', want)
    down()
    ok = not FAILED and not NOTRUN
finally:
    if holder and holder.poll() is None:
        holder.kill()
    c.stop_all()
    print('failed cells:', FAILED or 'none', flush=True)
    print(f'{"DONE" if ok else "NOTRUN" if NOTRUN and not FAILED else "RED"}; directory: {c.dir.resolve()}', flush=True)
sys.exit(0 if ok else 1)
