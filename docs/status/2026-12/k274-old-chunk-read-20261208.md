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

## Built (December 8): built, measured, not merged

**Verdict: FAIL against the merge rule, on time only.** The rule was a wall-time gain of the unaligned rewrite beyond
the spread, and there is none. The product change and its tests are on branch `claude/k274-skip-flush-read-13d76c`, head
`e399b021e`: **built, measured, not merged, kept for the design of the load inside `write()`.** Neither is in this tree.
The starter agreed (December 8).

**What the numbers mean.** The flush read of a covered chunk is gone (2,048 to 0). `fsync()` fell from 0.34 to 0.29 s.
Wall time is unchanged warm (5.27 to 5.31 s) and, cold, fell from 4.97 to 4.63 s with overlapping ranges. The remaining
cost is the read inside `write()` (2,048 of them, one per cut chunk), which needs its own design.

**libfuse deviation, scratch only.** The ORCD timing builds used libfuse 3.17.4 (a prefix already built on node9901)
with `make FUSE_MIN=3.17.4`, for base and head alike: no built 3.18 on those hosts. The tree's floor is unchanged.

**What changes for an application:** none of `write()`'s or `fsync()`'s bytes or return values on success. When a chunk
was written completely in pieces, the flush no longer reads the replaced chunk from the members. One side effect:
`fsync()` or `close()` no longer fails (`EIO`) because the replaced chunk cannot be read.

**What was built.** At both flush sites (`dcache_steal_dirty_budgeted`, `dcache_flush_slot_inner_budgeted`), when
`nrange == 1 && roff[0] == 0 && rlen[0] == len` on the captured ranges, no base buffer is taken and
`dcache_fetch_merge_base` gets `base == NULL`: it pulls the row, handles an absent row as before, then reads the row
once from the table for the base generation and the observation. The image sent is the snapshot. `EFS_DCACHE_TRACE`
prints `base-skip`. Replays and the load inside `write()` are unchanged.

**Why the stored bytes cannot differ:** the old code copied the owned ranges over the read data and copied that back.
With one range of the whole chunk the result is the snapshot, whatever was read. The generation and observation came
from the same one read of the row. One difference besides the error above: when the read failed against a superseded
map, the old code pulled the row again and named the newer one; now the first row is named, so the compare-and-swap can
refuse and replay.

| Earlier defect | Rule it protects | In the build |
| --- | --- | --- |
| W148/K8 | a partial load must not publish a stale base without CAS | no base byte enters the image; CAS on the pulled row |
| K130 | an unconditional rewrite over a span is refused | entry not made unconditional; the PUT names the row's span list |
| K217/D71 | bytes of a failed write are not stored | the cut shortens the range before it is captured, so the chunk is read (unit control) |
| K225 | which replay may store a whole image | `whole_seq`, `unheard`, `sent_whole` untouched; replay paths read as before |
| D23 | what happens to the body after commit | depends on the base being unconditional or not: unchanged |
| W38 | a row-only observation never authorizes a fold | the one exception, only for full coverage: every span byte is replaced by this mount's own |

### The two-mount cases of the verdict cannot skip; what replaces them

**The rule this skip depends on (K236 cache rights; a change to it must revisit the skip).** A mount buffers two writes
into one chunk only while it holds the file's cache rights, and it gives them up only after it has flushed and reported:

- `src/client/efs_fuse/delegation.c:338`: on a recall, `answer()` runs `efs_append_flush_report("delegation", ...)`;
- `src/client/efs_fuse/delegation.c:394`: only when that succeeded does it send `SURRENDER` (a failed flush sends
  `FLUSH_FAILED` and returns);
- `src/client/efs_fuse/delegation.c:544-546`: the other mount's `open()` sets `*waiting` and asks for the recall;
  `reconcile()` loops until the view no longer says another owner has the rights;
- `src/client/efs_fuse/delegation.c:1055`: without the rights, one `write()` of a file runs at a time on a mount, and
  each publishes before it returns, so two pieces never meet in one flush.

So a peer cannot write between this mount's row pull and its REPORT. Two paths are outside this: an operator's fence of
a holder that is cut off (its REPORT is then refused by the fence), and a writer that never asks for rights (D88's
`efs-bench`); for the latter the compare-and-swap is what remains, shown by the unit test below. The starter accepted
(December 8) the cases below in place of the verdict's two, on four conditions, met as follows: (a) each case asserts
that the skip happened or did not (a mount without cache rights here; a cut range and a replay in the unit test) and
compares every round's bytes on a new mount; (b) the source lines above and the `held` case's order; (c) the unit case
in which the row changes between pull and REPORT; (d) the rule named above.

