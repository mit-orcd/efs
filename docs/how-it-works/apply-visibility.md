# Apply visibility: staged, committed, visible

[Architecture](architecture.md) · owners: [`src/meta/meta_apply/`](../../src/meta/meta_apply/README.md),
[`src/server/`](../../src/server/README.md) (`raft_host.c`)

This is the one description of when a metadata row written by a Raft apply
can be seen, and by whom. It binds `host_apply` (`src/server/raft_host.c`),
the KV apply scope (`efs_kv_lsm_apply_begin` / `efs_kv_lsm_apply_end`,
`src/kv/kv_lsm.c`, `include/efs/kv_lsm.h`) and the two derived counters in
`src/meta/meta_apply/gc.c`: the D26 pending-GC watermark (`gc_wm_*`) and the
W154 degraded-mark count (`dg_wm_*`). The abort lifecycle is covered by
[W172 evidence](../status/2026-11/apply-abort-ownership-20261112.md).

"Staged" here is the KV apply scope's word. It is not the two-phase
publication stage (`pub_stage.c`, `efs_meta_pub_stage_visible` in
`include/efs/meta_apply.h`), which is a committed row of its own.

## The three states of a metadata row

| State | Meaning | Who can read it |
|---|---|---|
| **staged** | Written into the apply thread's scope, not yet in the committed table | Only the applying thread (`apply_scope` is `__thread`; `lookup`/`merge_scan` in `kv_lsm.c` read `apply_scope.mt` while `apply_staging(l)` holds) |
| **committed** | `efs_kv_lsm_apply_end` wrote the scope's items plus the apply cursor as one atomic WAL record (`lsm_batch`), which merges them into the readable memtable and drops the view lock before `apply_end` releases the writers lock | Every reader, including a table scan on another thread (`lsm_scan_from` takes `lsm_rlock`, a read hold on `l->view_rw` in `kv_lsm_internal.h`, not `l->writers`, and so sees "the old committed table" until then: `kv_lsm.h`) |
| **visible** (to a derived counter) | The counter's delta was noted (`efs_meta_gc_pending_note`, `degraded_note`, both in `gc.c`) | Any thread at once, through `efs_meta_gc_pending_peek` / `efs_meta_degraded_count_peek`, under the counter's leaf mutex |

The note is not tied to the commit. In efsd every note runs on the apply
thread inside the scope: each noting function (step 4 below) is reached
only from an `apply_*_cmd` that `host_apply_dispatch` calls (grep of
`src/` callers; `src/sim/` calls them on its own). So a counter can show a
row that is still only staged, and an aborted scope (`efs_kv_lsm_apply_end`
with a NULL cursor) discards the rows but not the note. `host_apply` therefore
calls `efs_meta_gc_pending_apply_abort` after a real scope abort or failed
commit: both hints become unknown and any in-flight derive is cancelled.
The KV layer owns rows; the host owns this metadata lifecycle hook.

## The sequence of one apply

Driver: the pump thread (`host_pump`) calls the Raft apply callback
`cfg.apply = host_apply` (`raft_host.c`, set in `attach_replica`), one entry
at a time.

1. **Open.** `host_apply` calls `efs_kv_lsm_apply_begin(h->kv)`. It takes
   `l->writers` exclusively and sets `apply_scope.owner`; other writers wait
   until step 5. Applies are therefore serialized by this lock.
2. **Apply-start hook.** Still in `host_apply`, under the writers lock:
   `efs_meta_gc_pending_apply_start()` (`gc.c`) zeroes `gc_wm_cur` and,
   through `degraded_apply_start`, `dg_wm_cur`. These hold "the inserts
   noted since the latest apply began".
3. **Stage.** `host_apply_dispatch` runs the command. Metadata writes go
   `meta_write_batch` → `meta_write_batch_as` (`rows.c`) → `efs_kv_batch` →
   `lsm_batch`, which, while `apply_staging(l)` holds, puts the items into
   `apply_scope.mt` and returns. Nothing reaches the table.
