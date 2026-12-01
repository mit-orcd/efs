#!/usr/bin/env python3
"""python3 ops.py <built tree> [seconds] <op:workers,...>: scripts/evidence/k205/rates.py with more cells for K218:
rename (one file renamed back and forth), create (create and unlink; one count per pair; any suffix
names a second cell of the same operation, as rename-again), chmod (0600/0640 in turn), chown (to the caller's own uid and gid), truncate (4096/8192 in turn), utimens-one (every
worker on one file), utimens-one-2m (the same, odd workers through a second mount), mix-A-B (even workers A, odd workers B, e.g. mix-utimens-append; failures tagged by operation),
beside its utimens, append and append+fsync. Also prints each worker's call count. Same cluster, output and
environment (EFS_K205_PORTS, EFS_K205_KEEP)."""
from pathlib import Path

rates = Path(__file__).resolve().parent.parent / 'k205' / 'rates.py'
CHANGES = (
    ("        if op == 'utimens':\n", """        if op == 'chmod':
            os.chmod(path, 0o600 + 0o40 * (done & 1))
        elif op.startswith('rename'):
            os.rename(path + ('.r' if done & 1 else ''), path + ('' if done & 1 else '.r'))
        elif op.startswith('create'):
            os.close(os.open(path + '.c', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
            os.unlink(path + '.c')
        elif op == 'chown':
            os.chown(path, os.getuid(), os.getgid())
        elif op == 'truncate':
            os.truncate(path, 4096 + 4096 * (done & 1))
        elif op == 'utimens':
"""),
    ("fd = os.open(path, os.O_WRONLY | os.O_APPEND)\n", """tag = ''
if op.startswith('mix-'):
    op = op.split('-')[1 + int(path[-1]) % 2]
    tag = op + ':'
op = op.split('-one')[0]
fd = os.open(path, os.O_WRONLY | os.O_APPEND)
"""),
    ("failed.append(errno.errorcode", "failed.append(tag + errno.errorcode"),
    ("files = [m.path / f'{op}-{n}-{w}' for w in range(n)]",
     "m2 = k.Mount(c, 1, 'mnt2') if op.endswith('-2m') else m\n"
     "        files = [(m2 if w % 2 else m).path / f'{op}-{n}-{0 if \"-one\" in op else w}' for w in range(n)]"),
    ("'failed': dict(errnos)}", "'failed': dict(errnos), 'per_worker': [int(s[0]) for s in said]}"),
)
source = rates.read_text()
for anchor, text in CHANGES:
    assert source.count(anchor) == 1, f'rates.py changed: anchor gone: {anchor!r}'
    source = source.replace(anchor, text)
exec(compile(source, str(rates), 'exec'))
