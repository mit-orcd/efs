# K274: which write() shapes read a chunk's old data (December 8)

Investigation only, no product change. Source `cd47010db`. Row: [K274](../k/K274.md).

**The K274 row's premise is wrong as written.** A `write()` that covers a whole chunk in one FUSE request reads
nothing, whether the file is new, rewritten, truncated or last written by another mount. K257's "256 sparse chunks" are
4 KiB partial writes, where the old bytes are needed. What the row can keep: a chunk written completely in **two**
pieces is still read before it is uploaded.

The common way to get two pieces: a 1 MiB `write()` from a buffer that does not start on a page boundary (a large
`malloc()`, a Python `bytes`, uutils `dd`) spans 257 pages, the kernel's limit is 256 per request
(`fs.fuse.max_pages_limit`), so it arrives as two requests, for example 1,046,560 + 2,016 bytes. The chunk at the cut
is then two partial writes. That is K257's "64 MiB" shape: all 320 flush-time reads of five rewrites were for chunks
the application had written completely.

## The three reads

| Name below | Where | Condition in source |
| --- | --- | --- |
| load (inside `write()`) | `dcache_load_and_patch` | piece smaller than a chunk, no cached body, read cache miss, local row has a generation |
| flush | `dcache_fetch_merge_base`, from `dcache_steal_dirty_budgeted` and `dcache_flush_slot_inner_budgeted` | the entry's base is not `EFS_CHUNK_BASE_UNCOND`; it pulls the row first and reads no data if the row is absent |
| replay | `dcache_replay_stale_ex_budgeted`, `replay_span_without_body` | a REPORT was answered STALE |

A whole-chunk piece sets `EFS_CHUNK_BASE_UNCOND` (`efs_fuse_write_buf_store`, then `dcache_patch_full` or
`dcache_apply_init`), so it has none of the three. A partial piece gets the row's generation, or 0 with no local row
(`dcache_apply_init`); neither is UNCOND, so it is read at flush.

## Counts per shape

amd, three loopback members on TCP, probe build. "Warm": the mount that wrote the old file. "Cold": a new mount.
Every file was compared byte for byte on a further new mount: all equal. "Row" is a metadata round trip without data.
Counts are of calls in the client; the wire was not traced.

| Shape, then `fsync()` | load warm / cold | flush data read warm / cold | Old chunk read? |
| --- | --- | --- | --- |
| new file, 1 MiB x8, page-aligned buffer | 0 | 0 | no |
| new file, 1 MiB x8, buffer 16 bytes past a page | 0 | 0 (8 rows, absent) | no, row only |
| rewrite, 1 MiB x8, aligned buffer and offset | 0 / 0 | 0 / 0 | no |
| rewrite, 1 MiB x8, buffer 16 bytes past a page | 8 / 0 | 8 / 8 | yes, for 8 fully written chunks |
| rewrite, 1 MiB x8, file offset +4 KiB (9 or more chunks per file) | 10 / 2 | 10 / 10 | yes; 6 of the 10 were fully written, the others are the two ends and chunks flushed between their halves |
| rewrite, one 128 KiB aligned | 0 / 0 | 0 / 0 | no |
| rewrite, one 4 KiB | 1 / 1 | 1 / 1 | yes, needed; read twice |
| 8 chunks as two 64 KiB `pwrite()` each (plus 3 one-byte writes elsewhere) | 10 / 4 | 10 / 10 | yes; 8 of the 10 fully written |
| `ftruncate(0)`, then 1 MiB x8 aligned | 0 / 0 | 0 / 0 | no |
| `ftruncate(0)`, then one 4 KiB | 1 / 1 | 1 / 1 | call returns in under 0.5 ms, no data to read |
| another mount wrote the chunk, then 128 KiB aligned | 0 | 0 | no |
| another mount wrote the chunk, then 4 KiB | 1 | 1 | yes, needed |
| K257 `sparse256` (4 KiB at the start of each of 256 chunks), 5 rewrites | 514 | 1280 | yes, needed |
| K257 `64m` (64 x 1 MiB from Python `bytes`), 5 rewrites | 22 | 320 | yes, all 320 for fully written chunks |

**First and last chunk of an unaligned 1 MiB write.** Both are partial pieces. Between two consecutive writes the last
chunk of one and the first of the next are the same chunk, which ends up fully written but keeps its row generation,
so it is read.

**No local row (evicted map).** The cold column is that state for most chunks: load does not happen and the flush read
does the merge. Real eviction under metadata pressure was not driven.

## dd: new file against rewrite

**Rates: NOTRUN.** amd was shared with other sessions' builds, tests and a model run: load 56 to 96 and the disk
fully stalled 20 to 60% of the time, from about 17:00 to 19:30. The series was queued for a quiet window for 85 minutes
and then stopped. The ORCD question (new 0.36 to 0.38 GiB/s, later rounds 0.26) is **not answered**.

