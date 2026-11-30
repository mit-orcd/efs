# K209: a committed write refused for good beside `ftruncate()`: cause (Nov 30)

Row: K209 (blocks alpha: yes). **Verdict: FAIL, reproduced on devel `6a0621528` (with hooks) and `442c86344` (without,
with the K204 F2+F3 fixes in); cause found; nothing fixed.**

## In POSIX terms

Mount A `pwrite()`s 1 MiB and `fsync()`s; mount B `ftruncate()`s the same file, cutting none of A's bytes. From then on
`read()` of that file on B returns -1 `EBUSY` after 9.7 s, and again 40 s later with no writer and no shrink. POSIX: the
bytes. The failing `read()` is at offset 0 while the refused record is a 128 KiB chunk further in: by the code
(`host_getchunks_collect`) one such record anywhere in the range a chunk-map request collects makes the whole reply
`BUSY`. How many bytes of the file that covers was not measured. A further write to the stuck chunk
cannot be published (apply-level probe below: `BUSY`; session K171 saw `fsync()` -1 `EIO` after 30 s, repeatedly). On disk
the written bytes **are** the file's current bytes (the chunk row holds the new object). A leftover staged copy of that
publication hides them, and every try to finish it is refused. By the code (`pub_stage_commit`) only deleting the file
removes it; unlink was not run.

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
   truncate epoch (`why=1`) **before** it looks for a replay. `pub_stage_commit` keeps the stage on every refusal.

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

## Fix proposal (not built)

In `efs_meta_apply_publication_stage`, before the dry run, apply the host's own ticket rule in log order: ticket
`PUBLISHED`: answer OK and **write no stage** (there is nothing left to do; its `RESOLVE` then finds nothing). A retired
ticket must write no stage either, but **what to answer is open**: `STALE` is what `host_pub_pack` says, while today such
a repeat answers OK through the dry run; what the mount would then see was neither traced nor exercised (K171's stranded
record read retired, after the fact). Every other state as now. One function, no format change, same result on every member (tickets
are in the same shard's group as the stage).

Why it closes the case: a stage then exists only for an unpublished record; every attempt includes each unpublished record,
so its shard is a participant, and `TXN_RETIRE` follows only that shard's successful `RESOLVE` after the record was
published. The same test covers the other group's lanes (span or whole chunk). F2 and F3 do not close it: F2's own `RESOLVE` then `TXN_RETIRE` has the same gap.

Not proposed: having `TXN_RETIRE` keep the mark while a stage of the transaction stands (a scan of up to the mark's
participant shards at each retire); a second guard if wanted. Tests owed with the fix: the two failing orders, whole
chunk and span, in `tests/test_pub_stage.c` (expect no stage, shrink applies, next writer OK; retired ticket: no stage), mutants.

## Environment and reproduction

fcstor011 (24 cores, `/tmp` on local md RAID), 3 members and 2 FUSE mounts on 127.0.0.1, TCP (members and mounts log
`transport tcp (EFS_TRANSPORT=tcp)`), ports 19200-19249 (devel) and 19250-19299 (F2+F3), both series at once. Source:
`efs-base-6ede10a1e.tar.gz` plus `git diff --binary 6ede10a1e <commit> -- . ':!graphify-out'`, then
`python3 -I refuse_hooks.py TREE` (branch `claude/k208-fsync-beside-shrink` at `7357c2ff8`, evidence only) and
`make -j12 all tests/faults/efsd`. Hooked binaries, sha256 prefixes (`tests/faults/efsd`, `efs-fuse`): devel
`492264df4913c2e0`, `9e76512bbd19c4f8`; F2+F3 `a8cb6bc129daf579`, `c8da4fd378f14622`. Without hooks, `442c86344` built the
same way minus `refuse_hooks.py`: `5ecb76b4a0a93854`, `a066ffce4bd5b84d`.

```bash
# in a built tree; stuck_resolve.py from claude/k208-fsync-beside-shrink
K208_GAP_S=0.3 EFS_EVIDENCE_PORTS=19200-19249 timeout -k 30 420 python3 -u scripts/evidence/k185/gate_ports.py \
  $PWD/scripts/evidence/k209/stress.py /path/to/stuck_resolve.py 150 16
```

```bash
python3 -I scripts/evidence/k209/order.py <member>/mdraft/log/raft.log
```

```bash
python3 -I scripts/evidence/k209/apply_probe.py $PWD /tmp/probe.c   # compile as the Makefile compiles tests/test_pub_stage
```

`scripts/evidence/k209/stuck_state.c` links against `libefs.a`; give it a **copy** of a stopped member's `mdraft/kv` (opening writes).
Cleanup: the stress removes a passing run's directory; remove kept directories after copying their logs.

Raw captures: fcstor011 `~/efs-artifacts/k209-20261130/` (`SHA256SUMS`, sha256
`5ab1f370ba7be364266c3e8e5b169de6a370e5a080091226291dfefe6f0dd783`; `PRUNED.txt`): all series logs, the probe outputs,
the K171 stress and hook scripts as run, stores and logs of the three stranded runs (devel runs 1 and 10, unhooked series
A run 11), logs of the other kept runs. The run tree `/tmp/efs-k204-9` was deleted.

## Not done, limits

Why the other group's `RESOLVE` answers `BUSY` beside a shrink (the trigger) is not traced. No fix built. RDMA, 6 or more
members, separate hosts: NOTRUN. A census `restaged` count includes `PREPARE`s after a refused `RESOLVE`; `retired over a
restage` is the exposure that a shrink can then hit. It counts only stages in the coordinator's group (the group that
logs the `TXN_RETIRE`), so a stranded span on the other group's lane would not show in it, and it reads only the entries
a log still holds.
