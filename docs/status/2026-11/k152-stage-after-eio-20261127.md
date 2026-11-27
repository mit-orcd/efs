# K152 test: a staged row after the EIO (Nov 27)

**Verdict: test race, not a product defect. Fixed test PASS 30 of 30 on intel1; full gate NOTRUN. Blocks alpha: no.**
The only product change is one log line in the decision sweeper.

Item: [K152](../k/K152.md), `tests/test_k152_double_stale.py` (test-long, budget 10 s, unchanged). The test failed on
intel1 with "intents or stages left": one staged row on member 1 after the first fsync returned EIO (coordinator's
runs: devel `868b5be2f` 2 of 10, wave 130 tree 3 of 10).

## Cause

- The row is the **third** publication unit's inode pin (a 40-byte kind-52 key ending in that unit's txid), not
  anything of the two refused units. A pin is deleted when the unit's RETIRE applies, and the finisher thread
  proposes RETIRE off the client's path: here it applied about 3 ms after the REPORT's answer.
- The third REPORT is **started by the test itself**. The test held the file open and read member state by starting
  `efs-mgmt`. The child closes its copy of the descriptor, every such close is a FUSE FLUSH (`efs_fuse_flush_ino`;
  its comment says FLUSH also runs for a dup or fork copy), and the flush sends the REPORT. The child's close waits for
  it, then `efs-mgmt` runs and reads member 1 a few milliseconds before that member applies the RETIRE.
- So the test's docstring ("the mount republishes them at once") was wrong, and its "before anything heals it" read
  never saw that state: in 20 of 20 logged runs the third REPORT arrived 0.46 to 0.89 ms **after** the test began its
  first member read, and that read showed the third unit's chunk rows.
- Both refused units were cleaned completely: in 20 of 20 logged runs member 1 had applied both units' RETIRE before
  the EIO reached the test.

## Method and identity

- Base: devel `5360d98ee`. Host intel1 (Core Ultra 7 256V, 8 CPUs, 15 GiB, XFS home volume, Linux
  6.12.0-211.67.1.el10_2, gcc 14.3.1, Python 3.12.15), three members and two mounts on one host over loopback TCP,
  ports from 18700, a 1 MiB file.
- Harness defaults: each member `--quota 1G --writers 2`; the daemon is `tests/faults/efsd` (fault hooks built in),
  the mounts the normal `efs-fuse` with no options but `-f`; store puts use O_DIRECT. Environment: `EFS_RAFT_DBG=1`
  and `EFS_FAULT_FWD_TXN_STALE`.
- Logged build: `scripts/evidence/pk/k152_instrument.py SRC daemon` on a host copy (logging only: timestamps on every
  applied transaction command, refusal, REPORT in and out, finisher hand-off; the test's member reads also list the
  kind-52 keys and, after a nonzero read, keep reading until it is zero). Its anchors match `5360d98ee`, not the fixed
  test. `tests/faults/efsd` sha256 `51af0330…`, `efs-fuse` `b7e08152…`, `efs-mgmt` `cb602850…`.
- Fixed-test build: this branch at `3f94c36e7` (binaries compiled at `bdd56a103`, which differs only in
  `tests/test_txn_decision_sweep.py`). `tests/faults/efsd` sha256 `f681c633…`, `efs-fuse` `a46ff703…`, `efs-mgmt`
  `c3bbc711…`, `tests/test_k152_double_stale.py` `3a631fb8…`.

Scripts: `scripts/evidence/pk/k152_instrument.py`, `scripts/evidence/pk/k152_runs.sh`,
`scripts/evidence/pk/k152_timeline.py`, `scripts/evidence/pk/k152_mutants.sh`. Needs gcc, FUSE 3 and `screen` only
for runs over two minutes.

```sh
# on the test host, in a directory holding the three trees; SCRIPTS = scripts/evidence/pk of this branch
git archive 5360d98ee | tar -x -C src          # and this branch's head into fix/
python3 -I $SCRIPTS/k152_instrument.py src daemon
for t in src fix; do make -C $t -j16 tests/faults/efsd efs-fuse efs-mgmt; done
sh $SCRIPTS/k152_runs.sh $PWD/src out/logged 20
python3 -I $SCRIPTS/k152_timeline.py $(ls -d out/logged/run-* | sort -V)
python3 -I $SCRIPTS/k152_timeline.py --print out/logged/run-2
sh $SCRIPTS/k152_runs.sh $PWD/fix out/fixed 30
git show 5360d98ee:tests/test_k152_double_stale.py > old_test.py
sh $SCRIPTS/k152_mutants.sh $PWD/fix $PWD/old_test.py out/mutants
(cd fix && make libefs.a && python3 tests/test_txn_decision_sweep.py)
```