`test_k274_two_mounts.py` (in `tests/` on the product branch), amd, three loopback members on TCP, fault build, 200 rounds each, every round's file
compared byte for byte on a mount made for that round: all equal.

| Case | Flushes without a data read | What it shows |
| --- | --- | --- |
| recall: A holds both halves over a live span, B opens and writes 4 KiB | 200 | the skip happens in A's flush for B's `open()` |
| held: the same, A's flush held after the row pull, then B's `open()` and write issued | 200 | `open()` does not return before the release, and A's log has its REPORT (`rc=0`) after the release when it does |
| between: B writes between A's halves | 0 | the verdict's order: A flushes the first half, which it reads for |
| shared: B holds the file open across A's halves | 0 | no cache rights: A reads |
| cold: another mount rewrites one half | 0 | a half chunk is still read |
| packed: 1,000-byte file, then two halves | 200 | packed base replaced without reading it |

Red on `alpha-1.1` code: `recall` ("did not skip"). Mutant `covered = nrange == 1`: `cold` red ("a half-chunk flush
skipped its read"; the bytes were still equal, the entry holding the loaded chunk). A cut range and a replay are
asserted to read in the unit test.

### Other tests

- `test_k274_skip_flush_read.py` (product branch, run there by `test_writer_fence_merge.py`): both flush sites; covered, absent row and
  row missing from the table make 0 data reads; one byte short at either end, two ranges and a cut range make 1. Red on
  `alpha-1.1` (1 read, want 0). Mutants red: `rlen[0] >= len - 1`, observation not taken from the row, either site
  always reading.
- In the same test, the row's generation changes after the pull and before the REPORT (a stub that accepts a REPORT only
  for the current generation), at both sites: the REPORT is refused, the production `dcache_replay_stale_ex_budgeted`
  reads the data, and its REPORT on the new generation stores the writer's bytes. Mutant red: REPORT sent
  unconditionally.
- `test_k217_shapes.py`, `test_k217_dropped_read.py`, `test_k225_patched_image.py` (14 cases),
  `test_k130_rewrite_after_span.py` (6 cases), `test_k188_flush_after_truncate.py`, `test_k257_rolling_flush.py` on
  head, amd: PASS. The new unit under valgrind memcheck: PASS.
- `make -i test` on amd (libfuse 3.18.3 prefix taken from `/home/efs/hsr/base/deps/libfuse`; `/data1/efs/deps/libfuse`
  does not exist there): `test_build_libfuse.py`, `faults/harness.py --self-test` and `test_qualify_driver.py` fail on
  base and head. Head, run beside the two-mount and sanitizer runs, also failed `test_rdma_segmented` `burst`,
  `burst-asym` and `churn` (a 250 ms bound: 710 ms); alone they pass 3 of 3 on both trees.
- `test_k171_unit_gate.py`, `test_put_window_callers.py`, `test_writer_fence_merge.py` got two stubs
  (`export_chunk_copy`, `dcache_trace_on`) so their sliced `dcache_fetch_merge_base` compiles; no assertion changed.
- Sanitizers on amd, the 23 flush-path entries including the new one: TSan 23 of 23, ASan/UBSan 23 of 23.
- `scripts/evidence/k274/shapes.py`, amd: "rewrite, 1 MiB x8, buffer 16 bytes past a page" 8 flush data reads on base,
  0 on head, warm and cold; K257 `64m` 320 to 0; every shape's bytes equal on a new mount on both.

### Time on RDMA

fcstor012 and fcstor013, two members per host (three data slots each), client on fcstor012 (shared with two members),
RDMA `mlx5_2`, buffered, leaders node1/node3 throughout, no errors. libfuse 3.17.4 with `FUSE_MIN=3.17.4` on both
sides: no built 3.18 on these hosts; not a release build. Members ran the head `efsd` for both sides. 2 GiB in 1 MiB
`pwrite()`, then `fsync()`; five alternated runs a side; seconds, median (min to max). Binaries: client base
`c4a03d41f1ec`, head `fc3d3b1f945d`, `efsd` `8989d542335d`.

