#!/usr/bin/env python3
"""EFS_EVIDENCE_PORTS=lo-hi python3 mount_check.py <built tree> [--check]

K220 on live mounts, one private three-member TCP cluster on one host:
1. the /proc/mounts line of an efs-fuse mount, as started plainly and with `-o suid` / `-o nosuid`, directly,
   through mount.fuse3 (what mount(8) and /etc/fstab run) and, for uid 0, through `mount -t` and an fstab file;
2. which write()s of the caller remove set-user-ID/set-group-ID bits: mount A holds the file open for writing, mount B
   (another client) runs chmod, A write()s, B stat()s. `local` is the same sequence on a file in TMPDIR.
Exit 0 when every cell ran; the modes are reported. With --check, also assert what this branch is meant to do
(older heads: leave it off).
With --k392, only the K392 cells (see k392()). Linux, FUSE. Build first: make all efsd.
mount(8) drops the environment: for `mount -t` and fstab, an `efs-fuse` (here: a wrapper that execs the tree's) must be
in /usr/local/bin or /usr/bin, e.g. bind-mounted over /usr/local/bin inside an
`unshare -Urm --propagation slave` namespace."""
import errno, os, platform, shutil, stat, subprocess, sys, tempfile, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
CHECK = '--check' in sys.argv[2:]
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402
k33_daemons.EFSD = tree / 'efsd'
assert 'EFS_EVIDENCE_PORTS' in os.environ and fuse_ok()


def line(path):
    return [x for x in Path('/proc/mounts').read_text().splitlines() if x.split()[1] == str(path)]


def expect(ok, what):
    if CHECK:
        assert ok, what


def option_mount(c, name, opts):
    path, logp = c.dir / name, c.dir / (name + '.log')
    path.mkdir()
    with open(logp, 'w') as log:
        p = subprocess.Popen([str(tree / 'efs-fuse'), c.ep(1), str(path), '-f', '-o', opts], stdout=log,
                             stderr=subprocess.STDOUT, env=c.env)
        end = time.time() + 30
        while time.time() < end and p.poll() is None and not os.path.ismount(path):
            time.sleep(0.1)
        up = os.path.ismount(path)
        print(f'-o {opts}: mounted={up} efs-fuse exit={p.poll()}')
        for x in line(path):
            print('  /proc/mounts:', x)
        flags = line(path)[0].split()[3].split(',') if up else []
        if up:
            subprocess.run(['fusermount3', '-u', str(path)], check=True)
        p.wait(60)
    said = logp.read_text(errors='replace')
    for x in said.splitlines():
        if 'suid' in x.lower() or 'fusermount' in x.lower():
            print('  log:', x)
    if opts == 'nosuid':
        expect(up and 'nosuid' in flags and p.returncode == 0, '-o nosuid mounts nosuid')
    else:
        expect(not up and p.returncode == 1 and 'option suid is refused' in said, f'-o {opts} refused')


