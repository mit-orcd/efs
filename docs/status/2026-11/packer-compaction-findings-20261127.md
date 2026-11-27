# Packer compaction: starvation, pending records, rising dead bytes (Task PK, Nov 27 UTC)

**Current state:** all three findings are defects, shown live at `ced200c52`. A fix confined to `src/server/packer.c` is on `claude/pk-packer-compaction-10d2c6`, changed after the coordinator's review of `db6c01077` and measured again at `e589bc9a6` (devel `868b5be2f` merged), **not merged into devel**. Model test and five daemon tests PASS; the full gate is NOTRUN.

## Purpose and verdict

Show or disprove three packer findings left beside [K173](../k/K173.md) (its Owed line: `dead_kib` rising during compaction, and the index writes after a load that were not traced). Code: `src/server/packer.c`; apply authority: `src/meta/meta_apply/pack.c` (read, not changed).

| # | Finding | Before the fix | Verdict | With the fix (`e589bc9a6`) |
|---|---|---|---|---|
| 1 | Compaction starves behind 64 candidates it cannot move | 0 records moved in a 5 minute hold with 2,000 movable | Defect: delays reclaim | Movable segments reclaimed in the first batch, PASS |
| 2 | Pack records stay pending | 2,236,416 to 2,949,120 B pending until a leader change | Defect: ledger rows accumulate | Same leader cancels them within 30.1 s, PASS |
| 3 | Dead and total bytes rise while compacting | Dead up 34% before falling, 590 to 602 s | Defect: temporary space and read work, converges | Never rises, 283 to 284 s, PASS; 15 to 20% more segments remain, permanently |

No run lost data: the `stuck` runs read every surviving file back exactly; the other modes do not re-read.

## Source and build

Two rounds, both built on intel1 with `make -j8 efsd efs-fuse efs-mgmt tests/faults/efsd` (gcc 14.3; five warnings in each full build, none in the packer). Measurement runs used a `tests/faults/efsd` with the logging-only patch [instrument.py](../../../scripts/evidence/pk/instrument.py), applied on the host to a `git archive` copy.

- **Review round (current figures).** Before: devel `868b5be2f` (`packer.c` identical to `ced200c52`) with this branch's `scripts/evidence/pk/`. After: `e589bc9a6`. Runs `stuck` and `pending` on both, `holes` after only, the model test and the five daemon tests after. Later commits change one comment in `packer.c`, documents and evidence scripts.
- **First round.** Baseline `ced200c52`; fixed `1004de13a` (`holes`, `converge`) and `ceb5ace4d` (`pending`, `stuck`, daemon tests). `converge` and the baseline `holes` figures below come from it.

| Binary (sha256) | Before `868b5be2f` | After `e589bc9a6` |
|---|---|---|
| patched `tests/faults/efsd` | `34fc4cd11133c6f9d04e16293d5e2b1ec6b192557ac2802d8d493c807dcee964` | `62e81d3ac99524a180d8f34c6262f799e5dc938c22a3775d441c50fbc353bfd2` |
| `efs-fuse` beside it | `04d06f3a7e5363e1930297416e54846c45d24b2717ad665c2e77e8ae4ee66f54` | `f07b61c1969ec284ef7452568767fd7d13722cd8ed7a4ea22935316ef8a0f913` |
| unpatched `tests/faults/efsd` (daemon tests) | not run | `b8a85d64301b86afade6d17767a137e2aa270053f5f8e0076a9ad7089d6b1ca7` |

| Binary (sha256), first round | `ced200c52` | `1004de13a` | `ceb5ace4d` |
|---|---|---|---|
| patched `tests/faults/efsd` | `fc575aa8583245bbb8f90cc19c8eb6010cd7548c2bc80eda3697ebd3db232578` | `2a6e238c52bbcd9a698ba18a44fdc6b6ba8e418d207cbcc4a58a2f3676114ba2` | `692603e2b2608d0c56ea4f3943210e4da5e1bb8fa7d079bcc3d3f313a32c0097` |
| `efs-fuse` beside it | `77b23d88967f94e493498e38d562be12fc3904bd20bf4271359c7628b712be5b` | `c8982a38f14dd3cbaad1b5a6a12409c7dbe4adb9edeb082dbacb44e5a4e547aa` | `d3ac712708594fde75d07e6de3876ee24bc0555aed54e2d1228f7afcc1d878f5` |
| unpatched `tests/faults/efsd` (daemon tests) | not run | `f6c8bf296673c4229abece95dec85ad5bdc7ae8dbdb607c0bc29a437e0263dcc` | `0a1ec190684bfa2eeb425f24d6027108e639eacfb726008ae46d5935db9bec24` |