| Shape | base wall | head wall | base `fsync()` | head `fsync()` | flush data reads |
| --- | --- | --- | --- | --- | --- |
| rewrite, buffer 16 bytes past a page | 5.27 (5.19 to 5.44) | 5.31 (4.97 to 5.41) | 0.34 (0.33 to 0.37) | 0.29 (0.26 to 0.32) | 2048 to 0 |
| rewrite, page-aligned (control) | 4.19 (4.14 to 4.77) | 4.64 (4.21 to 4.83) | 0.44 (0.19 to 0.49) | 0.35 (0.24 to 0.38) | 0, 0 |
| new file, unaligned (control) | 4.79 (4.60 to 5.02) | 5.01 (4.63 to 5.12) | 0.26 (0.24 to 0.27) | 0.26 (0.25 to 0.27) | 0, 0 |
| extra: cold rewrite, unaligned | 4.97 (4.70 to 5.13) | 4.63 (4.43 to 4.81) | 0.33 (0.30 to 0.35) | 0.30 (0.25 to 0.33) | 2048 to 0 |

Read counts are from one run a side of probe builds. Warm, the 2,048 reads inside `write()` remain, one per chunk
that was also read at flush. The cold rewrite (a new mount after the file was written; not the rule's shape) is about
7% faster at the median, with overlapping ranges. The controls run no changed code (no chunk reaches the condition), and
their spread, up to 0.6 s, is the noise of this setup.

### Reproduce

On the product branch (`e399b021e`): `python3 tests/test_k274_skip_flush_read.py`; and on a Linux tree built with
`make EFS_FAULTS=1 all tests/faults/efsd`, `TMPDIR` on the data volume,
`K274_ROUNDS=200 python3 tests/test_k274_two_mounts.py`. For timing, build `alpha-1.1` `fbb702284` as base and
`e399b021e` as head in `~/k274b/{base,head}`, start two members a host with `timing_host.sh start`, run
`efs-mgmt raft-mkfs`, and write the first member's address to `~/k274b/seed`.

Timing: `scripts/evidence/k274/timing.sh` (series), `scripts/evidence/k274/timing_host.sh` (members and client, `COLD=1`, `COUNT=1` with
`probe.py` builds, `CHECK=1` for the byte check), `scripts/evidence/k274/timing_write.py`.

### Not checked

A refused REPORT of a skipped flush on real daemons (no POSIX order produces it, above), a merge with the `alpha-1.1` commits
that landed during this work (`fbb702284` to `1210f4910`), a second mount on another host in the
two-mount cases, `O_APPEND`, `mmap` writeback, `O_DIRECT`, map eviction under metadata pressure, a member down during a
skipped flush, why the warm rewrite does not get faster, and an official libfuse 3.18
build for the timings.

## Load inside write() (December 9)

**Verdict: built and tested, read counts down (2,048 / 2,048 to 0 / 0 on RDMA for the unaligned rewrite), time gain NOT beyond the spread, so the merge rule is NOT met.** Branch `claude/k274-load-in-write-5129aa`
(on top of the flush-side skip `e399b021e`, merged in; the page sections above this one come from `alpha-1.1`). The merge
rule's "unaligned rewrite faster beyond the spread" is **not met**: median wall 4.25 s to 3.98 s (6%) with overlapping
ranges (see "Time on RDMA" below).

### Why the load exists, and what reads its result

`dcache_load_and_patch` reads the old chunk (one GET) on a read-cache miss when the first piece is partial and the local row
has a generation. The flush never uses that image: since W148 every flush of a non-UNCOND entry reads the base again
(`dcache_fetch_merge_base`). So the loaded bytes outside the written range are read by exactly three things before a flush:
a `read()` of the unwritten part (`efs_dcache_copy` serves a whole image only when `have_base` and the map still names the
base), the reclaim walk (it takes partial chunks only when `have_base`), and `efs_dcache_copy_kept` (a deleted file whose row
is gone). Everything else (flush, recall, replay, truncate) reads the base itself and overlays the ranges.

The state without the load already exists: a failed load, a chunk with no local row and the O_APPEND stage all leave an entry
with `have_base=0`, zeros and ranges. K274 reuses it.

### Design (a), smallest form

A first piece that is at least half a chunk and starts or ends at a chunk end, on a read-cache miss with a row, is stored
without the GET: a **lazy** entry (`have_base=0`, `lazy=1`, exactly one range, zeros elsewhere). Then:

- a later piece that touches or overlaps the range is patched in (`dcache_patch`); when the ranges cover the chunk the entry
  becomes `have_base=1`, `lazy=0`, `base_gen` unchanged (not UNCOND). It is then what a loaded entry would hold after the
  second piece, byte for byte, and the flush skip reads nothing;
- a piece that touches no part of the range is refused by `dcache_patch`; the load reads the base and folds it in under the
  first range (`dcache_merge_owned`: base, then the entry's ranges, then the piece), so no zero is ever published as the
  chunk's bytes. The 33rd disjoint range (`DCACHE_NR` is 32) collapses the entry to UNCOND, which sends the whole image: the zeros of a lazy
  entry would be sent with it, so a lazy entry never reaches it;
- everything else reads the base as it does for any sparse entry: the flush, a recall, a replay, a `read()` of the gap (the
  reader fetches the chunk and `efs_dcache_overlay` lays the range over it).

Row generation and compare-and-swap at flush are untouched: a lazy entry's `base_gen` is 0 like every sparse entry, and the
flush takes the generation and the observation from the row it pulls. No flush or replay code changed in this step.

**Which pieces defer (predicate `len * 2 >= cs && (off == 0 || off + len == cs)`).** It covers the 64 KiB half at a chunk
edge and the 1 MiB split (first piece all but the last 16 bytes). Left reading as before: a 4 KiB piece (random 4 KiB, K257
`sparse256`), a piece in the middle of a chunk, a piece under half a chunk, a chunk in the read cache (no GET to save), a
second piece that arrives after the first was flushed and dropped (a 16-byte tail on a clean chunk).

**Cost.** A deferred entry is not reclaimed by the background walk until it is covered (it skips `have_base=0`); the
pressure drain of `write()` admission flushes the file with `have_only=1`, so a lazy entry never waits for `fsync()` under
memory pressure. A gap `read()` now reads from the members each time instead of from the loaded image (one GET, the one the
load did). If the second piece never comes, the flush reads once; before, the load and the flush both read.

### Case table

| Case | What `read()` / the flush / the other mount sees | State it reduces to | Covered by |
| --- | --- | --- | --- |
| `read()` of the gap on the same mount | old bytes from the members with this mount's range over them | sparse entry (as after a failed load) | unit (copy, overlay); mounted `gapread` |
| `mmap` | cannot happen: the mount refuses `mmap()` with `ENODEV` | none | the first run of the mounted case |
| another mount opens, reads, writes (recall of cache rights) | A flushes the first half (reads the base, as it must), then patches the second half into the installed image | flushed sparse entry | mounted `peer`; unit `flush between` |
| pressure flush or `fsync()` between the pieces | reads the base once and uploads base plus first half; second half patched into the image | same | mounted `fsync`; unit |
| truncate between the pieces | the truncate flushes first, as for any dirty chunk | same | mounted `truncate` |
| second piece never comes | the flush reads the rest once (before: load and flush) | sparse entry | unit `gap`; mounted `never` |
| second piece fails | first piece stays as a range; flush as above | sparse entry | not run apart from the unit failed-load control |
| disjoint second piece, up to 40 more | base read and folded; image is base plus every write; the 33rd range collapses to UNCOND with the base in the gaps | loaded entry | unit (mutant: refusal removed, base not folded); mounted `disjoint` |
| range cut at a lost byte (K217) | `dcache_cut_at_lost` shortens the range, the chunk is not covered, the flush reads | as today | unit `cut`; `test_k217_shapes.py` |
| replay after a stale REPORT | replay reads the committed base and overlays the ranges; `whole_seq`, `unheard`, `sent_whole` untouched | as today | `test_k274_skip_flush_read.py` (changed row), K225 test |
| file unlinked while open, gap read | the ghost row stays while the file is open, so the read takes the normal path and returns old bytes | normal read | mounted `unlink` |
| row missing on an open fd (`efs_dcache_copy_kept` fallback of `read.c`) | cannot meet a lazy entry: a lazy entry is dirty, so its inode is pinned (`dcache_pin_add`, `efs_dcache_ino_pinned`) and the stage evictor refuses to drop the row (`stage_evict.c` 471, 494, 598, 827); after the flush the entry is a `have_base` image and `copy_kept` serves it | pinned row | source reading only; no test |
| append stage onto a lazy entry | adds a range as for any sparse entry; a lazy entry with more than one range refuses a further patch until the base is folded | sparse entry | not run |

### Read counts per shape (amd, probe build, TCP, three loopback members; base `6288972af`, head this branch)

`scripts/evidence/k274/probe.py` and `shapes.py` on scratch copies of each tree. Counts of old-chunk data reads, load
(inside `write()`) / flush; every file equal on a new mount on both sides. Row pulls are unchanged in every row. Times are
not usable (amd shared, load 37).

| Shape | base warm | head warm | base cold | head cold |
| --- | --- | --- | --- | --- |
| rewrite 1 MiB x8, buffer 16 bytes past a page | 8 / 8 | **0 / 0** | 0 / 8 | **0 / 0** |
| rewrite 1 MiB x8, file offset +4 KiB | 10 / 10 | 8 / 4 | 2 / 10 | 0 / 4 |
| 8 chunks, each as two 64 KiB `pwrite()` (+3 one-byte writes) | 10 / 10 | 3 / 2 | 4 / 10 | 3 / 2 |
| 4 KiB + `fsync()` (span), then two 64 KiB over it | 4 / 4 | 3 / 3 | 4 / 4 | 3 / 3 |
| K257 `64m`, 5 rewrites | 88 / 320 | **0 / 0** | | |
| K257 `sparse256`, 5 rewrites | 514 / 1280 | 514 / 1280 | | |
| rewrite one 4 KiB; page-aligned rewrite; new file (both buffers); `ftruncate(0)` shapes; nine and 40 disjoint 1-byte writes | unchanged | unchanged | unchanged | unchanged |
| A 1 byte, B 4 KiB `fsync()`, A 8 bytes | 2 / 2 | 1 / 1 | | |

Left reading, as designed: at file offset +4 KiB the first chunk of each write is a 4 KiB tail of the previous write, a
piece under half a chunk, so it loads; the 4 KiB, `sparse256` and one-byte shapes are unchanged. The remaining reads of the
8-chunk and span rows are the one-byte warm-up writes and the existing span, which are partial. The last row dropped one load
without a piece that qualifies; not explained (read-cache timing is the likely reason, not checked).

### Time on RDMA

fcstor012 and fcstor013, two members per host (three data slots each, `/data1/08` to `/data1/13`), **client on fcstor012**
(shared with two members), RDMA `mlx5_2`, buffered, leaders node1/node2 throughout, `errors=0` in every run. Private libfuse
**3.18.3 from `make libfuse`** (the committed recipe, pinned Meson and Ninja in a venv under the scratch tree; approved by
the user for this task), the same for both sides. Base `6288972af`, head this branch at `8c1994072` plus the timing-script
commit; members ran the head `efsd` for both sides. 2 GiB in 1 MiB `pwrite()` then `fsync()`; five runs a side, alternated
(base first in runs 1, 3, 5); seconds, median (min to max):

| Shape | base wall | head wall | base `fsync()` | head `fsync()` |
| --- | --- | --- | --- | --- |
| rewrite, buffer 16 bytes past a page | 4.25 (3.84 to 4.48) | 3.98 (3.88 to 4.10) | 0.26 (0.23 to 0.34) | 0.24 (0.21 to 0.25) |
| rewrite, page-aligned (control) | 3.32 (3.17 to 3.95) | 3.47 (3.26 to 3.99) | 0.21 (0.10 to 0.33) | 0.27 (0.20 to 0.39) |
| new file, unaligned (control) | 3.80 (3.64 to 3.94) | 3.85 (3.72 to 3.94) | 0.20 | 0.20 |
| 65,536 random 4 KiB writes (control) | 68.13 (65.29 to 70.18) | 66.47 (65.50 to 67.59) | 0.83 | 0.81 |
| 10 GiB sequential read through a new mount (control) | 5.57 (5.50 to 5.64) | 5.73 (5.55 to 5.86) | | |

Old-chunk reads inside `write()` / at flush (one run a side of probe builds of the same two trees, `COUNT=1`): unaligned
rewrite **2,048 / 2,048 to 0 / 0**; aligned rewrite and new file 0 / 0 on both sides. A final run a side with a byte check
(each file read back through a new mount): all equal, both sides.

**Reading.** The unaligned rewrite is 6% faster at the median and the ranges overlap (base minimum 3.84 s is below head's
maximum 4.10 s): **not beyond the spread**. `fsync()` is the same within its spread. No control is slower beyond its spread;
the aligned rewrite (+0.15 s) and the 10 GiB read (+0.16 s) are higher at the median with overlapping ranges, on code that
the head does not change on those paths. Why the removed reads do not show in the wall time was not measured. The same finding as the flush-side skip alone (December 8): fewer reads, no time gain beyond noise.

### Tests

- `tests/test_k274_lazy_load.py` (unit, sliced like `test_k274_skip_flush_read.py`, run by `test_writer_fence_merge.py`, TSan,
  ASan, leak lists): two 64 KiB halves, reversed halves, the 1 MiB split, three pieces: 0 reads inside `write()`, 0 at flush;
  PUT image equals base overlaid with the writes. Controls that read: gap (flush reads 1), 4 KiB, middle and just-under-half
  pieces (load reads), flush between (1), disjoint piece (load 1), 40 more disjoint (UNCOND with the base), cut (flush 1),
  failed load, read-cache hit, no local row. **Red on `6288972af`: "halves: 1 reads inside write(), 1 at flush; want 0 and 0";
  red on `e399b021e`: 1 and 0.** 7 mutants red: disjoint piece accepted, no end required, any size, never settled, base not
  folded, flag never set, refused piece folded. `python3 tests/test_k274_lazy_load.py [SOURCE]` runs it on another `write.c`.
- `tests/test_k274_lazy_two_mounts.py` (amd, three loopback members on TCP, fault build, 200 rounds a case, every round
  compared byte for byte on a new mount, every round asserting the trace: `lazy-store`, `lazy-settle`, `base-skip`): halves,
  split, gapread, never, fsync, peer (B reads, writes, `fsync()`s between A's pieces), unlink, truncate, disjoint. All green, no
  wrong byte. The first 200-round run stopped in `peer` with a `BrokenPipeError` of the harness janitor while `make -i test` and
  the sanitizer build ran beside it; the four remaining cases were rerun alone, 200 rounds each, green.
- Slicing tests updated for the new field and helpers only: `test_load_merge_race.py`, `test_partial_uncond.py`,
  `test_k38_stale_span_replay.py`. Green on amd or the Mac: `test_k217_shapes`, `test_k217_dropped_read`,
  `test_k225_patched_image`, `test_k130_rewrite_after_span`, `test_k188_flush_after_truncate`, `test_k257_rolling_flush`,
  `test_k274_skip_flush_read`, and every `tests/*.py` that slices a touched function.
- Sanitizers on amd, the two K274 entries: TSan 2 of 2, ASan/UBSan 2 of 2. `make -i test` on amd (system libfuse 3.18.2),
  head and `6288972af`: each has exactly two failing lines (`test_k33_setup.py`, `test_tmpdir_hygiene.py`), the same on both.
  `make docs-check`: PASS. The 200 rounds ran on the binary built before the commit that completed the `dcache_init`
initializers (a warning fix, no behaviour); `peer` and later cases ran on the rebuilt one. `py_compile` of both new tests
passed on Python 3.9.25 (fcstor012).

**Mounted-test mutants and red-before (amd, 3 rounds).** `dcache_patch` refusal removed: `disjoint round 0: WRONG BYTES:
size 655363 want 655363, first difference at 65536` (the gap holds zeros: real data loss, so the case reaches the collapse
path on real daemons). Base build (`6288972af` `write.c`): `halves round 0: 0 lazy-store lines, want 1`.
The janitor's `BrokenPipeError` in the first run: cause not established (no log of an `efs-fuse` or `efsd` exit was found).

### Not checked

A second client host; O_DIRECT; the RDMA read counts are from one run a side; the page-aligned, new-file, 4 KiB random and 10 GiB read
controls (none touch the changed path but none was measured); a second piece that fails (only the failed load); the append stage meeting a
lazy entry; map eviction under metadata pressure; `O_DIRECT`; concurrent writer threads on one chunk (the fold refusal,
`dcache_merge_owned` returning 2, is hit by a direct call in the unit test, not by a race); packed files; a mount on a
separate host. The mounted case used TCP; the timings used RDMA.

### Reproduce

`sh scripts/evidence/k274/lazy_run.sh TREE RUN` on a Linux host with FUSE, TREE built with
`make EFS_FUSE_PREFIX= EFS_FAULTS=1 all tests/faults/efsd tests/faults/fullwait-client`; `python3 tests/test_k274_lazy_load.py`
anywhere. Sanitizers: `EFS_SAN_ONLY='k274_lazy_load k274_skip_flush_read' bash tests/sanitizer_check.sh tsan|asan` from a clean
export of the tree (a tree with a fault build's `.o` files fails to link).

### Twenty pairs, unaligned rewrite only (December 9)

Pass rule, written before the run: head faster in at least 16 of 20 pairs **and** the medians apart by more than the interquartile range of
base. Sides alternate by run number (odd: base first, even: head first); the cluster formed once and no member restarted, so the metadata
leaders were the same in all 40 runs (recorded per run: `group0=node1 group2=node3`, errors 0 in every run).

Environment: fcstor012 and fcstor013, four members (two a host), 2+1, RDMA on mlx5_2, one client mount on fcstor012, libfuse 3.18.3 (private
build), 2 GiB file rewritten with 1 MiB `pwrite()`s 16 bytes past a page boundary then `fsync()`; base `6288972af`, head = this branch's
product code (`bbaa5436b` differs from the tested head only in scripts). Host load average 6.6 to 10.9 during the series.

| | median | range | IQR |
|---|---|---|---|
| base | 4.21 s | 4.09 to 4.39 s | 0.09 s |
| head | 3.88 s | 3.73 to 3.99 s | 0.08 s |

Head faster in **20 of 20** pairs; medians 0.33 s apart (3.8 times the base IQR); the two ranges do not overlap (the fastest base run, 4.09 s, is slower than the slowest head run, 3.99 s). Verdict: **PASS** on the rule above. The earlier 5-run series showed a
smaller gap (4.25 to 3.98 s, ranges overlapping); the 20-pair series is the one that decides.

### Where the rest of the gap to the aligned rewrite goes (probe build, one run, not a timing)

Probe build (`probe.py` applied) with `EFS_DCACHE_TRACE=1`, same cluster, `TRACE=1 COUNT=1 NOREAD=1 bash -s -- run phead att1`. Both rewrites read 0
chunks (`flush-data-reads=0 load-reads=0`). Per 2 GiB rewrite (2048 `write()` calls, 16384 chunks), counted from the trace in the window of each
shape:

| per 2 GiB rewrite | unaligned (16 + 1048560 bytes) | aligned (1 MiB) |
|---|---|---|
| FUSE write requests | 4096 (two per `write()`) | 2048 (one) |
| chunks inserted dirty, uploaded (`put-record`), reported (`report`), snapshotted | 16384 each (one per chunk) | 16384 each |
| 128 KiB images installed | 16271 | 15539 |
| range merges into an existing entry (`patch`) | 2048 (the one split chunk per MiB) | 0 |
| lazy entries stored / settled / flush read skipped (`base-skip`) | 2047 / 2048 / 2048 | 0 |
| chunk row lookups for the lazy decision | 2048 (mean 0.87 ms, max 6.3 ms under trace) | 0 |
| entries handed to the read cache after upload (`to-rdcache`, a pointer move) | 2048 | 0 |
| bytes copied into a chunk | 131072 per chunk, both | 131072 per chunk |

So uploads, snapshots, reports and bytes copied per chunk are the same; the flush passes are the same count. What the unaligned shape adds is,
for each of the 2048 split chunks: one extra FUSE request (the kernel splits the 1 MiB `pwrite()` at the page-shifted offset into a 16-byte and a
1048560-byte request; `k274 req` shows both), one range merge, one row lookup, and a conditional (generation) put with a read-cache hand-over instead of the unconditional put
of a fully overwritten chunk. These counts explain what differs; they do not give seconds. The traced run is slow in absolute terms (unaligned 4.46 s,
aligned 4.15 s with the probe and trace printing, so the gap there was 0.3 s, similar to the 0.66 s untraced), and the row-lookup times do not add up to the gap (2048 x 0.87 ms = 1.8 s would exceed it), so they overlap
with uploads in flight and I do not claim any one of them as the 0.66 s. The two-request split is the kernel's and is outside this row; the
remaining parts (row lookup, conditional put, read-cache hand-over) are in the change's path and were not timed separately. Not checked: a
timed run with each of them removed.
