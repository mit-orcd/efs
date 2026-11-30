# K209: a committed write refused beside `ftruncate()`: cause and fix (Nov 30)

Row: K209 (blocks alpha: yes). Cause reproduced on devel `6a0621528` (with hooks) and `442c86344` (without, with the
K204 F2+F3 fixes in); fixed in `52569c160` on branch `claude/k209-stuck-publication-8bdca0`, on devel since wave 172 (gate `86b80a9d1`). **Verdict on the fix: PASS**
for the unit orders, the forced mounted test, and no stranded stage in 24 series runs without hooks and 12 with (the
same tree with the devel rule: 1 of 24 and 1 of 12; fcstor011, 3 members on one host, TCP). RDMA, 6 or more members, separate hosts: NOTRUN. The `ftruncate()` `EBUSY` and
`fsync()` `EIO` that the same series show stay open ([K204](../k/K204.md)).

## In POSIX terms

Mount A `pwrite()`s 1 MiB and `fsync()`s; mount B `ftruncate()`s the same file, cutting none of A's bytes. From then on
`read()` of that file on B returns -1 `EBUSY` after 9.7 s, and again 40 s later with no writer and no shrink (forced
run: still `EBUSY` after 65 idle seconds, and `open()` for write on the mount that wrote it fails `EBUSY` too). POSIX:
the bytes. It ends only if a transaction retires on the inode's shard 60 s or more after the refused one (see "How long
it lasts"). The failing `read()` is at offset 0 while the refused record is a 128 KiB chunk further in: by the code
(`host_getchunks_collect`) one such record anywhere in the range a chunk-map request collects makes the whole reply
`BUSY`. How many bytes of the file that covers was not measured. A further write to the stuck chunk
cannot be published (apply-level probe below: `BUSY`; session K171 saw `fsync()` -1 `EIO` after 30 s, repeatedly). On disk
the written bytes **are** the file's current bytes (the chunk row holds the new object). A leftover staged copy of that
publication hides them, and every try to finish it is refused. Besides the reclaim below, by the code
(`pub_stage_commit`) deleting the file removes it; unlink was not run.

## Cause

1. A publication is one transaction: each chunk record is staged on its lane shard, one mark on the inode blocks shrinks,
   then `DECIDE COMMIT`, `RESOLVE` per shard, `TXN_RETIRE` (which removes the mark).
2. Beside a shrink, a `RESOLVE` of a lane in the other group answers `BUSY` (why is not traced). The first error stops the
   server from proposing the remaining `RESOLVE` entry (`host_txn_batch_flush`), the mount gets `BUSY` and sends the same
   `REPORT` again at once, while the finisher resolves the shards one by one.
3. The second attempt reads a record's PUT ticket as not yet published (`host_pub_pack`), but its `PREPARE` lands in the
   log **after** that shard's `RESOLVE`. The apply accepts it: `efs_meta_apply_publication_stage` finds no stage, its dry
   run sees a replay and answers OK, and the stage is written again, for a publication already applied.
4. A `TXN_RETIRE` follows that does not know of it, and the mark goes. In the two hooked devel hits below it is the first
   attempt's finisher, which counted that shard's `RESOLVE` as done before the stage came back. In the hit without hooks
   two drivers finished the first attempt (its finisher and, on that tree, possibly F2's shrink-side finish,
   `host_pins_finish`): which proposed it is not told apart. By the code a third attempt with fewer participants under
   the same transaction id can do it too (the kept hit's `TXN_RETIRE` fits that or the finisher).
5. A shrink now finds no mark and applies. The leftover stage's `RESOLVE` meets `publish_inner_as`, which refuses an old
   truncate epoch (`why=1`) **before** it looks for a replay. `pub_stage_commit` keeps the stage on every refusal, and
   recovery repeats the `RESOLVE` about every 5 s.

A record on a lane of the **other** group is stranded too, in two ways. A sub-chunk record (a span) is tested against
the lane's epoch first (`why=3`) and is refused like the one above (apply-level probe only: the stress writes whole
chunks). A whole chunk there would resolve if its `RESOLVE` were sent (its replay test comes first), but recovery walks
the transaction's shards in order and returns at the first refusal (`host_fin_thread`'s loop), so a whole chunk behind a
refused shard is never sent: seen mounted, in the run without hooks below.

The written bytes are on disk; the reader gets `EBUSY` instead of them, because a committed, unresolved stage is `BUSY`
to it. No wrong bytes were seen. `host_getchunks_collect` assumes "no mark, no committed stage" for a lane the inode does
not list as active; this defect breaks that assumption, and that path was not examined further.

## Evidence

### The kept devel hit of session K171 (devel `3c8386d72` with its older hooks)

