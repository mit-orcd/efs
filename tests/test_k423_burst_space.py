#!/usr/bin/env python3
"""K423: a burst of small files that fits a member's quota once settled must not meet ENOSPC.

Three private daemons, node 3 at 64 MiB, default packer (no fault hooks). One mount writes up to
BURST 4 KiB files (create, write, close, no fsync: the shape of Grok's board #650 burst, 6 MiB of
file data) and stops at the first ENOSPC or EDQUOT from write() or close(). Node 3's `data_usage_bytes`
(efs-mgmt gc-status) is sampled every SAMPLE files: the curve of used bytes against file bytes.
After the burst the mount gives its held chunk up, and the test waits until the ledger has stopped
falling for STABLE s (the packer has caught up); that is the settled size of the files really held.
Verdict: a refusal while the settled size is under the quota is RED (the burst fit; the pile of
unpacked files did not). A refusal with a settled size over the quota means the shape is wrong
(a real full), reported as such. No refusal: PASS, the peak ratio is printed. The files written
before the refusal are read back exact. Skipped (NOTRUN) without FUSE.
"""
import errno, os, re, tempfile, time
from pathlib import Path
import k33_daemons
from k33_daemons import Cluster, Mount, fuse_ok, give_up_held, mgmt, payload, place_leaders

if not fuse_ok():
    print('K423 burst space: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
QUOTA = 64 << 20
SIZE, BURST, SAMPLE = 4096, 1536, 128    # 6 MiB of file data, under an eighth of the quota; devel refuses at file 1024
STABLE, DRAIN_MAX = 30, 900              # ledger flat for 30 s ends the drain; the bound only ends a hung run
print('K423 commit:', os.environ.get('K423_COMMIT', 'unset'))   # a git-archive tree has no .git: the runner names the commit
work = Path(tempfile.mkdtemp(prefix='efs-k423-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(work, 'burst', [1, 2, 3], env)


def used():
    rc, text = mgmt(env, 'gc-status', c.ep(3))
    m = re.search(r'\bdata_usage_bytes=(\d+)', text)
    assert rc == 0 and m, text
    return int(m[1])


try:
    c.start(1); c.start(2, join=1); c.start(3, join=1, quota=str(QUOTA >> 20) + 'M')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    # The packer runs on group 0's leader and reads peers' `used` from its own node table: node 1 leads, node 3 is full.
    place_leaders(c, int(os.environ.get('K423_LEADER', '1')), groups=(0,))
    a = Mount(c, 1, 'mnt-a')
    base, t0, curve, written, err = used(), time.monotonic(), [], 0, None
    for n in range(BURST):
        name = f'f-{n}'
        fd = os.open(a.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        op = 'write'
        try:
            assert os.write(fd, payload(name, SIZE)) == SIZE
            op = 'close'
            os.close(fd)
        except OSError as e:
            err = (n, name, e.errno, op)
            break
        written = n + 1
        if written % SAMPLE == 0:
            curve.append((round(time.monotonic() - t0, 1), written, used() - base))
    burst_end = used() - base
    rc, named = give_up_held(a)
    fbytes = written * SIZE
    peak = max([u for _, _, u in curve] + [burst_end])
    # Drain: the packer catches up. The ledger is polled until it has been flat for STABLE s.
    end, last, flat_since, drain = time.monotonic() + DRAIN_MAX, None, time.monotonic(), []
    while True:
        u = used() - base
        if u != last:
            last, flat_since = u, time.monotonic()
            drain.append((round(time.monotonic() - t0, 1), u))
        if time.monotonic() - flat_since >= STABLE or time.monotonic() > end:
            break
        time.sleep(1)
    settled = last
    ratio = lambda u: round(u / fbytes, 1) if fbytes else 0
    print(f'K423 curve (s, files, used bytes on node 3, ratio to file bytes): '
          + ', '.join(f'({t}, {f}, {u}, {ratio(u)}x)' for t, f, u in curve))
    print(f'K423 drain (s, used): {drain}')
    print(f'K423: files written {written}/{BURST} ({fbytes} B), refusal {err} '
          f'({errno.errorcode.get(err[2]) if err else None} from {err[3] if err else None}), burst-end used {burst_end}, peak {peak} '
          f'({ratio(peak)}x), settled {settled} ({ratio(settled)}x), quota {QUOTA}, unmount exit {rc}')
    assert time.monotonic() <= end, 'ledger never settled'
    # What the packer saw: leaders per group, and each member's packer lines (written only by a pass that
    # packed or unindexed something, packer.c "if (segs || ndrop)"; a pass that finds every file young is silent).
    print('K423 leaders (group: node):', c.leader_placement(1))
    for i in (1, 2, 3):
        for line in re.findall(r'^.*packer: .*$', c.last_run(i), re.M)[:60]:
            print(f'K423 n{i}: {line[:400]}')
    # The leader's own view of the fullest member (packer.c pk_used_frac, `used_pct` in its pass lines): K423's cause
    # is that it saw only its own usage, so this stayed near 1 while node 3 was full.
    seen = [float(x) for x in re.findall(r'packer: group=0 .* used_pct=([\d.]+)', c.last_run(1))]
    print(f'K423 node 1 packer used_pct over its passes: max {max(seen, default=None)} of {len(seen)}')
    if err:
        assert err[2] in (errno.ENOSPC, errno.EDQUOT), err
        assert base + settled < QUOTA, f'real full: settled {base + settled} B does not fit {QUOTA} B'
        b = Mount(c, 1, 'mnt-b')
        for n in range(written):
            assert (b.path / f'f-{n}').read_bytes() == payload(f'f-{n}', SIZE), f'f-{n}'
        raise AssertionError(f'RED: {err[3]}() returned {errno.errorcode[err[2]]} at file '
                             f'{err[0]} ({fbytes} B), settled {base + settled} B fits the {QUOTA} B quota; peak {peak} B')
    assert max(seen, default=0) >= 50, f'the pack leader never saw node 3 above 50%: {seen}'
    print(f'K423 burst space: {written} files, no refusal, peak {ratio(peak)}x settled: PASS')
finally:
    c.stop_all()