Fetch counts do not depend on load. `dd` of 128 MiB, `bs=1M`, `conv=fsync`, one round, 1,024 chunks:

| `dd` | new file: load / flush data / row without data | over it, truncating | over it, `conv=notrunc` |
| --- | --- | --- | --- |
| GNU (`gnudd`, page-aligned buffer) | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| uutils (amd's `dd`, buffer 16 bytes past a page) | 0 / 0 / 128 | 0 / 98 calls that moved no data / 30 | 128 / 128 / 0 |

The 98 truncating calls averaged 17 us (97 under 100 us) against 480 us for the 128 `notrunc` ones, so after a
truncate there was nothing to fetch. **If** the ORCD run wrote with a page-aligned buffer (not checked: which program
and options it used, and whether its later rounds rewrote a file), old-chunk reads do not explain its slower later
rounds. What else differs between the two (the truncate, discard of old objects, publication over existing rows) was not measured:
the times taken under this load are not usable.

**One `EIO`, not explained.** The first series (probe build, uutils `dd`, 2 GiB to a new file, load 60 to 76) ended with
`dd: IO error: Input/output error`. All 2,048 MiB of write requests had reached the client, the traced `fsync()`
(28 s) and `close()` returned 0, and no `write()` error or errno line appeared in the mount log. `strace` traced only
`openat`, `fsync` and `close`, of one thread, so `write()`, `ftruncate()` and other threads were not seen and the
failing call is unknown. The run's logs are no longer kept. Not reproduced (the 2 GiB run was not repeated).



## Verdicts

| Shape | Reads old data today | Verdict |
| --- | --- | --- |
| a chunk written completely in two or more pieces before its flush (split 1 MiB write, two halves, boundary chunk of consecutive unaligned writes) | flush read, and often load | **GO** for the flush read; **NO-GO** for the load |
| the same chunk flushed between its pieces | each flush that sees part of it | **NO-GO**: the bytes are needed |
| whole chunk in one request; new file | no data | nothing to do |
| partial chunk (4 KiB, K257 `sparse256`, ends of an unaligned write, short last chunk) | yes | **NO-GO** for a full image; spans are E2 on the A11-G page |

### GO: no flush-time data read for a chunk the entry's own ranges cover

**Condition**, on the ranges captured with the snapshot, at both flush call sites:
`nrange == 1 && roff[0] == 0 && rlen[0] == len` (`dcache_add_range` merges touching ranges, so full coverage is one
range). **Design:** keep the row pull, take the generation and the observation from the pulled row, skip the data read.
Do not turn the entry into an UNCOND one.

**Flushed between its two pieces.** The first flush sees part of the chunk, so it reads and uploads a merged image, as
it must. If that upload is not yet committed when the second piece arrives, the entry still holds the first range, the
two merge to the whole chunk and the next flush may skip: both ranges are this mount's own writes, and today's overlay
puts both over the base anyway. If it has committed, the ranges are gone, the second piece is alone and is read for. A
mount without cache rights on the file (the first writes after it opens or after another mount wrote) uploads each
write at once, so it keeps reading.

**Why the bytes cannot change:** the caller copies the owned ranges over the base and then copies the base back. With a
range of the whole chunk the result is the snapshot itself, whatever the base held, including a peer's bytes or a
truncate's zeros.

| Earlier defect | What the present rule protects | Under the condition |
| --- | --- | --- |
| W148/K8 | a partial load must not publish a possibly stale base without CAS | no base byte enters the image; CAS stays on the pulled row |
| K130 | an unconditional rewrite over a span is refused | not made unconditional; the fold names the row's span list as today |
| K217/D71 | bytes of a failed write are not stored | `dcache_cut_at_lost` runs before the capture and shortens the range, so the read happens |
| K225 | which replay may store a whole image | `whole_seq`, `unheard`, `sent_whole` untouched |
| D23 | what happens to the body after commit | depends on the base being UNCOND or not: unchanged |
| W38 | a row-only observation never authorizes a fold, because the fold would drop span bytes the image lacks | this is the one exception, and only for full coverage: every span byte is replaced by the writer's own |

**What it removes:** one data read per such chunk. Warm, the load inside `write()` stays, so two reads become one;
cold, one becomes none. A side effect: `fsync()` would no longer fail because the replaced chunk cannot be read.

**Scratch check** (`whatif.py`, never in `src/`): all shapes above again, every file equal on a new mount, no
`report-stuck` or `dcache-flush-fail` line; flush data reads for K257 `64m` 320 to 0, for the split rewrite 8 to 0.
A covered chunk that already had a span (4 KiB write and `fsync()`, three warm-up writes elsewhere, two 64 KiB halves):
flush reads 4 to 3, bytes equal, warm and cold.
No two-mount case reached the skip under the what-if: in each, the chunk was not covered at the flush and was read.
**`fsync()` p50/p95 before and after was not measured**, so the gain in time is not claimed.

**Failing-first test for a build.** The observable red: `scripts/evidence/k274/shapes.py` row "rewrite, 1 MiB x8,
buffer 16 bytes past a page" has 8 flush data reads today and must have 0 (measured 0 with the what-if). As tests in the
tree:

1. Unit, sliced like `tests/test_k122_flush_direct.py`: an entry with a row generation and one range of the whole chunk
   is flushed; count calls of `efs_client_fetch_published_chunk_obs`. Today 1, wanted 0; assert the PUT's base is the
   row's generation, its observation is the row, and its bytes are the entry's. Controls that must stay 1: one byte
   short at either end, two ranges.
2. Mounted, two mounts: a chunk with a live span (4 KiB write, `fsync()`), then two 64 KiB `pwrite()` covering it, with
   the other mount writing and `fsync()`ing the chunk between the two; cold read byte for byte. The same with a held
   flush (`u1_fault_hold`) and a peer write after the row pull: the REPORT must be refused and replayed.
3. K217's `tests/test_k217_shapes.py`, K225's and K130's tests unchanged and green.

### NO-GO: the load inside write()

When the first piece arrives the chunk is not covered and nothing says a second piece follows. The loaded image is not
reused by the flush (since W148 the flush always reads again), so a partial write on a cache miss reads the chunk
twice. Dropping the load would leave the entry without a base: reclaim skips such entries
(`if (!have_only && !e->have_base)`) and reads of the rest of the chunk go to the members. That needs its own design
and measurement, with the random 4 KiB case the load was added for. Reusing the loaded image at flush is not safe: the
same object can be masked by a fence without changing generation.

### NO-GO (nothing to do): whole-chunk writes, new files

They read no old data today. A new file written in split requests pays one row pull per cut chunk, which is the CAS
authority.

### Not decided here: partial writes (K257 `sparse256`)

The old bytes are needed for a full image. Building a span without them is E2 on the
[A11-G page](a11g-eligibility-design-20261208.md).

### NO-GO: avoiding the split from the mount

The kernel allows 256 pages per request (`fs.fuse.max_pages_limit`; raising it needs root on every client host). The
mount already asks for `max_write` of 4 MiB and gets 1 MiB. Asking for less does not help, because libfuse sets the page
limit from `max_write`: a scratch build with `max_write` of 7 chunks (896 KiB) still split an unaligned 1 MiB write,
into 917,488 + 131,088, still cut 8 chunks in 8 MiB, doubled the requests of page-aligned writes (8 to 16) and raised
the fully written chunks read at file offset +4 KiB from 6 to 14. The remaining way is a patch to the private libfuse
that asks for 256 pages with a `max_write` of 896 KiB: every 1 MiB write would be two requests. Not built, not measured.

## Reproduce

Scripts: `scripts/evidence/k274/probe.py`, `scripts/evidence/k274/shapes.py`, `scripts/evidence/k274/dd.py`,
`scripts/evidence/k274/whatif.py`. On a scratch copy of the tree on a Linux host. A plain `make` clones libfuse from GitHub if `deps/libfuse` is missing
(`EFS_FUSE_PREFIX=<dir>` takes an existing private build instead).

```bash
python3 scripts/evidence/k274/probe.py TREE
```

```bash
make -C TREE -j32 all efsd
```

```bash
EFS_EVIDENCE_PORTS=23400-23499 python3 scripts/evidence/k274/shapes.py TREE /data1/efs/runs/k274-shapes /tmp/k274/mnt
```

```bash
head -c 2147483648 /dev/urandom > /tmp/k274/src.bin
```

```bash
DD=gnudd EFS_EVIDENCE_PORTS=23600-23699 python3 scripts/evidence/k274/dd.py TREE /data1/efs/runs/k274-dd /tmp/k274/mnt-dd /tmp/k274/src.bin
```

`whatif.py` on a second copy of the probed tree, rebuilt, gives the scratch check. Store and mount directories must not
exist; remove them afterwards. The counts above used `MIB=128 ROUNDS=1`, with `DD=gnudd` and `DD=dd`. Probed `efs-fuse` `00d31571a962`, with the what-if `e4088ddd1bec`, `efsd`
`9e99eb2f0e32`.

## Not checked

RDMA, separate client hosts, map eviction under metadata pressure, `O_APPEND` (its own path), `mmap` writeback,
`O_DIRECT`, concurrent writer threads, packed small files, a peer write between the row pull and the PUT under the
what-if, the test suite with the what-if, and any `fsync()` time gain. The collapse at a ninth disjoint range
(`dcache_add_range` sets UNCOND, also on an entry without a base) was read but not provoked: two burst cases of 40
one-byte writes stored the right bytes and did not show whether it ran.
