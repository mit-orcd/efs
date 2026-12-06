#!/usr/bin/env python3
"""K236 (D83 trial): what files cost later when the creating mount keeps their cache rights past close(), on the tree
this file is run in. Run it on devel, the head and the trial and compare.

Three loopback members (TCP), mounts A and B on different members, N files of 4 KiB per step, each step in a directory
of its own, created and closed by A:
  held      A holds N new files open, three 4 KiB writes each, not stored: B's ls -l, ms and commits per file
            (HELD_ONLY=1 in the environment runs this step alone)
  ls        B lists the directory and stat()s every file (ls -l), twice: ms and commits per file, every size 4096
  open      B open() + pread() + close() of every file: ms and commits per file, and the bytes must be A's
  load      A creates files with three 4 KiB writes for 4 s, alone and while B lists the directory in a loop: files/s
  peer      B unlinks half of A's 200 closed files and renames a file of its own over the others: what A then gets
  own       A itself: stat, chmod, rename, open(O_TRUNC) + write, append, on 20 files; B must read the results
  unlink    A: create + write + close + unlink per cycle: ms and commits per cycle; free blocks before and 3 s after
  unmount   seconds A's unmount takes with the N files of this step, then B's open() + pread() of one of them
  killed    a third mount creates K files, closes them and is killed (SIGKILL). B's stat(), open() + pread(), ls -l
            (two entries) and unlink(): seconds and result each. Then the operator fences and attests, and B's
            stat(), read (the bytes must be the dead mount's), ls -l of all K, unlink of all K, free blocks
Prints one JSON line. Usage: kept_rights_prices.py [N, default 2000] [K, default N]"""
import json, os, re, resource, shutil, sys, tempfile, threading, time
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k

N = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
K = int(sys.argv[2]) if len(sys.argv) > 2 else N
DATA = b'd' * 4096


def commits(cluster):
    rc, out = k.mgmt(cluster.env, 'raft-status', cluster.ep(1))
    return sum(int(c) for c in re.findall(r'group \d+ hosted=\d+ .*?commit=(\d+)', out))