def helper_mount(c, name, how, opts):
    """how: 'mount.fuse3' (the argv mount(8) gives it), 'mount -t' or 'fstab' (both need uid 0). opts None: no -o."""
    helper = shutil.which('mount.fuse3', path='/sbin:/usr/sbin:/bin:/usr/bin')
    path, logp = c.dir / name, c.dir / (name + '.log')
    label = f'{how} {"(no options)" if opts is None else "-o " + opts}'
    why = None
    if how == 'mount.fuse3':
        why = None if helper else 'mount.fuse3 not installed'
    elif os.getuid() != 0:
        why = 'needs uid 0'
    elif not shutil.which('efs-fuse', path='/usr/local/bin:/usr/bin'):
        why = 'no efs-fuse in /usr/local/bin or /usr/bin'
    if why:
        print(f'{label}: NOTRUN, {why}')
        return
    path.mkdir()
    o = [] if opts is None else ['-o', opts]
    if how == 'mount.fuse3':
        argv = [helper, c.ep(1), str(path), *o, '-t', 'fuse.efs-fuse']
    elif how == 'mount -t':
        argv = ['mount', '-t', 'fuse.efs-fuse', c.ep(1), str(path), *o]
    else:
        table = c.dir / (name + '.fstab')
        table.write_text(f'{c.ep(1)} {path} fuse.efs-fuse {opts} 0 0\n')
        argv = ['mount', '-T', str(table), str(path)]
    env = dict(c.env, PATH=f'{tree}:{os.environ["PATH"]}')
    with open(logp, 'w') as log:  # a file, not a pipe: the daemon keeps it open
        rc = subprocess.run(argv, stdout=log, stderr=subprocess.STDOUT, env=env, timeout=90).returncode
    up = os.path.ismount(path)
    print(f'{label}: exit={rc} mounted={up}')
    flags = []
    for x in line(path):
        flags = x.split()[3].split(',')
        print('  /proc/mounts:', x)
    said = logp.read_text(errors='replace')
    for x in said.splitlines():
        if 'suid' in x.lower() or (rc and 'option suid is refused' not in said):
            print('  log:', x)
    if up:
        if how == 'mount -t':  # reported only: root changing the flags afterwards does not ask efs-fuse
            r = subprocess.run(['mount', '-i', '-o', 'remount,bind,suid', str(path)], capture_output=True, text=True)
            print(f'  mount -i -o remount,bind,suid: exit={r.returncode} {r.stderr.strip()}')
            for x in line(path):
                print('  /proc/mounts:', x)
        subprocess.run(['fusermount3', '-u', str(path)], check=True)
        pid = int(said.split('efs-fuse daemon pid=')[1].split()[0])
        end = time.time() + 60
        while os.path.exists(f'/proc/{pid}') and time.time() < end:
            time.sleep(0.1)
        assert not os.path.exists(f'/proc/{pid}'), f'efs-fuse {pid} still running'
    if 'nosuid' in (opts or '').split(','):
        asked = {'nosuid', 'nodev'} & set(opts.split(','))
        expect(rc == 0 and up and asked <= set(flags), f'{label} mounts {sorted(asked)}')
    else:
        left = [p.parent.name for p in Path('/proc').glob('[0-9]*/cmdline')
                if os.fsencode(path) in (p.read_bytes() if p.exists() else b'').split(b'\0')]
        expect(rc != 0 and not line(path) and not left and 'option suid is refused' in said,
               f'{label} refused, nothing left (processes {left})')


def mode(path):
    return oct(stat.S_IMODE(os.stat(path).st_mode))


def cell(case, a, b):
    """a, b: one directory as the writing and the other client see it."""
    name = case
    os.close(os.open(a / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o755))
    fd = os.open(a / name, os.O_WRONLY)
    try:
        if case == 'seen_fstat_unpublished':
            assert os.write(fd, b'a' * 4096) == 4096
        os.chmod((a if case == 'own_chmod' else b) / name, 0o6755)
        before = mode(b / name)
        if case == 'peer_removed':  # A is shown the bits, then B takes them off: A's held row keeps them
            os.stat(a / name)
            os.chmod(b / name, 0o755)
            print(f'{case:24} B chmod 0755 after A saw 06755; A stat() {mode(a / name)}, B stat() {mode(b / name)}')
        if case == 'seen_stat':
            os.stat(a / name)
        if case == 'seen_fstat_unpublished':
            os.fstat(fd)
        got = os.write(fd, b'b' * 4096)
        after = mode(b / name)
        os.fsync(fd)
    finally:
        os.close(fd)
    closed = mode(b / name)
    print(f'{case:24} chmod 06755 -> {before}; write()={got}; after write {after}, after close {closed}')
    return got, after, closed


def call(name, fn):
    try:
        r = fn()
        print(f'  {name} -> {r}', flush=True)
    except OSError as e:
        print(f'  {name} -> -1 {errno.errorcode[e.errno]}', flush=True)


