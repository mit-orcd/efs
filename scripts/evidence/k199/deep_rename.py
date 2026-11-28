#!/usr/bin/env python3
"""K199: a directory rename into DEPTH directories that all sit on one metadata shard.

An unprivileged client can build such a chain: a new directory's shard is a hash of (parent inode, name, export
salt), and st_ino & 0xfff shows it. This script computes the names offline (one mkdir per level), renames a directory
into the deepest one, then makes a directory at the mount root to see whether metadata group 0 still answers.

With --restart-with TREE (a built tree), the members are then stopped and started again on the same stores with
TREE/tests/faults/efsd: it shows what a build that has the K199 halt answers over a log that another build committed
and cannot apply. They are started a second time to show that the halt returns.

With --recover-with TREE (a tree whose server applies what stalled this one), the members are started again under
TREE's server (efs-mgmt and efs-fuse are TREE's too from then on) and the call that never returned must have been applied: the entry is there, a mkdir at the root
succeeds and the replicas are identical. K199_RESTART=1 does the same restart with this tree after a call that
succeeded. K199_HALT_FIRST=TREE2 first starts the members under TREE2's server, which has to halt on the entry.

With --expiry-create, the cluster expiry policy is switched on and the first directory of the chain gets a folder
policy; the call under test is then mknod of a file in the deepest directory (an expiry birth reads all DEPTH
directories), not a rename; K199_CALL=symlink makes it a symlink. K199_REPEAT=N repeats the call up to N times
(stopping at EBUSY or no answer) and then makes two files at the mount root. K199_SPREAD=1 names the chain plainly,
so its directories fall on many shards. K199_TIMES=1 (with the servers built from a tree that apply_time.py patched)
prints how long each member took to apply each RESOLVE entry that the call under test committed.

usage: deep_rename.py DEPTH [--restart-with TREE | --recover-with TREE | --expiry-create]
Needs Linux, FUSE, tests/faults/efsd (no fault armed) and efs-fuse in the tree the script lies in. Starts three
members and one mount, prints the result lines, then stops every process it started by pid. K199_PORT_BASE=N takes
the listen ports from N..N+99.
"""
import ast
import errno
import os
from pathlib import Path
import re
import socket
import struct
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


