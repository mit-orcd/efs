#!/usr/bin/env python3
"""K199: a directory rename into DEPTH directories that all sit on one metadata shard.

An unprivileged client can build such a chain: a new directory's shard is a hash of (parent inode, name, export
salt), and st_ino & 0xfff shows it. This script computes the names offline (one mkdir per level), renames a directory
into the deepest one, then makes a directory at the mount root to see whether metadata group 0 still answers.

With --restart-with TREE (a built tree), the members are then stopped and started again on the same stores with
TREE/tests/faults/efsd: it shows what a build that has the K199 halt answers over a log that another build committed
and cannot apply. They are started a second time to show that the halt returns.

usage: deep_rename.py DEPTH [--restart-with TREE]
Needs Linux, FUSE, tests/faults/efsd (no fault armed) and efs-fuse in the tree the script lies in. Starts three
members and one mount, prints the result lines, then stops every process it started by pid. K199_PORT_BASE=N takes
the listen ports from N..N+99.
"""
import errno
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402
import test_k189_name_matrix as m  # noqa: E402
from test_k154_foreign_retry import wait  # noqa: E402

SHARD = 3  # odd: metadata group 0, as the root (shard 1) is; not the root's shard
CALL = 'import errno,os,sys\ntry:\n getattr(os,sys.argv[1])(*sys.argv[2:])\n print("ok")\n' \
       'except OSError as e:\n print(errno.errorcode.get(e.errno,e.errno))'


def mkdir_shard(parent, name, salt):
    """efs_kv_mkdir_shard (src/kv/kv_key.c)"""
    h = 2166136261
    for b in parent.to_bytes(8, 'big') + name.encode() + salt.to_bytes(8, 'big'):
        h = (h ^ b) * 16777619 & 0xffffffff
    shard = h & 0xfff
    return shard if parent == 1 else shard & ~1 | parent & 1


def timed(seconds, call, *args):
    """the call in its own process: a call that never returns must not hold this one"""
    p = subprocess.Popen([sys.executable, '-c', CALL, call, *map(str, args)], stdout=subprocess.PIPE, text=True)
    try:
        return p.communicate(timeout=seconds)[0].strip(), p
    except subprocess.TimeoutExpired:
        return f'no answer in {seconds} s', p


def ports_from(base):
    """k33_daemons.free_ports, searching 100 ports up from base (for a host with an assigned port range)"""
    def free_ports(n):
        out = []
        for port in range(base, base + 100):
            with socket.socket() as s:
                try:
                    s.bind((k.HOST, port))
                except OSError:
                    continue
            out.append(port)
            if len(out) == n:
                return out
        raise AssertionError(f'no {n} free ports from {base}')
    return free_ports


def restarted(cl, tree, tag, left):
    """the same stores under TREE's server: wait for every member's halt line, then calls through the old mount"""
    for i in (1, 2, 3):
        cl.c.stop(i)
    k.EFSD = Path(tree).resolve() / 'tests/faults/efsd'
    for turn in (1, 2):
        before = cl.count(' INCOMPATIBLE entry ')
        for i in (1, 2, 3):
            cl.c.restart(i)
        wait(cl.c, 'every member halted', lambda: cl.count(' INCOMPATIBLE entry ') >= before + 3)
        print(f'{tag}: start {turn} with {tree}: all three members logged the halt', flush=True)
        if turn == 2:
            break
        for i in (1, 2, 3):
            line = [x for x in cl.c.log(i).splitlines() if ' INCOMPATIBLE entry ' in x][-1]
            print(f'{tag}: member {i}: {line[line.index("raft-host:"):]}', flush=True)
        # the mount made before the restart on member 2: nothing it is asked for here is in a client cache
        root = cl.b.path
        calls = [('stat', root / 'never-looked-up'), ('listdir', root), ('mkdir', root / 'halted'),
                 ('rmdir', root / 'after')]
        started = [(c, path, subprocess.Popen([sys.executable, '-c', CALL, c, str(path)], stdout=subprocess.PIPE,
                                              text=True)) for c, path in calls]
        t0 = time.monotonic()
        for c, path, p in started:
            left.append(p)
            try:
                answer = p.communicate(timeout=max(0, t0 + 120 - time.monotonic()))[0].strip()
            except subprocess.TimeoutExpired:
                answer = 'no answer'
            print(f'{tag}: {c}({"mount root" if path == root else path.name}) -> {answer}, '
                  f'{time.monotonic() - t0:.0f} s after the calls began', flush=True)
        where = cl.c.dir / 'new-mount'
        where.mkdir()
        new = subprocess.Popen([str(k.FUSE), cl.c.ep(2), str(where), '-f'], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, env=cl.c.env)
        try:
            print(f'{tag}: a new mount exits {new.wait(timeout=40)}', flush=True)
        except subprocess.TimeoutExpired:
            print(f'{tag}: a new mount after 40 s: mounted={os.path.ismount(where)}, still running', flush=True)
            subprocess.run(['fusermount3', '-uz', str(where)], capture_output=True)
            new.kill()
            new.wait()
        for i in (1, 2, 3):
            cl.c.stop(i)


def main():
    depth = int(sys.argv[1])
    if os.environ.get('K199_PORT_BASE'):
        k.free_ports = ports_from(int(os.environ['K199_PORT_BASE']))
    os.umask(0)
    cl = m.Cluster('nested')
    left = []
    try:
        salt = int(re.search(r'root=1 salt=(\d+)', k.mgmt(cl.c.env, 'raft-status', cl.c.ep(1))[1]).group(1))
        deepest = cl.a.path
        for level in range(depth):
            parent = 1 if not level else os.stat(deepest).st_ino
            name = next(n for n in (f'l{level}-{j}' for j in range(1 << 20)) if mkdir_shard(parent, n, salt) == SHARD)
            deepest = deepest / name
            os.mkdir(deepest)
            assert os.stat(deepest).st_ino & 0xfff == SHARD, f'level {level} is on another shard'
        os.mkdir(cl.a.path / 'moved')
        print(f'K199 depth={depth}: {depth} directories on shard {SHARD}', flush=True)
        answer, p = timed(40, 'rename', cl.a.path / 'moved', deepest / 'moved')
        left.append(p)
        print(f'K199 depth={depth}: rename -> {answer}', flush=True)
        probe, p = timed(20, 'mkdir', cl.a.path / 'after')
        left.append(p)
        print(f'K199 depth={depth}: mkdir at the root afterwards -> {probe}', flush=True)
        for text in ('namespace-capacity phase=ancestry-shard', 'INCOMPATIBLE'):
            print(f'K199 depth={depth}: server log lines with "{text}": {cl.count(text)}')
        for i in (1, 2, 3):
            for line in k.mgmt(cl.c.env, 'raft-status', cl.c.ep(i))[1].splitlines():
                if re.search(r'\bgroup[= ]0\b', line):
                    print(f'K199 depth={depth}: member {i}: {line.strip()}')
        if len(sys.argv) > 2:
            assert sys.argv[2] == '--restart-with' and all(p.poll() is not None for p in left), 'a call is still open'
            restarted(cl, sys.argv[3], f'K199 depth={depth}', left)
    finally:
        stuck = [p for p in left if p.poll() is None]
        if stuck:
            for mount in cl.mounts:
                mount.p.kill()  # ends the FUSE connection, so the stuck calls return
        cl.close(keep=False)
        for p in stuck:
            p.kill()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
