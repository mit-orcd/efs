#!/usr/bin/env python3
"""K299: recovery keeps a root's barrier history when the only fragments it misses belong to deleted files.

Three fault-build members (which host every metadata group) and one mount; node 3 is SIGKILLed and restarted. Cases (argv, default all):
  deleted  the K297 shim holds the metadata-phase proof inside pread(); files of that inventory page are unlink()ed and
           reclaimed, then released. Asserted: superseded fragments, no void. Red on devel (rv_mark voids first).
           The sequence is scripts/evidence/k297/recovery_race.py's inventory case.
  needed   fragments of live files are removed while node 3 is down, and recovery crashes right after its first mark:
           the void line precedes the crash line, so the history was forgotten durably before the mark.
  count    the same removal, recovery runs through: one question, one void, every fragment marked.
  packed   small files are packed while the proof is held and their old chunk files removed: their inodes live, so
           the history is voided as before.
  unhosted six members, the deleted sequence on member 6: a member that does not host the inode's group still voids,
           as on devel. Printed only, never a failure: the behaviour is unchanged.
Every case prints fsync() and read() of a live file after recovery.
NOTRUN (77) without FUSE, as root, or without tests/faults/efsd."""
import os, re, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
VOID = r'barrier history forgotten.*a published fragment is missing without a mark'
ASK = r'unmarked missing fragment, file not proven deleted'


def frags(c, i):
    out = set()
    for d, _, names in os.walk(c.dir / f'n{i}' / 'data' / 'exports'):
        out |= {os.path.join(d, n) for n in names if re.match(r'^\d+\.\d+\.\d+$', n)}
    return out


def wait(what, cond, timeout=180):
    end = time.time() + timeout * k.SLOW
    while time.time() < end:
        v = cond()
        if v:
            return v
        time.sleep(0.1)
    raise AssertionError(f'timed out: {what}')


def put(m, name, size):
    with open(m.path / name, 'wb') as f:
        f.write(k.payload(name, size))
        f.flush()
        os.fsync(f.fileno())


def check(run, case, bad):
    """Print node 3's recovery lines and return the counters."""
    for l in run.splitlines():
        if ('recovery: ' in l and 'phase' not in l) or 'barrier history' in l or 'fault: injected' in l:
            print(f'REC {case} node3', l[:260], flush=True)
    return {n: max([int(x) for x in re.findall(rf'\b{n}=(\d+)', run)] or [0]) for n in ('superseded', 'marked')}


def posix(m, case, name, size, bad):
    fd = os.open(m.path / name, os.O_RDONLY)
    try:
        os.fsync(fd)
        err = 0
    except OSError as e:
        err = e.errno
    finally:
        os.close(fd)
    ok = (m.path / name).read_bytes() == k.payload(name, size)
    print(f'REC {case} fsync() of {name} after recovery: errno {err}; read() {"ok" if ok else "DIFFERS"}', flush=True)
    if err or not ok:
        bad.append(f'{case}: fsync errno {err}, read ok {ok}')