def folder_expiry(cl, directory):
    """cluster policy on, then an hour's TTL on directory, with the RPC helper of tests/test_expiry_policy_live.py"""
    source = (Path(k.__file__).parent / 'test_expiry_policy_live.py').read_text()
    keep = [n for n in ast.parse(source).body
            if isinstance(n, ast.FunctionDef) and n.name in ('exact', 'rpc', 'folder_policy')
            or isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', '') == 'HELLO']
    names = {'socket': socket, 'struct': struct, 'time': time, 'SLOW': k.SLOW, 'ACCES': -16}
    exec(compile(ast.Module(keep, []), 'expiry-rpc', 'exec'), names)
    out = k.mgmt(cl.c.env, 'expiry-policy', cl.c.ep(1), 'cluster', 'set', 'on', '0')[1]
    assert 'expiry=on' in out, out
    wait(cl.c, 'every member sees the expiry policy', lambda: all(
        'expiry_enabled=1' in k.mgmt(cl.c.env, 'gc-status', cl.c.ep(i))[1] for i in (1, 2, 3)))
    assert names['folder_policy'](cl.c, os.stat(directory).st_ino, 3600, 1) == 0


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
        for line in cl.b.text().splitlines()[-8:]:
            print(f'{tag}: old mount log: {line[:200]}', flush=True)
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


def use(tree):
    """the server and tools of TREE from here on: another build may speak another protocol version"""
    t = Path(tree).resolve()
    k.EFSD, k.MGMT, k.FUSE = t / 'tests/faults/efsd', t / 'efs-mgmt', t / 'efs-fuse'


def apply_times(cl, i):
    return [f'{a}:{b}' for a, b in re.findall(r'k199-apply len=(\d+) us=(\d+)', cl.c.log(i))]


def replayed(cl, tree, made, tag):
    """the same stores under TREE's server: it applies what is committed, the made entry is there, replicas agree"""
    for mount in list(cl.mounts):
        mount.close()
        cl.mounts.remove(mount)
    for i in (1, 2, 3):
        cl.c.stop(i)
    if os.environ.get('K199_HALT_FIRST'):  # a tree that halts on the entry runs over the stores before TREE does
        use(os.environ['K199_HALT_FIRST'])
        for i in (1, 2, 3):
            cl.c.restart(i)
        try:
            wait(cl.c, 'every member halted', lambda: cl.count(' INCOMPATIBLE entry ') >= 3)
        except AssertionError:
            for i in (1, 2, 3):
                status = k.mgmt(cl.c.env, 'raft-status', cl.c.ep(i))[1]
                print(f'{tag}: halting build, member {i}: halt lines {cl.c.log(i).count(" INCOMPATIBLE entry ")}; ' +
                      ' | '.join(x.strip() for x in status.splitlines() if re.search(r'\bgroup[= ]0\b', x)))
                print('\n'.join(x[:240] for x in cl.c.last_run(i).splitlines()[-12:]), flush=True)
            raise
        for i in (1, 2, 3):
            line = [x for x in cl.c.log(i).splitlines() if ' INCOMPATIBLE entry ' in x][-1]
            print(f'{tag}: halting build, member {i}: {line[line.index("raft-host:"):]}', flush=True)
            cl.c.stop(i)
    halts = cl.count(' INCOMPATIBLE entry ')
    use(tree)
    for i in (1, 2, 3):
        cl.c.restart(i)
    cl.c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    view = cl.mount(3, 'replayed')
    wait(cl.c, 'the entry is visible after the restart', lambda: os.path.lexists(view.path / made))
    os.mkdir(view.path / 'after-restart')
    view.close()
    cl.mounts.remove(view)
    k.assert_replicas_identical(cl.c)
    print(f'{tag}: restart with {tree}: the entry is there, mkdir at the root succeeds, replicas identical, '
          f'{cl.count(" INCOMPATIBLE entry ") - halts} halt lines from it', flush=True)


def main():
    depth = int(sys.argv[1])
    if os.environ.get('K199_PORT_BASE'):
        k.free_ports = ports_from(int(os.environ['K199_PORT_BASE']))
    os.umask(0)
    cl = m.Cluster('nested')
    left = []
    try:
        salt = int(re.search(r'root=1 salt=(\d+)', k.mgmt(cl.c.env, 'raft-status', cl.c.ep(1))[1]).group(1))
        spread = os.environ.get('K199_SPREAD')
        deepest = cl.a.path
        for level in range(depth):
            parent = 1 if not level else os.stat(deepest).st_ino
            name = f'l{level}' if spread else next(
                n for n in (f'l{level}-{j}' for j in range(1 << 20)) if mkdir_shard(parent, n, salt) == SHARD)
            deepest = deepest / name
            os.mkdir(deepest)
            assert spread or os.stat(deepest).st_ino & 0xfff == SHARD, f'level {level} is on another shard'
        expiry = sys.argv[2:3] == ['--expiry-create']
        if expiry:
            folder_expiry(cl, cl.a.path / deepest.relative_to(cl.a.path).parts[0])
        else:
            os.mkdir(cl.a.path / 'moved')
        where = 'on shards by name hash' if spread else f'on shard {SHARD}'
        print(f'K199 depth={depth}: {depth} directories {where}', flush=True)
        if not expiry:
            call = ('rename', cl.a.path / 'moved', deepest / 'moved')
        elif os.environ.get('K199_CALL') == 'symlink':
            call = ('symlink', 'target', deepest / 'born')
        else:
            call = ('mknod', deepest / 'born')
        seen = {i: len(apply_times(cl, i)) for i in (1, 2, 3)}
        answer, p = timed(40, *call)
        left.append(p)
        print(f'K199 depth={depth}: {call[0]} -> {answer}', flush=True)
        if os.environ.get('K199_TIMES'):
            os.mkdir(cl.a.path / 'settled')  # a later entry of the group: the call's RESOLVE is applied before it
            for i in (1, 2, 3):
                new = apply_times(cl, i)[seen[i]:]
                print(f'K199 depth={depth}: member {i}: RESOLVE entries of the call, bytes:us = '
                      f'{" ".join(new)}', flush=True)
        if os.environ.get('K199_REPEAT'):
            # the same call again and again on one mount, then calls that nothing refuses
            answers = {}
            for i in range(int(os.environ['K199_REPEAT'])):
                a, p = timed(40, *call[:-1], deepest / f'again-{i}')
                left.append(p)
                answers[a] = answers.get(a, 0) + 1
                if a.startswith('no answer') or a == 'EBUSY':
                    break
            print(f'K199 depth={depth}: {i + 1} more {call[0]} into the same directory -> {answers}', flush=True)
            for i in range(2):
                t0 = time.monotonic()
                a, p = timed(45, 'mknod', cl.a.path / f'plain-{i}')
                left.append(p)
                print(f'K199 depth={depth}: mknod at the root -> {a} in {time.monotonic() - t0:.0f} s', flush=True)
        probe, p = timed(20, 'mkdir', cl.a.path / 'after')
        left.append(p)
        print(f'K199 depth={depth}: mkdir at the root afterwards -> {probe}', flush=True)
        print(f'K199 depth={depth}: server log lines with "INCOMPATIBLE": {cl.count("INCOMPATIBLE")}')
        for i in (1, 2, 3):
            for line in k.mgmt(cl.c.env, 'raft-status', cl.c.ep(i))[1].splitlines():
                if re.search(r'\bgroup[= ]0\b', line):
                    print(f'K199 depth={depth}: member {i}: {line.strip()}')
        made = (deepest / ('born' if expiry else 'moved')).relative_to(cl.a.path)
        if len(sys.argv) > 2 and not expiry:
            assert sys.argv[2] in ('--restart-with', '--recover-with'), sys.argv[2]
            assert all(p.poll() is not None for p in left), 'a call is still open'
            if sys.argv[2] == '--restart-with':
                restarted(cl, sys.argv[3], f'K199 depth={depth}', left)
            else:
                replayed(cl, sys.argv[3], made, f'K199 depth={depth}')
        elif os.environ.get('K199_RESTART'):
            replayed(cl, Path(__file__).resolve().parents[3], made, f'K199 depth={depth}')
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
