#!/usr/bin/env python3
"""K255 owed item: what the members hold for a file whose close() returned ENOSPC.

Fills the cluster of tests/test_k255_packer_full.py while every member refuses segment writes as full, then closes one
new file on each of two mounts. One mount is then killed (its cache is gone), the other stays. A third mount reads
both files, before the refusal is lifted and for 20 s after. Run from the tree root with the test's environment."""
import os, sys, time
from pathlib import Path
tests = Path(__file__).resolve().parents[3] / 'tests'
sys.path.insert(0, str(tests))
exec((tests / 'test_k255_packer_full.py').read_text().split('\nbad = []\n')[0])   # its helpers


def look(path):
    """What stat() and a read() of the whole file give."""
    try:
        size = f'size {path.stat().st_size}'
    except OSError as e:
        size = f'stat: {os.strerror(e.errno)}'
    try:
        data = path.read_bytes()
    except OSError as e:
        return f'{size}, read: {os.strerror(e.errno)}'
    return f'{size}, read {len(data)} bytes' + (' (as written)' if data == DATA else '')


c, kept, faults = cluster('left', (1, 2, 3))
try:
    (kept.path / 'd').mkdir()
    assert all(g[1] == 'OK' for g in load(kept.path / 'd', QUOTA // FRAG))
    killed, other = Mount(c, 1, 'killed'), Mount(c, 1, 'other')
    print(f'full: used {used(c)}', flush=True)
    print(f'kept mount:   open, write, close = {create(kept.path / "d" / "kept")[1:]}', flush=True)
    print(f'killed mount: open, write, close = {create(killed.path / "d" / "killed")[1:]}', flush=True)
    killed.closing = True     # the harness: this death is arranged
    killed.p.kill()
    killed.p.wait()
    names = [other.path / 'd' / n for n in ('kept', 'killed')]
    print(f'another mount, refusal still on: {[look(p) for p in names]}; used {used(c)}', flush=True)
    for f in faults.values():
        f.unlink()
    t = time.monotonic()
    for after in (2, 10, 20):
        time.sleep(max(0, t + after - time.monotonic()))
        print(f'another mount, {after} s after the refusal is lifted: kept, killed = {[look(p) for p in names]}; '
              f'used {used(c)}', flush=True)
finally:
    c.stop_all()