## Environment

intel1: 8 cores, 15 GB, Rocky 10, gcc 14.3, Python 3.12, NVMe. Each run: three members and two mounts on loopback TCP, private ports 18701 to 18799, quota 20G, buffered I/O. Product timings except: the daily compaction window pinned 12 h away; `EFS_QUERY_STAGE_TRACE=1`; minimum pack age 2 s in `holes`, `stuck` and `pending`; compaction idle 20 s in `stuck`. Before the first runs, the fixed runs of `1004de13a` and each round of the review runs no other EFS process or mount was on the host; before the other first-round reruns only this task's ports and processes were checked. First round: `converge`, `stuck` and `pending` shared the host, the `ceb5ace4d` daemon tests overlapped the `stuck` reruns, and both `holes` runs compacted alone. Review round: daemon tests and K37 repeats first, then `stuck` before and after side by side, `pending` before and after side by side, then `holes` alone.

## Reproduce

From a built tree on a Linux host (start each in `screen`; each mode stops only its own processes). For a "before" tree, copy this branch's `scripts/evidence/pk/` into a checkout of the old commit.

```sh
python3 scripts/evidence/pk/instrument.py .
make -j8 efsd efs-fuse efs-mgmt tests/faults/efsd
A=~/efs-artifacts/pk-20261127; W=~/efs-pk/run
python3 -u scripts/evidence/pk/run.py converge --port-base 18700 --work $W/conv --out $A/conv
python3 -u scripts/evidence/pk/run.py stuck --release-s 400 --port-base 18710 --work $W/stuck --out $A/stuck
python3 -u scripts/evidence/pk/run.py pending --port-base 18720 --work $W/pending --out $A/pending
python3 -u scripts/evidence/pk/run.py holes --files 48000 --flat-s 400 --port-base 18730 --work $W/holes --out $A/holes
python3 scripts/evidence/pk/tally.py $A/holes
python3 scripts/evidence/pk/figures.py $A/stuck $A/pending
```

[run.py](../../../scripts/evidence/pk/run.py) says what each mode does; [tally.py](../../../scripts/evidence/pk/tally.py) prints the batch, byte and admission figures and [figures.py](../../../scripts/evidence/pk/figures.py) the held-period and pending figures. Regression test (any host): `python3 tests/test_pack_compact_progress.py`, 18.7 to 19.0 s in three runs on intel1 against its 30 s row, and PASS under Python 3.9.6 on the Mac; the same scenarios against an old source (needs git history): `python3 scripts/evidence/pk/before.py` and `... before.py db6c01077` ([before.py](../../../scripts/evidence/pk/before.py)). The daemon tests ran with their ports moved into the private range by [in_range.py](../../../scripts/evidence/pk/in_range.py): `python3 scripts/evidence/pk/in_range.py 18830 tests/test_k41_packer_placement.py`. Cleanup: delete the `--work` directories.

Workloads: `converge` is d4's own load (120 s, 8 threads; about 20,000 files in the baseline) with the files kept, then idle until compaction is flat for 600 s, then 500 truncates. `holes` writes 48,000 files of 1 B to 8 KiB, waits until all are packed and unlinks every eighth, which leaves every segment holed. `stuck` packs two sets of 4,000 files of 8 KiB in one directory, set A then set B, holds the 3,500 survivors of A open, unlinks every eighth file of A and every second of B, holds 300 s and closes. `pending` stalls the apply of group 0 on its leader three times under 4 writers.

## Finding 1: compaction starves behind candidates it cannot move

