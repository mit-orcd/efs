# Packer compaction: starvation, pending records, rising dead bytes (Task PK, Nov 27 UTC)

**Current state:** all three findings are defects, shown live at `ced200c52`. A fix confined to `src/server/packer.c` is on `claude/pk-packer-compaction-10d2c6` (source `ceb5ace4d`), measured before and after, **not merged**. Model test and five daemon tests PASS; the full gate is NOTRUN.

## Purpose and verdict

Show or disprove three packer findings left beside [K173](../k/K173.md) (its Owed line: `dead_kib` rising during compaction, and the index writes after a load that were not traced). Code: `src/server/packer.c`; apply authority: `src/meta/meta_apply/pack.c` (read, not changed).

| # | Finding | At base `ced200c52` | Verdict | With the fix |
|---|---|---|---|---|
| 1 | Compaction starves behind 64 candidates it cannot move | 0 records moved in a 5 minute hold with 2,000 movable | Defect: delays reclaim | Movable segments reclaimed in the first batch, PASS |
| 2 | Pack records stay pending | 2,949,120 B pending until a leader change | Defect: ledger rows accumulate | Same leader cancels them within 30 s, PASS |
| 3 | Dead and total bytes rise while compacting | Dead up 34% before falling, 590 to 602 s | Defect: temporary space and read work, converges | Never rises, 272 s, PASS; about 20% more segments remain |

No run lost data: the `stuck` runs read every surviving file back exactly; the other modes do not re-read.

## Source and build

- Baseline: `ced200c52` plus the logging-only patch [instrument.py](../../../scripts/evidence/pk/instrument.py), applied on the host to a `git archive` copy.
- Fixed: two commits, both with the same patch. `holes` and `converge` ran on `1004de13a`; `pending` and `stuck` ran on `ceb5ace4d`, which differs in `packer.c` only in the cancel result and the sweep's stop (see below). Neither `1004de13a` run entered the sweep's loop (0 abandons; `converge` had one ordinary short-segment cancel). The `stuck` mode of [run.py](../../../scripts/evidence/pk/run.py) is as of `7f1613558`, for both builds.
- Built on intel1: `make -j8 efsd efs-fuse efs-mgmt tests/faults/efsd` (gcc 14.3; five warnings in each build, none in the packer). The measurement runs used the patched `tests/faults/efsd`.

| Binary (sha256) | Baseline `ced200c52` | Fixed `1004de13a` | Fixed `ceb5ace4d` |
|---|---|---|---|
| patched `tests/faults/efsd` | `fc575aa8583245bbb8f90cc19c8eb6010cd7548c2bc80eda3697ebd3db232578` | `2a6e238c52bbcd9a698ba18a44fdc6b6ba8e418d207cbcc4a58a2f3676114ba2` | `692603e2b2608d0c56ea4f3943210e4da5e1bb8fa7d079bcc3d3f313a32c0097` |
| `efs-fuse` beside it | `77b23d88967f94e493498e38d562be12fc3904bd20bf4271359c7628b712be5b` | `c8982a38f14dd3cbaad1b5a6a12409c7dbe4adb9edeb082dbacb44e5a4e547aa` | `d3ac712708594fde75d07e6de3876ee24bc0555aed54e2d1228f7afcc1d878f5` |
| unpatched `tests/faults/efsd` (daemon tests) | not run | `f6c8bf296673c4229abece95dec85ad5bdc7ae8dbdb607c0bc29a437e0263dcc` | `0a1ec190684bfa2eeb425f24d6027108e639eacfb726008ae46d5935db9bec24` |

## Environment

intel1: 8 cores, 15 GB, Rocky 10, gcc 14.3, Python 3.12, NVMe. Each run: three members and two mounts on loopback TCP, private ports 18701 to 18799, quota 20G, buffered I/O. Product timings except: the daily compaction window pinned 12 h away; `EFS_QUERY_STAGE_TRACE=1`; minimum pack age 2 s in `holes`, `stuck` and `pending`; compaction idle 20 s in `stuck`. Before the first runs and the fixed runs of `1004de13a` no other EFS process or mount was on the host; before the later reruns only this task's ports and processes were checked. `converge`, `stuck` and `pending` shared the host, and the `ceb5ace4d` daemon tests overlapped the `stuck` reruns. Both `holes` runs compacted alone; this task's build and daemon tests ran after the baseline had no holed segment left.

