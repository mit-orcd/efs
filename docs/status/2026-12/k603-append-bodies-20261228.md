# K603: what a small O_APPEND write() prepares (Dec 28, 2026)

Source: trial `83e7c58bc2`, `efs_client_append_stage_alloc/_enter/_commit` in `src/client/write.c`.

## By source

- **Why bodies before the reservation:** once the member has granted the place, the write cannot fail. So the body,
  cache entry, own-byte record and unit row for the worst alignment (`ceil(size/cs)+1` chunks) are taken first. This
  is unchanged.
- **Why cleared:** a pool buffer holds old bytes. The append owns only `[off, off+n)` of a chunk; the rest of the body
  is stored or shown only after a merge with the published chunk, and was zero before this change.
- **What was wasted:** both bodies were cleared whole before the place was known, also the second one (unused by a
  write that does not cross a boundary) and the range the write then copies over.
- **The 64 shards** (`_stage_enter`): each shard's mutex is taken and its `pressure_slots` entries are searched for
  this file, to refuse (before the RPC) a typed owner, taken-back bytes, a partial-length body or an unreported
  `write()` past the end. Unchanged, not measured.

## Repair

`_alloc` no longer clears the bodies. `_commit` makes the stage's own body whole (zeros, then the append's bytes) before
it takes any lock, and only then installs it with `dcache_take`; an entry that already has a body gets the `memcpy`
under the slot mutex as before. So a body is never visible with old bytes in it, and what the cache then holds is byte
for byte what it held before this change. Clearing outside the lock adds no hold time (one of 64 shard mutexes, 1,024
slots each); a fresh body's `memcpy` even leaves it. Clearing 126,976 bytes takes 3.2 us on fstor007 (memset, 64 MiB
walked 20 times). Not clearing at all would need a proof about every reader of a body without a base.

## Counts (`tests/test_append_prepared.py`, cs = 128 KiB, pool buffers filled with 0xA5 first)

| bytes cleared per append | before | after |
|---|---|---|
| 4 KiB at a chunk's start, middle, end, past a grow, after a failed append | 262,144 | 126,976 |
| 4 KiB across a boundary | 262,144 | 258,048 |
| chunk already has a body (the staged one is cleared and dropped; rare) | 262,144 | 131,064 |
| 1 MiB, aligned / at offset 100 | 1,179,648 | 0 / 131,072 |

The unit also requires every body byte to be the append's or zero, both at the moment of `dcache_take` and afterwards,
and `efs_dcache_overlay` to show the base everywhere else; refused, short and retried placements are included. It goes
red with either clear removed or with the copy moved after the install. `test-slow` now runs `--mutations` (12.7 s;
three of its five strings had gone stale unnoticed).

In a run of appends from one writer each one takes a fresh body (by source: the previous one is published and dropped),
so 4 KiB appends save about half, not all.

## Mounted and sanitizers (fstor007, source `4419bd22d3`, host shared)

`scripts/evidence/k603/append_cells.py check`: two mounts, two threads each, 300 records of 4 KiB per thread with O_APPEND, every record
exactly once through a third mount; an append after an ftruncate that grew the file reads zeros in the gap (three
sizes). PASS over TCP and RDMA (mlx5_0). `test_k137_shared_append`, `test_k211_append_beside`,
`test_k272_append_second_fd` PASS on both; `test_k188_held_append` PASS on TCP.

`tests_for.py client/write` and `client/efs_fuse.write`, 202 commands over TCP: 199 PASS. The other three:
`test_k252_mounted` and `test_k249_close_slot_put` need a fault build (and a commit id) and PASS on one;
`test_k35_fsync_degraded` failed once on its setup condition (no stripe of 24 files used node 3), then 3 of 3 PASS,
base 3 of 3 PASS.

Red on the base too:
- `test_k188_held_append lost` over RDMA, 3 of 3 on both: the helper `tests/live/k201_committed_read` cannot read over
  RDMA (rc=-6 after 30 s without progress, last_status=255). Why is not diagnosed.
- `k510_truncate_caller` (TSan and ASan lists): the harness does not compile, `size_applied_reply` is not in its slice.

ASan list entries whose test reads `write.c`: 59 run, 1 failed (that one). TSan: 58 run, 1 failed (that one). The unit
passes under ASan and under valgrind 3.28.0 with each pool body marked undefined.
`test_make_test_recipe.py` and docs-check pass.

## Speed: plan, not measured yet

Base: the head of `claude/102-decided`; head: the same tree with K603's commits. One host held alone, three loopback
members and one mount on it. Ranks 1 (one writer process). Six rounds, base and head alternating within each.

| cell | block per file | transfer | fsync | figure |
|---|---|---|---|---|
| appends, one file | 16,384 transfers (64 MiB) | 4 KiB | once, at the end | efs-fuse utime+stime, s per GiB |
| appends into one cached tail chunk | 31 transfers per file, 528 files | 4 KiB | none | the same |
| appends to many files at once | 1,024 transfers, 16 files, one thread each | 4 KiB | none | the same, and wall seconds |
| plain write() | 1 GiB | 1 MiB | once, at the end | MiB/s |

Statistic: the median over six rounds of the per-round ratio (better over worse, so above 1 is a gain: base/head for
CPU, head/base for MiB/s). "Not slower": median at least 0.97. A gain is claimed only from 1.03 with 5 of 6 rounds
above 1. Say whether other work wrote to the drive, and write it if a figure moves by less than its own spread.