Archive on the Mac, `/Users/mike/efs-artifacts/k208-20261129/xorinox-stuck-devel-stores-3s7aljml.tar.xz`, sha256
`c0cc6125543d16d01a718f68af5522f2052810a2f159d098d2b2a29615a343ee`, read on a scratch copy. All three stores (`stuck_state.c`): one stage, shard 1285, `ino=20481
ci=44`, decision COMMIT, epoch 7; **chunk 44's row holds the staged object**; row epoch 8; ticket state 4 (retired); no
mark. All three Raft logs (`order.py RAFT_LOG b89b3a461cb4ec189082b22643983262 20481`), inode group:

| Index | Entry |
|---|---|
| 9038, 9051 | attempt 1: stages ci 40, 42, 44, 46 and the mark (9 participants); DECIDE COMMIT |
| 9055 | shrink from epoch 7 (the mark stands) |
| 9069 | RESOLVE shard 1285: ci 44 published, its stage gone |
| 9070 | **attempt 2: the same PREPAREs: ci 44 staged again** |
| 9091-9099 | attempt 3: 6 participants, not 1285; DECIDE; its RESOLVEs |
| 9104 | **TXN_RETIRE: the mark goes** |
| 9116 | **shrink from epoch 7 applies** |
| 9135 | RESOLVE shard 1285: refused `why=1 rec_epoch=7 row_epoch=8`, and about every 5 s from then on |

The member log has the three attempts of that `REPORT` (`report-receipt id=…:1267`, `BUSY` at 03:13:05.127 and .333, OK at
.538) and the first refusal at .869. That no `RESOLVE` entry of attempt 1 exists for the inode group before 9069 is read
from the log; that the flush stopped at the other group's `BUSY` is inferred from the code. The log census also finds two
earlier marks removed over a re-staged record in the same run (index 1259, shard 2869; index 6885, shard 3647). In both,
that shard's `RESOLVE` came (1260; 6894) before the next shrink of the file (1270; 6899), so nothing was stranded.

### New reproduction on devel `6a0621528` (run 1 of the series below)

Stuck at 122.1 s: `resolve sh=3019 dec=1 rc=-14`, `ino=45057 ci=46 rec_epoch=21 row_epoch=22`; `read()` `EBUSY` after
9.7 s, and again 40 s later. The one `fsync()` `EIO` of the run ended about 0.2 s **before** the stage was stranded: it is
not this defect (a run of 3.3 s stale rounds on devel, the K208 subject; not analysed further). Hooks on that transaction: stage ci 46 published (`C`) and
staged again (`S`) 1 ms later. Raft log: PREPARE 62184, RESOLVE 3019 62212, PREPARE again 62213, TXN_RETIRE 62229, shrink
62238 applies, RESOLVE 3019 refused from 62274. The census names this transaction and no other in that run. After the run, all three members' stores held that one
stage: chunk 46's row has the staged object, row epoch 22 against the record's 21, decision COMMIT, PUT ticket
`PUBLISHED`.

A second hit, run 10 of the same series (35.1 s, `ino=12289 ci=46`, tx `f14199ff1cc4ec1818eb886b9ef9811c`), has the same
chain: RESOLVE 3019 22448, PREPARE again 22450 (5 participants), TXN_RETIRE 22468, shrink applies 22475, RESOLVE 3019
refused from 22493; the same one stage in all three stores, row epoch 7 against 6, ticket `PUBLISHED`. In both new hits
no `RESOLVE` of the re-staged shard lies between that `PREPARE` and the `TXN_RETIRE`, and no third `PREPARE` precedes it:
the retire is the first attempt's.

### Reproduction without the hooks, `442c86344`

24 runs of the same stress on devel `442c86344`, source unmodified: no `refuse_hooks.py`; the daemon is
`tests/faults/efsd` with no fault switched on, and mount A runs with `EFS_REPORT_DBG=1` (the stress sets it).
**1 run stranded** (series A run 11, 53.1 s: `txn-finish coord=1 resolve sh=3647 dec=1 rc=-14`; `read()` `EBUSY` after
9.7 s and again 40 s later). All three members' stores hold **two** stages of tx `271bc81948c6ec18bc044e4fd9028724`, both
decided COMMIT, both with the staged object in the chunk row, row epoch 10 against 9, ticket `PUBLISHED`: shard 3647
`ci=42` (inode group, refused) and shard 3886 `ci=47` (other group, whole chunk). Raft logs: attempt 1 PREPARE 26657,
RESOLVE 3647 26690, **PREPARE again** 26692 (3 participants: 1, 3647, 3886), **TXN_RETIRE** 26693, shrink applies 26701,
RESOLVE 3647 refused from 26704; in the other group RESOLVE 3886 19690, **PREPARE again** 19693, and no later `RESOLVE`
of 3886. Attempt 1's shards are resolved twice there (1285 at 26678 and 26680, 1913 at 26682 and 26684, 3019 at 26687
and 26694): two drivers. The `TXN_RETIRE` precedes attempt 2's `DECIDE` (26697), so it is not attempt 2's; the member
logs name neither driver. Otherwise the chain is that of the hooked hits.