4. **Note.** On the same thread, inside the scope:
   - GC insert: `gc_queue` (`gc.c`) calls `efs_meta_gc_pending_note(+1)`
     when it queues the record, before the batch is even staged
     (its comment: "at queue time, not batch commit");
     `efs_meta_apply_degraded_clear` notes `+1` for a new GC record before
     its `meta_write_batch`.
   - GC retire: `gc_ack_apply` (`sweep.c`) notes `-1` after its `meta_write_batch`.
   - Degraded mark: `degraded_note(+1)` after `meta_write_batch` in
     `efs_meta_apply_degraded_mark` and `efs_meta_apply_recovery_mark`;
     `-1` after `efs_meta_apply_degraded_clear`'s batch when the mark was found; `publish_inner_as` (`publish.c`) notes the
     net after `meta_write_batch_as`, skipped for a dry PREPARE (its
     `gc_queue` GC note has no dry check).
   Known count: the delta is applied (clamped at 0). Unknown count: a
   positive delta is added to both `*_pos` and `*_cur`; a negative one is
   dropped (`efs_meta_gc_pending_note`, `degraded_note`).
5. **Commit or abort.** `host_apply` calls `efs_kv_lsm_apply_end` with the
   apply cursor when the normalized apply result (`ret`) is `EFS_OK`, else
    with NULL. A business refusal (`rc`) can still commit its receipt and
    cursor; IO/NOMEM/UNSUPPORTED/TXN_FULL/TXN_VALUE are apply failures and abort. With a cursor
   it commits every staged item plus the cursor in one `lsm_batch` call
   (one WAL record); with NULL nothing staged escapes. Committed means
   readable, not yet fsynced: per `kv_lsm.h`, under a sync hold the WAL
   write is not fsynced until the last `efs_kv_lsm_sync_release`. It then clears the
   scope and releases `l->writers`. Scans on other threads can see the rows
   earlier: once `lsm_batch` has merged them and dropped the view lock.

## How a derived counter is derived

Driver: the GC thread (`host_gc_thread`), only for groups this node leads
(`efs_raft_role(...) == EFS_RAFT_LEADER`; a follower skips every pass). In
`host_gc_frag_pass` (GC watermark) and `host_rebuild_pass` (degraded count):

1. `*_peek` returns `-1` (unknown: process start; or
   `efs_meta_gc_pending_invalidate` / `efs_meta_degraded_count_invalidate`
   after a snapshot import or its cancel, `snap_import_cancel` and the
   import completion in `raft_host.c`).
2. `efs_meta_gc_pending_begin` / `efs_meta_degraded_count_begin` sets
   `*_pos = *_cur` while the count is unknown.
3. `efs_kv_scan_prefix` counts the committed rows of the anchor's prefix
   (`gc_count_cb`, `dg_count_cb`) without the writers lock, so it runs
   beside an apply in flight and does not see that apply's staged rows.
4. `efs_meta_gc_pending_derived` / `efs_meta_degraded_count_derived` set
   `count = n + *_pos`, clear `*_pos` and mark the count known.
5. A later pass that scans the whole prefix and finds it empty clamps an
   overshoot with `*_zero_if(anchor, expect)`, which refuses if a note
   raced the scan.

## The rule: each row counted once across a leader change

A row must be counted by the scan or by `*_pos`, never by neither, and
should not be counted by both. Because step 2 of the apply runs under the
writers lock and applies are serialized by it, every note made before the
latest `apply_start` belongs to an apply whose `efs_kv_lsm_apply_end`
already ran: its rows are committed (or were aborted) and the scan counts
the live ones. So `begin` keeps only the latest apply's notes (`*_cur`,
maybe still staged) and the notes made during the scan; derive adds them
to the committed scan. The result may overshoot by those notes (a row the
latest apply committed before the scan read it, or an aborted apply's
note), never miss a row inserted while unknown. An overshoot costs
bounded extra scans (`gc.c` comments); it is the only accepted drift.
A known count can temporarily lead a staged lower. On abort the row stays
and the host forgets both hints. Cancelling a pre-abort derive is essential:
a scan can precede an earlier successful insertion whose note the abort
reset also discards; accepting that old scan would reinstall a false zero.
The abort hook clears `*_cur` too, so a fresh derive does not retain notes
from the discarded scope.

## Worked example 1: the follower tenure counted twice

