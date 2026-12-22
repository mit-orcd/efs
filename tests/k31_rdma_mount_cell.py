#!/usr/bin/env python3
"""K31 gated RDMA mount cell: stat(), mkdir() and a 1 MiB write() with exact read-back.

Mount mode: the cell does not mount. The caller mounts each path with
scripts/client.sh WITHOUT -f, so efs-fuse daemonizes and forks (the K31 defect
path: the mount command returns while the forked daemon keeps serving). Running
the cell against a -f (foreground) mount does not exercise that path. Every step
is a plain syscall on the mount; a failure reports the step, errno and the byte
count.

By-hand run (generic; <dev> is the RDMA device, <member-a>/<member-b> the
member addresses, <mnt-a>/<mnt-b> two mount paths):
  EFS_TRANSPORT=rdma EFS_RDMA_DEV=<dev> scripts/client.sh <member-a>:<port> <mnt-a>
  EFS_TRANSPORT=rdma EFS_RDMA_DEV=<dev> scripts/client.sh <member-b>:<port> <mnt-b>
  python3 tests/k31_rdma_mount_cell.py <mnt-a> <mnt-b> --run-tag TAG
  Stop each mount with: efs-fuse --stop <mnt>, then fusermount3 -u <mnt>.

Usage: k31_rdma_mount_cell.py MOUNT [MOUNT2] [--run-tag TAG]
  MOUNT2, if given, reads the payload back through a second mount.
Exit 0 PASS (one JSON line), 1 FAIL (one JSON line with the failing step).
"""
import hashlib
import json
import os
import stat
import sys

SIZE = 1024 * 1024  # one 1 MiB write(), as in the K31 invariant


def result(verdict, **kw):
    kw['verdict'] = verdict
    print(json.dumps(kw, sort_keys=True))
    sys.exit(0 if verdict == 'PASS' else 1)


def fail(step, exc, **kw):
    result('FAIL', step=step, errno=getattr(exc, 'errno', None),
           error=str(exc) if exc is not None else None, **kw)


def read_all(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        chunks = []
        while True:
            b = os.read(fd, 1 << 20)
            if not b:
                break
            chunks.append(b)
        return b''.join(chunks)
    finally:
        os.close(fd)


def main():
    args = sys.argv[1:]
    tag = 'k31'
    if '--run-tag' in args:
        i = args.index('--run-tag')
        tag = args[i + 1]
        del args[i:i + 2]
    if not args:
        print('usage: k31_rdma_mount_cell.py MOUNT [MOUNT2] [--run-tag TAG]', file=sys.stderr)
        sys.exit(2)
    mnt = args[0]
    mnt2 = args[1] if len(args) > 1 else None
    name = '%s-%d' % (tag, os.getpid())

    try:
        st = os.stat(mnt)
    except OSError as e:
        fail('stat(mount)', e, path=mnt)
    if not stat.S_ISDIR(st.st_mode):
        fail('stat(mount)', None, path=mnt, mode=oct(st.st_mode))

    d = os.path.join(mnt, name)
    try:
        os.mkdir(d, 0o755)
    except OSError as e:
        fail('mkdir', e, path=d)
    try:
        dst = os.stat(d)
    except OSError as e:
        fail('stat(mkdir result)', e, path=d)
    if not stat.S_ISDIR(dst.st_mode):
        fail('stat(mkdir result)', None, path=d, mode=oct(dst.st_mode))

    # 1 MiB of deterministic bytes, distinct per run
    seed = hashlib.sha256(name.encode()).digest()
    data = (seed * (SIZE // len(seed) + 1))[:SIZE]
    path = os.path.join(d, 'payload.bin')
    try:
        fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o644)
    except OSError as e:
        fail('open(O_CREAT)', e, path=path)
    written = 0
    try:
        view = memoryview(data)
        while written < SIZE:
            n = os.write(fd, view[written:])
            if n <= 0:
                fail('write', None, path=path, bytes_written=written)
            written += n
        os.fsync(fd)
    except OSError as e:
        fail('write/fsync', e, path=path, bytes_written=written, bytes_wanted=SIZE)
    finally:
        os.close(fd)

    digest = hashlib.sha256(data).hexdigest()
    readers = [('mount1', mnt)] + ([('mount2', mnt2)] if mnt2 else [])
    seen = {}
    for label, root in readers:
        p = os.path.join(root, name, 'payload.bin')
        try:
            got = read_all(p)
        except OSError as e:
            fail('read-back(%s)' % label, e, path=p)
        if len(got) != SIZE:
            fail('read-back(%s)' % label, None, path=p, bytes_read=len(got), bytes_wanted=SIZE)
        if got != data:
            first = next(i for i in range(SIZE) if got[i] != data[i])
            fail('read-back(%s)' % label, None, path=p, first_diff_offset=first, bytes_read=len(got))
        seen[label] = hashlib.sha256(got).hexdigest()

    result('PASS', dir=d, bytes=SIZE, sha256=digest, readback=seen)


if __name__ == '__main__':
    main()
