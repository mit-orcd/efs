# K369: the memtable flush on its own thread, before and after

- Purpose: acceptance figures for [K369](../k/K369.md). Verdict: apply-thread syscalls, longest apply and pin,
  create rate, bytes per create and reopen **PASS**; point-read p99 at 4 MiB is 1.2-1.7 µs (2-3%) above devel at a
  fixed create rate, outside the run-to-run spread, **accepted by fable** as the cost of one more source on the read
  path (speed follow-up in alpha 1.3). [Mounted create storm](#mounted-create-storm): no errno at natural rate;
  `EBUSY` and `EIO` reach a program when the cap holds for about a minute (forced), on both builds, not distinguishable
  at n=3. A forced run found a branch-only stack overflow in the prefix scan, **fixed**
  ([what it did](#a-daemon-crash-a-forced-run-found-branch-only-fixed)).
- Source: branch `claude/k369-flush-thread`. Devel baseline `a186797fea` plus the branch's bench files. After:
  `698b7d76d` (before a rebase; its `src/kv` and `src/bench` equal the branch's but for one README line) for the
  full-rate, bytes, 5,000/s and reopen arms; `6c43b19fb` for the trace, paced-read and 300 s arms.
- Host: fcstor011 (EPYC 7402P, 24 CPUs, 250 GB, el9 5.14.0-687.39.1, gcc 11.5.0, XFS on one NVMe, `/data1/08`).
- Fixture: `efs-kv-bench`, one process, no network; a 100M-row bulk-built store unless stated, memtable 4 MiB
  (default) or 64 MiB, L0 trigger 4, buffered writes, fsync on.
- Orders: random, load (ascending), interleaved=16, interleaved=256.

## Reproduce

In a `git archive` copy of each commit, with `TMPDIR` on the data disk; `RUN` must be on it too.

```bash
sh scripts/evidence/kv-scale/build.sh BIN
sh scripts/evidence/kv-scale/hold.sh BIN RUN                       # full rate, pins every 200,000, 3 repeats
MEMS=4M sh scripts/evidence/kv-scale/stall.sh BIN RUN              # 10M creates, bytes per create; run 3 times
sh scripts/evidence/kv-scale/applier.sh BIN RUN                    # applier thread's file syscalls, with pins
DEFAULT_ONLY=1 sh scripts/evidence/kv-scale/rate.sh BIN RUN        # 5,000/s, 10M at rest, kill and reopen
MEMS=4M ORDERS=random RATE=5000 sh scripts/evidence/kv-scale/hold.sh BIN RUN 100000000 4 1   # 3 times per build
MEMS=4M ORDERS=random SECS=300 sh scripts/evidence/kv-scale/hold.sh BIN RUN 100000000 4 1
sh scripts/evidence/kv-scale/reopen.sh BIN RUN                     # 64 MiB, reopen against WAL size
sh scripts/evidence/kv-scale/refuse.sh RUN DEVELBIN BIN            # each build refuses the other's store
```

ThreadSanitizer, in a fresh copy (the harnesses link `libefs.a`, so it is built with the sanitizer too; the flush
and wait cells ran on `951129486`, `wal_faults` on `6c43b19fb`, the others on `698b7d76d`):

```bash
export TSAN_OPTIONS='detect_deadlocks=0 halt_on_error=0 exitcode=66 die_after_fork=0'
make -j CC='gcc -fsanitize=thread' libefs.a tests/test_kv_lsm   # and the other C units named below
CC='gcc -fsanitize=thread' python3 tests/test_kv_flush_thread.py
```

The bound, kill-under-a-merge and export cases ran on `951129486`. Raw outputs, not kept in Git: fcstor011
`/data1/08/efs/kv/runs/` (`chain6.out` devel baseline, `chain7.out` after, `chain8.out` extra arms, `chain9.out`
reopen); they may be deleted once this merges.

Each script removes its store when it ends.

The mounted create storm (`scripts/evidence/k369/storm.py`, both builds and both arms by
`scripts/evidence/k369/storm.sh RUN HEAD DEVEL`; its header gives the layout; `scripts/evidence/k369/storm_summary.py` reduces a run).

## The apply thread's file calls

`applier.sh`, after: in all four orders, 6-8 snapshot pins each, the only file call of the applying thread is
`pwrite64` on `wal.<n>`: one per apply, plus one 20-byte header per WAL switch (random 62,444 = 62,432 + 12; load
94,302 = 94,294 + 8; interleaved=16 91,315 = 91,308 + 7; interleaved=256 75,402 = 75,395 + 7). The header goes into
the next file, which the flush thread created, reserved (`fallocate`) and directory-synced. An append never calls
`fallocate`. The reservation is 1.25 times the memtable setting (5 MiB at 4 MiB, 80 MiB at 64 MiB), and the unflushed
total reaches 55-104 MB, so while a flush waits many appends go past it: that `pwrite` extends the file and can still
block in the kernel. The bound on it is only the measured longest apply. Devel's same trace (no pins) also shows segment
and MANIFEST writes, `fsync`, `rename`, `ftruncate` and `fallocate`.

## Longest apply and pin (bar: 100 ms)

Worst of 3 repeats of 60 s at full create rate, 16 readers, one export running. Refused applies (`busy`): 0 in every
run, both builds. About one pin per 60 s run (an export takes ~56 s).

| Memtable, order | apply ms devel → after | pin ms | creates/s | largest unflushed MB |
|---|---|---|---|---|
| 4M random | 4667 → 7.7 | 52 → 0.4 | 7190 → 10640 | 3.9 → 54.6 |
| 4M load | 1493 → 7.6 | 61 → 0.3 | 12531 → 14825 | 4.0 → 45.8 |
| 4M i16 | 1478 → 8.3 | 106 → 0.3 | 14793 → 17083 | 36.7 → 55.0 |
| 4M i256 | 1399 → 7.8 | 119 → 1.4 | 12526 → 14943 | 32.7 → 54.1 |
| 64M random | 1236 → 4.7 | 259 → 1.4 | 9462 → 10823 | 63.8 → 72.3 |
| 64M load | 1214 → 46.1 | 152 → 1.2 | 14032 → 14802 | 63.5 → 79.2 |
| 64M i16 | 921 → 11.9 | 285 → 0.4 | 15789 → 16759 | 63.9 → 103.5 |
| 64M i256 | 1650 → 22.7 | 191 → 0.6 | 13761 → 14195 | 63.8 → 79.5 |

300 s, 4M random, full rate, after: 10,445 creates/s, apply 6.9 ms, pin 0.9 ms (5 pins), `busy` 0, unflushed up to
75.0 MB.

Locks (scratch timer build, one run each, devel → after at 4 / 64 MiB, random): longest apply-thread wait for the
store lock 59.6 / 7.4 → 4.0 / 3.2 ms; longest hold by anyone 530 / 348 → under 5 ms. The committed head has no
timers. Devel's MANIFEST write under the lock alone: mean 1.0-1.4 ms, max 61.7 ms (64M, about 800 files).

## Create rate and device bytes per create (4 MiB)

`stall.sh`, median of 3 runs of 10M creates, single thread.

| Order | creates/s devel → after | device bytes/create | create p99 µs | point-read p99 µs |
|---|---|---|---|---|
| random | 15572 → 22175 | 17248 → 11769 | 200 → 194 | 34.7 → 35.8 |
| load | 54680 → 60194 | 6560 → 6010 | 33.7 → 41.9 | 33.4 → 33.7 |
| i16 | 31865 → 36602 | 10678 → 9462 | 63.1 → 100.7 | 33.4 → 33.7 |
| i256 | 42124 → 47404 | 8272 → 7546 | 46.8 → 77.0 | 33.4 → 33.7 |

At rest (10M in load order, merges finished): 6658 → 6020 bytes. Create p99 rose while the rate rose; the row's bar
names rate, not create p99.

## Read p99 beside creates (4 MiB)

Fixed 5,000 creates/s, random, 16 readers, one export running, 3 runs each, µs:

| Op | devel median (min-max, spread) | after median (min-max, spread) | median difference | ranges overlap |
|---|---|---|---|---|
| lookup (hit) | 69.0 (69.0-69.0, 0) | 70.4 (70.4-75.4, 5.0) | +1.4 (2.0%) | no |
| getattr (hit) | 57.7 (57.7-58.2, 0.5) | 59.4 (58.8-63.7, 4.9) | +1.7 (2.9%) | no |
| miss | 59.4 (59.4-59.4, 0) | 60.6 (60.0-66.3, 6.3) | +1.2 (2.0%) | no |
| readdir (scan) | 6382 (6256-6446, 190) | 4735 (4735-4977, 242) | -1647 (-26%) | no |

The point-read difference, +1.2 to +1.7 µs, is outside devel's spread (at most 0.5 µs): a real, small cost, accepted.
It is smaller than the spread of
the runs after (4.9-6.3 µs, from one high first run); no run after was faster than any devel run. In the same
runs devel's longest apply was 133-144 ms and pin 26-38 ms; after, 6-12 ms and 0.3 ms.

Without exports, one run each at 5,000/s: lookup 50.2 → 48.7 (load), 89.4 → 73.2 (random); miss 40.3 → 39.1,
55.4 → 53.3; readdir 4330 → 4287, 5127 → 4596.

At full rate with exports (`hold.sh`, medians of 3, devel → after), where after also applies more creates:

| Memtable, order | lookup | getattr | readdir | miss |
|---|---|---|---|---|
| 4M random | **77.7 → 137.1** | **66.3 → 113.5** | **6256 → 7192** | **67.0 → 99.7** |
| 4M load | **74.0 → 78.5** | **61.8 → 65.6** | 6775 → 6012 | **65.6 → 69.7** |
| 4M i16 | **71.8 → 77.0** | **59.4 → 62.4** | 6775 → 6133 | **64.3 → 68.3** |
| 4M i256 | **78.5 → 83.3** | **67.0 → 71.1** | 6843 → 6382 | **68.3 → 70.4** |
| 64M random | **71.8 → 74.7** | **59.4 → 61.8** | 6195 → 6133 | **65.6 → 67.6** |
| 64M load | 75.4 → 75.4 | **60.6 → 61.2** | 6195 → 6072 | **67.0 → 67.6** |
| 64M i16 | **65.0 → 77.7** | **56.5 → 61.2** | **6133 → 6195** | **53.3 → 69.7** |
| 64M i256 | **69.7 → 74.7** | **58.8 → 62.4** | 6511 → 6382 | **57.1 → 67.0** |

Bold: worse. 4M random at full rate is the large one; after also carries up to 55 MB unflushed there against 3.9 MB.
The fixed-rate arm above is the like-for-like comparison.

## Reopen after `kill -9`

Median of 3 reopens; WAL record bytes left by the kill (`walbytes.py`, reserved space not counted).

| Order | devel | after |
|---|---|---|
| load | 6.37 MB, 0.236 s | 5.36 MB, 0.168 s |
| random | 2.44 MB, 0.228 s | 1.78 MB, 0.172 s |

Shorter in time. With 2-6 MB of log the fixed cost of opening dominates, so the per-MB bar is measured at 64 MiB
(`reopen.sh`, three kills per order at different times, median of 3 reopens):

| Order | devel: MB of WAL → s (ms/MB) | after: MB of WAL → s (ms/MB) |
|---|---|---|
| load | 58.4 → 5.2 (89), 82.8 → 10.4 (125), 83.1 → 11.5 (138) | 10.8 → 0.23 (21), 30.6 → 0.27 (9), 44.7 → 0.31 (7) |
| random | 16.8 → 2.2 (132), 38.3 → 9.5 (248), 63.6 → 24.3 (382) | 8.6 → 0.26 (30), 24.5 → 0.36 (15), 59.5 → 0.70 (12) |

**PASS.** Devel's replay time grows faster than the log; the branch carries the replay fix (`6abda4a66`), which is why
its time per MB is 10 to 30 times lower at similar sizes.

## Memory

- Bound under a held flush (`test_kv_flush_thread.py`, budget 4 MiB, 64 KiB rows): `apply_room` answers BUSY to new
  proposals at 3,156,108 bytes unflushed (3/4) and to applies at 4,205,644, one row past the budget; 100 further
  tries answer BUSY and the count does not move. The bound holds for a caller that asks `apply_room` first, as `efsd`
  does; the engine does not refuse a put, and a published memtable pinned by a view is outside it. The flush was held
  by the test's seam on segment finish, not by a daemon fault hook.
- `efsd` asks twice: before applying (refused at the budget) and before admitting a proposal (`apply_room(kv, 1)` in
  `raft_host.c`, refused at 3/4: 96 MiB, 100.7 MB, at 4 MiB). The bench asks only the first. At 4 MiB the largest
  total was 55 MB after 60 s and 75 MB after 300 s at full rate, not shown to level off; neither threshold was reached.
- Unflushed rows (live memtable plus the frozen one) are no longer held near the memtable setting: while a flush or
  the merge it waits for runs, they grow, up to the refusal bound `mem_budget` (128 MiB at 4 MiB, 256 MiB at 64 MiB
  on a host of this size; new entries refused at 3/4 of it). Seen at most 103.5 MB; no refusal. A merge that lasts
  long enough at full rate would reach the bound and applies would answer BUSY.
- A snapshot view holds the memtable it pinned only until that flush publishes it: [below](#view-pins).

## Who writes the memtable, and what bounds it

From the source; no run. `efs_kv_lsm_apply_room` has three callers: `efs_kv_import_step` (`kv_snap.c`, since `61bcb5210`),
`host_apply` (`raft_host.c` 4360, limit `mem_budget`) and `host_kv_pressure` (line 6876, 3/4 of it, for admission and
leadership). The engine's own put and batch path (`lsm_batch_committed`, `kv_lsm.c` 1209) never asks: it freezes if it
can and otherwise lets the memtable grow (`kv_maybe_flush_locked`, `kv_compact.c` 1006).

| Writer | Asks first | Bound | What bounding it would take |
|---|---|---|---|
| `host_apply`: every Raft entry, leader and follower (create, unlink, rename, txn steps, pack, publication, session, lock, mkfs, membership) | yes, once per entry | `mem_budget` plus one entry's writes. One apply scope may hold up to 64 MiB (`EFS_KV_APPLY_BYTES`, `kv.h` 22) | nothing; the overshoot is that cap |
| Snapshot import on a follower (`snap_import_poll` → `efs_kv_import_step`, `raft_host.c` 4769-4826, `kv_snap.c`) | yes, before each batch, since `61bcb5210`; before that **no** | `mem_budget` plus one batch (1,024 keys or 1 MiB). A refused step keeps its batch; the next leader retry asks again, which flushes or kicks the compactor | done. `tests/test_kv_flush_thread.py`: with the flush held at the budget, 100 steps answer BUSY and write nothing, and the import finishes after the release. It failed without the check |
| Import mark set and clear, applied-cursor rewind (`raft_host.c` 4658, 4674, 4822, 10152) | no | one small row each, at most a few per import | nothing needed |
| WAL replay at open (`replay_item`, `kv_lsm.c` 1523) | no | the log left on disk, which holds only rows written under the two bounds above (the log is dropped as flushes publish), so about `mem_budget` plus one entry; no freeze happens during replay | nothing more |
| Test hooks (`EFS_FAULT_*`, `raft_host.c` 3330, 21453) | no | one row, test builds only | nothing |

No other daemon path writes the store directly: the metadata writers in `src/meta` are reached from `host_apply`
(traced by following calls from the daemon's functions). The store's function tables are two, the engine
(`kv_lsm.c` 1503) and the in-memory store (`kv_mem.c` 297); `meta/txn.c` 627 wraps the engine inside an apply.

## View pins

A view pins every segment of its moment and, if rows are not yet in a segment, the frozen memtable
(`efs_kv_lsm_view_pin`). Since `f3f14de60` the flush thread gives every such view the new segments in the same locked
step that puts them in L0, so the view drops the memtable when the flush finishes and an export never reads one
(`kv_views_publish`). Ordinary reads take no pin. The daemon pins in two places:

| Pin | Lifetime | What ends it |
|---|---|---|
| Snapshot export for a lagging follower: the pump pins in `host_snap_open` (`raft_host.c` 4574), one per group (`snap_exporting`) | until the GC thread has written the whole group image (`host_snap_export_pass`, 13058-13084). It starts when that thread gets to it, after whatever maintenance pass is running; in the bench an export of a 100M-row store took about 56 s | the export returning, success or error; a lost race to publish it (4585); daemon stop (16130). **No time limit, and losing leadership does not end it** |
| Local image before a snapshot import (13217-13220, GC thread) | that one export | the export returning |

**Memory.** A pin adds no memtable bytes: until publication the frozen memtable is the store's own, counted by
`apply_room` against `mem_budget` (128 MiB per `efsd` at default settings, proposals refused at 96 MiB, the "100.7 MB
proposal cap"; the 4,194,304 budget in the bound test is that test's own). Before the swap a pinned memtable stayed
outside the budget until the export ended, up to 384 MiB with two groups exporting and the flush behind.
`tests/test_kv_flush_thread.py`: an export running and a second view waiting, the frozen memtable's bytes are freed
when its flush ends; the export equals one pinned after publication. It failed before the swap; clean under
ThreadSanitizer (fcstor011).

**What a pin keeps besides its memtable.** The segments of that moment stay alive, so once compaction has replaced
them their index, Bloom filter, cached blocks (up to 256 per segment, `KV_SEG_CACHE_SLOTS`) and files are extra, up
to one more copy of the store's segment memory per view (shared between views that hold the same segment). This grows
while the pin is held under heavy creates, it grows with the store rather than with the budget, and `apply_room`
does not count it. Not measured. For scale, the bench process is about 210 MB resident just after opening a
100M-row store.

**How long.** No time limit. An export of a 100M-row store took about 58 s in the bench (5 exports in 291 s), so of
the order of 40 minutes at 4B if it grows in proportion (not measured). The second group's view waits for the first
group's export, so it can be held for two exports.

**Against devel** (`c4ee97518`; `raft_host.c` and `kv_seg.c` are unchanged by K369, line numbers are devel's):

| What a snapshot export costs | devel | K369 | |
|---|---|---|---|
| Memtable rows held by the view | none: `host_snap_open` flushes on the pump thread first (`lsm_flush`, `kv_lsm.c` 1600-1645), the view is a list of segments (1998-2036) | none after the flush finishes (swap, `f3f14de60`) | same |
| Old segments kept after compaction replaces them | yes: the view pins every segment (2022-2032); a replaced one is freed only at its last reference (`kv_compact.c` 871-876, `kv_seg.c` 563-572) | the same | unchanged |
| No time limit on the pin | unpinned when the export returns (`raft_host.c` 13083-13084) or at daemon stop | the same | unchanged |
| The export opens its own copy of every segment | `kv_seg_open` per segment (`kv_lsm.c` 2540): a second set of indexes while it runs | the same | unchanged |

So the segment memory is an existing gap, to get its own line.

## When the proposal cap refuses

From the source; no run. The K342 rerun will measure it. At 3/4 of `mem_budget` (100.7 MB at 4 MiB) the leader's
`host_admit` answers BUSY to new proposals; transaction resolution, drops and session cleanup are exempt
(`raft_host.c` 6886-6900). The same test marks the member as pressured: a leader that stays so for four election
timeouts (2-4 s) steps down, so a peer with room can lead (`efs_raft_set_pressure`, `raft.h` 374-380). The client
retries with backoff inside the call's own budget:

| Call | Budget | Errno when it runs out |
|---|---|---|
| `creat()`, `open(O_CREAT)` | 30 s for the whole call (`efs_fuse_create_at`, `namespace.c`) | `EBUSY` (`fuse_create_errno` → `fuse_stat_errno`) |
| `mkdir()`, `rmdir()` | 30 s (`ll_run.c` 145, 190) | `EBUSY` |
| `unlink()`, `rename()` | the RPC budget | `EBUSY` (`fuse_unlink_errno`) |
| `fsync()`, `close()` with data to publish | the writer's REPORT budget, 30 s | `EIO` (`write.c`, `flush-meta stage=report`; [failure routes](../../how-it-works/failure-routes.md)) |

`creat()` returning `EBUSY` and `fsync()` returning `EIO` are not errors POSIX gives for a busy server. The
`unlink()` and `rename()` budgets were not traced to a number.

## Mounted create storm

`efsd` three members on amd over TCP, one `/data1` disk (9 ms `fdatasync`), three mounts, 48 threads creating 4 KiB
files; head `0a8117da7` against its merge base `c4ee97518`. **One run per arm**, and the binaries predate the import
check (`61bcb5210`) and the view swap (`f3f14de60`), which changes the flush publication step. "Forced" is the fault
build with a 1 MiB budget, a 2 MiB L0 cap and compaction stalled for 20 s at 40 s and for 60 s at 130 s.

| | head | devel | head forced | devel forced |
|---|---|---|---|---|
| run, s | 600 | 600 | 240 | 240 |
| files created | 58,200 | 55,234 | 14,024 | 9,987 |
| errnos to the program | none | none | 18 `open` `EBUSY`, 16 `close` `EIO` | 32 `open` `EBUSY`, 14 `close` `EIO` |
| nothing created | never | never | about 40 s in the 60 s stall | about 40 s |
| proposals refused, all members | 0 | 0 | 76,265 | 67,884 |
| client busy retries / total wait, 3 mounts | 0 | 0 | 928 / 619 s | 735 / 464 s |
| calls the client gave up on | 0 | 0 | 98 | 40 |
| longest `open()` / `close()`, s | 0.5 / 1.1 | 1.0 / 1.2 | 30.0 / 82.8 | 30.1 / 79.0 |
| leader changes | 0 | 0 | terms 1 to 4 and 2 to 5 | 1 to 5 and 2 to 6 |
| longest time a group had no leader, s | 0 | 0 | 46 | 35 |
| `efsd` RSS, largest of three, MiB | 96 | 91 | 84 | 85 |
| longest pump pass, ms | 186 | 303 | 473 | 1,622 |

RSS in the natural runs climbs from 13 MiB to about 80-90 MiB on the two larger members in the first minutes and stays
there; in the forced runs it moves between 43 and 85 MiB with no growth over the run.

**Where the errnos come from: two batches** (both inside and just after the 60 s stall; head times, UTC).

1. **No leader** (09:06:14-15: all 18 `open` `EBUSY` and 8 of the 16 `close` `EIO`). A leader under memory pressure
   steps down after four election timeouts and no pressured member campaigns (`capacity_hold`, `src/raft/raft.c`,
   unchanged from devel). Every member was pressured, so both groups had no leader for 39 and 46 s (`raft: group=N
   election held: low capacity`), longer than a call's 30 s budget.
2. **BUSY from the daemon with leaders back** (09:07:07: the other 8 `EIO`). Both groups had leaders from 09:06:36 and
   admission refused nothing after that, yet chunk reports were answered BUSY after proposing (`report-busy ...
   phase=wait|finish fail_rc=-13 proposed=1`) for 30 s, until the client gave up with no progress. **Why the daemon
   answers BUSY then is not traced.** Devel shows the same two batches.

The 20 s stall left the groups without a leader for a few seconds and produced no errno.

**What a program sees, in POSIX terms** (both builds): `open(O_CREAT|O_EXCL)` returns -1 `EBUSY` after 30 s, which
POSIX does not give for a busy server; the client keeps the create queued (`efs_pending_create_queue`), so the file
may still appear afterwards. `close()` of a file whose data is being published returns -1 `EIO` after 30 to 83 s
although each `write()` returned 4096; whether those bytes were stored later was not checked. Creation returned to
its earlier pace after each stall.

The natural runs never reached the cap: unflushed rows stayed at 4.2 MB of 128 MiB and no client retried. So on this
host it is reached only by force. Also seen on both builds: up to 19,719 refusals a second on one member from about
900 client retries in the whole run, so something inside the daemon re-proposes without pace; not traced. Head had
more calls given up (98 against 40), some of them lookups ending at the attempt cap; one run cannot say whether that
is the build or chance.

Raw logs: `amd:/data1/efs/logs/<commit>/k369-storm/{natural,forced}/`, commits `0a8117da72d1` and `c4ee9751895b`.
Script: `scripts/evidence/k369/storm.sh`.

### Three forced runs each, on the fixed head

Branch `4f69addf1907` (the scan fix; later commits name its limit, same compiled code, and touch a test) against the
merge base `c4ee97518`, alternating on amd with the arguments of "forced" above
(`ARMS=forced REPS=3 sh storm.sh k369-storm4 4f69addf1907 c4ee9751895b`). No daemon exited in any of the six.
Leaderless is total/longest seconds, group 0; group 2.

| Run | Branch files | `open` `EBUSY` / `close` `EIO` | Leaderless | Devel files | `open` `EBUSY` / `close` `EIO` | Leaderless |
|---|---|---|---|---|---|---|
| 1 | 14,158 | 37 / 9 | 49.7/48.2; 48.2/39.4 | 9,300 | 19 / 20 | 7.9/7.9; 47.7/46.9 |
| 2 | 13,828 | 25 / 15 | 45.2/34.1; 46.5/45.8 | 9,357 | 38 / 3 | 101.2/69.6; 39.5/32.3 |
| 3 | 14,046 | 24 / 16 | 51.3/49.3; 49.8/39.9 | 9,359 | 6 / 16 | 39.5/30.9; 39.6/30.7 |

The branch creates about 1.5 times as many files in the same time. Errnos per run are 46, 40, 40 against 39, 41, 22:
per 1,000 files 2.8-3.3 against 2.4-4.4. Leaderless seconds, both groups together, 92-101 against 56-141. One
`write()` took 12 s in branch run 2 (0.81 s in branch run 1; devel's longest 0.18 s). Verdict (fable):
**not distinguishable at n=3**, so no worse than devel, not better; the errnos remain K371 and K372. Raw logs:
`amd:/data1/efs/logs/<commit>/k369-storm4/forced-{1,2,3}/`.

One more forced run with `efsd`, `efs-fuse` and `efs-mgmt` built with AddressSanitizer and UBSan (branch only,
`4f69addf1907`, not compared): 14,087 files, 23 `open` `EBUSY`, 17 `close` `EIO`, leaderless 46.0/34.2; 43.4/32.5, no
sanitizer report and no daemon exit; `efsd` RSS 133 MiB at the first sample and about 2 GiB at most, and the binary
had ASan's symbols (`amd:/data1/efs/logs/4f69addf1907/k369-asan/`).

The one daemon exit in any storm run was in an earlier branch run (`096ebcdd249d/k369-storm3/forced-1`, next section);
its errnos and leader figures are not used anywhere on this page, and are no evidence for K371 or K372. The runs in
the table above this subsection had no daemon exit.

### A daemon crash a forced run found (branch only, fixed)

One member's `efsd` died with `*** buffer overflow detected ***` (SIGABRT) in a prefix scan on its GC thread
(`efs_kv_lsm_scan_work`, `merge_scan`). K369 raised the scan's source limit from 131 to 132 for the frozen memtable
and left the stack array at 131, so a scan with exactly 132 sources wrote a 64-byte entry past it. Devel has 131 and 131.
Fixed by `8803ab1e1` and `9af5c7af3` (one named constant and a static assert); `test_scan_many_sources` in
`test_kv_lsm` aborts without the fix.

- **What a program saw:** no call returned an errno in the 17-22 s between the crash and the harness's teardown.
  All three mounts paused about 1 s and went on creating, 35-48 files/s each, on the other two members.
- **Not observed:** anything after that (the harness ends the run when a daemon dies), the member's restart, and the
  data: no file was read back. The crash is in a read path and the fortify check stops before the write. A build
  without that check would zero 64 bytes of stack past the array and go on.
- **Why no gate had seen it:** it needs exactly 132 sources (live memtable, frozen memtable and 130 segments, or 131
  segments); more than 132 takes the heap. No test went past 80 segments, and no AddressSanitizer run had been made on
  this branch.
- **Other sizes K369 changed, checked:** the pinned view's segment array (reserves 512, the most one flush writes); the
  flush's output array (ranges counted first, more than 512 refused); its job array (drained when full); the snapshot
  pin's row arrays (sized from both memtables); the MANIFEST copy (both levels); the export's heap (sized after the view
  swap); the private-read scan limit (its store has no frozen memtable); the WAL's file list (grown as read).
- **At the limit and past it:** the scan neither refuses nor merges in passes. The array's size
  (`KV_SCAN_STACK_SRCS`, `src/kv/kv_lsm_internal.h`, 132) is not a limit on sources: `merge_scan` counts them first
  and, above it, takes a heap array of that count (`if (need > cap)`, `src/kv/kv_lsm.c`), as devel does above 131.
  The fill loop's `nsrc >= cap` guard (`EFS_ERR_NOMEM`) needs more sources than were counted, which cannot happen:
  `lsm_scan` holds `view_rw` shared across both passes (`lsm_rlock`, `kv_lsm_internal.h`), and the flush publishes
  its files and drops the frozen memtable only under `lsm_lock`, the exclusive side (`flush_one`, `kv_compact.c`).
  `test_scan_many_sources` asserts it scanned at 132 and at 133 sources and passes under AddressSanitizer and UBSan
  (fcstor011, `make CC='gcc -fsanitize=address,undefined' tests/test_kv_lsm`).
- **What a program gets if that heap allocation fails** (from the source; no run injects it): `readdir()` returns
  `EIO`. `rmdir()`, and `rename()` onto a directory, check emptiness on the leader before proposing, and a failure there
  also returns `EIO` with nothing changed. `rmdir()` checks again when its entry applies; an allocation failure there
  is not a verdict, so the member retries the entry and the call waits. Each attempt is logged, `raft-host: apply rmdir rc=<rc> index=<n> parent=<ino> name=<name>`
  (`src/server/raft_host.c:2446`), a routine line that a full log queue drops and counts. K199 halts a group only for
  a commit that can never apply, so none happens here. The other scan limit, 256 segments returning
  `EBUSY` (`KV_LSM_SNAPSHOT_SCAN_SEGS`), is on the query-snapshot scans, not on these calls, and is the same on devel.
- The head's later move of that constant to the header leaves the seven `src/kv` objects' code identical to
  `5a45b465e`'s, and the 27 harnesses that name `kv_lsm` pass (fcstor011), so the runs above stand.

### Merged head: what triggered each step-down

Head `aba2d489fb5c` (devel `8a30e1bd6` merged) against that devel commit, three forced runs each on amd, alternating,
no daemon exit. [`storm_elections.py`](../../../scripts/evidence/k369/storm_elections.py) counts from the members'
once-a-second counters and from the step-down lines of their logs. Leaderless time is read per run time (fable).

| Trigger, per run 1, 2, 3 | Branch | Devel | When |
|---|---|---|---|
| Memory-pressure (capacity) step-down | 5, 7, 5 | 4, 4, 5 | during the storm |
| Heartbeat timeout | 0, 0, 0 | 0, 0, 0 | |
| Higher term seen, or accept-starved hand-over | 0, 0, 0 | 0, 0, 0 | |
| Member restart | 0, 0, 0 | 0, 0, 0 | |
| Operator step-down (leader balancing) | 0, 1, 1 | 2, 1, 0 | at formation, before the first sample |
| Voluntary (shutdown) | 2, 2, 2 | 2, 2, 2 | after the last sample |

Elections during the storm equal the capacity step-downs (the counters) in every group of all six runs. **No branch
step-down has a trigger devel does not show.** The capacity, operator and shutdown rows name every step-down line
found; `src/raft` and `src/server` are the same on both arms.

| Run | Arm | Files | Elections g0 + g2 | Longest gap s, g0; g2 | Leaderless s, g0 + g2 |
|---|---|---|---|---|---|
| 1 | branch | 14,471 | 3 + 2 | 36; 47 | 92 |
| 1 | devel | 9,879 | 2 + 2 | 32; 31 | 79 |
| 2 | branch | 14,691 | 4 + 3 | 32; 32 | 81 |
| 2 | devel | 10,225 | 2 + 2 | 40; 29 | 79 |
| 3 | branch | 14,641 | 3 + 2 | 37; 48 | 95 |
| 3 | devel | 10,055 | 1 + 4 | 41; 30 | 79 |

- **Where the branch's extra seconds come from:** the [K371](../k/K371.md) mechanism, reached sooner because the branch
  applies faster. It fills L0 to the cap at 137-139 s against devel's 140-142 and its long gap starts at 143-144 s
  against 148-151, after about 40% more committed entries.
- **More elections:** the extra ones are step-downs with gaps of 1 s or less, mostly in the 20 s stall at about 59 s,
  where the branch reaches the cap in all three runs and devel in one.
- **The longer longest gap (runs 1 and 3):** pressure lifts for about 3 s near 180 s; a group whose election misses
  that window waits until about 191 s. It happens in two of six group-gaps on each arm (branch: group 2 in runs 1
  and 3; devel: group 0 in runs 2 and 3). In the window a voter that was just held refuses the pre-vote, still counting
  the old leader as live (`capacity_hold` resets its election timer; `on_prevote_req`, `src/raft/raft.c`).
- **The flush thread:** the longest logged pump pass is at most 161 ms on the branch and 1.0-1.2 s on devel.
- **The log-derived leaderless figures earlier on this page are not reliable:** a full log queue drops `raft-obs`
  lines. From the counters, those earlier three runs each are 99, 90, 101 s (branch) against 91, 81, 80 s (devel), not
  the 92-101 against 56-141 recorded above.
- The logs are kept on amd, `/data1/efs/logs/<commit>-k369/k369-gate/`, until the tech lead says.

## Why the flush falls behind at full rate

Two causes. The 300 s bench arm (binaries from before the view swap) was run twice more with a stats line every 5 s
(`MTS`, `src/bench/kv_model.c`), the second time with a local copy of `hold.sh` that does not delete the store log
`s.kvlog`, and `EFS_RAFT_OBS=1` for flush timings.

- **Single flushes stall.** A flush typically takes 0.1 s (median 98 ms); several took 6 to 9 s for the same 4 MiB
  and about 200 files, in the segment writes (`io_ms` up to 6.3 s), the manifest (`manifest_ms` up to 7.1 s) or both.
  There is one frozen memtable at a time, so rows pile up behind it: 26 to 34 MB while L0 was still well under its
  1 GiB cap, with the flush count standing still. The compaction count barely moves in the same windows, so flush and
  compaction stall together; the cause is not traced.
- **L0 at its cap, flush skipped (D9)**, because compaction does not keep up (K360). L0 starts at 731 MB after the
  load and reaches the cap at about 150 s; after that the log shows five `kv-compact: backpressure` episodes, and
  unflushed rows reached 49 to 67 MB (78 MB in the first rerun).

10,447 creates/s, `busy` 0. A longer run can be expected to reach the 100.7 MB proposal cap (not run).

## Crash, export and format cases

| Case | Run | Result |
|---|---|---|
| Kill after the freeze (WAL already switched), segment unfinished | `test_kv_flush_thread.py`, point `segment` | PASS |
| Kill with segments written, before the MANIFEST | same, `before-manifest` | PASS |
| Kill after the MANIFEST, before the old WAL file is removed | same, `after-manifest` | PASS |
| Kill after the old WAL file is removed | same, `after-drop` | PASS |
| Merge held open across a flush publication, then kill | `test_kv_compact_no_wait.py`, `die` then `read` | PASS |
| Detached sync outstanding across the WAL switch | `test_kv_wal_faults.py`, `detached_across_switch` (no kill) | PASS |
| Power loss: old file cut mid-record, and at a record boundary, new file intact | same, `prefix_rule` | PASS |
| Export with the frozen memtable held equals export after publication, both groups | `test_kv_flush_thread.py`, `held` | PASS |
| New build opens a devel store | `efs-kv-bench`, stores made by each build (2M rows, then 50,000 through the engine) | refused (`KVLSM1`), store unchanged |
| Devel build opens a new store | same | refused (reader bits 14), store unchanged |

The kill cases compare every row and the scan count with the expected values, not export bytes. There is no separate
kill point between the WAL switch and the freeze: both happen under the store lock and leave the same files as the
`segment` point. Each build reopened its own store after the refusal.

## Tests

- Red before: `tests/test_kv_compact_no_wait.py` on devel, a `require_reader` call waits 2,002 ms for the merge;
  after, every apply-path call takes 0-1 ms. The stall table above is the red-before for the flush.
- KV unit and fault set (29 checks) PASS on fcstor012.
- After the view swap: the 48 KV and source-slicing tests and `test_meta_apply` pass (efs1). `test_kv_lsm` was red
  on the branch since the flush thread (a put no longer flushes inline); it now flushes itself. ThreadSanitizer on
  fcstor011 is clean for `test_kv_lsm`, `test_kv_snap_import` and the flush-thread, compaction and WAL harnesses; `test_snap_import_host` and `test_snap_import_pump` warn once on a global
  of the test's own (`watch_host`), and do so on `c4ee97518` too.
- ThreadSanitizer, no warning: `test_kv_lsm`, `lsm_concurrent`, `fold_reopen`, `compact_manifest_view`,
  `manifest_order`, `snap_import`, `insertion_buffer`, `reader_gate`, `flush_thread`, `flush_finish`, `wal_faults`,
  `compact_no_wait` (rerun after they were extended, `flush_thread` and `compact_no_wait` last with the two cases
  above; one race in the test itself fixed in `dffaf61c1`). `detect_deadlocks=0`.
- `make -i test` at `348457abb` against devel on fcstor012, binds confined to ports 21000-21999: identical failing
  lists, two on each (`formation failure hidden` and the harness-regression list).

**Sanitizers, at `9af5c7af3`**, on fcstor011: the KV unit tests, `test_meta_apply` and every Python harness that
compiles KV source (87 entries), each compile going through a `gcc`/`cc` wrapper that adds the flags. No other gate on
this page ran under a sanitizer, except ThreadSanitizer where it says so; `test_scan_many_sources` is in the set.

- **AddressSanitizer and UBSan:** three fail, the same way on the merge base: `test_meta_apply` stops at a stack buffer
  overflow in `efs_meta_apply_epoch_fence` (`attr.c:477`, 66 items into 65; K373, fixed on devel at `8247f1795`, after
  this merge base; the tests after it did not run), `test_txn_apply_exact` (LeakSanitizer), `test_txn_stack_frames` (ASan's larger frames).
  `test_kv_bench_smoke` passes once its binary is built.
- **ThreadSanitizer:** `test_kv_compact_no_wait` had a race on its own release flag (fixed, `e653a7618`, then clean);
  `test_kv_lsm` and `test_kv_bench_smoke` pass with `die_after_fork=0` and the binary built. Four fail the same way on
  the merge base (compile warnings or time limit under TSan): `test_apply_unsupported`, `test_kv_key_prefix`,
  `test_pack_compact_progress`, `test_txn_apply_exact`.

## Full test lists on amd

These lists were taken **before the scan fix**. `test` and `test-long` together (`make test-all`), branch at `096ebcdd2` (later commits change only documents and the
storm scripts) against the merge base `c4ee97518`, one tree after the other on amd (32 CPUs, private libfuse 3.18.3).
In each `git archive` tree:

```sh
TMPDIR=/tmp/k369-tmp EFS_STORE_ROOT=/data1/efs/runs/k369-suite-<commit> EFS_TEST_JOBS=8 bash scripts/make_test_summary.sh
```

| Tree | Commands | FAIL | NOTRUN | Over budget |
|---|---|---|---|---|
| branch | 1,104 | 17 | 3 | 176 |
| merge base | 1,102 | 21 | 4 | 166 |

Sixteen failures are in both lists. Only the branch: `test_k240_report_no_id.py`, which passes alone on both. Only the
merge base: `test_k109_stalled_member_unmount.py`, `test_k128_utimens_writer.py`, `test_k137_foreign_hold.py`,
`test_k171_progress.py`, `test_readindex_tickets.py`. Another session built and started two small clusters on amd
04:44-04:47 (host time), during the branch run; every branch failure was rerun alone afterwards.

Alone on both trees, the 17 branch failures and five tests the branch ran much slower: the slower five pass in about the
same time (within 3 s). These still fail on both: `test_k36_recovery.py`, `test_k190_wave.py skew`,
`test_k131_rename_open.py`, `test_k38_shared_chunk_pressure.py`, `test_k122_same_chunk.py` and its `multi8`. Two were
then run six more times on each tree (seven runs with the first):

| Case | Branch | Merge base |
|---|---|---|
| `test_k122_same_chunk.py multi2`, longest call, bound 8 s | fails 7 of 7, 9.7-15.6 s | fails 6 of 7, 9.8-24.2 s |
| `test_k236_cross_mount.py --created-commits`, commits for 12 files, bound under 144 | fails 2 of 7, 138-146, mean 142.1 | fails 0 of 7, 139-143, mean 140.7 |

The second count includes one periodic commit per group and second, and both trees fail it under the full suite (159
and 158). The 1.4-commit difference in the means is inside the spread of either tree; its cause is not traced. Logs:
`amd:/data1/efs/logs/<commit>/k369-suite-<commit>/` and `amd:/data1/efs/logs/k369-alone/`.

**On the fixed head** (`4f69addf1907`, the same amd command, against the merge-base list above): 1,104 commands, 19
FAIL, 3 NOTRUN, 175 over budget; devel 21 FAIL. Every non-zero exit is counted. 18 are in both lists. Only the branch:
`test_client_metadata_authority.py` (a 10 s limit), which then passed three times of three alone on both trees. Only
devel: `test_k106_accept_starved.py handover`, `test_k109_stalled_member_unmount.py`, `test_k137_foreign_hold.py`.
The devel
figures are the list above, not a second run. `test_compare.py` cannot read the gate runner's logs, so this list is
compared by exit code and command: no devel command is missing, and the branch adds its two new tests. Logs:
`amd:/data1/efs/logs/4f69addf1907/k369-suite-4f69addf1907/`.

**`make -i test`** at `d193bff82` against `c4ee97518` on fcstor011 (ports confined to 21000-21999), compared with
`scripts/test_compare.py` (`claude/test-compare`, `--host fcstor011`): 820 test commands against 818, 7 did not pass
in each, **0 only in the branch, 0 only in devel**. Logs: `fcstor011:/data1/08/efs/kv/runs/k369-mt/{head,devel}-test.log`.

## Gate on the merged head

Head `aba2d489f` (devel `8a30e1bd6` merged in), test fix `ed5ed6e52` on top. amd, intel1, intel2.

| Check | Head | Devel |
|---|---|---|
| `make -i test`, commands that did not pass | 5 | the same 5; both K367 tests pass in head |
| `make -i test-long` | 278 commands, `test_k122_same_chunk` over its 1.00 s bound | the same one failure |
| `test_k122_same_chunk`, 5 alternating runs, median | 1.63 s | 1.62 s |
| `make asan-check` at `ed5ed6e52` | 142 of 142 | 142 of 142 |

`test_k36_recovery` first failed on the head: it corrupted the first new node 3 file, here one node 3 never
acknowledged (0 bytes, dropped by recovery; devel failed the same way once). `ed5ed6e52` picks an acknowledged file.

### Early degraded publication in k36 (K385, opened on devel)

The series showed it 4 times in 40 on the branch, 0 in 40 on devel. A forced cell
(`scripts/evidence/k369/stale_conn.py`: restart node 3, write 4 MiB at once, 240 restarts per tree) shows the same
rate on both: **17 on the branch, 15 on devel**, so it is not K369's. `src/client` is identical on both trees.

Cause, from a devel copy that printed each attempt: attempt 1 `failed=010`, attempt 2 `acked=111 resent=0`, then
`degraded missing=2`. `put_fragments_parallel_run` sets `*unreachable_mask` on a hard failure and clears it only on
the K35 resend; when that member is under a down-mark the retry goes through the reprobe path, which does not, so a
fully acknowledged stripe is returned with the old mask and recorded degraded. The fragment is stored: `write()` and
`close()` return 0 and no stripe is short. The false record queues a rebuild, and by K35's rule `fsync()` does not
ask that member for proof of this stripe (not tested).

Restart timing in the forced cell (ms from the restart call, rounds 4-6, median): node 3 listening 61 branch, 42
devel; first new fragment 162 branch, 130 devel. Not needed to explain the forced rates; why k36 showed it only on
the branch is open.

## Limits and what is left

- The bench host ran no `efsd`. The storm on amd had a 473 ms longest pump pass on head (forced), above the 400 ms of
  the cluster check; that check is the K342 session's rerun on the merged head.
- The merged-head lists and storms are done (above). The mounted cluster check is the K342 rerun.
- The earlier tables compare with devel of Dec 12; the gate above compares with devel `8a30e1bd6`.
