# K148: a size report blocked by a dead member's transaction finishes it before waiting (Nov 30)

Row: [K148](../k/K148.md), first gap (K125 group, run 4). Release gate: NOTRUN (the lead gates the landing).
**Verdict: PASS for the change's tests at `bf37d2d99`; the review follow-up `ce3e0f378` (the recovery's bound) has run on
the Mac only, its host gate is NOTRUN. The measured delay is not reproduced or re-measured: no mounted case forces it.**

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

## Cost, not measured

The report that finds such a transaction pays its recovery, one record after the other on the report's thread, at most
32 records. No record's drive starts at or after the report's own bound (one read grant, 400 ms from the request;
`src/server/raft_host.c:27095`); a drive already started is not cut. Worst case: the bound plus one record's drive.
With [K209's recovery change](k209-recovery-past-refusal-20261130.md) (in the tested tree) one drive costs at most one
unanswered wait per group: 400 ms to 2 s where this member leads, and where it does not, the forward's transport bound
(30 s) plus a 400 ms routing window. A stopped (not killed) leader of the other group is the case that could reach it.
The other caller, the append-barrier retirement (wave 109), has no such deadline at hand and is unchanged: up to 32
drives. **Neither the forced delay nor this cost was measured (NOTRUN)**; the forced case is not built.

## A stalled issuer that is alive (by reading, `ce3e0f378`; the `fsync()` case is not forced or run)

The predicate does not prove death. It takes a pending transaction a member issued, at least 500 ms old, whose issuer
has answered no `AppendEntries` for one election timeout in every group the calling member leads and the issuer votes in
(`src/server/raft_host.c:27036` to `:27062` and `:27088`). A member stopped, swapping or stuck on its disk that long
meets it. The recovery scans the whole shard and filters on issuer, age and silence only, not on the file that blocked
the caller. The same test already ran from the append-barrier retirement (`c99ba89c5`). What the report wait adds: a
report blocked on any file of that shard, on another member, now aborts the stalled issuer's transactions there. The
age-gated scan does the same to any transaction 5 s old.

* **The publication `fsync()` waits for is never taken by the early recovery.** Its transaction id is a content hash
  with the issuer bit cleared (`:27974`) and the filter requires that bit (`:27088`). Only the 5 s scan can abort it, as
  before: the refused `DECIDE` ends the unit as `ESTALE` between member and mount, and the mount builds a new
  publication.
* **`fsync()` can return -1 with `EIO` through the other transaction on its path.** For a file written with `O_APPEND`
  the size report also removes the file's reservation barriers in a member-issued transaction (`:27165` to `:27168`),
  which the early recovery does take. Condition: it is aborted after its last `PREPARE` applied and before its
  `DECIDE COMMIT` applies, and the commit meets the abort row while that row is still kept.
  * Kept row, live or already retired: the commit is answered "decided otherwise" (`EFS_ERR_PROTO`). Nothing converts it
    (`:21477`; `:27173` converts only `STALE`; `:28371`), the reply is the generic error status (`:8050`), the mount maps
    that to `EIO` (`src/client/inode_rpc.c:268`), does not send the report again (`src/client/write.c:3581`; one call,
    `src/client/efs_fuse/append.c:118`), marks the records dirty again (`write.c:3712`) and answers the syscall `-EIO`
    (`src/client/efs_fuse/write.c:917`). `close()` and an `O_SYNC`/`O_DSYNC` `write()` take the same path.
    **That is an errno to an application on a cluster with no member down**, with one member stalled about half a second
    or more.
  * Row reclaimed (kept at least 60 s after retirement, `EFS_TXN_DECISION_RETAIN_NS`): the commit is answered `STALE`,
    which becomes busy; the mount sends the report again and `fsync()` can return 0.
  * The two answers were checked in the library on the Mac (a throwaway program on a memory store: abort, late commit
    -7, retire, late commit -7, reclaim past the retention, late commit -14).
* **No acknowledged write is lost.** The data and size were published by their own transaction before this step; the
  aborted one only deletes barriers, which stay for a later report. The coordinator shard's decision row is the only
  arbiter: both sides cannot win.
* Other member-issued transactions: a name-level call search of `raft_host.c` from the report's entry points (the
  forward dispatcher left out) finds only this one minted by a report itself. **Not traced:** the lane bootstrap a mount
  asks for when a writer finds no lane view (`inode_rpc.c:3389`; whether a flush behind `fsync()` meets it, and the
  errno), the append reservation behind an `O_APPEND` `write()` (`:22045` converts only `STALE`), close and mtime
  steps. The namespace calls (`mkdir`, `rmdir`, `unlink`, `link`, `rename`, hashed create) turn this refusal into a busy
  answer that the mount sends again, when the answering member's own replica shows the abort (`host_aborted_busy`,
  `:21049`, K189).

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

NOTRUN also: the mounted forced case (a decided transaction of a killed member under a report), RDMA, 6 or more
members, separate hosts.

## Evidence

Logs (not in Git): fcstor011 `~/efs-artifacts/k148-report-recovery-20261130/` (the final run in `final-bf37d2d99/`,
three earlier runs beside it), `SHA256SUMS` sha256
`3298aa0cf5f8306f20e6e908c9662cd21a567fbc1b50324148161a13b08bd469`. Runtime stores and build trees were not kept: the commit and the method rebuild them.
