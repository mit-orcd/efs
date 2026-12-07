#!/usr/bin/env python3
"""K236 (D83): the requests one mount sends and the commits the members make for one new-file cycle,
open(O_CREAT | O_EXCL) [+ N pwrite() of 4 KiB] + close(), on the tree this file is run in.

Three loopback members (TCP), one efs-fuse mount, 20 cycles after 5 that are not counted. The mount's writev() calls
are traced (strace -f -x); a frame is [length:4][type:1] and, for type 95 (a submit to a Raft group), [group][command]
[subcommand]. Prints per cycle: each kind of frame with its count, and the growth of every group's commit index, less
what the same members commit in the same time with nothing running. Whether a call waits for a request is read
from the per-call trace line: frames between a call's entry and its return. Usage: create_cycle_requests.py [N]"""
import collections, os, re, subprocess, sys, tempfile, time
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k

WRITES = int(sys.argv[1]) if len(sys.argv) > 1 else 0
CYCLES = 20


def commits(cluster):
    rc, out = k.mgmt(cluster.env, 'raft-status', cluster.ep(1))
    return {int(g): int(c) for g, c in re.findall(r'group (\d+) hosted=\d+ .*?commit=(\d+)', out)}


def cycles(mount, tag, count):
    marks = []
    for i in range(count):
        t0 = time.time()
        fd = os.open(mount.path / f'{tag}{i}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        t1 = time.time()
        for nth in range(WRITES):
            os.pwrite(fd, b'd' * 4096, nth * 4096)
        t2 = time.time()
        os.close(fd)
        marks.append((t0, t1, t2, time.time()))
    return marks


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k236-cycle-'))
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    cluster = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for node in (1, 2, 3):
            cluster.start(node, join=None if node == 1 else 1)
        cluster.wait_members([1, 2, 3], 3)
        mount = k.Mount(cluster, 1, 'one')
        cycles(mount, 'warm', 5)
        time.sleep(2)
        idle0 = commits(cluster); time.sleep(2); idle1 = commits(cluster)
        trace = work / 'trace'
        tracer = subprocess.Popen(['strace', '-f', '-ttt', '-x', '-s', '8', '-e', 'trace=writev,sendto,sendmsg,write',
                                   '-o', str(trace), '-p', str(mount.p.pid)], stderr=subprocess.DEVNULL)
        time.sleep(1)
        before = commits(cluster)
        start = time.time()
        marks = cycles(mount, 'f', CYCLES)
        took = time.time() - start
        time.sleep(1)   # what the mount sends after close() returned is counted too, as "after close"
        after = commits(cluster)
        tracer.send_signal(2); tracer.wait()
        kinds = collections.Counter()
        for line in trace.read_text().splitlines():
            m = re.match(r'\d+\s+([\d.]+) \w+\(', line)
            parts = re.findall(r'"((?:\\x[0-9a-f]{2})+)"', line)
            if not m or not parts:
                continue
            at = float(m[1])
            data = b''.join(bytes.fromhex(part.replace('\\x', '')) for part in parts[:2])
            head, body = data[:5], data[5:]
            if len(head) != 5:
                continue
            name = f'type {head[4]}'
            if head[4] == 95 and len(body) >= 3:
                name += f' group {body[0] & 0x7f} command {body[1]} sub {body[2]}'
            where = 'outside'
            for t0, t1, t2, t3 in marks:
                if t0 <= at <= t3:
                    where = 'open' if at <= t1 else 'pwrite' if at <= t2 else 'close'
            kinds[(name, where)] += 1
        for (name, where), n in sorted(kinds.items()):
            print(f'{n / CYCLES:6.2f} per cycle  {where:8s} {name}')
        for g in sorted(after):
            idle = (idle1[g] - idle0[g]) / 2 * (took + 1)
            print(f'group {g}: {(after[g] - before[g] - idle) / CYCLES:.2f} commits per cycle')
    finally:
        cluster.stop_all()
    subprocess.run(['rm', '-rf', str(work)])


main()
