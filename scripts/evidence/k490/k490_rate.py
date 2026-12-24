#!/usr/bin/env python3
"""K490 cost: fsync() rate of a degraded cluster, without and with finds. Run the same command from a devel tree and
from a tree with the change, alternating, on one physical host given alone.

Three members, member 3 stopped. Each round mount 1 writes --files files of --stripes x 128 KiB (close, no fsync):
that is the window of published unproven stripes, never more than the mount's 2^18 records; both live members hold
a fragment of each. Then every file is fsync()ed and only the fsync() calls are timed.
  --finds none    nothing is lost: the two trees must not differ.
  --finds once    one stored copy of a spare file is removed and read from mount 2 before the first fsync().
  --finds series  the same before every file's fsync() (a drive giving finds in series).
The change may pay one read-back of the window in once and series, never more: seconds(once or series) - seconds(none)
of the changed tree is that cost, and "proven" (this round's, from the mount log) is at most 2 x files x stripes.
"finds" is how many spare reads failed: fewer than planted and the round is NOTRUN.

EFS_STORE_ROOT set, built tree:  python3 scripts/evidence/k490/k490_rate.py --finds once
"""
import argparse, os, re, signal, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

a = argparse.ArgumentParser()
a.add_argument('--files', type=int, default=64)
a.add_argument('--stripes', type=int, default=32)
a.add_argument('--rounds', type=int, default=5)
a.add_argument('--finds', choices=('none', 'once', 'series'), required=True)
a = a.parse_args()
CHUNK = 128 * 1024
work = Path(tempfile.mkdtemp(prefix='efs-k490r-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
c = k.Cluster(work, 'c', [1, 2, 3], env)


def fragments():
    return {p for i in (1, 2) for p in (c.dir / f'n{i}').resolve().rglob('0.*.*')}


try:
    c.start(1, quota='64G')
    c.start(2, join=1, quota='64G')
    c.start(3, join=1, quota='64G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    w = k.Mount(c, 1, 'w', env=env)
    r = k.Mount(c, 2, 'r', env=env)
    c.stop(3, signal.SIGKILL)
    seen = 0
    for n in range(a.rounds):
        spare = []
        for s in range({'none': 0, 'once': 1, 'series': a.files}[a.finds]):
            before = fragments()
            (w.path / f's{n}-{s}').write_bytes(os.urandom(CHUNK))
            new = {int(p.name.split('.')[1]): p for p in fragments() - before}
            new[min(new)].unlink()
            spare.append(r.path / f's{n}-{s}')
        files = [w.path / f'f{n}-{i}' for i in range(a.files)]
        for p in files:
            p.write_bytes(os.urandom(CHUNK * a.stripes))
        spent, finds, planted = 0.0, 0, len(spare)
        for p in files:
            if spare:
                try:
                    spare.pop().read_bytes()
                except OSError:
                    finds += 1   # one copy left: the read fails after the member was asked
            fd = os.open(p, os.O_RDONLY)
            try:
                t = time.monotonic()
                os.fsync(fd)
                spent += time.monotonic() - t
            finally:
                os.close(fd)
        log = (c.dir / 'w.log').read_text(errors='replace')
        total = sum(int(x) for x in re.findall(r'(\d+) fragments proven by verification', log))
        proven, seen = total - seen, total
        if finds != planted:
            print(f'K490 rate NOTRUN: {finds} of {planted} planted finds happened')
            sys.exit(77)
        print(f'K490 rate finds={a.finds} round={n} files={a.files} stripes={a.stripes} seconds={spent:.3f} '
              f'fsync_per_s={a.files / spent:.1f} finds={finds} proven={proven}', flush=True)
finally:
    c.stop_all()
    print(f'logs: {work}')