### Apply order alone, no cluster, no hooks (`apply_probe.py`; macOS and fcstor011, devel and F2+F3: same output)

Record A is a whole chunk in the inode's group; record B is on a lane of the other group, once as a whole chunk and once
as a span. "Stuck" = the leftover stage's `RESOLVE` is refused, the stage stays, the read check is `BUSY`.

| Order after attempt 1's DECIDE and RESOLVE | Shrink | A (inode group) | B whole chunk | B span |
|---|---|---|---|---|
| no second PREPARE | applies | nothing left | nothing left | nothing left |
| second PREPARE before the first RESOLVE | applies | nothing left; next writer `STALE` (old base, expected) | nothing left | nothing left |
| **second PREPARE between RESOLVE and TXN_RETIRE** | applies | **stuck, `STALE` `why=1`** | resolves | **stuck, `why=3`** |
| second stages and mark after TXN_RETIRE | `BUSY` (mark) | published | published | published |
| **second stages after TXN_RETIRE, mark entry not yet applied** | applies | **stuck, `why=1`** | resolves | **stuck, `why=3`** |

In the two failing orders both records' PUT tickets read `PUBLISHED` (state 2) just before the repeated `PREPARE`. A new
writer of record A's chunk is then answered `BUSY`.

### Series without hooks, `442c86344`

Two series of 12 runs of 150 s at once (ports 19200-19249 and 19250-19299), Nov 30 08:16-08:52 UTC.

| 24 runs, `442c86344` | |
|---|---|
| runs with a stranded stage | **1** |
| shrinks that returned 0, all runs | 8,670 |
| marks removed over a re-staged record (census) | 162, in 23 runs |
| other failed calls (not stranded, not analysed) | `ftruncate()` `EBUSY`: 6 in series A run 2 and 1 in series B run 3 (27 and 41 shrinks in those runs). `fsync()` `EIO`: A runs 2, 5, 7, 9, 10: 1, 1, 5, 4, 3; B runs 3, 5: 1, 7; the stranded run 1 |

The `ftruncate()` `EBUSY` calls are on a tree **with** the K204 F2+F3 fixes. Devel before F2 shows them too (hooked
runs 6 and 12). The member logs of all four runs hold `txn-finish ... abort decided ... (coordinator lost its group)`
lines (34, 99 on devel; 11, 16 here); other runs were not compared. Cause not examined: K204 stays open, and this may or
may not be its forwarded `PREPARE`.

### Series with hooks: devel `6a0621528` against F2+F3 `da155996e`

12 runs of 150 s per tree, Nov 30 07:37-08:15 UTC, both trees at once.

| | devel `6a0621528` | F2+F3 `da155996e` |
|---|---|---|
| runs with a stranded stage | **2 of 12** (runs 1, 10) | 0 of 12 |
| shrinks that returned 0, all runs | 3,851 | 5,009 |
| marks removed over a re-staged record (census) | 9, in 7 runs | 54, in 10 runs |
| other failed calls (not stranded, not analysed) | runs 6 and 12: `ftruncate()` `EBUSY` 18 each, `fsync()` `EIO` 26 and 70, only 7 and 5 shrinks; run 1 and 10: one `fsync()` `EIO` each | run 9: `fsync()` `EIO` 6 |

### Does F2+F3 change the rate

F2+F3 does **not** close K209: marks are still removed over re-staged records with it, the apply probe ends the same way,
and the `442c86344` hit has both fixes in. Measured on the precursor (marks removed over a re-staged record, per shrink
that returned 0): devel `6a0621528` 9 / 3,851 = **0.23%**; F2+F3 `da155996e` 54 / 5,009 = **1.08%**; `442c86344` without
hooks 162 / 8,670 = **1.87%**. The cause of the rise is **not verified**: F2's finish is one more driver that retires
marks, which could be it. The trees differ in more than F2+F3: `da155996e` stands on an older devel base and lacks the
K205 forward-cut changes that `6a0621528` has; `442c86344` has both, plus K201, and ran without hooks. The stranded
outcome, counted separately, is 2 of 12, 0 of 12 and 1 of 24 runs: too few for any rate.

## How long it lasts

