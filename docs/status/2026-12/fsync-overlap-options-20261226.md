# A shorter `fsync()` of a new small file: what may overlap (Dec 26)

**Design analysis from the code and [the measured split](fsync-split-20261225.md). No code, no run: every saving
below is NOTRUN.** Line numbers are at `20cc10897e`. No proposal to build is made here. blocks alpha: no.

Separate hosts, one writer, ms: rights view 1.54, ticket 0.67, chunk map 0.13, fragments 0.47, REPORT 0.50,
`DATA_COMMIT` 1.21, total 4.64. Today the last three run one after the other: 2.18 ms.

## A. REPORT and `DATA_COMMIT` at the same time

**Saving: at most 0.50 ms (11 %)**, the whole REPORT. A ceiling: REPORT's Raft log syncs and the fragment barriers
would then meet on the same drives, which may lengthen either.

**Shape.** Only the COMMIT requests and the wait for them overlap REPORT. The pass that judges the answers
(`data_commit.c:640`-`830`) still runs **after REPORT's verdict**, because it needs the publication in three places:
a fragment of a restarted member is DATA_PROVEd only when published, else counted lost (`:658`); the degraded mark
answers NOT_FOUND before publication (`:757`-`759`); and then, or with fewer than two durable fragments, the pass closes
the PUT ticket (`stripe_close_for_absence`, `:766`, `:799`), which would refuse the REPORT still in flight.

**Lines.** Start after the fragments are stored and noted (`write.c:6474`), in `efs_fuse/append.c:236`-`239` before
`efs_client_report_dirty_ino`, only for `fsync()`/`O_SYNC` (not `close()`); join and judge at
`efs_fuse/write.c:1085`-`1099`, with the sends inside K171's wait scope (`:1093`-`1096`), which today begins after
the flush; split `stripe_prove` into send and judge in `data_commit.c`. `efs_fuse/*` is a
stop-and-say area.

**After a power cut of all three members**, `fsync()` not returned, the client's machine still up. A new file's "old
bytes" are none (size 0). A GET serves only a fragment whose record names that object and whose payload matches its
digest (`store.c:3055`-`3093`), so `read()` never returns a mix.

