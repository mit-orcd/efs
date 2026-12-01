#!/usr/bin/env python3
"""EFS_EVIDENCE_PORTS=lo-hi python3 mount_check.py <built tree>

K220 on live mounts, one private three-member TCP cluster on one host:
1. the /proc/mounts line of an efs-fuse mount, as started plainly and with `-o suid`;
2. which write()s of the caller remove set-user-ID/set-group-ID bits: mount A holds the file open for writing, mount B
   (another client) runs chmod, A write()s, B stat()s. `local` is the same sequence on a file in TMPDIR.
Exit 0 when every cell ran; the modes are reported, not asserted. Linux, FUSE. Build first: make all efsd."""
import os, platform, stat, subprocess, sys, tempfile, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402
k33_daemons.EFSD = tree / 'efsd'
assert 'EFS_EVIDENCE_PORTS' in os.environ and fuse_ok()


def line(path):
    return [x for x in Path('/proc/mounts').read_text().splitlines() if x.split()[1] == str(path)]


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
        if up:
            subprocess.run(['fusermount3', '-u', str(path)], check=True)
        p.wait(60)
    for x in logp.read_text(errors='replace').splitlines():
        if 'suid' in x.lower() or 'fusermount' in x.lower():
            print('  log:', x)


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
        if case == 'seen_stat':
            os.stat(a / name)
        if case == 'seen_fstat_unpublished':
            os.fstat(fd)
        got = os.write(fd, b'b' * 4096)
        after = mode(b / name)
        os.fsync(fd)
    finally:
        os.close(fd)
    print(f'{case:24} chmod 06755 -> {before}; write()={got}; after write {after}, after close {mode(b / name)}')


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
    for case in ('unseen', 'seen_stat', 'seen_fstat_unpublished', 'own_chmod'):
        cell(case, a.path, b.path)
    (work / 'local').mkdir()
    for case in ('unseen', 'own_chmod'):
        print('local file system:', end=' ')
        cell(case, work / 'local', work / 'local')
    a.close()
    b.close()
    option_mount(c, 's', 'suid')
finally:
    c.stop_all()
subprocess.run(os.environ.get('EFS_RUN_RM', 'rm -rf').split() + [str(work)], check=True, stdout=subprocess.DEVNULL)
print('RUN')