A retired decision is kept 60 s (`EFS_TXN_DECISION_RETAIN_NS`) and removed only by a later `TXN_RETIRE` on the same
coordinator shard. Until then recovery's `DECIDE ABORT` is answered "decided COMMIT" and the refused `RESOLVE` repeats.
After it, the answer is "unknown", and recovery drops the stage as a straggler; the file then reads the bytes, which the
chunk row holds. A shard with no further publication or namespace transaction keeps it for as long as it stays so.
Measured with `after_busy.py` on the forced test with devel's rule: `read()` `EBUSY` after 9.65 s; at once again; after
65 s without traffic still `EBUSY`; then `pwrite()` + `fsync()` of 1 MiB further on in the same file, through a
descriptor opened before: 0; the read 4.8 s later returned the bytes, and a member logged `txn-recover shard=1 coord=1
unknown decision (reclaimed) -> drop rc=0` after 18 `resolve sh=1 dec=1 rc=-14`. A first try with 128 KiB further on
reclaimed nothing in the 38 s watched: no transaction of it showed on shard 1 in the Raft log. One run each. How often a
busy file recovers in a real workload was not measured.

## Fix (`52569c160`)

`efs_meta_apply_publication_stage` (`src/meta/meta_apply/pub_stage.c`), after the session check and only when no stage
of the chunk stands, reads the record's PUT ticket, a row of the same lane shard, before its dry run. Ticket
`PUBLISHED`: OK, **no stage**. Ticket retired: **no stage**; OK while the chunk row holds the record
(`efs_meta_apply_chunk_holds`, the replay rule `publish_inner_as` uses, so a span folded into a later image counts),
else `STALE`. Every other state goes to the dry run as before. No format change.

Why it closes the case: a record that is already published can no longer be staged, so `TXN_RETIRE` cannot remove a
mark over such a stage. Both lane groups pass through this one function. F2 and F3 do not close it: F2's own `RESOLVE`
then `TXN_RETIRE` had the same gap.

### Each answer, and what follows

"Before" is `442c86344`'s source under the same unit cases (`test_k209_late_prepare`).

| Late `PREPARE` meets | Before | Fixed | After it |
|---|---|---|---|
| published, row holds the record | OK, **stage written** | OK | the attempt decides and resolves with nothing staged there; `REPORT` OK; `fsync()` 0 |
| published, since overwritten or behind a truncate | `STALE` by code (`why=2`, `why=1`) | OK | as above: the record was applied and is not published again |
| retired, row holds it (folded span included) | OK, stage written | OK | the mount settled the ticket, so no call of its waits for this answer |
| retired, held, behind a truncate | `STALE` `why=1` | OK | same |
| retired, an image since overwritten; abandoned, never published | `STALE` | `STALE` | the unit aborts, a set is retried unit by unit, `REPORT` `STALE`; as above no call waits |
| `REJECTED`; never admitted; a record naming no ticket | `STALE`; `NOT_FOUND`; dry run | same | unchanged |
| a record whose body differs from its stored ticket | OK, stage written | `PROTO` | no mount reaches it: `host_pub_pack` reads the same ticket first and refuses |

Why no call waits on a retired ticket: the mount retires a ticket only once it is settled (acknowledged, superseded or
failed; [put lifecycle](../../how-it-works/put-lifecycle.md) §5), and a revoked session is refused before the ticket
is read. Had a mount been waiting, `STALE` makes it pull the chunk map again; a record whose object the server holds
counts as done (`stale_repull_replay`), and otherwise it uploads the chunk anew, since a retired ticket is not
`ADMITTED` (`stale_retry_owned`), and `fsync()` goes on to 0. Read from the code; no mounted run forces this case.
No new errno.

An abandoned order seen by K171 without hooks (abort rounds, the same `PREPARE` again, a `DECIDE COMMIT` that is
refused, `TXN_RETIRE`, the shrink, then the abort `RESOLVE`) is another path: the record was never published, its
ticket is `ADMITTED`, so the rule does not apply and the stage is written as before. The probe's `re-prepare` line
ends the same on both sources: commit `DECIDE` -7, the abort `RESOLVE`s remove both stages, reads and the next writer 0.

**A mark written again after the last `TXN_RETIRE`.** The rule holds back stages, not the mark: a late set of `PREPARE`s
that applies after the transaction's last `TXN_RETIRE` writes the mark alone. Recovery skips a mark whose decision it
can still read (before the fix the stage written beside it brought recovery to it). The next shrinking `ftruncate()`
finishes such a mark itself (`host_pins_finish`, K204 F2). Forced with `mark_orphan.py`, 3 of 3: recovery did nothing
for 20 s, then `ftruncate()` 0 after 0.02 to 0.03 s with `truncate-pin-finish ... rc=0`. Until a shrink, or the
decision's reclaim, the mark stands. Besides the shrink, the content fences (`lanes.c`, `attr.c`) refuse on a mark and
the chunk-map collect reads one lane more for it; which calls reach the fences without a shrink was not read.

