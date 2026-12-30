#!/usr/bin/env python3
"""1.0.4 opens a store written by 1.0.3 (D253): three members and one mount on this host, TCP, ports 18940-18942.
usage: EFS_STORE_ROOT=<dir> EFS_MOUNT_ROOT=<dir> cell.py OLD_TREE NEW_TREE      both built with `make -j16 all efsd`
       cell.py selftest
1.0.3 writes; every mount and member is stopped; 1.0.4 starts on the same stores and must show the same names, bytes,
link targets, xattrs, sizes, link counts, modes and time stamps, and then take new changes. Exit 0 pass, 1 fail, 2 NOTRUN.
Removes nothing but the one name the rename/unlink check unlinks through the mount (the workload)."""
import concurrent.futures, hashlib, os, socket, stat, subprocess, sys, time

BIG = 66000                 # past EFS_DIR_SPREAD_MIN (65536): a spread directory and its time stamps
PORTS = (18940, 18941, 18942)


def sh(tree, *cmd, **kw):
    r = subprocess.run(cmd, cwd=tree, capture_output=True, text=True, timeout=300, **kw)
    return r.returncode, r.stdout + r.stderr


def manifest(root):
    """{path: (type and mode, nlink, size, mtime_ns, ctime_ns, content or target, xattrs)}"""
    got = {}
    for d, dirs, files in os.walk(root):
        for p in [d] + [os.path.join(d, n) for n in files + [x for x in dirs if os.path.islink(os.path.join(d, x))]]:
            st = os.lstat(p)
            body, attrs = None, ()
            if stat.S_ISLNK(st.st_mode):
                body = os.readlink(p)
            else:
                attrs = tuple(sorted((k, os.getxattr(p, k)) for k in os.listxattr(p)))
                if stat.S_ISREG(st.st_mode) and st.st_size:
                    with open(p, 'rb') as f:
                        body = hashlib.sha256(f.read()).hexdigest()
            size = None if stat.S_ISDIR(st.st_mode) else st.st_size
            got[os.path.relpath(p, root)] = (st.st_mode, st.st_nlink, size, st.st_mtime_ns, st.st_ctime_ns, body, attrs)
    return got


def write(path, data):
    with open(path, 'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def fill(m):
    os.mkdir(f'{m}/d')
    for i in range(200):
        write(f'{m}/d/small{i}', os.urandom(4096))
    write(f'{m}/large', os.urandom(64 << 20))
    with open(f'{m}/sparse', 'wb') as f:
        f.seek(32 << 20)
        f.write(b'end')
    write(f'{m}/appended', b'a' * 5000)
    with open(f'{m}/appended', 'ab') as f:
        f.write(b'b' * 5000)
    os.link(f'{m}/d/small0', f'{m}/hard')
    os.symlink('d/small1', f'{m}/sym')
    os.setxattr(f'{m}/d/small2', 'user.k', b'v' * 100)
    os.rename(f'{m}/d/small3', f'{m}/renamed')
    write(f'{m}/mode', b'x')
    os.chmod(f'{m}/mode', 0o4750)
    os.utime(f'{m}/mode', ns=(1_000_000_001, 2_000_000_002))
    os.mkdir(f'{m}/big')
    with concurrent.futures.ThreadPoolExecutor(16) as ex:
        list(ex.map(lambda i: os.close(os.open(f'{m}/big/f{i}', os.O_WRONLY | os.O_CREAT, 0o644)), range(BIG)))


class Cluster:
    def __init__(self, tree, run, ip):
        self.tree, self.run, self.ip = os.path.abspath(tree), run, ip
        self.env = dict(os.environ, EFS_TRANSPORT='tcp')
        self.mnt = os.path.join(os.environ['EFS_MOUNT_ROOT'], os.path.basename(run))

    def ep(self, i):
        return f'{self.ip}:{PORTS[i]}'

    def start(self, init):
        for i in range(3):
            store = f'{self.run}/n{i + 1}:20G'
            if init and i == 0:
                assert sh(self.tree, './scripts/server.sh', 'init', self.ep(0), store, env=self.env)[0] == 0, 'init'
            join = [self.ep(0)] if init and i else []
            rc, text = sh(self.tree, './scripts/server.sh', self.ep(i), store, *join, env=self.env)
            assert 'efsd started' in text, f'member {i + 1}: {text[-400:]}'
        if init:
            for _ in range(30):
                if 'raft-mkfs rc=0 ' in sh(self.tree, './efs-mgmt', 'raft-mkfs', self.ep(0), env=self.env)[1]:
                    return
                time.sleep(2)
            raise AssertionError('raft-mkfs')

    def stop(self):
        for i in (2, 1, 0):
            rc, text = sh(self.tree, './scripts/server.sh', 'stop', f'{self.run}/n{i + 1}', env=self.env)
            assert rc == 0, f'member {i + 1} did not stop in order: {text[-400:]}'

    def mount(self):
        os.makedirs(self.mnt, exist_ok=True)
        with open(f'{self.run}/client.log', 'a') as f:
            subprocess.run(['timeout', '120', f'{self.tree}/efs-fuse', self.ep(0), self.mnt], stdout=f, stderr=f,
                           env=self.env, cwd=self.tree)
        for _ in range(120):
            if os.path.ismount(self.mnt):
                return
            time.sleep(1)
        raise AssertionError(f'mount failed, see {self.run}/client.log')

    def umount(self):
        assert subprocess.run(['fusermount3', '-u', self.mnt]).returncode == 0, 'unmount failed'
        for _ in range(120):
            if subprocess.run(['pgrep', '-f', f'efs-fuse {self.ep(0)} {self.mnt}$'],
                              capture_output=True).returncode:
                return
            time.sleep(1)
        raise AssertionError('client still running')


def differ(a, b):
    return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))