The runners stop if any `efsd`, `efs-fuse`, EFS mount or listener on 187xx exists. Cleanup: remove that directory.

## Logged runs on devel: 5 of 20 FAIL

Runs 2, 9, 10, 11 and 18 failed at the same assertion, each on a 40-byte key carrying the third unit's txid; in each,
the next reads showed no stage on any member. Passing runs took 4.6 to 5.9 s, failing runs 9.7 to 10.7 s.

Times in ms from the first REPORT reaching member 1 (one monotonic clock; "applied" is that member's apply).

| Event | Run 2, FAIL | Run 1, PASS |
| --- | --- | --- |
| first REPORT in (member 1) | 0 | 0 |
| refusal 1 (a forwarded TXN_BATCH answered STALE) | 9.60 (member 2, group 0) | 10.76 (member 3, group 2) |
| unit 1 DECIDE ABORT applied, member 1 | 12.16 | 12.17 |
| unit 1 RETIRE applied, member 1 | 31.54 | 28.27 |
| refusal 2 | 44.63 (member 3, group 2) | 37.06 (member 2, group 0) |
| unit 2 DECIDE ABORT applied, member 1 | 47.77 | 38.70 |
| unit 2 RETIRE applied on all three members | by 68.59 | by 57.82 |
| EIO reaches the test | 74.58 | 63.49 |
| test begins reading member 1 (starts `efs-mgmt`) | 75.54 | 64.08 |
| third REPORT in | 76.35 | 64.67 |
| unit 3 first PREPARE applied, member 1 | 79.22 | 67.42 |
| unit 3 DECIDE COMMIT applied, member 1 | 83.58 | 71.67 |
| unit 3 REPORT answered, RETIRE proposed | 89.37 | 81.66 |
| unit 3 RETIRE applied, member 1 | 92.50 | 83.41 |
| `efs-mgmt` answer, member 1 group 0 | 92.15: applied 45, 4 chunk rows, **1 stage** | 84.66: applied 37, 4 chunk rows, 0 stages |
| later read of the same member and group | 113.23: applied 47, 0 stages | |

The scan happens some time before its answer arrives, so the answer's time alone does not decide a run (run 18 failed
with an answer 0.34 ms after the RETIRE applied); the returned applied index and keys do.

## The fix

- A separate process writes the file and runs the fsyncs. The test process holds no descriptor of the file while
  it reads member state, so nothing republishes during the read.
- After the EIO it waits for both units' RETIRE in every member's log, then runs the old assertion unchanged (no
  intent, no stage), requires **no** chunk row (was "0 or 8") and exactly two REPORTs.
- The "at least 3 REPORTs" assertion (the retained records are republished) moved to after the second fsync, which is
  what now sends the third.
- The final read first waits for the third unit's RETIRE (it raced the same way).
- After each of the two reads it asserts that no member logged `raft-host: txn-sweep` or `raft-host: txn-recover`:
  the server cleaned up nothing by itself. This replaces the old "no `txn-recover … ABORT`" check. It reads each
  member's whole log, setup included and on every shard: wider than the abort-to-read window, so a failure naming
  another coordinator shard is a cleanup of some other transaction.
- One product line: `host_txn_decision_sweep` logs `raft-host: txn-sweep shard= coord= parts= age= dec= tx=` for each
  decision it takes over, **before** it proposes anything. It is not on a request path: it fires only for a live
  decision older than 5 s, at most once per recovery pass of its shard (32 per shard per pass), as the neighbouring
  `txn-recover` lines do. It does repeat: a decision whose participant stays unavailable logs again on each pass
  that retries it (the sweep harness, with 40 blocked decisions and a real logger, printed 677 lines in one run).
  `tests/test_txn_decision_sweep.py` counts the line (removing it fails that test).