def make(mount, name, count=None):
    d = mount.path / name
    os.mkdir(d)
    for i in range(N if count is None else count):
        fd = os.open(d / f'f{i}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        os.pwrite(fd, DATA, 0)
        os.close(fd)
    time.sleep(1)   # what the mount sends after the last close() is not the next step's cost
    return name


def timed(call):
    start = time.monotonic()
    try:
        value = call()
    except OSError as e:
        value = f'errno {e.errno}'
    return round(time.monotonic() - start, 2), value


def read_one(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        return os.pread(fd, 4096, 0) == DATA
    finally:
        os.close(fd)


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k236-kept-'))
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    cluster = k.Cluster(work, 'c', (1, 2, 3), env)
    class Shown(dict):   # each result as it comes: a step that hangs must not hide the ones before it
        def __setitem__(self, key, value):
            print(f'  {key}: {value}', file=sys.stderr, flush=True)
            dict.__setitem__(self, key, value)
    out = Shown()
    out['files'] = N
    try:
        for node in (1, 2, 3):
            cluster.start(node, join=None if node == 1 else 1)
        cluster.wait_members([1, 2, 3], 3)
        a, b = k.Mount(cluster, 1, 'a'), k.Mount(cluster, 2, 'b')
        time.sleep(2)
        idle0 = commits(cluster); time.sleep(2); idle = (commits(cluster) - idle0) / 2

        os.mkdir(a.path / 'held')
        hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
        resource.setrlimit(resource.RLIMIT_NOFILE, (hard, hard))
        fds = []
        for i in range(N):
            fds.append(os.open(a.path / 'held' / f'f{i}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
            for nth in range(3):
                os.pwrite(fds[-1], DATA, nth * 4096)
        time.sleep(1)
        before, start = commits(cluster), time.monotonic()
        sizes = [e.stat().st_size for e in os.scandir(b.path / 'held')]
        took = time.monotonic() - start
        time.sleep(1)
        out['held_ls_ms'] = round(took * 1000 / N, 3)
        out['held_ls_commits'] = round((commits(cluster) - before - idle * (took + 1)) / N, 2)
        assert sizes == [3 * 4096] * N, (len(sizes), set(sizes))
        for fd in fds:
            os.close(fd)
        if os.environ.get('HELD_ONLY'):
            print(json.dumps(out))
            return

        d = make(a, 'ls')
        def counted(name, call):
            before, start = commits(cluster), time.monotonic()
            call()
            took = time.monotonic() - start
            time.sleep(1)
            out[name + '_ms'] = round(took * 1000 / N, 3)
            out[name + '_commits'] = round((commits(cluster) - before - idle * (took + 1)) / N, 2)

        def ls(turn):
            sizes = [e.stat().st_size for e in os.scandir(b.path / d)]
            assert sizes == [4096] * N, (turn, len(sizes), set(sizes))
        for turn in ('ls_first', 'ls_again'):
            counted(turn, lambda: ls(turn))

        d = make(a, 'open')

        def read_all():
            assert all(read_one(b.path / d / f'f{i}') for i in range(N))
        counted('open_read', read_all)

        for turn in ('load_alone', 'load_listed'):
            os.mkdir(a.path / turn)
            stop = threading.Event()

            def lister():
                while not stop.is_set():
                    for e in os.scandir(b.path / turn):
                        try:
                            e.stat()
                        except FileNotFoundError:
                            pass
            thread = threading.Thread(target=lister)
            if turn == 'load_listed':
                thread.start()
            made, until = 0, time.monotonic() + 4
            while time.monotonic() < until:
                fd = os.open(a.path / turn / f'f{made}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                for nth in range(3):
                    os.pwrite(fd, DATA, nth * 4096)
                os.close(fd)
                made += 1
            stop.set()
            if turn == 'load_listed':
                thread.join()
            out[turn + '_files_per_s'] = round(made / 4)

        d = make(a, 'peer', 200)
        free0 = os.statvfs(a.path).f_bfree
        (b.path / d / 'mine').write_bytes(b'from b')
        for i in range(0, 200, 2):
            os.unlink(b.path / d / f'f{i}')
        for i in range(1, 200, 2):
            (b.path / d / f'x{i}').write_bytes(b'from b')
            os.rename(b.path / d / f'x{i}', b.path / d / f'f{i}')
        for i in range(200):
            p = a.path / d / f'f{i}'
            if i % 2:
                assert (os.stat(p).st_size, p.read_bytes()) == (6, b'from b'), i
            else:
                assert not os.path.exists(p), i
                try:
                    os.close(os.open(p, os.O_WRONLY))
                    raise AssertionError(('opened an unlinked name', i))
                except FileNotFoundError:
                    pass
        time.sleep(3)
        out['peer_ok'] = True
        out['peer_free_blocks_lost'] = free0 - os.statvfs(a.path).f_bfree

        d = make(a, 'own', 20)
        for i in range(20):
            p = a.path / d / f'f{i}'
            assert os.stat(p).st_size == 4096
            os.chmod(p, 0o600)
            os.rename(p, a.path / d / f'g{i}')
            fd = os.open(a.path / d / f'g{i}', os.O_WRONLY | os.O_TRUNC)
            os.write(fd, b'new')
            os.close(fd)
            fd = os.open(a.path / d / f'g{i}', os.O_WRONLY | os.O_APPEND)
            os.write(fd, b'er')
            os.close(fd)
        for i in range(20):
            p = b.path / d / f'g{i}'
            st = os.stat(p)
            assert (st.st_size, st.st_mode & 0o777, p.read_bytes()) == (5, 0o600, b'newer'), (i, st)
            assert not os.path.exists(b.path / d / f'f{i}')
        out['own_ok'] = True

        os.mkdir(a.path / 'unlink')
        time.sleep(1)
        free0, before, start = os.statvfs(a.path).f_bfree, commits(cluster), time.monotonic()
        for i in range(N):
            p = a.path / 'unlink' / f'f{i}'
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            os.pwrite(fd, DATA, 0)
            os.close(fd)
            os.unlink(p)
        took = time.monotonic() - start
        time.sleep(3)
        out['unlink_cycle_ms'] = round(took * 1000 / N, 3)
        out['unlink_cycle_commits'] = round((commits(cluster) - before - idle * (took + 3)) / N, 2)
        out['unlink_free_blocks_lost'] = free0 - os.statvfs(a.path).f_bfree

        c = k.Mount(cluster, 3, 'c')
        free0 = os.statvfs(b.path).f_bfree
        d = make(c, 'killed', K)
        uuid, epoch = re.search(r'session uuid=([0-9a-f]{32}) epoch=(\d+)', c.text()).groups()
        c.closing = True   # the harness ends the run for a mount that dies unannounced
        c.p.kill()
        c.p.wait()
        dead = b.path / d
        out['killed_files'] = K
        out['killed_stat'] = timed(lambda: os.stat(dead / 'f0').st_size)
        out['killed_open_read'] = timed(lambda: read_one(dead / 'f1'))

        def two():
            got = []
            for e in os.scandir(dead):
                got.append(timed(lambda: e.stat().st_size))
                if len(got) == 2:
                    break
            return got
        out['killed_ls_two_entries'] = timed(two)
        out['killed_unlink'] = timed(lambda: os.unlink(dead / 'f2'))
        out['fence'] = k.mgmt(cluster.env, 'raft-session', cluster.ep(1), 'fence', uuid)[0]
        out['attest'] = k.mgmt(cluster.env, 'raft-session', cluster.ep(1), 'attest-terminated', uuid, epoch)[0]
        out['attested_stat'] = timed(lambda: os.stat(dead / 'f3').st_size)
        out['attested_read_is_data'] = timed(lambda: read_one(dead / 'f4'))

        def all_sizes():
            sizes = [e.stat().st_size for e in os.scandir(dead)]
            return len(sizes), sorted(set(sizes))
        out['attested_ls_all'] = timed(all_sizes)

        def unlink_all():
            return sum(1 for e in os.scandir(dead) if os.unlink(e.path) is None)
        out['attested_unlink_all'] = timed(unlink_all)
        time.sleep(3)
        out['killed_free_blocks_lost'] = free0 - os.statvfs(b.path).f_bfree

        d = make(a, 'unmount')
        start = time.monotonic()
        a.close()
        out['unmount_s'] = round(time.monotonic() - start, 1)
        out['after_unmount_open_s'], out['after_unmount_open'] = timed(lambda: read_one(b.path / d / 'f0'))
        print(json.dumps(out))
    finally:
        cluster.stop_all()
    shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
