# K148: a size report blocked by a dead member's transaction finishes it before waiting (Nov 30)

Row: [K148](../k/K148.md), first gap (K125 group, run 4). Release gate: NOTRUN (the lead gates the landing).
**Verdict: PASS for the split-leader mounted case on `b89d8ab9c` (the change merged with wave 199, which holds the
[K189](../k/K189.md) refused-commit fix): no `rename()` returned -1 `EIO` in 60 runs, and every size report finished
within 2.04 s (devel: 3.55 to 8.65 s). One limit: with the other member killed, `rename()` returned -1 `EBUSY` in 3 of 20
runs, as often as on devel.** Before that fix the change was held: [the same case](#split-leader-mounted-case-nov-30-the-early-recovery-fires-and-rename-can-then-return-eio)
returned `EIO` in 20 of 20 short stalls. The first measured delay (4.83 s) is not reproduced.

## Merged with the refused-commit fix (Dec 1)

POSIX terms as in the section below: mount A calls `rename("D/s", "D/F")`, mount B `pwrite()`s 4 KiB to F and
`fsync()`s, and the member that executes the rename (X) is stopped for under 2 s (`brief`), stopped until B's `fsync()`
has returned (`stop`) or killed (`kill`). Twenty runs a cell. "Report" is the other leader's time from its first attempt
at B's size report to the applied one.

| Case | Tree | `rename()` on A | Report, range (median) | Recovery under 5 s |
|---|---|---|---|---|
| `brief`, X stopped 0.59 to 1.22 s | merged | **0, 20 of 20** | 1.00 to 1.74 s (1.36) | 20 |
| `brief`, X stopped 2.35 to 2.74 s | devel | 0, 20 | 3.55 to 3.94 s (3.84) | 0 |
| `stop`, X stopped 6.6 to 7.4 s | merged | **0, 20** | 1.05 to 1.93 s (1.45) | 20 |
| `stop`, X stopped 16.9 to 18.2 s | devel | 0 17, -1 `EBUSY` 3 | 7.37 to 8.65 s (7.63) | 0 |
| `kill` | merged | 0 17, -1 `EBUSY` 3 | 1.04 to 2.04 s (1.34) | 14 |
| `kill` | devel | 0 17, -1 `EBUSY` 3 | 6.36 to 8.45 s (7.64) | 0 |

* B's `pwrite()` was full and its `fsync()` returned 0 in all 120 runs, and its bytes read back.
* Where `rename()` returned 0, a fresh mount lists only `D/F` with the source's byte. In `brief` a third mount's later
  `rename("D/s", "D/G")` returned `ENOENT` in 40 of 40: the call applied once.
* Where it returned `EBUSY` (at the mount's 8 s deadline; 9 runs, `stop` and `kill`), both names were left and F held B's
  bytes; the same call again returned 0 at once.
* In 6 of the 20 merged `kill` runs the early recovery logged its resolve of D's shard unanswered ("retry next pass"),
  and in exactly those 6 `rename()` still waited: 0 after 7.66 to 7.81 s in 3, -1 `EBUSY` at 8.00 s in 3. In the other 14
  it returned 0 after 1.06 to 2.83 s. The size report was not held (all 20 within 2.04 s). What the resent `rename()` met
  while it waited was not traced. Devel's three `EBUSY` came with the 5 s scan's abort at 7.4 to 7.6 s of age.
* The refused commit happened in every merged `brief` and `stop` run (X logs `decide rc=-7` in 40 of 40) and in devel
  `stop` (20 of 20); none reached an application as an error.

Tree: `b89d8ab9c` is devel `22c71de69` plus this change, two unit edits and a comment ([K189](k189-refused-commit-lagging-replica-20261130.md)'s
follow-ups). `fcstor011`, three members and their mounts on one host, loopback TCP in a private network and mount
namespace without IB devices, ports 19200 to 19299, stores under `/tmp` (1 GiB quota each), daemon defaults, gcc 11.5.0,
Python 3.9.25. Fault builds (SHA-256, first 16 hex digits):

| tree | `tests/faults/efsd` | `efs-fuse` | `raft_host.c` | build warnings |
|---|---|---|---|---|
| devel `22c71de69` | `40230e7fc58c5926` | `950fa42c1864f287` | `edfe021357276c77` | 10 |
| merged `b89d8ab9c` | `fdae23cab3bc1b88` | `0de1294adc4df157` | `8dd89d5b7c799c79` | 10 |

Host checks on the merged tree: `make -k -j16 test` exit 0 (479 s), `test_txn_stack_frames.py` PASS,
`k165_report_wait` ThreadSanitizer and ASan 1 of 1 each, `append_cohort` ASan 1 of 1 (no TSan entry), the K219, K205 and
four publication mutants all killed; the new `failed-read-reads-record` mutant is killed by the failed-ReadIndex case.
Fault hooks 126, sanitizer list ASan 113, TSan 100. NOTRUN: the full gate, the 90 mounted commands, other sanitizer
entries, RDMA, separate hosts, six members.

Reproduce, on a build host, `RUNDIR/in` holding `build.sh` (from `scripts/evidence/k219`), `split.py` and `split.sh`
(from `scripts/evidence/k189`), `checks.sh` (from `scripts/evidence/k148`) and, for `devel` and `head`, `TREE.patch.gz` =
`git diff --binary 6ede10a1e <commit> -- . ':!graphify-out' | gzip -9`; delete `RUNDIR` afterwards:

```bash
sh $RUNDIR/in/build.sh $RUNDIR "devel head"
sh $RUNDIR/in/split.sh $RUNDIR head 20 brief stop kill
sh $RUNDIR/in/split.sh $RUNDIR devel 20 brief stop kill
sh $RUNDIR/in/checks.sh $RUNDIR    # scripts/evidence/k148/checks.sh
```

Logs: `fcstor011` `~/efs-artifacts/k148-merged-20261201/` (`out.tar.gz`), `SHA256SUMS` sha256
`0f0e9294871a94a71e0d7739021e4b5c6869bf83bee6deee9534ec123692d18d`. The run directory is deleted.

## Split-leader mounted case (Nov 30): the early recovery fires, and rename() can then return EIO

Before the refused-commit fix of wave 199; [the section above](#merged-with-the-refused-commit-fix-dec-1) is the same
case with it.

In POSIX terms. Three members run; mount A calls `rename("D/s", "D/F")` over an existing file F. The directory D and
the file F belong to the two metadata groups, led by different members: member 2 (X) leads D's, member 1 (Y) leads
F's. X stalls between preparing and committing the rename (test hold). Mount B, which has F open, `pwrite()`s 4 KiB and
`fsync()`s; its size report cannot be applied while F is under the rename. Once Y has refused one report, X is stopped
(`SIGSTOP`) or killed (`SIGKILL`). With the change, Y finishes X's silent transaction (aborts it) about half a second
into the stall and applies B's report. When X resumes **within the time mount A is still waiting for it**, X asks to
commit, is answered "decided otherwise", and A's `rename()` returns -1 `EIO`. POSIX expects the rename to succeed, or
an error only when it cannot be done. On disk nothing of the rename applied: `D/s` still exists, `D/F` is still the old
file (with B's bytes), and the same `rename()` made again succeeds (10 of 10).

Measured, fcstor011, TCP, three members on one host, ten runs a cell. "Report" is Y's time from its first attempt to
the applied one. No `pwrite()` or `fsync()` of B returned an error in any run (60 of 60), and B's bytes read back.

| X | Tree | `rename()` on A | Size report | Recovery under 5 s |
|---|---|---|---|---|
| stopped 0.55 to 1.55 s (`brief`) | merged | **-1 `EIO` 10 of 10** (10 of 10 again in a second series) | 1.05 to 2.04 s | 10 of 10 |
| stopped 2.35 to 2.75 s (`brief`) | devel | 0, 10 of 10 | 3.64 to 4.04 s | 0 of 10 |
| stopped about 6.6 to 7.0 s (`stop`) | merged | 0, 10 of 10 | 1.04 to 1.59 s | 10 of 10 |
| stopped about 16 to 18 s (`stop`) | devel | 0 8, -1 `EBUSY` 2 | 6.44 to 8.45 s | 0 of 10 |
| killed (`kill`) | merged | 0 8, -1 `EBUSY` 2 | 1.16 to 1.84 s | 10 of 10 (8 a logged `ABORT`, 2 a resolve left unanswered) |
| killed (`kill`) | devel | 0 8, -1 `EBUSY` 2 | 7.36 to 8.45 s | 0 of 10 |

* **Not the layout alone: the errno reaches `rename()` only when the abort lands while mount A still waits on X.** The
  early recovery makes that happen after about half a second of silence. Devel ran the same layout and driver 30 times
  with no `EIO`; its only recovery is the 5 s scan. The refused commit itself is on devel: X logs `decide rc=-7` in 10
  of 10 devel `stop` runs, where the scan aborted at 6.4 to 7.8 s of age, after A had given X up (about 5.4 to 5.6 s into a
  stall in these runs). By reading, devel returns the same `EIO` if the scan aborts while A still waits; not seen, not
  forced. So the missing conversion is devel's, and this change moves the abort inside the caller's wait.
* `stop` is not clean either: on the merged tree X logs the same refused commit there (`decide rc=-7`); `rename()`
  returns 0 only because mount A had stopped waiting for X and sent the call to the new leader.
* The `fsync()` time in `stop` (6.6 to 7.0 s merged) is not the report: the same call also proves the data durable on
  all three members and waits out the silent one before marking the stripe degraded.
* `kill` on the merged tree: the two `EBUSY` runs logged the abort's resolve of D's shard as unanswered ("retry next
  pass"). Devel shows the same count by a different path; no cause is claimed for either.
* Second series (merged tree, `brief`): `rename()` was in the call 1.04 to 1.95 s and returned -1 `EIO`; X had been
  stopped 0.55 to 1.45 s. The same call made again returned 0 at once, and a fresh mount then listed only `D/F`, holding
  the source's bytes: 10 of 10.

### Cause

Measured with a throwaway edit (`scripts/evidence/k148/probe.py` at `1d57d1fa8`): in `host_aborted_busy`, read
the decision, take a ReadIndex of the coordinator's group, read it again. In the 10 runs that kept member logs, X's
replica had **no record before (`NOT_FOUND`) and `ABORT` after**; X answered busy, mount A sent the call again and
`rename()` returned 0. With that edit `rename()` returned 0 in `brief` 20 of 20 and in `stop` 10 of 10. The coordinator
here is F's shard, a group X does not lead, so X's record is only what X has applied, and X decides the moment it
resumes. No fix was part of this branch then, as it changes the name calls; it landed in wave 199 (K189). One of
this shape would also have to take a reclaimed record (answered `STALE`), as `host_append_rerun_decide` does.

Found in the register at the time: [K189](../k/K189.md)'s family C fix ([page](k189-family-c-20261127.md)) turns exactly this
refusal into a busy answer, but only when the decision record the answering member reads says `ABORT`; that page keeps
`EIO` where the record cannot be read there and names only a coordinator shard the member does not host (by reading).
Here the shard is hosted and the replica is behind. K219's invariant (no member ends another live member's transaction in a way its
caller cannot repeat) is the one broken. K34, K39, K184 and K211 are other paths (stopping member, put ticket, create
answered `STALE`, append beside `pwrite()`).

## In POSIX terms

A mount publishes what it wrote with a size report (the request behind `fsync()` and the background flush). After one
of three members was killed with `SIGKILL`, one report was answered OK only after 4.83 s against the 3 s bound: no
errno, data intact, and it was not inside an `fsync()`. A running member answered it busy six times, about 400 ms each,
because a transaction the dead member had issued still held what the report had to write. That transaction was already
decided COMMIT; only its `RESOLVE`s were missing on disk, and nobody sent them until the recovery scan's 5 s age.

## Change (`src/server/raft_host.c`; `1ff287f39`, stack fix `62c62d1e0`, merge `bf37d2d99`)

The wait a report does when its publication is refused busy (K165) now hands the blocking shard to the early recovery
of a dead issuer's transactions (wave 109) before its first wait on that shard, and looks again if that recovery
attempted anything. Before, only the append-barrier retirement called it.

* Which transactions it touches is unchanged: issued by a member (not by a client), not a bare mark, at least
  `HOST_DEAD_AGE_NS` old, and its issuer silent in every group this member leads and the issuer votes in. At most
  `HOST_REC_MAX` (32) pending records of the shard are looked at. The shard's decision row stays the only arbiter.
* New: a report may now trigger that abort-or-finish, so an undecided transaction of a silent member can be aborted
  from this path too, under the same predicate.
* Once per shard in a row; no bound, timer or budget changed. Since `ce3e0f378` the recovery starts no record's drive
  at or after the report's own bound (below).
* Devel's `1fb17f6a8` (the same loop: a `RESOLVE` applied between the blocked check and the view needs no later apply)
  is merged. Its second blocked check now compares the **shard**, not only the group, so a shard first seen there has its
  dead issuers resolved before it is waited on; its three mutants are kept, one rewritten to that comparison.
* `host_recover_dead_issuers` takes its 19 KB record array from the heap: with a second caller the compiler stopped
  inlining it and `tests/test_txn_stack_frames.py` failed (frame 19,488 > 8,192 bytes, measured on `1ff287f39`).

**Does it reach the measured shape? By reading, yes; not forced.** The report was refused in the publication's apply
wait, which this loop handles; the loop acts when the inode row or the record's lane key is under an exclusive intent
(`efs_report_blocked`), and an intent stands until that shard's `RESOLVE` is applied, decided or not. The run's logs do
not name the blocking record: that it was this transaction is inferred (the only recovery logged in the window). The
intent's shard, inode or lane, holds a pending record the recovery's scan returns (`efs_txn_scan_pending` reads
intents, guards, reductions and stages; an intent is never counted as a bare mark). The transaction recovered in that
run is one the early recovery takes: its logged id is `4da2aef2a8ccec1847a1c74470fb0080` (`txn-recover shard=90`,
10:43:02.471Z, in the K125 group's retained `writer-first-rule/` log), member-issued (top bit of the last byte set),
raft id 0.

**What that run would meet now, by reading:** both gates are 500 ms (`HOST_DEAD_AGE_NS`; silence is one election
timeout, 100 ticks of 5 ms). At the first refused attempt the transaction was 0.89 s old and its issuer, killed at
-0.84 s, had been silent longer than that, so the first attempt would try the recovery. Group 0 had a new leader only
11 ms before: if that drive fails, the call asks no second time for the shard and the next attempt (about 0.45 s later)
does. So the report would be answered after one or two attempts instead of 4.83 s. Not forced, not measured.

## What it does not do

* It still needs a **silent** issuer. It does not help a request that waits on a live member's transaction, a `SETATTR`
  included (the K205 session's reading of this change).
* The second shape on [K148](../k/K148.md) (5.60 s, ten busy answers at the finish phase, no recovery line) is a
  different phase: not targeted, holder not determined.
* The first attempts after a leader change are still refused by design (a leader younger than one election timeout
  cannot call a peer silent).

## Cost

The report that finds such a transaction pays its recovery, one record after the other on the report's thread, at most
32 records. No record's drive starts at or after the report's own bound (one read grant, 400 ms from the request;
in `host_recover_dead_issuers`); a drive already started is not cut. Worst case: the bound plus one record's drive.
With [K209's recovery change](k209-recovery-past-refusal-20261130.md) (in the tested tree) one drive costs at most one
unanswered wait per group: 400 ms to 2 s where this member leads, and where it does not, the forward's transport bound
(30 s) plus a 400 ms routing window. A stopped (not killed) leader of the other group is the case that could reach it.
The other caller, the append-barrier retirement (wave 109), has no such deadline at hand and is unchanged: up to 32
drives. In the 30 forced runs above the report took at most 2.04 s, the other group's leader stopped or killed
included; the 30 s forward wait was not met.

## A stalled issuer that is alive

The predicate does not prove death. It takes a pending transaction a member issued, at least 500 ms old, whose issuer
has answered no `AppendEntries` for one election timeout in every group the calling member leads and the issuer votes in
(`host_peer_silent`, `host_recover_dead_issuers`). A member stopped, swapping or stuck on its disk that long meets it.
The recovery scans the whole shard and filters on issuer, age and silence only, not on the file that blocked the caller.
The same test already ran from the append-barrier retirement (wave 109). What the report wait adds: a report blocked on
any file of that shard, on another member, now aborts the stalled issuer's transactions there. The age-gated scan does
the same to any transaction 5 s old.

* **The publication `fsync()` waits for is never taken by the early recovery** (by reading): its transaction id is a
  content hash with the issuer bit cleared, and the filter requires that bit.
* **No acknowledged write is lost** (by reading): the coordinator shard's decision row is the only arbiter.
* **Append steps:** the barrier retirement, the reservation and the cleanup of earlier appends now run the step again
  when their commit is refused this way ([K219](../k/K219.md), waves 188 and 190). By reading, session cleanup, the
  revoked-tail release and append abandon and fence still answer `PROTO`.
* **Name calls** (`mkdir`, `rmdir`, `unlink`, `link`, `rename`, hashed create): before wave 199, busy only when the
  answering member's own replica showed the abort, and the other case was the `EIO` forced above. Since wave 199 the
  verdict is read behind a ReadIndex ([K189](k189-refused-commit-lagging-replica-20261130.md)).

## Tests

fcstor011 (24 cores, kernel 5.14.0-687.39.1.el9_8, gcc 11.5.0, Python 3.9.25), three members on one host, TCP, FUSE,
Nov 30. Tree: `efs-base-6ede10a1e.tar.gz` plus `git diff --binary 6ede10a1e <commit> | git apply --binary -p1`, private
copy of the shared libfuse, `make -j20 all tests/faults/efsd libefs.a`. Tested commit **`bf37d2d99`** (`62c62d1e0`
with devel `f1d2ead3f` merged). The commits
after it on the handed-over head change documents and the graph only (devel `93154ed25`). Sha256 prefixes:
`tests/faults/efsd` `eee5d80dac9d8512`, `efs-fuse` `238e62d773133f97`, `src/server/raft_host.c` `e9d469cc9f1be204`;
10 build warnings.

| Run | Result |
|---|---|
| `make -j16 test` | exit 0 in 483 s (skipped lines below) |
| ThreadSanitizer: `apply_ring` | PASS |
| ASan + UBSan: the five harnesses named below | PASS, 5 of 5 |
| ThreadSanitizer: the same five | 4 PASS; `test_unlink_verdict.py` does not compile (gcc refuses `atomic_thread_fence` under `-Werror`) and passes with `-Wno-tsan` |
| `test_txn_stack_frames.py` | PASS |
| `EFS_SAN_ONLY=k165_report_wait bash tests/sanitizer_check.sh tsan`, and `asan` | PASS, 2 of 2 |
| the 90 mounted commands | 90 of 90 |
| Mac, `bf37d2d99`: the ten harnesses that name the touched functions, `test_unlink_verdict.py`, `test_fin_abort_handoff.py`, `test_k171_report_wait.py` | 13 of 13 PASS; 11 of 11 mutants of the report wait killed |
| Mac: `bf37d2d99`'s harness against devel `f1d2ead3f`'s `raft_host.c` | fails (no early recovery: the wait runs past the stub's 64 applies) |
| Mac, `ce3e0f378`: the nine harnesses that name the touched functions | exit 0 (`test_txn_stack_frames.py` is NOTRUN with this compiler) |
| Mac, `ce3e0f378`: report wait harness | PASS; 13 of 13 mutants killed, among them one for the recovery's bound. New cases: a second shard after the first is done; two shards of one group, the second first seen at the final check, which alone kills "ignore changed shard" (checked with the older two-group schedule removed) |
| host gate of `ce3e0f378` | NOTRUN |

Commands, from the tree's root, each in `unshare -rn` (loopback up; the unit and sanitizer runs as the user's own id):
`make -j16 test` in `unshare -rnm` with an empty `/dev/infiniband` mounted over it;
`EFS_SAN_ONLY=apply_ring bash tests/sanitizer_check.sh tsan`;
`CC="gcc -g -fsanitize=address,undefined -fno-sanitize-recover=all" python3 tests/<harness>.py` and
`CC="gcc -g -fsanitize=thread" python3 tests/<harness>.py` for `test_k165_report_wait`, `test_append_catchup_host`,
`test_txn_decision_sweep`, `test_fin_abort_handoff`, `test_unlink_verdict` (the last under ThreadSanitizer with
`-Wno-tsan`); `python3 tests/test_txn_stack_frames.py`;
and the 90 mounted commands of `scripts/evidence/k148/mounted.txt`, one at a time in `unshare -rnm` with
`/dev/infiniband` masked.

**RDMA is NOTRUN:** the private network namespace cannot set up an RDMA connection (`test_declaration_gate` failed at
`server_accept` there until the devices were hidden), so every RDMA path of these runs was skipped. Skipped lines of
`make test`: the RDMA path of `test_declaration_gate`, `test_rdma_xprt`, the seven modes of `test_rdma_segmented`, the
hardware cells of `test_qualify_rdma_live`, the RDMA Memcheck gate (no valgrind headers) and the cluster stop/remount
scripts (no `~/git/cluster` on the host).

The Mac negative control: `EFS_RAFT_HOST_SOURCE=<devel's raft_host.c> python3 tests/test_k165_report_wait.py`.

NOTRUN also: a mounted case with a killed member's transaction already decided but not resolved (the split case forces
an undecided one), RDMA, 6 or more members, separate hosts, the 90 mounted commands on `32d5be84d`.

## Split case and merged-tree checks: method

Host, build and namespaces as above. Trees: devel `97a764cc1` and the merge `32d5be84d` (devel into this branch), each
`efs-base-6ede10a1e.tar.gz` plus `git diff --binary 6ede10a1e <commit> -- . ':!graphify-out'`, built with
[`build.sh`](../../../scripts/evidence/k219/build.sh) `RUNDIR 'devel head'`. Sha256 prefixes: `tests/faults/efsd`
devel `f7a4046366e9ee24`, merged `91a949f80b81ecc3`; `efs-fuse` `011e9458d2038e02`, `d16681ffc149bae6`;
`src/server/raft_host.c` `e1899b6ccbcc66cd`, `881e0493d877337b`. Hold: `EFS_FAULT_NAME_HOLD_PREPARED_FILE`.
Series: `split.sh RUNDIR TREE 10`, which runs
`split.py brief|stop|kill`. The second `rename()` and the call's length
were added to the driver after the series and measured by ten more `brief` runs on the merged tree. Merged-tree checks
and the probe: `checks.sh RUNDIR`, with
`probe.py` (a throwaway edit, not part of the change) as `RUNDIR/in/probe.py`. All four are the files of
`scripts/evidence/k148/` at `1d57d1fa8`; the driver is now [`../k189/split.py`](../../../scripts/evidence/k189/split.py).
Clean up by deleting `RUNDIR`.

| Run on `32d5be84d` (merged) | Result |
|---|---|
| `make -k -j16 test` | exit 0, 470 s (NOTRUN: RDMA paths, RDMA Memcheck gate, cluster stop/remount scripts) |
| `test_txn_stack_frames.py` | PASS |
| `EFS_SAN_ONLY=k165_report_wait`, `tsan` and `asan` | PASS, 2 of 2 |
| the earlier head's `apply_ring` and five-harness sanitizer runs | NOTRUN |
| Mac: 31 harnesses that name the touched functions | 29 PASS; stack frames NOTRUN (clang); decision sweep does not link on the Mac and passes in `make test` on the host |

## Evidence

Split case and merged-tree checks: fcstor011 `~/efs-artifacts/k148-split-20261130/` (20 files: the series logs
`devel-*.log`, `head-*.log`, `retry-brief.log`, `probe-*`, the host checks), `SHA256SUMS` sha256
`d7753270cd33cb4751ef29ab18b6518fa7fafdb8f91ad304ea9d2c161abf3033`. Member and mount logs were not kept; the lines
quoted here are printed by the driver.

Earlier logs (not in Git): fcstor011 `~/efs-artifacts/k148-report-recovery-20261130/` (the final run in `final-bf37d2d99/`,
three earlier runs beside it), `SHA256SUMS` sha256
`3298aa0cf5f8306f20e6e908c9662cd21a567fbc1b50324148161a13b08bd469`. Runtime stores and build trees were not kept: the commit and the method rebuild them.