**Read from a log** (`stuck`, before, review round): the group had 464 holed segments, 55,118,350 B with 17,218,975 B dead. All 14 passes between 29 and 292 s after the holes read **one and the same set of 64 segments** (1,009 live records, all 1,009 leased) and moved 0. Dead bytes did not fall during the hold although B's 2,000 survivors were movable. After the close, no holed segment was left 104 s later. The first round showed the same (963 records, about 100 s).

**Read from a log** (`stuck`, after): the first batch, 29 s after the holes, passed over the held segments, moved 2,000 records into 117 segments in 3.3 s and left 3,444,000 B dead in 236 holed segments, the held set. Total bytes never rose. The held segments were read again from 231 s, ten idle periods later. After the close, no holed segment was left 150 s later.

An earlier version of this mode put each set in its own directory and so in its own metadata group: the starved group then held only open files. It showed the same 64 segments read 14 times but not that movable work waited, and is superseded.

**Read from code** (base): `pk_cscan_cb` keeps the best `PK_COMPACT_MAX` (64) of the whole index each pass, ranked by live share and coldness, and nothing remembers a candidate that yielded nothing. `pk_compact` skips a leased file (`efs_lease_any`) or an unreadable segment, and the batch loop in `pk_group` ends at the first pass that moves 0. So the next batch reads the same 64.

**Classification:** defect. Lose data: no. Leak without bound: while 64 higher-ranked segments stay held or unreadable nothing below them is reclaimed, so under continuing churn dead bytes grow without bound for that long. Otherwise delay only. The unreadable variant is shown only by the model test.

## Finding 2: records stay pending

**Read from a log** (`pending`, before, review round): in three apply stalls (4.5 to 5.0 s) 20 admissions returned `rc=-13` (BUSY). All 20 committed: the leader's summary showed pending 925,696, then 1,597,440, then 2,236,416 B, every record of those segments pending, owned by node 1 in term 1. No cancel and no abandon followed through 200 s idle. When leadership moved, the new leader cancelled all 20 with `rc=0` and pending fell to 0 (active 431 to 411). Both groups ended with an empty candidate backlog: the files were packed again. The first round showed the same with 24 segments (2,949,120 B).