def run(case, work, so, bad):
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env.update(EFS_FAULT_PACK_INTERVAL_MS='200', EFS_FAULT_PACK_COMPACT_IDLE_S='1000000',
               EFS_FAULT_PACK_MIN_AGE_MS='15000' if case == 'packed' else '1000000000')
    v = 6 if case == 'unhosted' else 3  # the member that is killed and recovers
    c = k.Cluster(work, case, list(range(1, v + 1)), env)
    shim = work / f'shim-{case}'
    shim.mkdir()
    hooked = dict(LD_PRELOAD=str(so), K297_DIR=str(shim))
    held = lambda: (shim / 'read-held').exists() and (shim / 'read-held').read_text().strip()
    m = None
    try:
        c.start(1)
        c.start(2, join=1)
        c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        for i in range(4, v + 1):
            c.start(i, join=1)
            c.wait_log(i, rf'raft-host: up raft_id={i - 1} n={i} formed', timeout=60)
        m = k.Mount(c, 1, f'mnt-{case}')
        size = 3000 if case == 'packed' else 300000
        names = [f'f{n}' for n in range(16 if v == 6 else 8)]
        owner = {}
        for n in names:
            before = frags(c, v)
            put(m, n, size)
            for p in frags(c, v) - before:
                owner[p] = n
        total = len(frags(c, v))
        c.stop(v, sig=signal.SIGKILL)
        keep = names[0]
        if case in ('needed', 'count'):
            gone = sorted(owner)
            assert gone, 'node 3 holds no fragment'
            for p in gone:
                os.unlink(p)
            c.restart(v, extra_env={'EFS_FAULT_CRASH': 'recovery-marked'} if case == 'needed' else {})
        else:
            # The local scan reads each file once; the next read is the metadata phase.
            (shim / 'read-match').write_text(f'{total} /data/exports/\n')
            c.restart(v, extra_env=hooked)
            target = wait('metadata proof held', held)
            assert 'recovery: phase metadata' in c.last_run(v)
            keep = owner.get(target, names[0])
            if case in ('deleted', 'unhosted'):
                for n in names:
                    if n != keep:
                        os.unlink(m.path / n)
                deadset = {p for p, n in owner.items() if n != keep}
                wait(f'node {v} reclaimed the deleted files', lambda: not (deadset & frags(c, v)))
            else:
                # The switched-out chunk files are reclaimed only later, so the test removes them once packed.
                wait('node 3 holds a packed segment', lambda: any(
                    f for _, _, f in os.walk(c.dir / f'n{v}' / 'data' / 'segments')))
                time.sleep(2)  # the switch commits after the segment's PUTs
                for p in set(owner) - {target}:
                    Path(p).unlink(missing_ok=True)
            (shim / 'read-release').touch()

        if case == 'needed':
            c.wait_log(v, r'fault: injected crash at recovery-marked', timeout=120)
            log = c.last_run(v)
            check(log, case, bad)
            first = re.search(VOID, log)
            if not first or first.start() > log.index('fault: injected crash at recovery-marked'):
                bad.append('needed: no durable void before the first mark')
            c.stop(v, sig=signal.SIGKILL)
            c.restart(v)
        c.wait_log(v, r'recovery: verified in \d+ ms|recovery: FAILED', timeout=120)
        log = c.last_run(v)
        n = check(log, case, bad)
        voids, asks = len(re.findall(VOID, log)), len(re.findall(ASK, log))
        print(f'REC {case} superseded={n["superseded"]} marked={n["marked"]} void-lines={voids} question-lines={asks}',
              flush=True)
        if case == 'deleted':
            if not n['superseded']:
                bad.append('deleted: the case was not reached: nothing superseded')
            if voids:
                bad.append('deleted: history forgotten for fragments of deleted files')
        elif case == 'count':
            if n['marked'] != len(gone) or len(gone) < 2 or voids != 1 or asks != 1:
                bad.append(f'count: {len(gone)} removed, marked={n["marked"]} voids={voids} questions={asks}')
        elif case == 'unhosted':
            hit = re.search(ASK + r' \(invalid argument\)', log, re.I)
            print('REC unhosted: ' + (f'member {v} does not host the inode\'s group: history voided, as on devel (unchanged '
                  'behaviour, not a failure)' if hit and voids else 'not reached: every inode asked about was hosted here'),
                  flush=True)
        elif case == 'packed':
            if not voids:
                bad.append('packed: a live file\'s packed fragment did not void the history')
        posix(m, case, keep, size, bad)
    finally:
        (shim / 'read-release').touch()
        if m:
            m.close()
        c.stop_all()


def main():
    if os.getuid() == 0 or not k.fuse_ok() or not (ROOT / 'tests/faults/efsd').exists():
        print('NOTRUN: needs FUSE as non-root and tests/faults/efsd')
        return 77
    work = Path(tempfile.mkdtemp(prefix='k299-', dir=os.environ.get('TMPDIR')))
    so = work / 'shim.so'
    subprocess.run(['gcc', '-O2', '-Wall', '-shared', '-fPIC', '-o', str(so), str(ROOT / 'scripts/evidence/k297/shim.c'),
                    '-ldl', '-pthread'], check=True)
    bad = []
    for case in sys.argv[1:] or ['deleted', 'needed', 'count', 'packed', 'unhosted']:
        run(case, work, so, bad)
    for msg in bad:
        print('FAIL', msg)
    print('PASS' if not bad else 'FAIL')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