- Every unit of one file is coordinated by its inode shard (`host_pub_unit_txn` orders the participants for that), so
  the RETIRE wait matches one shard; a comment in the test says so.
- No fault hook, sleep or wall-clock bound; no budget changed.

## Checks of the fixed test

- 30 sequential runs: 30 PASS, 4.53 to 6.62 s; no `txn-sweep` or `txn-recover` line in any of them.
- Product mutants in `host_pub_unit_abort`, 3 runs each:

| Mutant | Fixed test | Test of `5360d98ee` |
| --- | --- | --- |
| the abort never proposes its RETIRE | 3 FAIL ("the server cleaned up, not the abort": `txn-sweep` lines, age 8.7 s in run 1) | 3 FAIL |
| the abort resolves only the coordinator group's participants | 3 FAIL (4 stages left in the other group) | detects none: 3 PASS |

- `tests/test_txn_decision_sweep.py`, `tests/test_recovery_pin_owner.py`, `tests/test_txn_recovery_priority.py`: PASS.
- TSan: not run. Neither list of `tests/sanitizer_check.sh` names this test.

Earlier versions of the fix, replaced:

- Parking the third unit with `EFS_FAULT_PUB_BARRIER prepare` while the test held the file: 3 of 3 FAIL. No third
  REPORT came during the 10 s wait; it came when that wait expired and cleanup started processes, and each such
  child's close then waited on the same file.
- The writer process with nothing about server cleanup: 30 of 30 PASS, but the no-RETIRE mutant passed 3 of 3 (the
  waits let the sweeper retire the decisions).
- The same with both reads required within 5 s of their fsync (`f43610dcd`): 30 of 30 PASS, mutants caught; replaced
  because a wall-clock bound does not scale with a slow build. Its mutant run had one failure of the old test on the
  coordinator-group-only mutant with the pin-race signature, which is not a detection.

## Evidence

intel1 `~/efs-artifacts/pk-k152-20261127/`, copied to the Mac at `/Users/mike/efs-artifacts/pk-k152-20261127/`,
checksums verified. `r2/` holds the results above for the fixed test (`r2/fixed/`, `r2/mutants/`, builds and harness
output; 199 files, `r2/SHA256SUMS` sha256 `acf318fbe190d55780daedf76da1eba44bdd538020bcdf124a57be63a0898701`). The
rest (557 files, `SHA256SUMS` sha256 `76d88a4ffca5d675b45eefd9f749946b858731fa8715471db3b4e20c5e759504`) holds
`logged/` (the runs on devel) and the earlier versions (`probe-barrier-rejected/`, `*-without-age-bound/`, and
`fixed/` and `mutants/` for `f43610dcd`). Text logs and results only; stores were not kept.

## Proposed K row (amends K152; no new row)

- Cause: Test defect: the test held the file open while starting efs-mgmt; each child's close is a FUSE FLUSH that sent the third REPORT, and member 1 was read before it applied that unit's RETIRE.
- Owners: `tests/test_k152_double_stale.py`; unchanged: `efs_fuse_flush_ino` (`src/client/efs_fuse/write.c`); in `src/server/raft_host.c`: `host_fin_add`, `host_txn_decision_sweep` (log line)
- Reproducer: `scripts/evidence/pk/k152_runs.sh` on a tree of `5360d98ee` patched by `k152_instrument.py`, intel1: 5 of 20 FAIL, each on the third unit's inode pin.
- Invariant: The proof that refused units left nothing reads after both RETIREs on every member, before another REPORT, with no txn-sweep or txn-recover line logged by any member.
- Owed: Merge. Gate runs. The check reads queued log lines: a dropped one would hide a cleanup. Correct the "republishes at once" text of the wave 111 page and row.

## Not covered

One host. The fixed test has not run on a gate host, under a sanitizer, or on a Python 3.9 host (it compiles under
3.9.6 on the Mac). The server's log lines go through the telemetry queue, which drops a line when full; `txn-recover`
is also written after its proposals, a moment the test's later check is assumed, not proven, to outlast. The failure was never seen on fstor007 or node9900, and why intel1's timing exposes it was not
measured. The [wave 111 page](k152-stale-after-apply-20261121.md) says the mount republishes at once and the data is
durable a millisecond after the EIO; that page's runs used this test, and its logs were not rechecked here.
