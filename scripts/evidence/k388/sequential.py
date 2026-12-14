#!/usr/bin/env python3
# K388 minimal probe: mount B O_APPEND write()s four 4 KiB records, one byte value each, and fsync()s; mount C reads.
# argv: who creates the empty file (A or B), number of files. Run from the root of a built tree.
import os, re, sys, tempfile, shutil, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons
from k33_daemons import Cluster, Mount
k33_daemons.EFSD = k33_daemons.root / 'efsd'
who, files = sys.argv[1], int(sys.argv[2])
work = Path(tempfile.mkdtemp(prefix='k388m-')).resolve()
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env['EFS_TRANSPORT'] = 'tcp'
c, mounts, bad = Cluster(work, 'k388m', [1, 2, 3], env), [], 0
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    for g, to in zip((0, 2), (1, 3)):
        k33_daemons.place_leaders(c, to, groups=(g,))
    mounts = [Mount(c, i, f'a-{i}', env=env) for i in (1, 2, 3)]
    A, B, C = mounts
    def runs(got):
        out = []
        for m in re.finditer(rb'(?s)(.)\1*', got):
            tag = 'zero' if m.group(1) == bytes(1) else m.group(1).decode()
            out.append(tag + '@%d+%d' % (m.start(), m.end() - m.start()))
        return ' '.join(out)
    want = b''.join(b'1234'[k:k + 1] * 4096 for k in range(4))
    for f in range(files):
        name = f'f{f}'
        (A.path / name).write_bytes(b'')
        fd = os.open(B.path / name, os.O_WRONLY | os.O_APPEND)
        for k in range(4):
            assert os.write(fd, want[k * 4096:(k + 1) * 4096]) == 4096
        os.fsync(fd)
        if who == 'closed':
            os.close(fd)
        first = (C.path / name).read_bytes() if os.environ.get('READ_FIRST') else want
        a = os.open(A.path / name, os.O_WRONLY)
        for k in range(8):
            assert os.pwrite(a, b'a' * (1 << 20), os.fstat(a).st_size + (4 << 20)) == 1 << 20
            os.fsync(a)
        os.close(a)
        if who == 'idle':
            os.close(fd)
        second = (C.path / name).read_bytes()[:16384]
        if first != want or second != want:
            bad += 1
            if bad <= 3:
                print(name, 'before A wrote:', len(first), runs(first), '| after A wrote:', runs(second))
    print(f'creator {who}: {bad} of {files} files wrong')
finally:
    for m in mounts:
        m.closing = True
        m.close()
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
