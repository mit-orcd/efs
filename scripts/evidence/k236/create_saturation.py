#!/usr/bin/env python3
"""K236 (D83): new files per second at saturation, and the members' commits per file, on the tree this file is run in.

Three loopback members (TCP). Each thread loops open(O_CREAT | O_EXCL) [+ one 4 KiB pwrite()] + close() in a
directory of its own for SECONDS. Shapes: 8 and 32 threads on one mount, and 4 mounts with 8 threads each.
Every shape gets members and mounts of its own (a filled store or a mount that keeps state per file it created
would slow the later shapes).
Prints one JSON line: per shape and write count, files per second, the growth of all groups' commit indexes per
file (less what the same members commit idle in the same time), and the seconds the slowest of the shape's mounts
took to unmount afterwards (30 means it did not end and was killed), the members leading group 0 and group 2
at the end of the shape with the members the mounts are on, and the size of the fullest member
directory against the 4 GiB quota each member is started with. Compare two trees with interleaved runs.
Usage: create_saturation.py [SECONDS, default 4]"""
import json, os, re, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k

SECONDS = float(sys.argv[1]) if len(sys.argv) > 1 else 4
QUOTA_GIB = 4   # a written 4 KiB file holds a 64 KiB fragment per member until packed: the harness's 1 GiB is full
                # after 16,384 files, and close() then waits on the full member (create-stall-20261205)


def fullest(cluster):
    """Bytes of the largest directory of the cluster (a member's store), to show the quota was not reached."""
    out = subprocess.run(['du', '-sb', '--', *[str(d) for d in cluster.dir.iterdir() if d.is_dir() and not os.path.ismount(d)]],
                         capture_output=True, text=True).stdout
    return max(int(line.split()[0]) for line in out.splitlines())


def commits(cluster):
    rc, out = k.mgmt(cluster.env, 'raft-status', cluster.ep(1))
    return sum(int(c) for c in re.findall(r'group \d+ hosted=\d+ .*?commit=(\d+)', out))


def worker(directory, writes, until, done):
    count = 0
    while time.monotonic() < until:
        fd = os.open(directory / f'f{count}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        if writes:
            os.pwrite(fd, b'd' * 4096, 0)
        os.close(fd)
        count += 1
    done.append(count)


def shape(cluster, mounts, threads, writes, tag, idle_per_s):
    dirs = []
    for m, mount in enumerate(mounts):
        for t in range(threads):
            d = mount.path / f'{tag}-{m}-{t}'
            os.mkdir(d)
            dirs.append(d)
    time.sleep(1)   # the mkdirs and the last shape's releases are not counted
    done, before, start = [], commits(cluster), time.monotonic()
    pool = [threading.Thread(target=worker, args=(d, writes, start + SECONDS, done)) for d in dirs]
    for t in pool:
        t.start()
    for t in pool:
        t.join()
    took = time.monotonic() - start
    time.sleep(1)   # what the mounts send after the last close() returned belongs to the files
    grown = commits(cluster) - before - idle_per_s * (took + 1)
    files = sum(done)
    return {'files_per_s': round(files / took), 'commits_per_file': round(grown / files, 2)}


def main():
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    result = {}
    for writes in (1, 0):
        for name, count, threads in (('1x8', 1, 8), ('1x32', 1, 32), ('4x8', 4, 8)):
            # Members and mounts of its own for every shape: no shape runs on a store the one before filled, or on
            # a mount that keeps state per file it created.
            work = Path(tempfile.mkdtemp(prefix='efs-k236-sat-'))
            cluster = k.Cluster(work, 'c', (1, 2, 3), env)
            try:
                for node in (1, 2, 3):
                    cluster.start(node, join=None if node == 1 else 1, quota=f'{QUOTA_GIB}G')
                cluster.wait_members([1, 2, 3], 3)
                tag = f'{name}w{writes}'
                use = [k.Mount(cluster, 1 + i % 3, f'{tag}m{i}') for i in range(count)]
                time.sleep(2)
                idle0 = commits(cluster); time.sleep(2); idle = (commits(cluster) - idle0) / 2
                result[f'{name}_w{writes}'] = row = shape(cluster, use, threads, writes, tag, idle)
                took = []
                for mount in use:
                    start = time.monotonic()
                    mount.close()
                    took.append(time.monotonic() - start)
                row['unmount_s'] = round(max(took), 1)
                # one member leading both metadata groups halves devel's create rate on a disk: compare like with like
                status = k.mgmt(cluster.env, 'raft-status', cluster.ep(1))[1]
                row['leaders'] = ' '.join(re.findall(r'leaders group0=node([0-9]+) group2=node([0-9]+)', status)[0])
                row['mount_members'] = [1 + i % 3 for i in range(count)]
                row['fullest_member_gib'] = round(fullest(cluster) / 2**30, 2)
            finally:
                cluster.stop_all()
                shutil.rmtree(work, ignore_errors=True)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
