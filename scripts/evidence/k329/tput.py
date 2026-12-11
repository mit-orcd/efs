#!/usr/bin/env python3
"""K329 fix 1: write throughput with the metadata leaders split, three members on one host.
Usage, from a tree built with `make all tests/faults/efsd`: tput.py MOUNTS MIB_EACH
Prints MiB/s (write() in 1 MiB pieces, then fsync(), all mounts at once) and each member's CPU seconds meanwhile.
K329_COUNT=1 also counts the session questions members asked a leader (one log line each, so do not time that run)."""
import os, shutil, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

n, mib = int(sys.argv[1]), int(sys.argv[2])
work = Path(tempfile.mkdtemp(prefix='efs-k329t-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env['EFS_TRANSPORT'] = 'tcp'
count = os.environ.get('K329_COUNT') == '1'
extra = {'EFS_FAULT_SESS_ASK_HOLD_FILE': str(work / 'never'), 'K329_RI': '1'} if count else {}
c = k.Cluster(work, 'c', (1, 2, 3), env)
passed = False


def cpu(pid):
    f = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
    return (int(f[11]) + int(f[12])) / os.sysconf('SC_CLK_TCK')


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='40G', extra_env=extra)
    c.wait_voters((1, 2, 3), lambda _, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 1, groups=(0,))
    k.place_leaders(c, 2, groups=(2,))
    mounts = [k.Mount(c, 1 + i % 3, f't{i}') for i in range(n)]
    block = os.urandom(1 << 20)
    errors = []

    def write(i):
        try:
            fd = os.open(mounts[i].path / f'f{i}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            for _ in range(mib):
                assert os.write(fd, block) == len(block)
            os.fsync(fd)
            os.close(fd)
        except Exception as e:  # reported below: a failed writer voids the rate
            errors.append((i, repr(e)))
    threads = [threading.Thread(target=write, args=(i,)) for i in range(n)]
    before = {i: cpu(c.procs[i].pid) for i in (1, 2, 3)}
    started = time.monotonic()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    took = time.monotonic() - started
    used = ' '.join(f'm{i}={cpu(c.procs[i].pid) - before[i]:.1f}' for i in (1, 2, 3))
    assert not errors, errors
    gib = n * mib / 1024
    text = ''.join((c.dir / f'n{i}.log').read_text(errors='replace') for i in (1, 2, 3))
    out = f'TPUT mounts={n} mib_each={mib} seconds={took:.1f} MiB/s={n * mib / took:.0f} cpu_s {used}'
    if count:
        import re
        asks = re.findall(r'session ask group=\d+ kind=(\w+) sessions=(\d+) bytes=(\d+) rc=(-?\d+) ms=(\d+)', text)
        batches = [int(x) for x in re.findall(r'status batch tickets=(\d+)', text)]
        ri = text.count('k329 read-index')
        by = {k: [a for a in asks if a[0] == k] for k in ('admit', 'status')}
        out += f' read_index_per_GiB={ri / gib:.0f} asks_per_GiB={len(asks) / gib:.0f}'
        for k, v in by.items():
            out += f' {k}_per_GiB={len(v) / gib:.0f} {k}_bytes={sum(int(a[2]) for a in v) // max(len(v), 1)} {k}_mean_ms={sum(int(a[4]) for a in v) / max(len(v), 1):.2f}'
        out += f' status_batches_per_GiB={len(batches) / gib:.0f} tickets_per_batch={sum(batches) / max(len(batches), 1):.2f}'
    print(out, flush=True)
    c.check_alive()
    passed = True
finally:
    c.stop_all()
    if passed:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print(f'run directory {work}', flush=True)
