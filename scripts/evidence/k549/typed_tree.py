#!/usr/bin/env python3
"""The files of the typed upgrade run (typed.sh), on the mounted directory TOP.

  typed_tree.py write TOP LIST    write them, then put every name's inode, mode, links, size, times and sha256 in LIST
  typed_tree.py check TOP LIST    compare with LIST
  typed_tree.py after TOP         new writes: a new file, an append, a hard link, a shrink; read them back
"""
import hashlib, json, os, sys
from pathlib import Path


def body(tag, n):
    seed = hashlib.sha256(tag.encode()).digest()
    return (seed * (n // len(seed) + 1))[:n]


def write(path, data, flags=os.O_CREAT | os.O_WRONLY, at=None):
    fd = os.open(path, flags, 0o644)
    try:
        assert (os.write(fd, data) if at is None else os.pwrite(fd, data, at)) == len(data)
        os.fsync(fd)
    finally:
        os.close(fd)


def snapshot(top):
    out = {}
    for d, subs, files in os.walk(top):
        for n in sorted(subs) + sorted(files):
            p = Path(d) / n
            s = os.lstat(p)
            out[str(p.relative_to(top))] = [s.st_ino, s.st_mode, s.st_nlink, s.st_size if p.is_file() else 0,
                                            s.st_mtime_ns, s.st_ctime_ns,
                                            hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else '']
    return out


what, top = sys.argv[1], Path(sys.argv[2])
if what == 'write':
    for name, n in (('w128k', 131072), ('w512k', 524288), ('w8m', 8 << 20), ('odd', 12345)):
        write(top / name, body(name, n))
    for n in range(300):
        write(top / 'app', body(str(n), 137), os.O_CREAT | os.O_WRONLY | os.O_APPEND)
    write(top / 'se', body('se', 1 << 20))
    os.truncate(top / 'se', 100000)
    os.truncate(top / 'se', 300000)
    write(top / 'se', b'tail', at=400000)
    write(top / 'h', body('h', 65536))
    os.link(top / 'h', top / 'h2')
    os.mkdir(top / 'd')
    os.link(top / 'h', top / 'd' / 'h3')
    for n in range(200):
        (top / 'd' / f'late{n}').touch()
    os.rename(top / 'odd', top / 'd' / 'odd-moved')
    os.chmod(top / 'w128k', 0o600)
    os.truncate(top / 'w512k', 200000)
    want = snapshot(top)
    Path(sys.argv[3]).write_text(json.dumps(want))
    print(f'wrote {len(want)} names')
elif what == 'check':
    want, got = json.loads(Path(sys.argv[3]).read_text()), snapshot(top)
    bad = sorted(n for n in set(want) | set(got) if want.get(n) != got.get(n))
    print(f'CHECK {"PASS" if not bad else "FAIL"}: {len(want)} names: inode, mode, links, size, mtime, ctime, sha256; '
          f'differ: {({n: (want.get(n), got.get(n)) for n in bad[:3]}) if bad else "none"}')
    sys.exit(bool(bad))
else:
    new, before = body('post', 4 << 20), (top / 'app').read_bytes()
    write(top / 'post', new)
    write(top / 'app', b'after', os.O_WRONLY | os.O_APPEND)
    os.link(top / 'post', top / 'd' / 'post2')
    os.truncate(top / 'se', 50)
    ok = ((top / 'post').read_bytes() == new and (top / 'app').read_bytes() == before + b'after'
          and (top / 'd' / 'post2').stat().st_nlink == 2 and (top / 'se').stat().st_size == 50)
    print(f'CHECK {"PASS" if ok else "FAIL"}: new 4 MiB file, append, hard link, shrink, read back')
    sys.exit(not ok)
