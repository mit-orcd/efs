# K152 test: a staged row after the EIO (Nov 27)

**Verdict: test race, not a product defect. Fixed test PASS 30 of 30 on intel1; full gate NOTRUN. Blocks alpha: no.**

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
- Fixed-test build: `5360d98ee` plus the test file of `f43610dcd` (sha256 `e0b8eb58…`). `tests/faults/efsd`
  `daf95304…`, `efs-fuse` `15905a20…`, `efs-mgmt` `b2364fba…`.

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

## The fix (test only)

- A separate process writes the file and runs the fsyncs. The test process holds no descriptor of the file while
  it reads member state, so nothing republishes during the read.
- After the EIO it waits for both units' RETIRE in every member's log, then runs the old assertion unchanged (no
  intent, no stage), requires **no** chunk row (was "0 or 8") and exactly two REPORTs.
- The "at least 3 REPORTs" assertion (the retained records are republished) moved to after the second fsync, which is
  what now sends the third.
- The final read first waits for the third unit's RETIRE (it raced the same way).
- Both reads must finish within 5 s of their fsync (`HOST_REC_AGE_NS`). Without that bound the waits let the server's
  decision sweeper clean up for a broken abort (below).
- No fault hook and no sleep was added; no budget changed.

## Checks of the fixed test

- 30 sequential runs: 30 PASS, 4.70 to 6.73 s.
- Margin on the first 5 s bound: member 1 received the third REPORT, which now follows the first read, 110 to 297 ms
  after the first, so that read ended well inside 0.5 s of the first REPORT. The second bound's elapsed time is not
  printed or logged, so its margin was not measured.
- Product mutants in `host_pub_unit_abort`, 3 runs each:

| Mutant | Fixed test | Test of `5360d98ee` |
| --- | --- | --- |
| the abort never proposes its RETIRE | 3 FAIL (read 7.8 to 9.3 s after the fsync began) | 3 FAIL |
| the abort resolves only the coordinator group's participants | 3 FAIL (4 stages left in the other group) | detects none: 2 PASS, 1 FAIL with the pin-race signature |

Two rejected versions of the fix, kept in the evidence:

- Parking the third unit with `EFS_FAULT_PUB_BARRIER prepare` while the test held the file: 3 of 3 FAIL. No third
  REPORT came during the 10 s wait; it came when that wait expired and cleanup started processes, and each such
  child's close then waited on the same file.
- The writer process without the 5 s bound: 30 of 30 PASS, but the no-RETIRE mutant passed 3 of 3.

## Evidence

intel1 `~/efs-artifacts/pk-k152-20261127/`, copied to the Mac at `/Users/mike/efs-artifacts/pk-k152-20261127/`
(557 files, checksums verified; `SHA256SUMS` sha256 `76d88a4ffca5d675b45eefd9f749946b858731fa8715471db3b4e20c5e759504`).
`logged/`, `fixed/` and `mutants/` are the results above; `*-without-age-bound/` and `probe-barrier-rejected/` are the
rejected versions. Text logs and results only; stores were not kept.

## Proposed K row (amends K152; no new row)

- Cause: Test defect: the test held the file open while starting efs-mgmt; each child's close is a FUSE FLUSH that sent the third REPORT, and member 1 was read before it applied that unit's RETIRE.
- Owners: `tests/test_k152_double_stale.py`; unchanged: `efs_fuse_flush_ino` (`src/client/efs_fuse/write.c`), `host_fin_add`, `host_txn_decision_sweep` (`src/server/raft_host.c`)
- Reproducer: `scripts/evidence/pk/k152_runs.sh` on a tree of `5360d98ee` patched by `k152_instrument.py`, intel1: 5 of 20 FAIL, each on the third unit's inode pin.
- Invariant: The proof that refused units left nothing reads after both RETIREs on every member, before another REPORT, and before the 5 s age at which the server cleans up by itself.
- Owed: Merge of the test. Gate and sanitizer runs: the 5 s bound does not scale with a slow build. Correct the "republishes at once" text of the wave 111 page and row.

## Not covered

One host. The fixed test has not run on a gate host, under a sanitizer, or on a Python 3.9 host (it compiles under
3.9.6 on the Mac). The failure was never seen on fstor007 or node9900, and why intel1's timing exposes it was not
measured. The [wave 111 page](k152-stale-after-apply-20261121.md) says the mount republishes at once and the data is
durable a millisecond after the EIO; that page's runs used this test, and its logs were not rechecked here.
