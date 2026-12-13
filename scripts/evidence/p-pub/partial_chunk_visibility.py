#!/usr/bin/env python3
"""When does mount B see what mount A wrote once and still holds open (no fsync, no close)?

Three-member TCP cluster, mounts A (member 1) and B (member 2). Per case A does one write() of SIZE bytes to a new file
and holds it open HOLD seconds. Arms: idle (B does nothing until the last second), stat (B stat()s every second),
read (B open()+read()+close() every second). Then A closes and B looks once more. One more idle case uses a file that already exists. A runs with EFS_DCACHE_TRACE=1; the
log lines A and the members add during a case are printed with their times relative to the write().

Run on a test host from a built tree, store root per AGENTS.md:
  EFS_STORE_ROOT=/data1/efs/runs/<run> TMPDIR=$EFS_STORE_ROOT python3 scripts/evidence/p-pub/partial_chunk_visibility.py
"""
import datetime, errno, os, re, sys, tempfile, time
from pathlib import Path

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k

HOLD = int(os.environ.get('HOLD', 60))
SIZES = (64 << 10, 128 << 10, 1 << 20)
ARMS = ('idle', 'stat', 'read')
k.EFSD = root / 'efsd'   # the product daemon, not the fault build


def look(path, data, arm, t0):
    """One observation on B. Returns a short string that changes only when what B sees changes."""
    t = time.monotonic()
    try:
        if arm == 'read':
            fd = os.open(path, os.O_RDONLY)
            try:
                got = b''
                while chunk := os.read(fd, len(data) + 1 - len(got)):
                    got += chunk
            finally:
                os.close(fd)
            what = f'read {len(got)} bytes' + ('' if got == data else ' (content differs)' if got else '')
        else:
            st = os.stat(path)
            what = f'size={st.st_size} mtime=write{st.st_mtime - t0:+.3f}s'
    except OSError as e:
        what = errno.errorcode.get(e.errno, str(e.errno))
    return what, time.monotonic() - t


def added(logs, offsets, t0):
    """The lines each log gained, as (seconds after the write, name, line)."""
    out = []
    for name, p in logs.items():
        with open(p, errors='replace') as f:
            f.seek(offsets[name])
            for line in f.read().splitlines():
                m = re.match(r'\[?(\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d(?:\.\d+)?)', line)
                at = (datetime.datetime.fromisoformat(m.group(1)).replace(tzinfo=datetime.timezone.utc).timestamp() - t0
                      if m else float('nan'))   # the log stamps are UTC
                out.append((at, name, line[m.end():].lstrip('Z] ') if m else line))
    return out


def case(a, b, logs, arm, size, existing=False):
    name = f'{arm}-{size}' + ('-existing' if existing else '')
    data = (name.encode() * size)[:size]
    offsets = {n: os.path.getsize(p) for n, p in logs.items()}
    if existing:   # an empty file made and closed before: the open below creates nothing
        os.close(os.open(a.path / name, os.O_WRONLY | os.O_CREAT, 0o644))
        time.sleep(2)
        offsets = {n: os.path.getsize(p) for n, p in logs.items()}
    fd = os.open(a.path / name, os.O_WRONLY | os.O_CREAT, 0o644)
    seen = None
    try:
        t0 = time.time()
        start = time.monotonic()
        assert os.write(fd, data) == size
        print(f'\n## {name}: write() returned after {time.monotonic() - start:.3f} s; '
              f'A fstat mtime=write{os.fstat(fd).st_mtime - t0:+.3f}s', flush=True)
        for sec in range(1, HOLD + 1) if arm != 'idle' else (HOLD,):
            time.sleep(max(0, start + sec - time.monotonic()))
            what, took = look(b.path / name, data, arm, t0)
            if what != seen:
                first, seen = seen is None, what
                print(f'B t={sec}s: {what} (call took {took:.3f} s)', flush=True)
                if first:
                    print(f'A fstat after B first look: mtime=write{os.fstat(fd).st_mtime - t0:+.3f}s', flush=True)
            elif took > 1:
                print(f'B t={sec}s: unchanged, call took {took:.3f} s', flush=True)
        closing = time.monotonic()
    finally:
        os.close(fd)
    print(f'A close() at {closing - start:.3f} s took {time.monotonic() - closing:.3f} s')
    for how in ('stat', 'read'):
        print(f'B after close, {how}: {look(b.path / name, data, how, t0)[0]}')
    lines = added(logs, offsets, t0)
    kept = [x for x in sorted(lines, key=lambda x: (x[0] != x[0], x[0]))
            if re.search(r'dcache ino|delegation|report|publish|recall', x[2], re.I)]
    for at, who, line in kept[:14]:
        print(f'  log {at:8.3f} {who}: {line[:230]}')
    if kept[14:]:
        print(f'  ... {len(kept) - 14} more such lines, last at {kept[-1][0]:.3f}')


def main():
    if not k.fuse_ok():
        sys.exit('NOTRUN: needs /dev/fuse, fusermount3 and efs-fuse')
    work = Path(tempfile.mkdtemp(prefix='ppub-'))
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    c = k.Cluster(work, 'cluster', [1, 2, 3], env)
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1)
        c.wait_members([1, 2, 3], 3)
        a = k.Mount(c, 1, 'A', env=dict(env, EFS_DCACHE_TRACE='1'))
        b = k.Mount(c, 2, 'B')
        logs = {'A': a.logp, **{f'n{n}': c.dir / f'n{n}.log' for n in (1, 2, 3)}}
        for size in SIZES:
            for arm in ARMS:
                case(a, b, logs, arm, size)
        case(a, b, logs, 'idle', 64 << 10, existing=True)
    finally:
        c.stop_all()
    print(f'\nDONE; logs in {c.dir}')


if __name__ == '__main__':
    main()
