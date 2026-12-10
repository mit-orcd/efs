#!/usr/bin/env python3
"""K294: how long another mount gets EIO after a writer is killed, and what ends it.

Two killed writers on the cluster of tests/test_k255_packer_full.py:
  enospc  close() returned ENOSPC (every member refuses segment writes as full), then the mount is killed;
  open    no refusal at all: write() returned, the file is still open, the mount is killed.
A third mount calls stat() on both for WATCH_S, then the operator fences the two dead sessions and it looks again.
Run from the tree root with the test's environment: watch.py [WATCH_S, default 660]."""
import os, re, sys, threading, time
from pathlib import Path
tests = Path(__file__).resolve().parents[3] / 'tests'
sys.path.insert(0, str(tests))
exec((tests / 'test_k255_packer_full.py').read_text().split('\nbad = []\n')[0])   # its helpers
WATCH_S = int(sys.argv[1]) if len(sys.argv) > 1 else 660
t0 = time.monotonic()


def say(text):
    print(f'{time.monotonic() - t0:6.1f}s {text}', flush=True)


def look(path):
    """What stat() and a read() of the whole file give, and how long each took."""
    out = []
    for call in (lambda: f'size {path.stat().st_size}', lambda: f'read {len(path.read_bytes())} bytes'):
        t = time.monotonic()
        try:
            got = call()
        except OSError as e:
            got = os.strerror(e.errno)
        out.append(f'{got} ({time.monotonic() - t:.1f} s)')
    return ', '.join(out)


def kill(mount):
    mount.closing = True     # the harness: this death is arranged
    mount.p.kill()
    mount.p.wait()
    return re.search(r'session uuid=([0-9a-f]{32})', mount.text())[1]


c, first, faults = cluster('left', (1, 2, 3))
try:
    (first.path / 'd').mkdir()
    assert all(g[1] == 'OK' for g in load(first.path / 'd', QUOTA // FRAG))
    a = Mount(c, 1, 'a')
    say(f'enospc writer: open, write, close = {create(a.path / "d" / "enospc")[1:]}')
    sessions = [kill(a)]
    say('enospc writer killed; refusal lifted')
    for f in faults.values():
        f.unlink()
    b = Mount(c, 1, 'b')
    assert create(b.path / 'd' / 'closed')[1] == 'OK'
    fd = os.open(b.path / 'd' / 'open', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    assert os.write(fd, DATA) == len(DATA)
    sessions.append(kill(b))
    try:
        os.close(fd)           # the mount is gone: this only frees our descriptor
    except OSError:
        pass
    say('open writer killed')
    other = Mount(c, 1, 'other', env=dict(c.env, EFS_DCACHE_TRACE='1'))
    say(f'closed-ok file of the killed mount: {look(other.path / "d" / "closed")}')
    end = time.monotonic() + WATCH_S
    while True:
        for name in ('enospc', 'open'):
            say(f'{name}: {look(other.path / "d" / name)}')
        if time.monotonic() > end:
            break
        time.sleep(max(0, min(30, end - time.monotonic())))
    seen = sorted({re.sub(r'rev=\d+ ', '', l[l.find('delegation metadata'):]) for l in other.text().splitlines()
                   if 'delegation metadata' in l})
    say('reader trace states: ' + '; '.join(seen[:12]))
    for name, uuid in zip(('enospc', 'open'), sessions):
        rc, text = mgmt(c.env, 'raft-session', c.ep(1), 'fence', uuid)    # raft-session NODE OP UUID
        say(f'fence of the {name} writer: rc={rc} {text.strip()[-200:]}')
        say(f'{name} after the fence: {look(other.path / "d" / name)}')
finally:
    c.stop_all()
