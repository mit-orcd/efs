# K209: recovery goes past a shard that refused its `RESOLVE` (Nov 30)

Row: [K209](../k/K209.md), from its Owed list; the cause page is [K209](k209-stuck-publication-20261130.md).
Release gate: NOTRUN (the lead gates the landing). **Verdict: PASS for the change's tests; the stalled-shrink shape is
not changed by it, and the trace below says what a refused shrink meets.**

## In POSIX terms

A decided publication is finished shard by shard (`RESOLVE`): that is what moves the staged chunk records of an
`fsync()` into the file, or drops them. Every driver that does this later (finisher, recovery scan, decision sweep,
a shrink's own pin finish) stopped at the first shard that did not answer OK. A shard that refuses for good (`STALE`,
seen mounted: `resolve sh=3019 dec=1 rc=-14`) therefore kept the shards behind it unfinished on disk for as long as
the decision lived.

## Change (`60a6bc6d5`, `src/server/raft_host.c`)

| A shard's `RESOLVE` answers | Recovery scan, sweep, shrink | Finisher |
|---|---|---|
| refused by the shard's apply (our own apply's verdict, or `STALE`) | next shard | next shard; `BUSY` is still retried in place |
| no answer: not leader, apply wait ended, forward failed, forwarded `BUSY` | that group's other shards left to a later pass; the other group still sent | `BUSY` / `NOT_PRIMARY`: retried in place as before; other codes: group left |
| any of the above | decision not retired; the first failure is returned | decision not retired |

**Narrower than "pass over every refusal":** the reply of a forwarded command carries one code, and the leader folds
its own admission refusal and apply-wait expiry into the same `BUSY` its apply can give. Only `STALE` is given by apply
and by no layer before it, so a forwarded refusal of any other kind skips its group, as no answer does. Telling them
apart needs the submit reply to say so (not built).

**What that leaves:** when the refusing shard sits in a group this member does not lead and its apply answers `BUSY`,
the later shards of that group still wait for the next pass, as before this change (the finisher retries that shard in
place, as before).

**The first [K148](../k/K148.md) gap is not in this class.** There, by the one run read (K125 group, run 4), a `REPORT`
was refused `BUSY` at the publication's apply wait while a killed member's decided transaction had not been driven at
all: the only recovery line is the 5 s scan's, `age=5.1s -> COMMIT (resolved)`, with no refused `RESOLVE`. By reading,
that wait never calls the early recovery; this change alters neither who drives a transaction nor when.

## Worst pass against the caller's budget

One `RESOLVE` without an answer costs at most the member's own apply wait (400 ms, renewed while it applies, 2 s cap)
where this member leads, or the forward's transport bound (30 s, plus a 400 ms routing window) where it does not.

| | Before | After |
|---|---|---|
| unanswered waits in one drive | 1 (it stopped there) | at most 2, one per group |
| answered rounds behind a failed shard | 0 | at most the remaining participants (`EFS_TXN_MAX_PART` 144) |
| a shrink's pin finish (up to 4 decisions, 8 s budget), unanswered waits, local 2 s cap | 4 (8 s) | 8 (16 s), only with both groups silent |
| a `REPORT`'s early recovery (up to 32 records, 3 s per leader change) | 1 per record | at most 2 per record |

A drive that today meets a silent shard first pays one wait in either version when the other group answers; what is new
is the answered rounds. The finisher's per-item end (10 s) is unchanged, but behind a refused shard it now sends later
shards, and a `BUSY` one can hold its single thread to that end while queued transactions wait.

## Tests

fcstor011 (24 cores, kernel 5.14.0-687.39.1.el9_8, `/tmp` on local md RAID, load 0.37 before the series), Nov 30.
Trees built from `efs-base-6ede10a1e.tar.gz` plus `git diff --binary 6ede10a1e <commit> -- . ':!graphify-out'`, private
copy of the shared libfuse, `make -j20 all tests/faults/efsd libefs.a`, 10 warnings each. Before = `989d60c13` (devel's
product code), after = `60a6bc6d5`. Binaries, sha256 prefixes (`tests/faults/efsd`, `efs-fuse`): before
`316aef161844f544`, `7d18c099ddc123bf`; after `e06ff8a8c5cf5033`, `7d8eeab389a5257b`.

| Run (after tree) | Result |
|---|---|
| new cases against the old code (Mac) | both harnesses fail: the later shard is not sent |
| `make -j16 test` | exit 0 in 468 s (RDMA, valgrind and cluster scripts NOTRUN) |
| ThreadSanitizer: `apply_ring`; the finisher and sweep harnesses | PASS |
| ThreadSanitizer: `test_unlink_verdict.py` | PASS with `-Wno-tsan`; without it gcc refuses `atomic_thread_fence` under `-Werror` |
| ASan + UBSan: the finisher, sweep and unlink harnesses | PASS |
| ASan: `apply_ring` | NOTRUN (not on the ASan list; its harness adds its own TSan build) |
| `test_txn_stack_frames.py`, `test_submit_unknown_tag.py` | PASS |
| 43 publication, shrink and recovery `test-long` commands, one at a time in a user and network namespace, TCP | 43 of 43 |

Commands: `make -j16 test`; `EFS_SAN_ONLY=apply_ring bash tests/sanitizer_check.sh tsan`;
`CC="gcc -g -fsanitize=address,undefined -fno-sanitize-recover=all" python3 tests/<harness>` and
`CC="gcc -g -fsanitize=thread -Wno-tsan" ...`; the 43 are the `test-long` lines of the `Makefile` matching `k38_`,
`k43_`, `k121`, `k148`, `k152`, `k189`, `k193`, `k204`, `k209`, `truncat`, `pub_`, `recover`, `report`, `txn` and their
neighbours (names without `bench_published`).