**Read from a log** (`pending`, after): stalls of 4.4 to 4.7 s; 20 admissions returned BUSY. Node 1, still in term 1, cancelled all 20 with `rc=0`, the last 30.1 s after its failure (the packer's 30 s failure backoff). No summary showed pending bytes, no cancel failed (so the resume path did not run), the leader move found nothing to cancel, and both backlogs ended empty.

**Read from code** (base): `host_bg_propose` waits for the apply verdict through `host_wait_applied_own`, capped at `HOST_APPLY_WAIT_CAP_US` (2 s), and returns BUSY while the entry is still in the log and commits. `pk_segment` counts `admit_errors`, backs the group off 30 s and returns without a cancel; on this path no fragment is written yet. `efs_pack_abandon_scan` spared every admission owned by this node and term. A second path to the same state, **read from code only**: `pk_cancel` ignored its proposal result, so a lost cancel after a short or failed write left pending records, and the fragments written, the same way.

**Classification:** defect. Lose data: no, the files keep their old placement and stay candidates. Leak without bound: ledger rows and pending bytes accumulate with every such failure for as long as the leader keeps its term. A failed admission leaves no fragments; the lost-cancel path leaves the written ones too. The 1,108 to 1,109 KiB pending in the K173 session's run is the size of about nine 123 KiB segments; that those were BUSY admissions is **inferred**, since that run's logs do not name them.

## Finding 3: total and dead bytes rise while compaction runs

**Read from a log** (baseline):

- `holes`: group 0 dead rose from 12,329,843 B after the unlinks to 16,477,684 B (up 34%) over eight batches and fell to 0 in the ninth; total went from 98,301,883 up to 102,449,724 B first (group 2 alike, dead to 16,263,950 B). Each group ran 669 passes of about 64 source reads, copied from 2,067 and 2,070 sources and drained 858 and 852, about 78 outputs per 10 s batch.
- `converge`, group 2: dead 778,327 to 1,487,506 B and total up by 709,179 B before dead fell to 0.
- `stuck`: total up by 571,950 B while held segments were released.

**Read from code** (base): a pass builds one output segment. It read all 64 candidates (each a segment read from the members), took records until one did not fit, broke off inside that source, then went on to later sources for smaller records. A source copied in part keeps its dead bytes, the copied records become dead in it too, and the copy adds to the total; the segment is freed only when its last live record leaves.

**Classification:** defect. Lose data: no. Leak: no; it converges, with extra space until then.

## Does compaction converge, and what remains

| Run | Before: no holed segment after | With the fix | What remains |
|---|---|---|---|
| `converge` (first round) | 143 s after the load, 2 batches (2,414 records) | 83 s, 1 batch (2,449 records), at `1004de13a` | dead 0, no underfilled segment |
| `holes` | 590 and 602 s after the unlinks, 9 batches | 283 and 284 s, 4 batches | all bytes live |
| `stuck`, idle 20 s | only after the close, 104 s later | movable at once; held ones 150 s after the close | dead 0 |

Before the fix, space is **not** reclaimed monotonically, and pending records do **not** drain within a term: only a new term's sweep drained them.

| `holes` | `ced200c52` (first round) | `e589bc9a6` |
|---|---|---|
| Peak dead bytes, group 0 (12.3 MB after the unlinks) | 16,477,684 | 12,314,219, the first value |
| Rise of total bytes, groups 0 and 2 | 4,147,841 and 4,030,681 | 0 and 0 |
| Records moved | 20,927 and 20,902 | 20,929 and 20,898 |
| Sources read | about 42,700 per group | 856 and 854, every one drained |
| Segments left (172,173,578 B live in both) | 1,384 | 1,593 |

Batches start every 60 to 61 s in both and end at 10 s or 256 outputs, so the time follows the batch count: the fixed batches reached or came near the 256 cap, the baseline ones about 78 outputs. The earlier fixed source `1004de13a` ended the same fixture after 272 s with 1,655 segments.

## Index writes after the load (K173 Owed)

**Read from a log** (`converge`, node 1, query-dirty counters per key kind, both builds alike): after the packing backlog, the only index-dirtying writes were LANE rows from compaction, as many as records moved (876 + 1,124 and 414 at base; 2,449 fixed). Then **no write of any counted kind for about 10 minutes**. Truncating 500 files wrote inode, lane, intent, decision and append-cursor rows within about 20 s, then nothing for 4 minutes. So in this fixture neither the truncate sweep nor intent rows are a continuing source after a load. Not covered: a deployment whose truncate sweep still has a backlog from the load.

## The fix

All in `src/server/packer.c`; [the data protocol](../../how-it-works/protocols/data.md) (Packed small files) says the same.

1. A source is copied from only when **all** its live records fit the output and can move: still the file's record, file linked, no delta, no lease. Otherwise nothing of it is copied.
2. A source a pass copies nothing from (a record that cannot move, or unreadable), and a lone underfilled segment with nothing to merge with, is passed over for ten idle periods; a batch continues while passes move records **or** pass candidates over.
3. A batch checks the group's backoff before every pass, so a failed or degraded segment write ends it; a failed pass does not end an operator's compaction request.
4. The abandon sweep cancels every pending record, the packer's own included. It runs on the packer thread between segments, so none is being copied; a switch that commits first wins (cancel touches only pending records), and apply refuses a switch of a cancelled record.
5. The sweep stops at the first cancel that fails, resumes at that record on the next pass, and steps over a record that fails twice running. `abandon_actionable` counts only records whose cancel was proposed. The step-over exists because a cancel that got no verdict in time and one refused because a transaction holds the record both return BUSY (read from code), so resuming without it could hold the sweep at one record.

Found live in the first round: on `1004de13a`, while apply was held, the sweep proposed one cancel per pending segment, each waiting out the 2 s cap (eight in 16 s of a 25 s stall) on the one thread both groups share; item 5's stop answers it. That run's third stall then saw no admission for 60 s and the script gave up. That is a race in the reproducer: the group's packer had admitted its last 38 eligible files about 100 ms before the apply was held (`n1.log`: `eligible=38`, `unindexed=38`), no new candidate can appear while apply is held, and the group's next summary shows backlog 0.

**Test:** `tests/test_pack_compact_progress.py` compiles the packer's functions over real segments and ledgers (file table, KV scan and output copy are models; the scan model honours the start key and the work bound): nine scenarios, fourteen mutants killed. All nine fail at `ced200c52`; scenarios 7 (a record that cannot move), 8 (backoff) and 9 (cancel resume) fail at `db6c01077`.

**Daemon tests**, intel1, `e589bc9a6`, unpatched build: `test_pack_dup_candidate` (17 s), `test_k41_packer_placement` (52 s), `test_k37_segment_rebuild` (45 s), `test_k36_segment_recovery` (21 s) and `test_d4_progress` (84 s) PASS. K37 compacts with a member down, so it was repeated alone: 41 and 42 s after, 40 and 42 s on devel with the logging patch. One `test_d4_progress` pass says nothing about K173's race. The packer source tests that run on any host pass.

**Known costs and limits.**

- **More segments, permanently.** `holes` ends with 1,593 (1,655 in the earlier fixed run) instead of 1,384 for the same bytes, 15 to 20% more. Only a segment with a hole, or under 8 KiB live, is a candidate again, so a part-full output without holes is never merged. The cost is ledger rows and fragments, not dead space. Owed: merge part-full outputs.
- **Reclaim bound.** While the cluster stays idle, a passed-over segment is reclaimed up to ten idle periods plus the wait for the next batch after its file closes: 600 to 660 s at the product's 60 s (computed; measured 150 s at 20 s). The coordinator accepted this as a reclaim schedule. A busy cluster runs no idle batch.
- **Remaining rise.** A file opened or changed between the movability check and the switch leaves its record cancelled in the output (dead bytes there) and live in the source, whose other records have moved.
- One record that cannot move keeps its whole source out, also one just unlinked and not yet reaped, or released between the scan and the check. Such a segment could not have been freed before it either.
- **Member down** (read from code). A degraded segment write sets the backoff, so compaction, an operator request included, now writes one degraded segment per backoff (30 s) at most instead of a batch of them.
- Batches do more: about 6,900 records per group per batch in `holes` against about 2,400, so index-dirtying LANE writes come in larger bursts over fewer minutes. Not measured against the index age bound under D4.
- Passes that only pass candidates over count toward a batch's 256 and a manual compaction request.
- A held segment is still read to learn it is held, once per ten idle periods.
- An unreadable source is retried after ten idle periods, so the compaction part of `read_errors` grows more slowly.
- While apply is held, a sweep that finds pending records costs one 2 s wait per pass; before, only another owner's records did. A record stepped over (two failures, for example during a long stall) waits for the sweep's next lap, at least segments / 1024 passes.
- The pass-over list is in memory (16 B per segment) and starts empty after a restart.
- The pass-over has a capacity: a pass passes over at most 64 and an entry expires after ten idle periods, so an unmovable set larger than ten batches can read through would hide lower candidates again. At about 80 such passes per 10 s batch that is about 50,000 segments (computed from the baseline pass time, not measured).

**Retry on lease release (not built).** The pass-over entry would keep the blocking file (inode, generation). Within the packer, each batch could look those leases up and drop the entries that are free: small, but one lookup per blocked segment per batch, so a recheck, not an event. An event needs every apply path in `src/meta/session.c` that deletes a lease record to notify the packer, and a map from file to passed-over segment: outside this task's files and on the apply path. Either way the segment then waits at most for the next batch.

## Relation to open rows

- [K151](../k/K151.md) (packer lag on a create load): none of the three is its cause. A failed admission also pauses that group's packing for 30 s, so a K151 sighting with `admit_errors` above 0 includes such pauses.
- [K105](../k/K105.md) (read error on a fresh small file): the selection path it concerns is unchanged.
- `include/efs/protocol.h` still describes `abandon_actionable` as foreign admissions; it now counts every record whose cancel was proposed, the packer's own too (outside the files this task may change).

## Not verified

`make test-all` and sanitizers; more than one host, RDMA, direct I/O; the daily window; a leader change during compaction; more than about 1,700 segments or many thousands of held ones; physical fragment deletion (all byte figures are ledger bytes of active segments). Only in the model test, never against live daemons: the batch stopping at a backoff (`pending` ran no compaction pass; the K37 repeats show only no slowdown), a source with only some records movable (the `stuck` sets are packed separately), a lease taken between check and switch (not in the model either), the unreadable pass-over, a lost cancel, and the cancel resume and step-over. `converge` was not rerun after the review changes.

## Evidence

Raw logs, samples and binaries' hashes: `/Users/mike/efs-artifacts/pk-20261127/` (copied from intel1 `$HOME/efs-artifacts/pk-20261127/`, checksums verified on the copy). First round: its `SHA256SUMS` has sha256 `99d248ac1568fccf032c10d9b66ebd0b29e239a1a1f9e50e62d12a3f1b1423ce`; runs `conv`, `stuck2`, `pending`, `holes` and `conv-fixed`, `stuck2-fixed`, `pending-fixed2`, `holes-fixed`; superseded `stuck`, `stuck-fixed`, `pending-fixed`. Review round: subdirectory `r2/`, whose `SHA256SUMS` has sha256 `5c1752b7d6541f2f02fd3be1fdae06333565ac7db89a8862c00fbcfd1bbac8ab`; runs `before-stuck`, `after-stuck`, `before-pending`, `after-pending`, `after-holes`, the daemon, K37 and model test logs and the host scripts. Store directories and build trees were not kept.

## Proposed K rows

Each `-` line is at most 220 characters. `Owed` assumes this branch is merged.

### A: Pack compaction starves behind 64 candidates it cannot move

Blocks alpha: no, with this branch's fix merged: it then only delays reclaim and loses no data. Without the merge nothing ranked below 64 held or unreadable segments is reclaimed for as long as they stay so.

- Cause: Each pass ranked the whole index, read the best 64 and remembered nothing; the batch ended at the first pass that moved 0, so 64 leased or unreadable segments hid every candidate below them.
- Owners: `src/server/packer.c` (`pk_cscan_cb`, `pk_compact`, `pk_compact_batch`)
- Reproducer: `scripts/evidence/pk/run.py stuck`: 3,500 files held open; 14 passes read the same 64 segments (1,009 records, all leased) and moved 0 while 2,000 movable records waited.
- Invariant: A candidate compaction cannot move does not keep another candidate from being compacted.
- Owed: Merge of the fix. A passed-over segment is reclaimed up to 600 to 660 s idle after its file closes. Capacity about 50,000 unmovable segments (computed). Unreadable variant: model test only.

### B: A pack admission reported failed but committed stays pending until the leader changes

Blocks alpha: no. No data is lost; ledger rows and pending bytes (and, after a lost cancel, written fragments) accumulate until a leadership change.

- Cause: The propose wait returns BUSY after 2 s of apply lag while the entry still commits; the packer sent no cancel (or ignored a failed one), and its abandon sweep spared records of its own node and term.
- Owners: `src/server/packer.c` (`pk_segment`, `pk_abandon`), `src/server/raft_host.c` (`HOST_APPLY_WAIT_CAP_US`)
- Reproducer: `scripts/evidence/pk/run.py pending`: three apply stalls left 20 segments (2,236,416 B) pending through 200 s idle; the leader after a move cancelled all 20.
- Invariant: A pending pack record that no running segment owns is cancelled while its leader keeps its term.
- Owed: Merge of the fix (the sweep cancels own pending records, resumes at a failed cancel, steps over one that fails twice). Lost cancel: read from code; its resume: model test only.

### C: Pack compaction copies sources in part, so dead bytes rise before they fall

Blocks alpha: no. It converges to no holed segment and loses nothing; the cost is temporary space and read work.

- Cause: A pass filled one output from whatever of 64 candidates fitted or could move, stopping inside a source; a source copied in part frees nothing and its copied records add to dead and total bytes.
- Owners: `src/server/packer.c` (`pk_compact`)
- Reproducer: `scripts/evidence/pk/run.py holes` (48,000 files, every eighth unlinked): dead bytes rise 34% above their starting value before falling, about 42,700 source reads per group.
- Invariant: With no file opened or changed between the check and the switch, compaction never raises a group's dead bytes and frees every source it copies from.
- Owed: Merge of the fix (all live records of a source or none). Merge part-full outputs: the fix leaves 15 to 20% more segments for the same bytes (1,593 and 1,655 against 1,384), permanently.
