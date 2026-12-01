#!/usr/bin/env python3
"""EFS_EVIDENCE_PORTS=lo-hi python3 mount_check.py <built tree> [--check]

K220 on live mounts, one private three-member TCP cluster on one host:
1. the /proc/mounts line of an efs-fuse mount, as started plainly and with `-o suid` / `-o nosuid`, directly and
   through mount.fuse3 (what mount(8) and /etc/fstab run);
2. which write()s of the caller remove set-user-ID/set-group-ID bits: mount A holds the file open for writing, mount B
   (another client) runs chmod, A write()s, B stat()s. `local` is the same sequence on a file in TMPDIR.
Exit 0 when every cell ran; the modes are reported. With --check, also assert what this branch is meant to do
(older heads: leave it off). Linux, FUSE. Build first: make all efsd."""
import os, platform, shutil, stat, subprocess, sys, tempfile, time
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


def helper_mount(c, name, opts):
    """The argv mount(8) gives mount.fuse3 for `mount -t fuse.efs-fuse NODE DIR -o opts` and for /etc/fstab."""
    helper = shutil.which('mount.fuse3', path='/sbin:/usr/sbin:/bin:/usr/bin')
    if not helper:
        print('mount.fuse3: NOTRUN, not installed')
        return
    path, logp = c.dir / name, c.dir / (name + '.log')
    path.mkdir()
    env = dict(c.env, PATH=f'{tree}:{os.environ["PATH"]}')
    with open(logp, 'w') as log:  # a file, not a pipe: the daemon keeps it open
        rc = subprocess.run([helper, c.ep(1), str(path), '-o', opts, '-t', 'fuse.efs-fuse'], stdout=log,
                            stderr=subprocess.STDOUT, env=env, timeout=90).returncode
    up = os.path.ismount(path)
    print(f'mount.fuse3 -o {opts}: exit={rc} mounted={up}')
    flags = []
    for x in line(path):
        flags = x.split()[3].split(',')
        print('  /proc/mounts:', x)
    said = logp.read_text(errors='replace')
    for x in said.splitlines():
        if 'suid' in x.lower():
            print('  log:', x)
    if up:
        subprocess.run(['fusermount3', '-u', str(path)], check=True)
        pid = int(said.split('efs-fuse daemon pid=')[1].split()[0])
        end = time.time() + 60
        while os.path.exists(f'/proc/{pid}') and time.time() < end:
            time.sleep(0.1)
        assert not os.path.exists(f'/proc/{pid}'), f'efs-fuse {pid} still running'
    if 'nosuid' in opts.split(','):
        expect(rc == 0 and up and 'nosuid' in flags, f'mount.fuse3 -o {opts} mounts nosuid')
    else:
        expect(rc != 0 and not up and 'option suid is refused' in said, f'mount.fuse3 -o {opts} refused')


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
    for case in ('unseen', 'seen_stat', 'seen_fstat_unpublished', 'own_chmod', 'peer_removed'):
        want = '0o6755' if case == 'unseen' else '0o755'  # unseen: the known limit
        expect(cell(case, a.path, b.path) == (4096, want, want), case)
    (work / 'local').mkdir()
    for case in ('unseen', 'own_chmod'):
        print('local file system:', end=' ')
        cell(case, work / 'local', work / 'local')
    a.close()
    b.close()
    for n, opts in enumerate(('suid', 'rw,dev,suid', 'nosuid')):
        option_mount(c, f's{n}', opts)
    for n, opts in enumerate(('rw', 'rw,suid', 'rw,nosuid')):
        helper_mount(c, f'h{n}', opts)
finally:
    c.stop_all()
subprocess.run(os.environ.get('EFS_RUN_RM', 'rm -rf').split() + [str(work)], check=True, stdout=subprocess.DEVNULL)
print('PASS' if CHECK else 'RUN')