Before the begin calls, every insert a replica applied while its count was
unknown stayed in `*_pos`. A follower never derives, so a node that applied
N marks as a follower and was then elected derived `count = scan + N`, and
the scan already held those N rows. Clears brought the count down to N, not
0; `efs_mgmt status` reported `Protection: DEGRADED` with every mark
retired (k37 step 3). Fixed for the degraded count by
`efs_meta_degraded_count_begin` (`85c309a60`, Task DY:
[k37 page](../status/2026-11/k37-degraded-count-overshoot-20261108.md)) and
for the GC watermark by `efs_meta_gc_pending_begin` (`6e7f838aa`, Task EI:
[blind reader page](../status/2026-11/blind-reader-20261109.md), question 2).

## Worked example 2: the apply in flight counted by neither

DY's `begin` set `dg_wm_pos = 0`. Order: the pump thread opens an apply,
stages a degraded mark and notes it (`dg_wm_pos = 1`); the GC thread calls
`begin` (`dg_wm_pos = 0`) and scans the committed table, which lacks the
staged mark; the apply commits. The count is low by that apply's marks
until the next derive, and a pass that then reads `have == 0` returns
without scanning. Task EI added `*_cur` and the apply-start hook for the GC
watermark (`6e7f838aa`); Task EK made the degraded `begin` keep `dg_wm_cur`
(`946095b28`:
[degraded-count begin race](../status/2026-11/degraded-count-begin-race-20261109.md)).
Unit cases: `test_gc_pending_follower_derive` and `test_degraded_marks` in
`tests/test_meta_apply.c` (`./tests/test_meta_apply gc_pending`,
`./tests/test_meta_apply degraded`).

## For a new derived counter

Note inside the apply; keep a per-apply `*_cur` reset by
`efs_meta_gc_pending_apply_start` (extend it, as `degraded_apply_start`
does); while unknown, drop lowers; call a `begin` that keeps `*_cur` just
before the committed scan; derive as scan plus kept notes; derive only on
one thread; invalidate its hint and cancel in-flight derivation after scope
abort. A counter that reads committed rows only (no note) needs none
of this.

## An apply reads only its own group's rows (K136)

One KV holds both metadata Raft groups, but each member applies the two logs
independently, so at any instant the members differ in how far the *other*
group has applied. An apply that reads a row the other group writes can give
the same committed entry different outcomes on different members, and the
members then diverge for good. The apply of a group's entry may therefore read
only rows its own group writes (and the entry itself).

Where the decision of a transaction, written by the coordinator's group, is
needed to settle a stage row in another group, the group's leader reads it
before it appends the entry (`efs_meta_pub_stage_abort_hint`, called from
`host_stage_hint_one` under `host_propose_impl`; the decision is read under
the coordinator group's ReadIndex) and puts the result in the entry. The
stage PREPARE is the 174-byte record plus a 16-byte trailer
(`EFS_PUB_STAGE_PREPARE_LEN`): the txid of the stage's owner if the leader
read that owner's decision as ABORT, else zeros. `efs_meta_apply_publication_stage`
deletes the stage it meets only when its owner is that txid
(`pub_stage_reap_if_hinted`); anything else answers BUSY, the same on every
member. A decision never changes, so the leader's assertion cannot become
wrong; a leader that read too early only costs a BUSY the client retries.
Detector: `efs-mgmt kvdigest` (per-kind digest of a group's keys under `h->mu`)
and `assert_replicas_identical` in `tests/k33_daemons.py`; unit test
`test_two_kvs_decide_positions` in `tests/test_pub_stage.c`. See
[K136](../status/k/K136.md).

A stage PREPARE can apply after its record was published (an older attempt's,
applied late). It must write no stage: `TXN_RETIRE` would remove the mark over
it, a shrink would apply, and the stage's `RESOLVE` would be refused, leaving
`open()` and `read()` `EBUSY` until a later `TXN_RETIRE` on the inode's shard,
60 s or more on, reclaims the decision and recovery drops the stage; on a shard
with no such traffic that never happens. Before its dry run
`efs_meta_apply_publication_stage` reads the record's PUT ticket, a row of the
same lane shard: PUBLISHED answers OK; retired answers OK while the chunk row
holds the record (`efs_meta_apply_chunk_holds`, a folded span included), else
STALE. Unit test `test_k209_late_prepare`. See [K209](../status/k/K209.md).

The drivers that finish a decided transaction in the background (finisher,
recovery scan, decision sweep) go on past a shard whose apply refused its
`RESOLVE`: a verdict the member's own apply read, or a forwarded `STALE`. With no answer (not
leader, apply wait ended, forward failed, a forwarded `BUSY`) it leaves that
group's other shards to a later pass and still sends the other group's; the
finisher instead keeps retrying `BUSY` and `NOT_PRIMARY` on that shard, to its
10 s end. A shrink's own drives (its pin finish and the end of its request's own
marks) stop at the first failure: the shrink is refused while a pin stands, the
pin goes only at `TXN_RETIRE`, and later shards would only take the caller's
time. The decision is retired only after every shard answered OK.