def k392(c, a, b):
    """K392 (--k392): the order of chmod() and open(), a mode without set-ID bits, fchmod(), and what is left after
    the write() that fails: the next write(), fsync() and close() on the same descriptor, then a fresh mount."""
    for name in ('chmod_before_open', 'held_chmod_0600', 'held_fchmod_06755', 'held_chmod_06755',
                 'held_chmod_06755_no_peer_stat', 'held_chmod_06755_reopen',
                 'held_fchmod_06755_other_mount'):
        os.close(os.open(a.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o755))
        if name == 'chmod_before_open':
            os.chmod(a.path / name, 0o6755)
        fd = os.open(a.path / name, os.O_WRONLY)
        if name == 'held_chmod_0600':
            os.chmod(a.path / name, 0o600)
        if name.startswith('held_fchmod_06755'):
            os.fchmod(fd, 0o6755)
        if name.startswith('held_chmod_06755'):
            os.chmod(a.path / name, 0o6755)
        if name.endswith('_no_peer_stat'):
            print(f'{name}: mount B does not touch the file')
        else:
            print(f'{name}: B stat() mode {mode(b.path / name)}')
        call('write', lambda: os.write(fd, b'b' * 4096))
        call('second write', lambda: os.write(fd, b'c' * 4096))
        call('fsync', lambda: os.fsync(fd))
        if not name.endswith('_other_mount'):
            call('close', lambda: os.close(fd))
        if name.endswith('_other_mount'):  # A's descriptor is still open
            other = os.open(b.path / name, os.O_WRONLY)
            call('open on mount B, write', lambda: os.write(other, b'e' * 4096))
            call('close', lambda: os.close(other))
            print(f'  B stat() mode {mode(b.path / name)}, A stat() mode {mode(a.path / name)}')
        if name.endswith('_reopen'):
            fd = os.open(a.path / name, os.O_WRONLY)
            call('reopen O_WRONLY, write', lambda: os.write(fd, b'd' * 4096))
            call('close', lambda: os.close(fd))
            print(f'  A stat() mode {mode(a.path / name)}')
        if name.endswith('_other_mount'):
            call('close of A\'s descriptor', lambda: os.close(fd))
        fresh = Mount(c, 3, 'fresh-' + name)
        data = (fresh.path / name).read_bytes()
        print(f'  fresh mount: size {len(data)}, mode {mode(fresh.path / name)}, bytes ' +
              ''.join(f'{chr(x)}x{data.count(x)} ' for x in sorted(set(data))), flush=True)
        fresh.close()


work = Path(tempfile.mkdtemp(prefix='efs-k220-mc-', dir=os.environ.get('TMPDIR')))
env = dict({k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}, EFS_TRANSPORT='tcp')
c = Cluster(work, 'c', [1, 2, 3], env)
head = tree / '.head'
print('tree', head.read_text().strip() if head.exists() else tree, 'uid', os.getuid(), 'kernel', platform.release())
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='2G')
    c.wait_members((1, 2, 3), 3, timeout=120)
    a, b = Mount(c, 1, 'a'), Mount(c, 2, 'b')
    print('plain: /proc/mounts:', *line(a.path))
    expect('nosuid' in line(a.path)[0].split()[3].split(','), 'a plain mount is nosuid')
    if '--k392' in sys.argv[2:]:
        k392(c, a, b)
        raise SystemExit(0)
    for case in ('unseen', 'seen_stat', 'seen_fstat_unpublished', 'own_chmod', 'peer_removed'):
        # unseen: the known limit. uid 0 keeps the bits; peer_removed's writer must not put them back.
        want = '0o6755' if case == 'unseen' or (os.getuid() == 0 and case != 'peer_removed') else '0o755'
        expect(cell(case, a.path, b.path) == (4096, want, want), case)
    (work / 'local').mkdir()
    for case in ('unseen', 'own_chmod'):
        print('local file system:', end=' ')
        cell(case, work / 'local', work / 'local')
    a.close()
    b.close()
    for n, opts in enumerate(('suid', 'rw,dev,suid', 'nosuid')):
        option_mount(c, f's{n}', opts)
    for n, opts in enumerate((None, 'rw', 'rw,suid', 'rw,nosuid', 'rw,nosuid,nodev')):
        helper_mount(c, f'h{n}', 'mount.fuse3', opts)
    for n, opts in enumerate((None, 'nosuid', 'nosuid,nodev')):
        helper_mount(c, f'm{n}', 'mount -t', opts)
    for n, opts in enumerate(('defaults', 'nosuid', 'nosuid,nodev')):
        helper_mount(c, f'f{n}', 'fstab', opts)
finally:
    c.stop_all()
subprocess.run(os.environ.get('EFS_RUN_RM', 'rm -rf').split() + [str(work)], check=True, stdout=subprocess.DEVNULL)
print('PASS' if CHECK else 'RUN')