That late mark has to be written. By reading, it is not ruled out that a set of three or more publication units brings a
retired transaction id back with a record still `ADMITTED` (not forced). Its stage is then written, the retired decision
answers a `DECIDE COMMIT` OK, and only the mark keeps a shrink from passing the stage. Unit case `k209_retired_mark`:
with the mark the shrink's apply is `BUSY` until that second round resolves, then applies. A rule that skips the mark
once the decision is retired (proposed in review, not built) fails the case in 4 checks, and a probe of that order ends
with the shrink applied, the `RESOLVE` refused `STALE` and the stage left.

**The late mark can still be refused; open.** `pub_pin_prepare` answers `BUSY` while another transaction holds an intent
on the inode row, before it looks at the mark. `row_intent.py`, apply level on a memory store, with the `pub_stage.c` of
devel `d280f4875` and of the fix, same two lines: in the order above with such an intent held when the mark applies and
aborted before the shrink, the mark is `BUSY` (-13), the shrink applies, the inode shard's `RESOLVE` answers `STALE`
(-14) and the stage stays; without the intent the shrink is `BUSY`, the `RESOLVE` publishes and no stage is left. That
state is the one that reads `EBUSY`. Run on macOS only (Linux NOTRUN); not forced mounted, and neither is the order that
leads there.

By reading (`host_pub_unit_commit`, `host_pub_unit_abort`, `host_truncate_lazy`, `efs_meta_apply_truncate_guarded`),
not run: this attempt does not send the refused mark again. It tries `DECIDE ABORT`, is answered by the recorded
`COMMIT` and hands the transaction to the finisher, which sends `RESOLVE` only; the stage then races the shrink (a
resent `REPORT` would propose the mark again). The holder is not the shrink: a server shrink takes intents on lane rows
of the other group only, and its inode-group entry checks the marks in the apply that cuts (`truncate_lazy_inner`). So
the holder is some other transaction on the inode row (which kinds reach it at that moment was not listed), and a late
mark that was let through that intent would make a later shrink's entry `BUSY`; what it does to that other transaction
was not read. `efs_meta_prepare_content_fence` does take an inode-row intent, but no server code sends its PREPARE kind
(`EFS_TXN_CONTENT_FENCE`); an earlier version of this paragraph named it as the shrink's path, which was wrong. The other
condition, a retired transaction id back with a record still `ADMITTED`, is not shown to happen. Session K184 reports the
same effect from the K211 bound check on its branch (its own unit probe, not repeated here). No change made.

Not in this fix: a second guard in `TXN_RETIRE`; the trigger (`BUSY` from the other group's `RESOLVE`, the flush
skipping the rest); recovery returning at the first refused shard. A store already stranded stays stranded.

## Tests of the fix

fcstor011, commit `aa19fbb05` (devel `003062e13` merged in; later commits on the branch change documentation, evidence
scripts, the graph and the test registration only). Binaries, sha256 prefixes: `efsd` `8196723e1877f63a`, `efs-fuse`
`f541e76f16fb4bae`, `tests/faults/efsd` `4fb3d48c6a071b8f`; 10 compiler warnings, none in `pub_stage.c`. Every command ran
in its own network and mount namespace (`unshare -rnm`, `lo` up, an empty tmpfs over `/dev/infiniband`: the verbs
cannot connect inside such a namespace, so every RDMA path reports NOTRUN), TCP.

