# K194: an applied O_APPEND stayed half-finished for other clients (Nov 28 2026)

Verdict: **PASS on nuc (loopback TCP) for the eight two-client cases: devel `b3efcf2b8` fails six of them, the fix
passes all eight. NOTRUN: full gate, gcc 11, TSan, ASan, RDMA, across hosts.** Row [K194](../k/K194.md), related
[K188](../k/K188.md). Branch `claude/k194-append-completion`; product commits `85e011c2f`, `3e5dd5d27`, `0d4c90ab4`,
`d00d34541`, `0ba991d7e`; devel `3fb2b260d` merged in. Wire change: protocol 7, so mixed builds refuse each other.

## What an application sees on devel

Healthy cluster, two clients, one file opened with `O_APPEND`. Client A's `write()` and `fsync()` succeed; inside the
client the flush was answered "stale" (another change got in first) although A's record was stored. A writes nothing
more. Then, while any client holds the file open:

| Client B | devel `b3efcf2b8` | fix | A local file system |
|----------|-------------------|-----|---------------------|
| `stat()` after A's `fsync()` | old size (0) | 131072 | new size |
| `write()` with `O_APPEND` | `EIO` after 25.9 s | 4096 after under 0.02 s | returns at once |
| `truncate()` | `EBUSY` after 8.0 s | 0 within 0.01 s | returns at once |

A's data was stored throughout.

Two more cases of the same unfinished or wrongly finished append:

- **A file lengthens again after `truncate()`** (case `relen`). B `pwrite()`s inside A's applied append and `fsync()`s,
  then `truncate(0)`; A `pwrite()`s 4 KiB at 0 and `fsync()`s. devel: `stat()` reports 131072 and `read()` returns
  126976 zero bytes past A's 4 KiB; that length is stored. A local file system and the fix: 4096.
- **A length covers an append not yet published** (case `lost`). A appends 131072 and 4096 bytes and calls `fsync()`;
  that flush is held in a member, so A's data is stored and not published. B `pwrite()`s inside the second append and
  `fsync()`s. devel: a third client's `stat()` reports 135168 at once. Fix: 0 until A's flush runs. A local file system
  would report 135168 with the bytes of both writers there, so the fix differs from it too: B's `fsync()` returns 0
  but its bytes inside A's open range raise no other client's size before A publishes.

## What stays unlike a local file system

**A later write is replaced by an earlier one** (not changed here; devel does the same; a row is to be opened, not
blocking). A `write()`s (`O_APPEND`) 4096 bytes at offset 131072. B then `pwrite()`s the same range and `fsync()`s,
which returns 0. A then `fsync()`s, which returns 0. `read()` of the range, from any client, returns A's bytes. A local
file system returns B's: B's call came after A's `write()` had returned. Bytes B was told are durable are replaced. Seen
in case `lost`, which records this result in one marked assertion so that a change of it is noticed; it does not require
it.

**A client that dies holding an append** (ruled acceptable for this merge, Nov 28; case `lost-killed`, A's client
killed with its flush held):

| Another client, before the dead session is fenced | devel `b3efcf2b8` | fix |
|----------------------------------------------------|-------------------|-----|
| `write()` with `O_APPEND` | 4096 after 0.02 s | `EIO` after 26.1 s |
| bytes it wrote and `fsync()`ed inside the dead client's range | visible at once (size 135168) | not readable: size 0 |

Nothing ends a dead client's session by itself: an operator fences it (`efs-mgmt raft-session ... fence`, K129). After
the fence the fix shows size 135168, the dead client's unpublished range reads zeros and the other client's bytes are
there; a flush of the dead client that runs later changes nothing. This is new against devel, where the other client's
flush completed the dead client's reservations at once, which is the hole this change removes. Whether a dead client's
session should end by itself was put to the user; nothing is built for it. Unchanged on every build: a `pwrite()` past
the end of an open append's range, then `fsync()`, answers `EIO` while that append is open.

## Cause

The server completes an append reservation from a flush answered OK, from the close step, or from a fence. A flush
answered STALE completed nothing, and the client sends nothing more for records it was told are applied. The
completion pass for several reservations (catch-up) completed every writer's rows up to the flushing client's size.

## Fix