def main(old, new):
    root = os.environ.get('EFS_STORE_ROOT', '')
    if not (root.startswith('/data1/') and os.path.isdir(root) and os.access(root, os.W_OK)
            and os.environ.get('EFS_MOUNT_ROOT')):
        print('NOTRUN: EFS_STORE_ROOT (a directory under /data1) and EFS_MOUNT_ROOT must be set')
        return 2
    ip = os.environ.get('EFS_TEST_HOST') or socket.gethostbyname(socket.gethostname())
    run = f'{root}/upgrade104-{os.getpid()}'
    os.mkdir(run)                      # fails if it exists
    print(f'run {run}', flush=True)
    a, b = Cluster(old, run, ip), Cluster(new, run, ip)
    for c in (a, b):
        print(c.tree, sh(c.tree, 'sha256sum', 'efsd', 'efs-fuse')[1].split()[::2], flush=True)
    live, client = None, None
    try:
        live = a
        a.start(init=True)
        a.mount()
        client = a
        fill(a.mnt)
        a.umount()
        client = None
        a.mount()                      # what the servers hold, not what the writer remembers
        client = a
        before = manifest(a.mnt)
        a.umount()
        client = None
        a.stop()
        live = b
        b.start(init=False)
        b.mount()
        client = b
        bad = differ(before, manifest(b.mnt))
        assert not bad, f'{len(bad)} of {len(before)} entries differ, first {bad[:5]}'
        print(f'same: {len(before)} entries', flush=True)
        write(f'{b.mnt}/big/new', b'n' * 4096)
        os.rename(f'{b.mnt}/big/f1', f'{b.mnt}/big/moved')
        os.unlink(f'{b.mnt}/big/f2')
        with open(f'{b.mnt}/appended', 'ab') as f:
            f.write(b'c' * 5000)
        b.umount()
        client = None
        b.mount()
        client = b
        names = set(os.listdir(f'{b.mnt}/big'))
        assert len(names) == BIG and {'new', 'moved'} <= names and not {'f1', 'f2'} & names, 'big directory'
        with open(f'{b.mnt}/appended', 'rb') as f:
            assert f.read() == b'a' * 5000 + b'b' * 5000 + b'c' * 5000, 'appended'
        print('PASS: 1.0.4 opens the store 1.0.3 wrote')
        return 0
    finally:
        if client:
            client.umount()
        if live:
            live.stop()


def selftest():
    assert differ({'a': 1, 'b': 2}, {'a': 1, 'b': 3, 'c': 4}) == ['b', 'c']
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        write(f'{d}/f', b'x')
        os.symlink('f', f'{d}/l')
        if hasattr(os, 'listxattr'):
            m = manifest(d)
            assert set(m) == {'.', 'f', 'l'} and m['l'][5] == 'f' and not differ(m, manifest(d))
    print('selftest: PASS')


if __name__ == '__main__':
    if sys.argv[1:] == ['selftest']:
        selftest()
    else:
        sys.exit(main(*sys.argv[1:]))