NOTRUN: a mounted case in which one shard refuses (unit cases only), mutants, RDMA, 6 or more members, separate hosts,
a host run of the head after devel `d6f4aee8e` was merged (it changes `src` only in `plock_init.c`).

## Shrink series, before and after

Rule, written before the first run: `scripts/evidence/k204/ab_ebusy.sh` with a = `989d60c13` and b = this change,
24 pairs of `K208_GAP_S=0.3`, 150 s, 16 files (the K209 stress and the K171 session's reproducer are this one
script). Two shapes, a against b, Fisher exact two-sided p < 0.05: runs with at least one `ftruncate()` -1 `EBUSY`;
runs where shrinks all but stop (fewer than 100 return 0; runs without `EBUSY` have about 300 or more). Also counted:
failed recovery drives per tree.

Run Nov 30 14:50 to 15:57 UTC, 48 of 48 runs exit 0, `R=<dir> python3 scripts/evidence/k204/ab_ebusy_sum.py`.

| 24 runs of 150 s | before | after | p |
|---|---|---|---|
| runs with >= 1 `ftruncate()` `EBUSY` | 9 | 6 | 0.53 |
| `EBUSY` calls | 104 | 63 | |
| runs with fewer than 100 shrinks | 9 | 7 | 0.76 |
| shrinks that returned 0 | 5,719 | 6,338 | |
| runs with `fsync()` -1 `EIO` (calls) | 2 (2) | 2 (2) | |
| `fsync()` returning 0 | 208,046 | 210,069 | |
| failed `RESOLVE` lines, recovery scan / finisher | 0 / 0 | 0 / 0 | |
| sweeper takes (one decision taken twice by a member) | 800 (0) | 500 (0) | |
| stranded runs | 0 | 0 | |

**Neither shape differs.** No run of either tree logged a failed `RESOLVE` from the scan or the finisher and no
decision was swept twice, so the paths this change alters were not the ones at work. Not covered by these counts: a
shrink's own pin finish, which logs nothing with debug logging off (the traced runs below log it). One run after the
change ends with 41 shrinks and no failed call; what slowed it was not examined.


## What a refused shrink meets (traced runs)

`scripts/evidence/k204/trunc_hooks.py TREE` (evidence only, never merged) on the after tree, `make tests/faults/efsd`,
the same stress two at a time until a pair stalls, then `scripts/evidence/k204/trunc_calls.py <run>/k208s`. Two sets on
fcstor011, 16:00 to 16:15 UTC (`tests/faults/efsd` `4b42fd05d7790ff0`, then `8784ba02ced057c8`, which also logs the
caller's tuple beside the member's before and after the pin finish): 3 of 6 runs stalled, with 12, 11 and 11
`ftruncate()` -1 `EBUSY`.

**In POSIX terms:** mount B's `ftruncate()` of a file mount A keeps writing returns -1 `EBUSY` after about 8 s and the
file keeps its size. No member holds anything the call waits for. Each request the mount sends is answered "your view
of the file is out of date" (`STALE`), the mount looks again and resends, until its 8 s deadline.

| In the stalled runs | Measured |
|---|---|
| calls with no request answered OK | 34; their requests ended at the precondition with `STALE` 385 times, `BUSY` (caller gone) once |
| attempts inside one request | one: none of these calls shows a retried attempt |
| refused requests, third stalled run | 231; median 0.71 s, p90 0.88 s; 156 finished 4 publication marks first |
| accepted requests, same run | 32; median 0.034 s; 26 found no mark |
| the caller's tuple, refused requests of the third run | matched the member's state before the pin finish and not after it: **220 of 232** refusal lines (one more than the 231 requests answered `STALE`); already moved: 12; size unchanged in all |
| marks the pin finish met in a failed call | 40 to 48, nearly all decided `COMMIT`; every drive in the three runs (2,375) ended OK |
| mark age at that point, one run (member 1) | median 0.6 s in the first 30 s, 2.2 s afterwards, up to 12.9 s |

So the request reads the file's state, spends about 0.7 s finishing up to four decided publications that still hold a
mark (each drive is one `RESOLVE` after another, then `TXN_RETIRE`), and only then compares the caller's tuple, whose
revision has moved by then. The next request finds four more marks and does the same. The step is `host_pins_finish`,
added for [K204](../k/K204.md) in `d2d9a1c50` (Nov 29); every tree measured on this page and in the
[A/B](k204-shrink-ebusy-ab-20261130.md) has it.

The time spent is enough by itself to explain the refusals: mount A makes about 3.6 `fsync()` a second on each file
(8,705 over 16 files in 150 s, if spread evenly), so a 0.7 s window rarely passes without one. In the third stalled run
the revision moved over the pin finish by 8.1 on average with one mark driven and 21.3 with four, but more marks also
take longer, so this does not say which publications moved it.

Not determined: whether the revision is moved by the publications the request itself finishes or by mount A's new ones;
why a decided publication keeps its mark for seconds; whether the shape occurs without the pin finish (NOTRUN).

## Evidence

fcstor011 `~/efs-artifacts/k209-recovery-20261130/`: the series logs, the gate's logs, the traced runs' member logs;
`SHA256SUMS` sha256 `9dfd84d6899bc0dd28bf178d4acaeaf8d54afbf55b72648f4679a7ab858cb455`. Runtime stores and build trees were not kept: the commits and the method rebuild them.