- A STALE flush runs the completion pass for each of its files whose records in the request are all published. If that
  pass fails, the answer is BUSY, so the identical resend runs it again
  ([failure route](../../how-it-works/failure-routes.md#raft-host-report-resolve)). Every file of a request is
  resolved, not the first 32.
- Catch-up completes only the requester's reservations. Its command always names the writer; the form without one is
  refused. For a requester that holds no open reservation of the file, no catch-up is proposed: it would change nothing
  and could still answer BUSY. The ownership read follows the leader's read proof and skips only on a definite "none".
- The client's owed end (K188) travels beside the written size with the content epoch of the grant; the server counts it
  only for a file still at that epoch, so an end from before a `truncate()` changes no length. The append reply carries
  the epoch. The client's mirror of the 32-file limit, its drop on OK and the floor under its cached size are removed.

Not changed: B still polls (400 attempts, about 26 s, then `EIO`) when A is alive but does not publish. A requester
that does hold an open reservation still gets BUSY if another reservation is added between the host's count and the
catch-up's apply.

**Remaining:** a client that stops between the apply and the completion (or gives up while the answer stays BUSY)
leaves the append open until no client holds the file open, or until its session is fenced. While the completion keeps
failing, A's `fsync()` returns `EIO` after 30 s although its data is stored, and others see the old size.

**A gap, by reading only, not reproduced.** In a STALE round the host reads the PUT ticket of each record
(`host_report_file_held`) and only afterwards takes the leader's read proof and reads the inode row, its content epoch
and the open count (`host_resolve_caught_up`). Apply re-checks that the reservation is the session's, that it ends at
or below the claim, and the file's generation and content epoch; it does not re-check that the records were published.
The written end in the claim carries no epoch (only the owed end does). So if, between those two reads, the open append
were completed by another request, the file truncated and the same session granted a new append below the old written
end, the completion would name the new epoch and could complete that unpublished range. A clean round on devel has the
same window between its publications and the completion's read of the row.

## Evidence

nuc: 8 cores, kernel 6.12.0-211.67.1.el10_2, gcc 14.3.1, three members and the mounts on loopback TCP, store and
`TMPDIR` on the home disk unless said, ports pinned to 18900-18999. The STALE answer is forced with the test fault
`EFS_FAULT_REPORT_STALE_FILE`, the held flush with `EFS_FAULT_HOLD_REQUEST_FILE`; how often real load produces either
state was not measured.

```bash
make -j8 efs-fuse efs-mgmt efsd tests/faults/efsd
```

```bash
python3 tests/test_k188_held_append.py
```

By name only: `held-kept`, `lost-parked`, `lost-killed`, `entries` (arguments of the same script).

**Final runs** (tree `2dae8b6fa`, product sources of `0ba991d7e`):

| Check | Result |
|-------|--------|
| eight cases | PASS; `held`: A's `fsync()` waited while the completion failed and returned 0 once it could succeed |
| `test_append_transaction`, `test_append_cleanup`, `test_meta_apply`, `test_txn`, `test_declaration_gate` | PASS (RDMA frame path NOTRUN) |
| unit: `test_k188_written_end`, `test_k194_report_resolve`, `test_append_catchup_host` | PASS |
| 197 fast Python tests that read `raft_host.c` or `append.c` | PASS |
| live: the 14 commands below | PASS, 14 of 14 |
| live: REPORT step-down, K122 late report (all five variants) | PASS |

```bash
for t in k110_barrier_history k129_idle_appender k129_dead_appender k137_shared_append k137_foreign_hold k142_ordered_wait; do python3 tests/test_$t.py; done
```

```bash
python3 tests/test_k114_false_cut.py append
for t in k188_flush_after_truncate k42_reap_owed append_sequence; do python3 tests/test_$t.py; done
for v in report reportrewrite; do K106_EXPECT_VERDICTS=2 python3 tests/test_k106_inflight_live.py $v; done
for t in k38_protection_now k38_shared_chunk_pressure report_stepdown; do python3 tests/test_$t.py; done
for v in "" delta two-delta control two; do python3 tests/test_k122_late_report.py $v; done
```

**Comparisons**, on a build of `0ba991d7e` unless the row names another. "Before `0ba991d7e`" means trees `d00d34541`
and `7d5b30cc5`, the second with devel `e4553e67b`:

| Check | Result |
|-------|--------|
| `lost` on devel `b3efcf2b8` | FAIL: size 135168 while A's append was unpublished |
| `lost-parked`: the held flush is not released | A's `fsync()` `EIO` after 30.00 s, others saw size 0: no resend publishes behind the hold |
| `lost-killed`, devel and fix | the table above |
| devel `b3efcf2b8`, the other seven cases (before `0ba991d7e`) | `rewrite`, `cut` PASS; `open`, `closed`, `stale-cut`, `relen`, `held` FAIL (`held`: A's `fsync()` returned 0, no completion tried, B saw size 0) |
| `held-kept`, completion fails for good (before `0ba991d7e`) | A's `fsync()` `EIO` after 30.00 s, B saw size 0 |
| `python3 tests/test_k194_report_resolve.py` mutants | ten of ten killed |
| `python3 scripts/evidence/k188/owed_mutants.py` (client owed-end rules, before `0ba991d7e`) | 12 of 12 killed |

**Test time under load** (five runs alone; five beside `scripts/evidence/k188/disk_load.sh`):

| Command (`test_k188_held_append.py ...`) | alone | loaded | row |
|------------------------------------------|-------|--------|-----|
| `rewrite` | 4.5 to 6.8 s | 9.4 to 12.3 s | 15 s, devel's, unchanged |
| `cut` | 5.3 to 6.2 s | 10.3 to 12.0 s | 15 s, devel's, unchanged |
| `open closed stale-cut lost relen held` | 5.3 to 7.1 s | 16.3 to 27.6 s | 35 s, new |
| devel build and devel's test, `rewrite` / `cut`, same hour | not run | 7.7 to 15.1 / 12.8 to 14.6 s | the 15 s rows have little room on devel too |

`rewrite` and `cut` keep their commands and rows; their steps changed with the fix (devel's version of the test
reports `SETUP` on the fix, because a STALE flush now completes the append, so the fault is told to skip that step).

**Raft entries.** The skipped catch-up saves one entry per flush by a client that holds no open append of a file on
which another client holds one. `entries` (A killed holding an append, B `pwrite()` + `fsync()` 20 times, commit index
of both groups, about 5 entries of it in the background), three alternated runs: before (`1065c2a0d`) 81, 82, 81
(4.05 to 4.10 per `fsync()`); after 63, 61, 61 (3.05 to 3.15). Several appenders on one file
(`scripts/evidence/task-gh/k137_shared.py --mounts 3 --threads 4 --files 1 --seconds 6`, four alternated runs): 8.7 to
8.8 entries per record before and after, 236 to 238 records, no failed call. No saving there: a second client's append
waits while another's is open, so an appender's flush normally owns the open reservation.

**Appends per second** (`scripts/evidence/k188/append_rate.py --appenders N --seconds S`, four alternated runs per
tree; rule: slower beyond noise when a median is lower by more than the larger max-to-min spread):

| appenders, store, run length | tree | devel median (runs) | fix median (runs) | verdict |
|------------------------------|------|---------------------|-------------------|---------|
| 16, disk, 10 s | `0ba991d7e` | 127.5 (125, 131, 130, 125) | 128.5 (129, 136, 128, 128) | not slower |
| 16, tmpfs, 6 s | `0ba991d7e` | 471.5 (490, 456, 487, 442) | 437.5 (515, 422, 452, 423) | not slower by the rule (7 % lower, the fix's own spread 93) |
| 1, disk, 10 s | before `d00d34541` | 35 (35, 35, 35, 33) | 34 (35, 34, 34, 34) | not slower |
| 1, tmpfs, 6 s | before `d00d34541` | 123 (112, 123, 123, 134) | 123.5 (118, 124, 134, 123) | not slower |

Four runs do not exclude a cost of a few percent. The added work: one local inode-row read per append reservation; in a
STALE flush one ticket read per record of a file with an open append; before a catch-up one local scan of the file's
reservations.

Binaries (sha256 prefixes), final runs: `efsd` `6951b24c`, `efs-fuse` `b5e7c5cc`, `efs-mgmt` `521a3f0f`, fault `efsd`
`1ed8a194`. Comparisons, entry counts and rates on `0ba991d7e`: `efsd` `4383e618`, `efs-fuse` `286566fe`, fault `efsd`
`197f2253`; before (`1065c2a0d`) `92f5564c`, `95888a67`, `7f234d03`; devel `b3efcf2b8` `44d404e2`, `004042fa`,
`b6b31cd7`. Raw logs and full hashes: `/Users/mike/efs-artifacts/k194-append-completion-20261128/` (`SHA256SUMS`, its
own sha256 `2df0c99d6ca9caea`). On a shared host pin the ports first (`ports_patch.py` with the captures). Remove the run
tree afterwards.
