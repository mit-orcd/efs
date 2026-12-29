#!/usr/bin/env python3
"""K631 cost on a mount: STALE rounds and replayed chunks of two writers, from the mount's report-stale lines.
Run from a built tree (make all), with EFS_STORE_ROOT and TMPDIR set: scripts/evidence/k631/cost.py
  synced:     16 pwrite() of 8 KiB per 128 KiB chunk, each followed by fsync(), 8 chunks
  sequential: a new 64 MiB file written in 128 KiB write()s, then close()
"""
import os, re, sys, tempfile, shutil
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
from k33_daemons import Cluster, Mount  # noqa: E402

CHUNK = 128 * 1024


def synced(path):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
    for i in range(8 * 16):
        os.pwrite(fd, bytes([i % 251 + 1]) * (CHUNK // 16), i * (CHUNK // 16))
        os.fsync(fd)
    os.close(fd)


def sequential(path):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
    for i in range(512):
        os.write(fd, bytes([i % 251 + 1]) * CHUNK)
    os.close(fd)


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k631-cost-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_TEST_')}
    c = Cluster(work, 'c', [1, 2, 3], env)
    try:
        c.start(1)
        for i in (2, 3):
            c.start(i, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'(formed: 3 members|n=3 formed|membership revision \d+: 3 members)', timeout=120, run=False)
        for n, f in enumerate((synced, sequential, synced, sequential, synced, sequential)):
            m = Mount(c, 1, f'm{n}')
            f(m.path / f'{f.__name__}{n}')
            m.close()
            log = m.logp.read_text(errors='replace')
            rounds = re.findall(r'^report-stale: .*?replayed=(\d+)', log, re.M)
            print(f'{f.__name__} stale_rounds={len(rounds)} replayed={sum(map(int, rounds))} '
                  f'stuck={len(re.findall(r"^report-stuck ", log, re.M))}', flush=True)
    finally:
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
