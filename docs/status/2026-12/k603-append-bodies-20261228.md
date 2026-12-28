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

`_alloc` no longer clears the bodies. `_commit`, when it takes a body into the cache, clears `[0, off)` and
`[off+n, cs)`, under the slot mutex beside the `memcpy` that is already there. A body it does not take is not touched.
The entry it installs is byte for byte what it was before, so no reader of a body without a base sees anything new;
that is the whole safety argument, and no reader audit is needed for it. Not clearing at all would need one.

## Counts (`tests/test_append_prepared.py`, cs = 128 KiB, pool buffers filled with 0xA5 first)

| bytes cleared per append | before | after |
|---|---|---|
| 4 KiB at a chunk's start, middle, end, past a grow, after a failed append | 262,144 | 126,976 |
| 4 KiB across a boundary | 262,144 | 258,048 |
| chunk already has a body | 262,144 | 0 |
| 1 MiB, aligned / at offset 100 | 1,179,648 | 0 / 131,072 |

The unit also requires every body byte to be the append's or zero, and `efs_dcache_overlay` to show the base
everywhere else. It goes red with either clear removed.

In a run of appends from one writer each one takes a fresh body (by source: the previous one is published and dropped),
so 4 KiB appends save about half, not all.

## Mounted, sanitizers, speed

`scripts/evidence/k603/append_cells.py check` and `speed`. Results: below.