The finisher thread takes every retire it has queued behind one another (at most
`EFS_MD_TXN_BATCH_MAX`, 96) and proposes one `TXN_BATCH` of `TXN_RETIRE`s per
coordinator group (K204): one round and one wait for a backlog. Each retire
applies as its own entry would; one whose record is gone answers `NOT_FOUND`
and the others apply. An entry not answered OK is not retried: the decisions
stand until the decision sweep, as after a lost single `TXN_RETIRE`. A full
queue (1,024 items) drops what arrives, to the recovery pass and the sweep.
The recovery pass, the sweep and a shrink's own drives retire one at a time.

### U2 incremental group guards

The single-entry RMDIR apply uses `efs_meta_apply_rmdir_group`: the current
parent/name must belong to the entry's group; the current dentry's victim
must belong to that group before its inode is read; every used lane of a
HASHED victim must also belong to that group before emptiness or intent
probes. Placement changed since the proposer checked it returns BUSY for
transaction retry. Receipt replay precedes the victim lookup. This guard
does not serialize a previously captured CREATE against parent removal.

`lookup_at` returns an absent parent without guessing HASHED or LOCAL
placement. Ordinary/log CREATE and MKDIR refuse absent parents rather than
fabricating their generation or layout. Explicit captured parent authority is passed to
`efs_meta_apply_lookup_row_tx`; absence alone supplies no such authority.
Local regression scope and outstanding close-drain/lifetime work are recorded
in [U2 evidence](../status/2026-11/u2-k136-group-guards-20261118.md).

### Directory lifetime and deferred close (U2 continuation)

A directory lane whose `fenced_epoch` is UINT64_MAX is a retained removal
marker for that directory generation. Directory stamping refuses the marker;
mtime reductions preserve the lane tail, so an older captured parent cannot
revive it. RMDIR includes an exact-image replacement of every used HASHED lane
in the transaction holding its dseq emptiness witnesses and deleting the
victim inode. The victim delete compares captured inode bytes, including
used_shards: a lane introduced since capture invalidates the removal attempt.
The same-group batch installs those markers atomically with deletion.

First-use transactions must prepare their inode reduction while the parent
exists. Once prepared, that reduction prevents a competing exclusive inode
delete; once deleted, a late reduction refuses NOT_FOUND. A committed inode
fold finding the row missing is PROTO, never silently dropped. Combined with
the per-lane marker this orders both established-lane captured CREATE and
first-use CREATE against RMDIR without an apply-time foreign-parent read.
These changes qualify RMDIR's lifetime path only; other directory removal
algorithms require their own audit and gates.

Legacy HOLD close no longer drains append lanes in apply. It records a
CLOSE_STEP identity `(generation, uuid=0, epoch=0, seq=Raft index)` on the
inode's anchor. Client epochs are nonzero, so this internal domain is disjoint
from client/revocation identities. The same inode's later close has a later
index; replay and snapshot continuation preserve the log position. The close
marker's exclusive transaction owner is checked before the lease mutation.
Existing deferred cleanup captures exact images off apply, and each participant
applies only its own images. Unsafe direct cleanup tag 32 and the old server
LEASE_DROP/nondeferred EDGE/PROBE subcommands are refused before the log and
at apply. No old store/log migration or compatibility replay is provided.

Portable tests and unresolved Linux/live gates are recorded in the
[U2 task evidence](../status/2026-11/u2-k136-group-guards-20261118.md).
