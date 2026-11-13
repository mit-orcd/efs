#!/usr/bin/env python3
"""One mount, one writer, one file: whole chunk, 4 KiB, whole chunk, 4 KiB, each pwrite followed by fsync.
Prints errno and seconds of every call."""
import os, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402
CS = 128 * 1024
work = Path(tempfile.mkdtemp(prefix='seq-', dir=os.environ['TMPDIR']))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)
try:
    for n in (1, 2, 3):
        c.start(n, join=None if n == 1 else 1)
    c.wait_voters((1, 2, 3), lambda n, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=15)
    ma = k.Mount(c, 1, 'ma')
    fd = os.open(ma.path / 'y', os.O_WRONLY | os.O_CREAT, 0o644)
    print('tree', Path(__file__).resolve().parents[3].name)
    for step, (n, fill) in enumerate([(CS, b'\1'), (4096, b'\2'), (CS, b'\3'), (4096, b'\4'), (CS, b'\5')]):
        for call in ('pwrite', 'fsync'):
            t0 = time.monotonic(); err = 0
            try:
                os.pwrite(fd, fill * n, 0) if call == 'pwrite' else os.fsync(fd)
            except OSError as e:
                err = e.errno
            print(f'  step {step} {call} {n} bytes: errno {err} {time.monotonic() - t0:.2f}s', flush=True)
    try:
        os.close(fd)
    except OSError as e:
        print('  close errno', e.errno)
    for n in (1, 2, 3):
        log = (c.dir / f'n{n}.log')
        if log.exists():
            import re
            why = re.findall(r'pub-stale[^\n]*', log.read_text(errors='replace'))
            if why:
                print(f'  n{n} pub-stale lines {len(why)}: {why[0][:300]}')
finally:
    c.stop_all()
    subprocess.run(['rm', '-rf', str(work)])