## Reproduce

From a built tree on a Linux host (start each in `screen`; each mode stops only its own processes):

```sh
python3 scripts/evidence/pk/instrument.py .
make -j8 efsd efs-fuse efs-mgmt tests/faults/efsd
A=~/efs-artifacts/pk-20261127; W=~/efs-pk/run
python3 -u scripts/evidence/pk/run.py converge --port-base 18700 --work $W/conv --out $A/conv
python3 -u scripts/evidence/pk/run.py stuck --release-s 400 --port-base 18710 --work $W/stuck2 --out $A/stuck2
python3 -u scripts/evidence/pk/run.py pending --port-base 18720 --work $W/pending --out $A/pending
python3 -u scripts/evidence/pk/run.py holes --files 48000 --flat-s 400 --port-base 18730 --work $W/holes --out $A/holes
python3 scripts/evidence/pk/tally.py $A/holes
```

[run.py](../../../scripts/evidence/pk/run.py) says what each mode does; [tally.py](../../../scripts/evidence/pk/tally.py) prints the batch, byte and admission figures below. Regression test (any host): `python3 tests/test_pack_compact_progress.py`, 19.1 to 19.3 s in three runs on intel1 against its 30 s row, and PASS under Python 3.9.6 on the Mac; the same scenarios against the old source (needs git history): `python3 scripts/evidence/pk/before.py` ([before.py](../../../scripts/evidence/pk/before.py)). The existing daemon tests ran with their ports moved into the private range by [in_range.py](../../../scripts/evidence/pk/in_range.py): `python3 scripts/evidence/pk/in_range.py 18760 tests/test_k41_packer_placement.py`. Cleanup: delete the `--work` directories.

Workloads: `converge` is d4's own load (120 s, 8 threads; about 20,000 files in the baseline) with the files kept, then idle until compaction is flat for 600 s, then 500 truncates. `holes` writes 48,000 files of 1 B to 8 KiB, waits until all are packed and unlinks every eighth, which leaves every segment holed. `stuck` packs two sets of 4,000 files of 8 KiB in one directory, set A then set B, holds the 3,500 survivors of A open, unlinks every eighth file of A and every second of B, holds 300 s and closes. `pending` stalls the apply of group 0 on its leader three times under 4 writers.

## Finding 1: compaction starves behind candidates it cannot move

**Read from a log** (`stuck`, baseline): the group had 477 holed segments, 55,119,375 B with 17,220,000 B dead. All 14 passes between 30 and 293 s after the holes read **one and the same set of 64 segments** (963 live records, all 963 leased) and moved 0. Dead bytes stayed at 17,220,000 for the whole hold although B's 2,000 survivors were movable. After the close, no holed segment was left about 100 s later.

**Read from a log** (`stuck`, fixed): the first batch, 29 s after the holes, passed over the held segments, moved 1,999 records into 112 segments in 3.5 s and left 3,436,825 B dead in 235 holed segments, the held set. Total bytes never rose. After the close, no holed segment was left 143 s later.

An earlier version of this mode put each set in its own directory and so in its own metadata group: the starved group then held only open files. It showed the same 64 segments read 14 times but not that movable work waited, and is superseded.

**Read from code** (base): `pk_cscan_cb` keeps the best `PK_COMPACT_MAX` (64) of the whole index each pass, ranked by live share and coldness, and nothing remembers a candidate that yielded nothing. `pk_compact` skips a leased file (`efs_lease_any`) or an unreadable segment, and the batch loop in `pk_group` ends at the first pass that moves 0. So the next batch reads the same 64.

**Classification:** defect. Lose data: no. Leak without bound: while 64 higher-ranked segments stay held or unreadable nothing below them is reclaimed, so under continuing churn dead bytes grow without bound for that long. Otherwise delay only. The unreadable variant is shown only by the model test.

## Finding 2: records stay pending

