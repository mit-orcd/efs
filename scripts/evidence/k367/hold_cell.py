#!/usr/bin/env python3
"""K367 cell: one leader apply step held for HOLD_MS while a mount creates, writes and fsync()s files.

Three members over TCP on one host, both metadata leaders and the mount on member 1. Each run is a new cluster: the
writer runs 3 s, the hold is armed once (EFS_FAULT_LEADER_APPLY_HOLD_FILE), the writer runs 5 s more. Per run: term
changes of the two groups, every errno the writer got, creates/s over the 8 s, and on each follower the longest silence
between two AppendEntries received (EFS_FAULT_AE_GAP; silences under 100 ms are not logged). A run fails on a term
change or an errno.

With "replace" (the red line: a hold far past the sender probe's progress bound) a run passes only if both groups are
elected on another member during the hold; new_leader_s is from the held member's "apply held" log line to the later of
the two groups' role changes to LEADER (EFS_RAFT_OBS, set in this mode; `status` waits on the held member and the
"became leader" line is rate-limited, so neither can time this). follower AE gaps are
not meaningful there: the old leader's stale frames after release end a "silence" too.

Usage: hold_cell.py HOLD_MS RUNS [replace]. Needs `make efs-fuse efs-mgmt tests/faults/efsd`, EFS_STORE_ROOT and TMPDIR inside a
run directory (AGENTS.md). EFS_EVIDENCE_PORTS=LOW-HIGH keeps the ports in a range.
"""
import errno, os, re, shutil, sys, tempfile, threading, time
from datetime import datetime
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402
from k33_daemons import mgmt  # noqa: E402

BEFORE, AFTER = 3.0, 5.0


def terms(c):
    """{group: (leader node id, term)}."""
    for _ in range(50):
        rc, out = mgmt(c.env, 'status', c.ep(2))
        got = {int(g): (int(n), int(t)) for n, rest in re.findall(r'^\s+node (\d+): leads (.*)$', out, re.M)
               for g, t in re.findall(r'group (\d+) \(term (\d+)\)', rest)}
        if len(got) == 2:
            return got
        time.sleep(.2)
    raise AssertionError('two leaders never reported:\n' + out)


def writer(top, stop, out):
    i = 0
    while not stop.is_set():
        i += 1
        op = 'open'
        try:
            fd = os.open(top / f'f{i}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            try:
                op = 'write'
                os.write(fd, b'k' * 4096)
                op = 'fsync'
                os.fsync(fd)
                op = 'close'
            finally:
                os.close(fd)
            out['done'].append(time.monotonic())
        except OSError as e:
            out['errors'].append(f'{op}:{errno.errorcode[e.errno]}')


def stamps(log, pattern):
    return [datetime.fromisoformat(t).timestamp()
            for t in re.findall(rf'^(\S+)Z {pattern}', log, re.M)]


def replaced_after(logs, hold_ms):
    """Seconds from the hold to both groups having a leader elected on member 2 or 3, or None."""
    held = stamps(logs[1], 'host-fault: leader apply held')
    if not held:
        return None
    took = []
    for g in (0, 2):
        won = [t - held[0] for n in (2, 3) for t in stamps(logs[n], rf'raft-obs: g{g} term \d+->\d+ role \S+->LEADER')
               if 0 <= t - held[0] < hold_ms / 1000]
        if not won:
            return None
        took.append(min(won))
    return max(took)


def one(hold_ms, run, replace):
    work = Path(tempfile.mkdtemp(prefix='efs-k367-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_AE_GAP='1')
    if replace:
        env['EFS_RAFT_OBS'] = '1'
    arms = {n: work / f'hold{n}' for n in (1, 2, 3)}
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    passed = False
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1, quota='4G',
                    extra_env={'EFS_FAULT_LEADER_APPLY_HOLD_FILE': str(arms[n])})
        c.wait_voters((1, 2, 3), lambda n, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1)
        m = k.Mount(c, 1, 'a')
        top = m.path / 'd'
        os.mkdir(top)
        out, stop = {'done': [], 'errors': []}, threading.Event()
        before = terms(c)
        offsets = {n: (c.dir / f'n{n}.log').stat().st_size for n in (1, 2, 3)}
        t = threading.Thread(target=writer, args=(top, stop, out))
        began = time.monotonic()
        t.start()
        try:
            time.sleep(BEFORE)
            staged = work / 'staged'
            staged.write_text(str(hold_ms))
            staged.rename(arms[1])
            time.sleep(AFTER + (hold_ms / 1000 if replace else 0))
        finally:
            stop.set()
            t.join()
        took = time.monotonic() - began
        after = terms(c)
        logs = {n: (c.dir / f'n{n}.log').read_bytes()[offsets[n]:].decode(errors='replace') for n in (1, 2, 3)}
        held = logs[1].count('host-fault: leader apply held')
        gaps = {n: max([int(x) for x in re.findall(r'host-fault: ae gap group=\d+ ms=(\d+)', logs[n])], default=0)
                for n in (2, 3)}
        changes = sum(after[g][1] - before[g][1] for g in before)
        moved = replaced_after(logs, hold_ms) if replace else None
        passed = held == 1 and (moved is not None if replace else not changes and not out['errors'])
        errors = {e: out['errors'].count(e) for e in sorted(set(out['errors']))}
        print(f"run={run} hold_ms={hold_ms} held={held} leaders_before={before} leaders_after={after} mount=1 "
              f"term_changes={changes} errors={errors} creates={len(out['done'])} "
              f"creates_s={len(out['done']) / took:.1f} follower_max_ae_gap_ms={gaps} "
              + (f"new_leader_s={'none' if moved is None else f'{moved:.1f}'} " if replace else '') +
              f"{'PASS' if passed else 'FAIL'}", flush=True)
        c.check_alive()
        return held, changes, len(out['errors']), len(out['done']) / took, max(gaps.values()), moved, passed
    finally:
        arms[1].unlink(missing_ok=True)
        c.stop_all()
        if passed:
            shutil.rmtree(work, ignore_errors=True)
        else:
            print(f'run directory {work}', flush=True)


def main():
    hold_ms, runs = int(sys.argv[1]), int(sys.argv[2])
    if not k.fuse_ok():
        print('K367 hold cell: NOTRUN (FUSE unavailable)')
        return 2
    replace = sys.argv[3:] == ['replace']
    got = [one(hold_ms, run, replace) for run in range(1, runs + 1)]
    rates = sorted(r[3] for r in got)
    bad = sum(not r[6] for r in got)
    print(f'SUMMARY hold_ms={hold_ms} runs={runs} held_once={sum(r[0] == 1 for r in got)} '
          f'runs_with_term_change={sum(r[1] > 0 for r in got)} runs_with_errno={sum(r[2] > 0 for r in got)} '
          f'creates_s_median={rates[len(rates) // 2]:.1f} min={rates[0]:.1f} max={rates[-1]:.1f} '
          f'follower_ae_gap_ms_max={max(r[4] for r in got)} min_of_run_max={min(r[4] for r in got)} '
          + (f"runs_replaced={sum(r[5] is not None for r in got)} "
             f"new_leader_s={sorted(round(r[5], 1) for r in got if r[5] is not None)} " if replace else '') +
          f"{'PASS' if not bad else 'FAIL'}")
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