| on disk | `read()` | what reclaims the fragments | existing test |
| --- | --- | --- | --- |
| neither REPORT nor `DATA_COMMIT` | old bytes | the ADMITTED ticket: a live client sends REPORT again (then the next row) or settles it; a dead one's is drained at session revoke (D31), then the orphan collector | dead client: `test_put_drain.py`; after a power cut: **none** |
| REPORT, no `DATA_COMMIT` (today's order): **the row where a published version can lose its fragments** | new bytes if two of three fragments verify, else `EIO`; never old | published, not garbage: recovery drops torn or missing ones and marks them for rebuild | one member: `test_k36_recovery.py`; all three: **none** |
| **`DATA_COMMIT`, no REPORT** | old bytes | as row one | **none** |
| both | new bytes | not garbage | one member at a time: `test_k36_recovery.py`; all three: **none** |

The third row is the state today's order cannot produce by request: there is no `DATA_COMMIT` before REPORT. The same
disk does occur, since a barrier also runs unasked (200 ms, 256 MiB). If the client then sends REPORT again, the barrier
history (K110) counts those fragments durable and `fsync()` may return 0, which is true. In row one, a REPORT sent again
publishes a name whose fragments may be gone: `DATA_PROVE` answers absent and `fsync()` returns `EIO`.

**One succeeds, the other fails** (no power cut):

| case | `fsync()` | `read()` after | fragments | a later `fsync()` | existing test |
| --- | --- | --- | --- | --- | --- |
| REPORT unanswered or no quorum, COMMIT done | `EIO` | this mount: its kept bytes; others: old | kept, durable | sends REPORT again; 0 only once published and proven | **none** with the COMMIT already done |
| REPORT refused for good (D86), COMMIT done | `EIO`, bytes discarded | stored (old) bytes | ticket rejected, orphan collector | **0** (D86: as Linux; nothing is stored) | `test_k152_double_stale.py`, without the COMMIT |
| REPORT out of quota (K285), COMMIT done | `ENOSPC` | this mount: its kept bytes | kept | the same error while refused | **none** with the COMMIT done |
| REPORT done, COMMIT failed (today's state) | `EIO`, or 0 with one member marked | new bytes | published | proves again; `EIO` while a stripe has fewer than two durable | `test_k35_fsync_degraded.py`, `test_data_commit.c` |

So one case answers a later `fsync()` with 0 for data that was not stored: the D86 discard. It is today's behaviour,
decided by the user, and A does not change it; "no later success for that data" would need D86 changed. The rule A must
keep: after a failed REPORT the judge records "durable" verdicts only and marks, closes and retires nothing.

A STALE REPORT replayed with a new PUT makes fragments newer than the COMMIT's target (`data_commit.c:651`), so a
second COMMIT is needed: no saving, one barrier wasted.

**Member down:** the two-of-three mark is still written after REPORT; `commit_group_wait`'s rule (no proof while a
COMMIT can still succeed) stays. **Rules:** none changes. D42 F22 (K35) requires both before the return and orders
neither; K110 is untouched. D83 concerns rights at create and is not involved in A to D.

## B. The fragment PUT carries "make durable"

**Saving: at most 0.18 ms**: the client's 1.21 less the slowest member's 1.03, that is one request round trip and the
thread starts. The member's time stays, since the same `syncfs` and record `fdatasync` run before the PUT is answered. It does not add to A: fragments, barrier,
REPORT in series is about 0.47 + 1.0 + 0.5, against 0.47 + 1.21 with A.

**Lines.** PUT upload header and reply (`protocol.h`), client put stage `write.c:6433`-`6475` (a stop-and-say file),
`efs_client_stripe_note`, `handler.c:619`-`640`, `store.c` `server_put_sync_commit`. A wire change (no
compatibility is owed). The flag can be set only when the flush is run for `fsync()`/`O_SYNC`; fragments sent
earlier by write-back still need `DATA_COMMIT`.

**Crash states:** before the barrier, as today's PUT; after it and before REPORT, durable unnamed fragments,
collected (a state the unasked barriers produce today); after REPORT, named **and** durable, so today's "named, maybe only in page cache" state goes away.
**Member down:** the PUT fails as today. A member that stores but cannot sync must answer "stored, not durable", so
that the client keeps the fragment pending and the mark is still written after REPORT. A slow barrier now delays
REPORT, so also the moment other mounts see the data. **Rules:** D42 (K35) and K110 hold; no numbered decision found
requires a separate COMMIT. It does turn back part of the unstable-PUT/COMMIT design (`735b82562`, which removed the
A/B selectors; [K11](../2026-10/k11-put-barrier-case-20261031.md)): a PUT is today acknowledged before any barrier.

## C. The member's two syncs in series

**No.** The record is the only thing that says after a crash how far the barriers got, and it can be written only
after `syncfs` has returned, so anything carrying that fact needs its own write and flush there. What reads it:
the clean flag (verifier reuse `store.c:1835`, the K36 fence), the last barrier position that K110 reports to
clients (`:2060`, D49), and its time, which decides what a recovery drop voids (`:2067`, `:2537`). Its `fdatasync`
also forces the device cache flush for `O_DIRECT` overwrites that changed no metadata (`:1676`-`1684`).

## D. `syncfs` of the whole drive beside other writers

**Measured since** ([results](fsync-split-20261225.md#many-writers-results)): beside a large EFS writer `syncfs` stayed
at about 0.6 ms; beside an unthrottled buffered writer on each member it took 174 to 230 ms, `DATA_COMMIT` 1.1 s, and
`fsync()` p99 36 s. Before that run, figures on devel were incidental, from other cells:

| `syncfs`, ms each | beside | source |
| --- | --- | --- |
| 2.4 / 9.0 / 44.4 | nothing / 64 KiB file loops / 1 MiB block loops (not EFS writers) | [gate-budget](../2026-11/gate-budget-20261129.md) |
| 11.6 | a shared disk under a GC round | [K133](../2026-11/k133-store-growth-20261113.md) |
| up to 5,954 and a 9,355 epoch | private clusters sharing one filesystem, unrelated dirty work; an `fsync()` took 14.1 s | [task-h](../2026-10/task-h-publication-repair-20261026.md) |

Root-wide `syncfs` was once replaced by per-file barriers (F25) and reverted in wave 38, the symptom not reproduced on
devel ([note](../2026-10/h-k38-publication-20261029.md)).

The checklist's P3-K ([open](../alpha-1.0-2plus1-checklist.md)) predicts the same for tails. EFS fragment data is
`O_DIRECT`, so a large EFS writer adds few dirty pages (KV segments, logs, index); a buffered non-EFS writer adds many.

**The cell, as planned** (run: the large writer's client was node9900). The set-up of `scripts/evidence/client-roundtrips/fsync-sep.sh` (on the development branch)
(fcstor006; members fcstor008, 009, 011), diagnostic build, `calls.py createsync` 3,000 files, three rounds per arm:
(0) alone; (1) beside one EFS writer, 1 MiB `pwrite` over a 4 GiB file, from a second client host (node9900; fcstor005 was held), no `fsync()`, so its barriers come from the 200 ms and 256 MiB bounds; (2) beside one
buffered writer on each member, cycling a 4 GiB file in that member's run directory. Record per member `syncfs` and
record time per barrier, request time, barriers per request (`COMMIT-SPLIT`), `Dirty` in `/proc/meminfo` each second
and `efs-mgmt sync-stats`; and `fsync()` p50 and p99. Barriers then also run for the large writer, so waiting for a
running barrier is the term to watch.

## Order

1. **A**: the largest saving (0.50), no rule change, no format or wire change.
2. **D**: measured; large only when something outside EFS leaves dirty data on the store's drive.
3. **B**: 0.2 ms for a wire change and a slower publication; nothing on top of A.
4. **C**: nothing to do.

All of this is smaller than the rights view (1.54) and the ticket (0.67) ahead of it.