| What | Result |
|---|---|
| unit cases `test_k209_late_prepare` in `tests/test_pub_stage.c` | pass; on the unfixed `pub_stage.c` 36 failures (macOS) |
| `mutants.py`, the rule | 13 of 13 killed (macOS, and fcstor011 at `e665c8db7`) |
| `apply_probe.py`, every order, whole chunk and span | no stage left, reads 0 (fcstor011 at `e665c8db7`; K171's order on macOS) |
| `make -j16 test` | exit 0. NOTRUN: the RDMA tests and paths, the RDMA Memcheck gate (no valgrind header), the cluster stop/remount scripts |
| TSan: `pub_stage txn put_ticket k122_late_report put_orphan txn_retire txn_resolve_faults` | 7 of 7 PASS |
| ASan + UBSan, the same 7 | 6 PASS; `pub_stage` FAIL: LeakSanitizer, stores of three older cases not freed. With `67686e6ab` (branch `claude/gate-small-items-20261129`, test only) applied: PASS |
| 48 publication, shrink and recovery commands of `test-long` (names matched from `tests/budgets.tsv`), 4 at once | 48 of 48 exit 0 |

After the later merges of devel (`b409240be`, devel `de6538f3d`): build exit 0 (10 warnings), `tests/test_pub_stage` PASS,
the forced test below 3 of 3, and the `pub_stage` sanitizer entry under TSan and under ASan + UBSan PASS (that head holds
wave 170's three frees, so the leak above is gone), in the same namespace, while the control series ran on the host.
`make test` and the other six sanitizer entries were not repeated on that head. Binaries, sha256 prefixes: `efsd` `259ff9d9fd90e362`, `efs-fuse`
`88f3a51536dfb497`, `tests/faults/efsd` `aa3c8fc83b303b9f`.

Cases added after that (`04a844717`: a published record with another `new_size` or `content_epoch` answers OK with no
stage; `7264c5dbf`: `k209_retired_mark`; test file only): `test_pub_stage` PASS on fcstor011, plain, under TSan and
under ASan + UBSan, on the `b409240be` tree with `tests/test_pub_stage.c` of `7264c5dbf`. The first two fail on devel's
`pub_stage.c` (macOS).

## Forced mounted test

`tests/test_k209_late_prepare.py` (3 members, 2 mounts, `EFS_FAULTS` daemon; `test-long`, budget 10 s, 1 slot). New one-shot hook
`EFS_FAULT_PUB_REPREPARE_FILE` in `host_pub_unit_commit`: after a unit's commit, its first record's `PREPARE` is
proposed once more. Mount B opens the file before A writes; a chunk-map request after the repeat waits until recovery
resolves the stage (about 8 s), before the shrink, and the state is then gone (first try on devel's rule: the test
failed as inconclusive). Its `PREPARE` lands after `TXN_RETIRE` in the run read from the Raft log; the order named in
the cause (between `RESOLVE` and `TXN_RETIRE`) leaves the same state in the apply probe.

| Tree | Result |
|---|---|
| fix (`aa19fbb05`) | `ftruncate()` 0, `read()` returns the 1 MiB: 3 of 3 |
| `48188bd35` with devel's `pub_stage.c` and the test of `e789bfe54` | `ftruncate()` 0, then `read()` -1 `EBUSY` after 9.65 s; members log `resolve sh=1 dec=1 rc=-14` |

Time on `aa19fbb05`: alone 20 of 20 PASS, 3.4 to 5.4 s; 8 copies at once, 5 rounds, 40 of 40, 3.4 to 5.5 s. The shrink
ended at most 0.09 s after the write began (the test fails as inconclusive from 5 s).

## Series with the fix

fcstor011, Nov 30, commit `aa19fbb05`, two series at once (ports 19200-19249 and 19250-19299), 150 s a run, 16 files,
`K208_GAP_S=0.3`, `scripts/evidence/k209/stress.py`. "Devel rule" is the same tree with `pub_stage.c` of devel
`003062e13` (sha256 `1017374a7e12c192`). Hooked is `refuse_hooks.py`, then `restage_hooks.py`. `tests/faults/efsd`,
`efs-fuse`, sha256 prefixes: fix `4fb3d48c6a071b8f`, `f541e76f16fb4bae`; devel rule `344f5a70443014fb`,
`83270c08131526bc`; hooked fix `aaf2c3010630953d`, `13fbffb0877bfe5d`; hooked devel rule `28ebf6931be0a616`,
`d9f0f588dccc03af`.

| | fix, 24 runs | devel rule, 24 runs | fix hooked, 12 runs | devel rule hooked, 12 runs |
|---|---|---|---|---|
| runs with a stranded stage | 0 | **1** (series B run 6) | 0 | **1** (run 3) |
| member stores with a stage left at the end | 0 of 72 | 3 of 72 | 0 of 36 | 3 of 36 |
| shrinks that returned 0 | 5,637 | 5,958 | 3,002 | 2,011 |
| `fsync()` that returned 0 | 192,119 | 206,141 | 106,081 | 104,908 |
| runs with at least one `ftruncate()` `EBUSY` (calls) | 9 (79) | 8 (68) | 4 (44) | 7 (66) |
| runs with at least one `fsync()` `EIO` (calls) | 5 (6) | 8 (14) | 3 (4) | 5 (7) |
| census: marks removed over a re-staged record | 185 | 227 | 118 | 40 |

The devel-rule series without hooks ran after the fix's, on the same host. Its stranded run stopped at 67 s:
`txn-finish coord=1 resolve sh=3019 dec=1 rc=-14`, `read()` of that file -1 `EBUSY` after 9.7 s and again 40 s later with
no load, on each member 3 stages left, all over a published or retired record. Its Raft log was not read. Short
builds and test runs of the merged head (at low priority) overlapped part of that series, one build of the orphan-mark
probe part of the fix's.

The census reads the order of the Raft log, not what apply did: with the fix a late `PREPARE` still stands in the log and
writes no stage, so there a census entry is no exposure.

**Apply-level counts** (`restage_hooks.py`). In these hooked runs `stress.py` printed none: its pattern missed the time
at the start of a member's line. They are read from the member logs of the runs that kept them, those with a failed
call; the other 8 fix and 4 devel-rule runs deleted theirs. Per member:

| kept runs | `PREPARE` applied after its shard's `RESOLVE` | of those, a stage written | `RESOLVE` refused `STALE` |
|---|---|---|---|
| fix, 4 | 110 | **0** | 0 |
| devel rule, 8 | 310 | 54, all with the ticket `PUBLISHED` | 40, in the stranded run |

One `TXN_RETIRE` applied while a stage of its transaction stood on the coordinator shard: once in the 4 kept fix runs,
twice in the 8 devel-rule ones. The line names no transaction; in the fix run it comes 2 ms after `txn-commit ...
decide rc=-7 (finisher abort)`, a `DECIDE COMMIT` answered by a recorded `ABORT`. That run has no `STALE` refusal and
ends with no stage. The recount below names the decision.

**Recount, a second hooked fix series** (same `aa19fbb05` tree; `restage_hooks.py` now names the retired decision and
`stress.py` reads the lines; `tests/faults/efsd` `1948ac6d308e5cb1`, `efs-fuse` `6f374620a087f365`; 12 runs, 6 + 6):

| | 12 runs |
|---|---|
| runs with a stranded stage; member stores with a stage left at the end | 0; 0 of 36 |
| shrinks that returned 0; `fsync()` that returned 0 | 3,289; 93,413 |
| runs with at least one `ftruncate()` `EBUSY` (calls); with `fsync()` `EIO` (calls) | 3 (34); 3 (4) |
| `PREPARE` applied after its shard's `RESOLVE`, per member | 796 |
| of those, a stage written | **0** |
| `TXN_RETIRE` over a standing stage of its transaction, per member | 7, **all with the decision `ABORT`**; none `COMMIT` or unread |

Every retire over a stage in this series is the retire of an aborted transaction, not of a committed one whose bytes a
leftover stage would hide. The devel-rule series was not recounted.

**The `ftruncate()` `EBUSY` and `fsync()` `EIO` calls** are not this defect, and the fix does not add them: on the same
tree with the devel rule `EBUSY` comes in 8 of 24 runs without hooks (fix 9) and 7 of 12 with (fix 4), and every fix run
ends with no stage left. `442c86344` showed it in 2 of 24; that tree differs from this one by what devel merged between
them, the K208 client change included. A paired series since did not show that change to be the rise
([A/B](k204-shrink-ebusy-ab-20261130.md)). Recovery past a refused shard: [page](k209-recovery-past-refusal-20261130.md). In the one member log read (fix
run 1), `txn-recover` and `txn-sweep` lines run at about 34 per 10 s from the first `EBUSY` to the end of the run; cause
not examined (K204).

**Pin finish in a run with `EBUSY`.** The members log `truncate-pin-finish` only with `EFS_RAFT_DBG=1`, off in every
series above (so no count from them). One more series of the fix tree with it on, 12 runs of 150 s, 6 + 6, `export
EFS_RAFT_DBG=1` before the stress: 0 stranded, 0 stages in 36 stores, 3,435 shrinks and 95,429 `fsync()` returned 0;
`ftruncate()` `EBUSY` in 1 run (1 call), `fsync()` `EIO` in 1 run (4 calls). In the `EBUSY` run the three member logs
hold 722 `truncate-pin-finish` lines, **0 with a non-zero rc** (709 decided `COMMIT`, 13 `ABORT`), and no
`truncate-own-marks` line; in the `EIO` run 712, all rc 0. That is one `EBUSY` call, with logging that changes timing:
it shows that this one did not come with a failed finish, not that none does. `host_pins_finish` also prints nothing for
a mark it skips (decision not readable as `COMMIT` or `ABORT`) or when it cannot list the marks, so the count says that
every finish it logged returned 0, not that no mark stood behind that call.

## Environment and reproduction

fcstor011 (24 cores, `/tmp` on local md RAID), 3 members and 2 FUSE mounts on 127.0.0.1, TCP (members and mounts log
`transport tcp (EFS_TRANSPORT=tcp)`), ports 19200-19249 (devel) and 19250-19299 (F2+F3), both series at once. Source:
`efs-base-6ede10a1e.tar.gz` plus `git diff --binary 6ede10a1e <commit> -- . ':!graphify-out'`, then
`python3 -I refuse_hooks.py TREE` (branch `claude/k208-fsync-beside-shrink` at `7357c2ff8`, evidence only) and
`make -j12 all tests/faults/efsd`. Hooked binaries, sha256 prefixes (`tests/faults/efsd`, `efs-fuse`): devel
`492264df4913c2e0`, `9e76512bbd19c4f8`; F2+F3 `a8cb6bc129daf579`, `c8da4fd378f14622`. Without hooks, `442c86344` built the
same way minus `refuse_hooks.py`: `5ecb76b4a0a93854`, `a066ffce4bd5b84d`.

Stress, in a built tree (the runs above passed the then-separate script as `stress.py`'s first argument; it now runs
`scripts/evidence/k208/stuck_resolve.py`, on devel since wave 169). With hooks:
first `python3 -I scripts/evidence/k208/refuse_hooks.py TREE`, then, for the apply-level counts of the fix series,
`python3 -I scripts/evidence/k209/restage_hooks.py TREE`, then `make tests/faults/efsd`. `K209_STATE` names a built
`stuck_state` and makes the run scan a copy of each member's store. For the devel-rule trees, put
`git show 003062e13:src/meta/meta_apply/pub_stage.c` in place before building.

```bash
K208_GAP_S=0.3 EFS_EVIDENCE_PORTS=19200-19249 K209_STATE=/path/to/stuck_state timeout -k 30 420 python3 -u scripts/evidence/k185/gate_ports.py $PWD/scripts/evidence/k209/stress.py 150 16
```

Unit mutants (13, of the rule; `libefs.a` built), the forced test, and the duration probe (the test's hook with devel's
`pub_stage.c`):

```bash
python3 scripts/evidence/k209/mutants.py $PWD
```

```bash
unshare -rnm sh -c 'ip link set lo up && exec python3 tests/test_k209_late_prepare.py'
```

```bash
unshare -rnm sh -c 'ip link set lo up && exec python3 scripts/evidence/k209/after_busy.py'
```

The orphan-mark order, in a scratch copy of a built tree (patch, rebuild `tests/faults/efsd`, run):

```bash
python3 -I scripts/evidence/k209/mark_orphan.py patch $PWD
```

```bash
unshare -rnm sh -c 'ip link set lo up && exec python3 scripts/evidence/k209/mark_orphan.py run'
```

```bash
python3 -I scripts/evidence/k209/order.py <member>/mdraft/log/raft.log
```

```bash
python3 -I scripts/evidence/k209/apply_probe.py $PWD /tmp/probe.c   # compile as the Makefile compiles tests/test_pub_stage
```

The refused late mark (compile and run the written file as above; two `probe other_intent=` lines come first):

```bash
python3 -I scripts/evidence/k209/row_intent.py $PWD /tmp/row_intent.c
```

`scripts/evidence/k209/stuck_state.c` links against `libefs.a`; give it a **copy** of a stopped member's `mdraft/kv` (opening writes).
Cleanup: the stress removes a passing run's directory; remove kept directories after copying their logs.

Raw captures: fcstor011 `~/efs-artifacts/k209-20261130/` (`SHA256SUMS`, sha256
`5ab1f370ba7be364266c3e8e5b169de6a370e5a080091226291dfefe6f0dd783`; `PRUNED.txt`): all series logs, the probe outputs,
the K171 stress and hook scripts as run, stores and logs of the three stranded runs (devel runs 1 and 10, unhooked series
A run 11), logs of the other kept runs. The run tree `/tmp/efs-k204-9` was deleted.

Captures of the fix: fcstor011 `~/efs-artifacts/k209-fix-20261130/` (`SHA256SUMS`, sha256
`4a723ba9dda8c8b72d25e6a1c6b1809406c2666f255f63e93707e75a2a98acc8`; `PRUNED.txt`): unit, mutant, forced and timing logs,
the output of every series run above, the run scripts, and the member and mount logs of the kept fix and hooked runs.
`logs-late.tar.gz` and `kept-runs-control-recount-dbg.tar.gz` add the control, recount and debug-log series and the later
unit logs. The member stores the kept runs left, the stranded ones' included, were removed, and the run tree
`/tmp/efs-k204-10` was deleted.

## Not done, limits

The late mark of a retired `COMMIT` can be refused and the stage then stranded (see "The late mark can still be
refused"): open. Why the other group's `RESOLVE` answers `BUSY` beside a shrink (the trigger) is not traced. RDMA, 6 or more members,
separate hosts: NOTRUN. The mount's side of a `STALE` answer for a retired ticket is read from the code only. The apply-level counts cover 4
runs of the first hooked fix series and all 12 of the second, none without hooks; the stage scan covers every run, at its
end only. A census `restaged` count includes `PREPARE`s after a refused `RESOLVE`; `retired over a
restage` is the exposure that a shrink can then hit. It counts only stages in the coordinator's group (the group that
logs the `TXN_RETIRE`), so a stranded span on the other group's lane would not show in it, and it reads only the entries
a log still holds.
