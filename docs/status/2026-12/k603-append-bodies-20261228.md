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

`_alloc` no longer clears the bodies. `_commit` touches the stage's body only when the cache entry has none: it clears
`[0, off)` and `[off+n, cs)`, copies the append's bytes in, and only then installs it with `dcache_take`, so a body is
never visible with old bytes in it. What the cache then holds is byte for byte what it held before this change. An entry
that has a body gets the `memcpy` under the slot mutex as before; the staged one goes back to the pool untouched.

The clear runs under the slot's shard mutex (one of 64, 1,024 slots each), where the `memcpy` already ran: clearing
126,976 bytes takes 3.2 us on fstor007 (memset, 64 MiB walked 20 times), once per installed body. Not clearing at all
would need a proof about every reader of a body without a base.

## Counts (`tests/test_append_prepared.py`, cs = 128 KiB, pool buffers filled with 0xA5 first)

| bytes cleared per append | before | after |
|---|---|---|
| the chunk already has a body | 262,144 | 0 |
| a body installed: 4 KiB at a chunk's start, middle, end, past a grow, after a failed append | 262,144 | 126,976 |
| 4 KiB across a boundary, both installed | 262,144 | 258,048 |
| 1 MiB, aligned / at offset 100 | 1,179,648 | 0 / 131,072 |

In a run of 4 KiB appends most find a body: a diagnostic build counted 1,984 of 2,048 (64 installed, one per chunk,
8 MiB appended to one file). That is about 4 KiB cleared per append instead of 256 KiB. An earlier version of this
page said the opposite, read from source; it was wrong.

The unit requires every byte of an installed body to be the append's or zero, at the moment of `dcache_take` and
afterwards (`efs_dcache_overlay` shows the base everywhere else), a held body to change only where the append writes,
and covers refused, short and retried placements. It goes red with either clear removed, with a clear or the copy moved
after the install, and with a byte of a held body changed outside the append. `test-slow` now runs `--mutations`
(12.7 s; three of its five strings had gone stale unnoticed).

## Mounted and sanitizers (fstor007, host shared, `02cd88bf32` on `claude/102-decided` `f6cfa91a19`)

`scripts/evidence/k603/append_cells.py check`: two mounts, two threads each, 300 records of 4 KiB per thread with
O_APPEND, every record exactly once through a third mount; an append after an ftruncate that grew the file reads zeros
in the gap (three sizes). PASS over TCP and RDMA, as `test_k272_append_second_fd` does; for both, every member and mount
log says `transport tcp` or `transport rdma: rdma on mlx5_0`.

Over TCP only: `test_k137_shared_append`, `test_k188_held_append`, `test_k211_append_beside` PASS. Their scripts force
TCP, so they are NOTRUN over RDMA. `test_k188_held_append lost` failed when the caller asked for RDMA because its
read helper did not get the test's environment; with `env=env` it passes (in this branch).

The unit (also `--sanitize`, `--mutations`), every slicer of the stage, and `test_make_test_recipe.py` PASS. Sanitizer
entries whose test reads `write.c`: TSan 53 run, 0 failed; ASan 54 run, 0 failed (`k510_truncate_caller` among them).
The unit also passed under valgrind 3.28.0 with each pool body marked undefined (old base).

The whole lists of `client/write` and `client/efs_fuse.write` were run on the old base `83e7c58bc2` (source
`1e6effc1c7`): 200 of 202 PASS, `test_k252_mounted` and `test_k249_close_slot_put` PASS on a fault build. Not rerun on
the new base.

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