**Read from a log** (`pending`, baseline): each of three apply stalls (2 to 4 s) made 8 admissions return `rc=-13` (BUSY), 15 files and 122,880 B each. All 24 committed: the leader's summary showed pending 983,040, then 1,966,080, then 2,949,120 B, each segment 15 of 15 pending, owned by node 1 in term 1. No cancel and no abandon followed, and the figure did not move in 200 s idle. When leadership moved, the new leader's sweep (term 2) abandoned all 24 in one pass, every cancel `rc=0`, and pending fell to 0 (active 398 to 374). Both groups ended with an empty candidate backlog: the files were packed again.

**Read from a log** (`pending`, fixed `ceb5ace4d`): stalls of 4.7, 14.0 and 4.9 s; 17 admissions returned BUSY. Node 1, still in term 1, cancelled all 17 with `rc=0`, the last 30.1 s after its failure (the packer's 30 s failure backoff). No summary showed pending bytes, one sweep cancel failed during a stall and ended that sweep, the leader move found nothing to cancel, and both backlogs ended empty. Eight switches also returned BUSY; no record of theirs was left pending.

**Read from code** (base): `host_bg_propose` waits for the apply verdict through `host_wait_applied_own`, capped at `HOST_APPLY_WAIT_CAP_US` (2 s), and returns BUSY while the entry is still in the log and commits. `pk_segment` counts `admit_errors`, backs the group off 30 s and returns without a cancel, before any fragment is written. `efs_pack_abandon_scan` spared every admission owned by this node and term. A second path to the same state, **read from code only**: `pk_cancel` ignored its proposal result, so a lost cancel after a short or failed write left pending records, and the fragments written, the same way.

**Classification:** defect. Lose data: no, the files keep their old placement and stay candidates. Leak without bound: ledger rows and pending bytes accumulate with every such failure for as long as the leader keeps its term; admission failures leave no fragments. The 1,108 to 1,109 KiB pending in the K173 session's run is the size of about nine 123 KiB segments; that those were BUSY admissions is **inferred**, since that run's logs do not name them.

## Finding 3: total and dead bytes rise while compaction runs

**Read from a log** (baseline):

- `holes`: group 0 dead rose from 12,329,843 B after the unlinks to 16,477,684 B (up 34%) over eight batches and fell to 0 in the ninth; total went from 98,301,883 up to 102,449,724 B first (group 2 alike, dead to 16,263,950 B). Each group ran 669 passes of about 64 source reads, copied from 2,067 and 2,070 sources and drained 858 and 852, about 78 outputs per 10 s batch.
- `converge`, group 2: dead 778,327 to 1,487,506 B and total up by 709,179 B before dead fell to 0.
- `stuck`: total up by 571,950 B while held segments were released.

**Read from code** (base): a pass builds one output segment. It read all 64 candidates (each a segment read from the members), took records until one did not fit, broke off inside that source, then went on to later sources for smaller records. A source copied in part keeps its dead bytes, the copied records become dead in it too, and the copy adds to the total; the segment is freed only when its last live record leaves.

**Classification:** defect. Lose data: no. Leak: no; it converges, with extra space until then.

## Does compaction converge, and what remains

| Run | Baseline: no holed segment after | Fixed | What remains |
|---|---|---|---|
| `converge` | 143 s after the load, 2 batches (2,414 records) | 83 s, 1 batch (2,449 records) | dead 0, no underfilled segment |
| `holes` | 590 and 602 s after the unlinks, 9 batches | 272 s, 4 batches | all bytes live |
| `stuck`, idle 20 s | only after the close, about 100 s later | movable at once; held ones 143 s after the close | dead 0 |

At base, space is **not** reclaimed monotonically, and pending records do **not** drain within a term: only a new term's sweep drained them.

| `holes` | Baseline | Fixed |
|---|---|---|
| Peak dead bytes, group 0 (12.3 and 12.2 MB after the unlinks) | 16,477,684 | 12,238,104, the first value |
| Rise of total bytes, groups 0 and 2 | 4,147,841 and 4,030,681 | 0 and 0 |
| Records moved | 20,927 and 20,902 | 20,980 and 20,989 |
| Sources read | about 42,700 per group | 862 and 860, every one drained |
| Segments left (172,173,578 B live in both) | 1,384 | 1,655 |

In the baseline run one node led both groups; in the fixed run two nodes led one each. Batches start every 61 s in both and end at 10 s or 256 outputs, so the time follows the batch count: the fixed batches reached the 256 cap, the baseline ones about 78 outputs.

## Index writes after the load (K173 Owed)

**Read from a log** (`converge`, node 1, query-dirty counters per key kind, both builds alike): after the packing backlog, the only index-dirtying writes were LANE rows from compaction, as many as records moved (876 + 1,124 and 414 at base; 2,449 fixed). Then **no write of any counted kind for about 10 minutes**. Truncating 500 files wrote inode, lane, intent, decision and append-cursor rows within about 20 s, then nothing for 4 minutes. So in this fixture neither the truncate sweep nor intent rows are a continuing source after a load. Not covered: a deployment whose truncate sweep still has a backlog from the load.

## The fix

All in `src/server/packer.c`; [the data protocol](../../how-it-works/protocols/data.md) (Packed small files) says the same.

1. A candidate a pass takes nothing from (held open, unreadable), and a lone underfilled segment with nothing to merge with, is passed over for ten idle periods; a batch continues while passes move records **or** pass candidates over.
2. A source is taken whole or not read: it is skipped when its live records do not all fit the output.
3. The abandon sweep cancels every pending record, the packer's own included. It runs on the packer thread between segments, so none is being copied; a switch that commits first wins (cancel touches only pending records), and apply refuses a switch of a cancelled record.
4. The sweep stops at the first cancel that fails (`ceb5ace4d`). Found live: on `1004de13a`, while apply was held, the sweep proposed one cancel per pending segment, each waiting out the 2 s cap, one after another (eight in 16 s of a 25 s stall) on the one thread both groups share. That run's third stall then saw no admission for 60 s and the script gave up. That is a race in the reproducer: the group's packer had admitted its last 38 eligible files about 100 ms before the apply was held (`n1.log`: `eligible=38`, `unindexed=38`), no new candidate can appear while apply is held, and the group's next summary shows backlog 0.

**Test:** `tests/test_pack_compact_progress.py` compiles the packer's functions over real segments and ledgers (file table, scan and output copy are models): six scenarios, eight mutants killed. All six scenarios fail at `ced200c52`. Its dead-bytes check covers files that are not open.

**Daemon tests**, intel1, `ceb5ace4d`, unpatched build: `test_pack_dup_candidate` (17 s), `test_k41_packer_placement` (52 s), `test_k37_segment_rebuild` (38 s), `test_k36_segment_recovery` (22 s) and `test_d4_progress` (84 s) PASS. The first four also passed on `1004de13a`. One `test_d4_progress` pass says nothing about K173's race. The packer source tests that run on any host pass.

**Costs and limits of the fix.**

- Fewer sources share an output: `holes` ends with 1,655 segments instead of 1,384 for the same bytes (104,032 against 124,403 B each on average), so more ledger rows and fragments.
- Reclaim after a file closes can wait up to ten idle periods: 600 s at the product's 60 s idle (143 s against about 100 s at 20 s).
- Batches do more: about 6,500 records per group per batch in `holes` against about 2,400, so index-dirtying LANE writes come in larger bursts over fewer minutes. Not measured against the index age bound under D4.
- Passes that only pass candidates over count toward a batch's 256 and a manual compaction request.
- A held segment is still read to learn it is held, once per ten idle periods; a source with only some files open is still copied in part.
- An unreadable source is retried after ten idle periods, so the compaction part of `read_errors` grows more slowly.
- While apply is held, a sweep that finds pending records costs one 2 s wait per pass; before, only another owner's records did.
- The pass-over list is in memory (16 B per segment) and starts empty after a restart.
- The pass-over has a capacity: a pass passes over at most 64 and an entry expires after ten idle periods, so an unmovable set larger than ten batches can read through would hide lower candidates again. At about 80 such passes per 10 s batch that is about 50,000 segments (computed from the baseline pass time, not measured).

## Relation to open rows

- [K151](../k/K151.md) (packer lag on a create load): none of the three is its cause. A failed admission also pauses that group's packing for 30 s, so a K151 sighting with `admit_errors` above 0 includes such pauses.
- [K105](../k/K105.md) (read error on a fresh small file): the selection path it concerns is unchanged.
- `include/efs/protocol.h` still describes `abandon_actionable` as foreign admissions; it now counts the packer's own too (outside the files this task may change).

## Not verified

`make test-all` and sanitizers; more than one host, RDMA, direct I/O; the daily window; a leader change during compaction; more than about 1,700 segments or many thousands of held ones; the unreadable-segment pass-over and a lost cancel against live daemons; physical fragment deletion (all byte figures are ledger bytes of active segments).

## Evidence

Raw logs, samples and binaries' hashes: `/Users/mike/efs-artifacts/pk-20261127/` (copied from intel1 `$HOME/efs-artifacts/pk-20261127/`, checksums verified on the copy); `SHA256SUMS` has sha256 `99d248ac1568fccf032c10d9b66ebd0b29e239a1a1f9e50e62d12a3f1b1423ce`. Baseline runs: `conv`, `stuck2`, `pending`, `holes`; fixed: `conv-fixed`, `stuck2-fixed`, `pending-fixed2`, `holes-fixed`; superseded: `stuck`, `stuck-fixed`, `pending-fixed`. Store directories and build trees were not kept.

## Proposed K rows

Each `-` line is at most 220 characters. `Owed` assumes this branch is merged.

### A: Pack compaction starves behind 64 candidates it cannot move

Blocks alpha: no. It only delays reclaim and loses no data, although nothing below those 64 is reclaimed for as long as they stay held open or unreadable.

- Cause: Each pass ranked the whole index, read the best 64 and remembered nothing; the batch ended at the first pass that moved 0, so 64 leased or unreadable segments hid every candidate below them.
- Owners: `src/server/packer.c` (`pk_cscan_cb`, `pk_compact`, `pk_compact_batch`)
- Reproducer: `scripts/evidence/pk/run.py stuck`: 3,500 files held open; 14 passes read the same 64 segments (963 records, all leased) and moved 0 while 2,000 movable records waited.
- Invariant: A candidate compaction cannot move does not keep another candidate from being compacted.
- Owed: Merge of the fix (pass-over for ten idle periods); it holds up to about 50,000 unmovable segments (computed, not measured). The unreadable-segment variant is shown only in the model test.

### B: A pack admission reported failed but committed stays pending until the leader changes

Blocks alpha: no. No data is lost and no fragment was written; ledger rows and the pending figure grow until a leadership change.

- Cause: The propose wait returns BUSY after 2 s of apply lag while the entry still commits; the packer returned without a cancel, and its abandon sweep spared admissions of its own node and term.
- Owners: `src/server/packer.c` (`pk_segment`, `pk_abandon`), `src/server/raft_host.c` (`HOST_APPLY_WAIT_CAP_US`)
- Reproducer: `scripts/evidence/pk/run.py pending`: three apply stalls left 24 segments (2,949,120 B) pending through 200 s idle; a leader move cancelled all 24 in one pass.
- Invariant: A pending pack record that no running segment owns is cancelled while its leader keeps its term.
- Owed: Merge of the fix (the sweep cancels own pending records and stops at a failed cancel). A lost cancel after a short write was only read from code.

### C: Pack compaction copies sources in part, so dead bytes rise before they fall

Blocks alpha: no. It converges to no holed segment and loses nothing; the cost is temporary space and read work.

- Cause: A pass read all 64 candidates and filled one output from whatever fitted, stopping inside a source; a partly copied source frees nothing and its copied records add to dead and total bytes.
- Owners: `src/server/packer.c` (`pk_compact`)
- Reproducer: `scripts/evidence/pk/run.py holes` (48,000 files, every eighth unlinked): dead bytes rise 34% above their starting value before falling, about 42,700 source reads per group.
- Invariant: With no file open, compaction never raises a group's dead bytes and frees every source it reads.
- Owed: Merge of the fix (whole sources only). It leaves about 20% more segments for the same bytes; accept or size a merge step for part-full outputs.
