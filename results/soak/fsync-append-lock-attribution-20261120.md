# Run08 fsync append-lock refusal: source attribution

Gate: continuous-soak final fsync correctness; investigate independently of
`write-buffer-deadline-fdafd8248`. Verdict: source attribution regression PASS;
natural cause OPEN, independent loaded reproduction NOTRUN. No production
behavior or deadline change is proposed for merge by this investigation.

Investigated normal source: `52c5c54a6d3d9b84e8f4557a9b8bc8eb1b80c87e`.
Test-only commit: `110b715382dd8e2249d68c588f48187a38b3fd2a`.
Branch: `codex/fsync-append-lock-investigation-20261120`.

## Observation and what it establishes

Coordinator supplied run08 compact failure detail under
`/data1/efs/evidence/mac-continuous-qual-live-20261121-08`: at epoch
1795224512.601 (2026-11-21 01:28:32.601 UTC), unlink_open seed431/slot82
failed its final fsync with EIO after an initial 262144-byte write and a later
4-byte write. One immediate exact retry passed. Snapshot: 1352 PASS / 1 FAIL
of 1353 transactions; guards healthy, no overlapping build. Corresponding
client-a line: `flush-prepare-fail ino=41755 stage=append-lock rc=-13`, followed
by the FUSE fsync resource-busy diagnostic. These are coordinator-provided
observations; this chat did not reread or modify the live fixture.
The existing normal soak topology/limits remain in force: three VMs, two groups,
four FUSE mounts, TCP, 2 GiB/member; 512 MiB node and 250 MiB client/workload
limits. This is not an isolated no-load reproduction.

Source trace:

1. `efs_fuse_fsync_ino` calls `efs_append_flush_report`; BUSY maps to EIO.
   A failed flush does not run data COMMIT or report successful fsync.
2. The flush wrapper installs min(inherited deadline, now+30000 ms), then
   restores the inherited value. It does not renew the budget after writeback.
3. `efs_append_flush_report_run` drains this inode's writeback, then calls
   `wb_lock_budget(append_mu(ino))` before PUT flush and REPORT.
4. `wb_lock_budget` checks expiration **before trying the mutex**. It returns
   BUSY either at this initial check or after polling a held mutex to expiry.
   Therefore `stage=append-lock` does not prove an observed contended mutex.
5. `append_mu` has 64 mixed-inode stripes. Different files can collide;
   inode41755 maps to stripe12. The log does not identify the holder.

The previous fixes change pressure reclaim only: skip a contended stripe,
then pace admission passes within the existing write deadline. Foreground
fsync still requires serialization and strict PUT/REPORT completion. The new
failure is at final fsync, not buffer admission; no pressure-fix rollback or
expiry relaxation follows from it.

## Targeted regression

Run from the repository root with Python and cc:

```sh
python3 tests/test_append_lock_attribution.py
EXTRA_CFLAGS='-fsanitize=address,undefined -fno-omit-frame-pointer' python3 tests/test_append_lock_attribution.py
python3 tests/test_append_flush_budget.py
```

All PASS on Darwin arm64, Apple clang21.0.0 (clang-2100.3.34.2), Python3.15.2.
C flags: `-std=gnu11 -Wall -Wextra -Werror -pthread`. Temporary executables
are compiled and removed by the script; no cluster, listener, mount, network
I/O, quota fixture or payload. No production binary was built or deployed.
Linux execution NOTRUN here.

Production stripe hashing, append mutex table, lock-budget helper and flush
wrapper/run execute unchanged. A real pthread holds an append stripe until the
main test releases it; a condition variable proves the holder acquired it.
Clock, writeback and storage completion are adapters. The deterministic clock
starts at100 ms, with an inherited deadline110 ms. Results:

| Schedule | Result | Lock polling | PUT/REPORT |
| --- | --- | --- | --- |
| Writeback adapter consumes remaining budget; target stripe free | BUSY | 0 sleeps | 0/0 |
| Different inode41829 holds stripe12 across the budget | BUSY | 10 one-ms sleeps | 0/0 |
| Different inode41756 holds stripe45 | OK | 0 sleeps | 1/1 |

Both refusal schedules emit exactly the observed append-lock diagnostic.
Every case preserves deadline110; refused calls do not publish, and all held
mutexes are released/joined. The first schedule demonstrates the callee's
contract, not that actual writeback consumed the natural failure's budget.
This characterization test intentionally PASSES on the investigated source;
it is not a red/green product-fix negative control. The disjoint-stripe case
is the control for synthetic cross-inode serialization.

## Proposed next attribution, without a new campaign

On a future coordinator-approved source revision, add failure-only phase
measurements to the existing append-lock diagnostic: start, writeback-return,
lock-entry and lock-return monotonic times, inherited/effective deadline,
stripe number, and whether the initial lock attempt was skipped due to expiry.
The existing CLOSE-PROF line is printed only after reaching PUT/REPORT and
cannot attribute this early return. Do not enable a broad profiling campaign
or change deadlines to obtain the distinction.

If time was spent waiting on the mutex, bounded holder identity/purpose and
hold-duration evidence is still needed to distinguish same-inode serialization,
an unrelated colliding inode, or repeated reacquisition by pressure/close.
Do not infer a leaked lock or starvation from a single failed waiter. Reuse
this test's colliding/disjoint schedules when evaluating any later lock design;
retain strict same-inode serialization, failed-publication ownership and EIO
on exhausted fsync. Coordinator owns any live reproduction and deployment.
