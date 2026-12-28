#!/usr/bin/env python3
"""K598: files of 4, 60, 64 KiB, an odd length, two chunks and zeros, written through one mount and read back through
a second one; then every fragment file on the three members' drives, as (path, size, sha of the whole file) lines, and the
members' stop lines.

argv: TREE (built: tests/faults/efsd efs-fuse efs-mgmt). Transport and device from the environment. Run it on the
unrepaired and the repaired tree with the same environment and compare the FRAG lines."""
import hashlib, os, re, sys, tempfile
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402


def body(name, n):
    seed = hashlib.sha256(name.encode()).digest()
    return (seed * (n // len(seed) + 1))[:n]


FILES = {name: body(name, n) for name, n in
         (('k4', 4096), ('k60', 61440), ('k64', 65536), ('odd', 12345), ('two', 196613))}
FILES['zeros'] = bytes(131072)

work = Path(tempfile.mkdtemp(prefix='k598-', dir=os.environ['TMPDIR']))
print('work', work, flush=True)
env = {a: b for a, b in os.environ.items() if not a.startswith('EFS_FAULT_')}
c = k.Cluster(work, 'c', [1, 2, 3], env)
try:
    for i in (1, 2, 3):
        c.start(i, join=1 if i > 1 else None)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=120)
    c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    a, b = k.Mount(c, 1, 'a'), k.Mount(c, 2, 'b')
    for name, data in FILES.items():
        fd = os.open(a.path / name, os.O_CREAT | os.O_WRONLY, 0o644)
        try:
            assert os.write(fd, data) == len(data)
            os.fsync(fd)
        finally:
            os.close(fd)
    for name, data in FILES.items():
        assert (b.path / name).read_bytes() == data, f'{name}: read back differs'
    print('READBACK PASS', len(FILES), 'files', flush=True)
finally:
    c.stop_all()
frags = []
for i in (1, 2, 3):
    top = c.dir / f'n{i}' / 'data'
    for d, _, names in os.walk(top):
        for f in names:
            p = Path(d) / f
            raw = p.read_bytes()  # the whole file, the record's tail page included
            frags.append((str(p.relative_to(top)), len(raw), hashlib.sha256(raw).hexdigest()))
for name, size, digest in sorted(frags):
    print('FRAG', name, size, digest)
for i in (1, 2, 3):
    said = (c.dir / f'n{i}.log').read_text(errors='replace')
    for line in said.splitlines():
        if re.search(r'store: (fragment writes=|put O_DIRECT)|transport |runtime error:|AddressSanitizer', line):
            print(f'n{i}: {line[-200:]}')
