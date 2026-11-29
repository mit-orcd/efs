# K201: after a forced unmount, accepted bytes that were lost give a shorter file, not zeros (Nov 28 and 29 2026)

Verdict: **PASS** on one host for the shapes in sections 2 to 4: where devel returned zeros below the file size, the
branch's files end before the first lost byte. **One shape still reads zeros** (a lost write below a size already
stored, `farfirst` in section 4). **[K190](../k/K190.md) is not gone** (section 8). **A new cost is measured:** while
one chunk's store stalls, `write()` waits once about 250 MiB more has been accepted (section 6). Full gate and a
multi-host cluster: **NOTRUN**. Rule: [D70](../decisions.md), built as "hold the records past the cut" (a2 of the
design). Item: [K201](../k/K201.md), blocks alpha; the rows stay the coordinator's.

Tested source, branch `claude/k201-ordered-size`: sections 2, 8 and 9, the second table of section 4 and the stall
measurement of section 6 on binaries of `dd8dd2716` (devel `a1898c463` merged), compared with devel `a1898c463`; the
scripts added for those runs are in the commit that updates this page. Sections 3, 5 and 7 and the first tables of
sections 4 and 6 at `fa2d08e6d` (devel `4e872f068` merged) or the commit named there. Devel `510e9a496` (wave 157,
protocol 9) is **not merged and not tested**. No protocol change, no sleep, no bound or existing budget raised.

## 1. The defect and the change, in POSIX terms

| Call | Condition | devel returns | Local file system | Branch returns | Stored data |
|---|---|---|---|---|---|
| `stat()`, `read()` after remount | sequential writer on a full store, forced unmount, a later chunk was stored | a size that covers the lost ranges; `read()` there: full count of zeros, no errno | the written bytes (space is reserved at `write()`) | a size that ends at or before the first lost byte; `read()` there returns 0 bytes | lost chunks never stored; chunks stored past the cut are not published and are deleted |
| `stat()`, `read()` on a second mount | writer still mounted, a lower chunk not stored yet | a size past that chunk, zeros inside | the bytes, or a shorter file | the size stops before that chunk (not when the server takes a `REPORT` in part, section 8) | none |
| `write()` | one chunk's store stalls while later chunks are stored | goes on | goes on | waits once about 250 MiB more is accepted, until that chunk is stored; no errno in an 8 s stall (section 6) | none |
| `read()` after remount | a lost overwrite of stored data | old bytes | new bytes | old bytes (unchanged) | old chunk kept |
| `read()` after remount | a lost `write()` below a size already stored | zeros | the written bytes | zeros (unchanged) | never stored |

| Piece | Rule | Where |
|---|---|---|
| the cut | the lowest byte of a file, at or past its **published size**, that this mount accepted and this `REPORT` does not publish. The `REPORT` claims no size past it, and holds the records of chunks that start at or past it (write units whole) | `src/client/write.c` `report_claim_sizes`, `dcache_unpublished_from` |
| published size | raised after a fully applied `REPORT`; set from a fresh server inode reply, replaced on a newer content epoch; lowered by this mount's truncate. Unknown or no memory: 0, which only holds more | `src/client/ops.c`, `inode_rpc.c` |
| discard | the forced unmount records each file's lowest lost byte; the report after it claims nothing past that byte | `efs_dcache_discard_dirty` |
| the wait | an `fsync()` or `close()` that waits behind held records ends `ENOSPC` on a full store, not `EBUSY`/`EIO` | `report_dirty_ino_complete` |

## 2. Mounted test (`tests/test_k201_mounted.py`; fcstor004, RDMA `mlx5_0`)

One chunk's flush is held (fault build); a second mount reads while the writer is still mounted.

| Case | devel `a1898c463`, 3 runs each | Branch `dd8dd2716` |
|---|---|---|
| `new`: new file, chunk 0 held | FAIL 3/3: size 1,048,576 with zeros | all five cases in one run: 28 of 28 started PASS, 6 runs at once (5.8 to 8.0 s); 3/3 alone (6.9 to 7.2 s) |
| `killed`: the writer is then killed | FAIL 3/3: a fresh mount sees size 1,048,576 | (as above) |
| `rewrite` (K190's shape): `O_TRUNC`, chunk 3 held | FAIL 3/3: size 1,048,576, zeros at chunk 3 | (as above); size seen while held 262,144 or 393,216 |
| `overwrite`, `hole` | PASS 3/3 (unchanged behaviour) | (as above) |

- 2 of the 30 parallel runs did not start: the runner found none of the 16 ports of one slot free (a harness limit).
- The test is new in `make test-long`. The unit case `tests/test_k201_ordered_size.py` covers the cut of a partly
  stored chunk and the forced unmount's discard.
- The test had one failure in 16 earlier runs (Nov 28): the background flusher can lose the request to store a full
  chunk (devel does too), and the test then waited for it. It now writes that chunk again. Checked on a throwaway
  build that loses the first such request for chunks 3 and 7 in every mount
  ([`dropkick.py`](../../../scripts/evidence/k201/dropkick.py)): the test of `3669ba7f9` FAIL 3/3 invocations; this
  test PASS 3/3, PASS 29/29 started 6 at once (10.2 to 12.9 s, one did not start) and 3/3 alone. The budget row (10 s)
  is for a normal build.

## 3. `ior` shape: 6 members, 1 GiB quota, 4 mounts, forced unmount (fcstor004, TCP, 3 runs each)

After the unmounts, every discarded 128 KiB range below the file's size is read on a fresh mount.

| Run | devel: zero blocks below the size, per file (ior0 to ior3) | Branch `fa2d08e6d` |
|---|---|---|
| 1 | 782, 530, 522, 622 | 0, 0, 0, 0 |
| 2 | 1171, 878, 794, 1181 | 0, 0, 0, 0 |
| 3 | 983, 593, 1305, 877 | 0, 0, 0, 0 |

- Branch: no discarded range lies below any file's size, so the check had nothing to read: each size stops before the
  first discarded chunk. Full-content reads are section 4.
- `write()` errno seen by ior: `ENOSPC` only, both builds. No `report-pressure` and no `report-admission timeout` line.
- The unmount's own whole-mount reports log `report-sync-fail`. Branch: `rc=-11` (quota), except one mount in run 1
  whose report after the discard and shutdown report ended `rc=-13` (busy). Devel: `rc=-13` on those two in every
  mount seen. `efs_fuse_destroy` ignores the first and no system call receives either.

## 4. One writer and several writers on a full store (fcstor004, RDMA)

Branch at `42cb83e9d` (before the search fix `31e45dab6` and the devel merge), devel `fea6134da`, both with the
recording script at `d932f4b6d` (sha256 `eb17505abacc…`). Counts are 128 KiB blocks below the final size, read on a
fresh mount. One run per case and build: devel's counts vary from run to run.

| Case | devel | Branch |
|---|---|---|
| `full3`, `full4`, `full6`, `seqfar` (its far write was refused), `multi6-w1-nocap` | 0 zeros | 0 zeros |
| `multi6-w2` (2 files) | 48, 0 zeros | 0, 0 |
| `multi6-w4` (4 files) | one file 40 zeros | 0 in 4 |
| `multi6-w4-nocap` | two files 80 and 16 zeros | 0 in 4 |
| `multi6-w4-nocap-q256` | three files 636, 449, 203 zeros | 0 in 4 |
| `farfirst`: a far block stored first, then sequential writes below it | 168 zeros | **168 zeros** |
| `overwrite` | 48 old blocks; `close()` `EIO` | 48 old blocks; `close()` `ENOSPC` |
| `slow`, `down` (nothing lost) | all bytes | all bytes |

Devel on fstor007 (RDMA, same day) also showed zeros: in `farfirst` (168), several `multi` cases (up to 1,033 blocks
in a file) and three of four ior files (621 to 1,012); `full4` showed 24 in one run and none in two later ones,
`seqfar` 8, 88 and 0 in three.

Again on `dd8dd2716` and devel `a1898c463` (fcstor004, RDMA, one run each):

| Case | devel | Branch |
|---|---|---|
| `full4` | 8 zeros | 0 |
| `seqfar` | 0 zeros (its far write was accepted) | 0 (its far write was refused: the shape was not reached) |
| `multi6-w2` (2 files) | 0, 0 | 0, 0 |
| `farfirst` | 176 zeros | **184 zeros** |
| `overwrite` | 48 old blocks; `close()` `ENOSPC` | 48 old blocks; `close()` `ENOSPC` |

## 5. Space taken by chunks stored past the cut

Fragment files on all stores, counted before the forced unmount and for 90 s after, members up, before any new mount
(`K201_RECLAIM=90`, branch `42cb83e9d`):

| Case | Before | Published afterwards | Count reached the published number after |
|---|---|---|---|
| `full4` | 1536 | 1296 | 1 s (80 chunks past the cut deleted) |
| `seqfar` | 1152 | 1032 | 1 s (40 chunks) |

Nothing is kept for them: the unmount revokes the mount's session and the collector deletes the unpublished bodies.
Devel does the same for its unpublished fragments (fstor007: within 2 s).

## 6. Held records and what holding costs a live writer (a2 or a1)

Nothing failing, 4 GiB quota, 5 runs per case and build, alternating (fcstor004, RDMA, script `68a6e1537f7a…`, one run at
a time). All 40 runs: every `write()`, `fsync()`, `close()` and `create` returned success;
no `report-pressure`, `report-admission timeout` or `report-sync-fail` line.

| Case | Median MiB/s devel / branch | Longest `write()` s, devel / branch | `st_size` still to appear just before `close()`, MiB, devel / branch |
|---|---|---|---|
| `seq` (control) | 157 / 157 | 0.16–0.37 / 0.25–0.58 | 151–182 / 193–230 |
| `header` (100 bytes at 0, then from 1 MiB) | 152 / 151 | 0.22–2.52 / 0.24–1.69 | 134–188 / 198–217 |
| `twoends` (two writers, `fsync()` every 0.5 s) | 131 / 130 | 1.26–2.53 / 1.17–1.54 | 39–91 / 14–55 |
| `backwards` (`fsync()` every 0.5 s) | 142 / 139 | 1.42–1.92 / 1.38–1.54 | 0 / 0 |

- `fsync()`: all succeeded on both builds; longest 2.52 s devel, 1.55 s branch.
- A second mount sees a sequentially written file's size about 50 MiB further behind (`seq`, `header`).
- `header`: the partly filled block at offset 0 is stored and published first (traced run: its `PUT` record, then the
  first size claim above 0, which is 100), so it does not hold the file back.
- Nothing failing, no pile-up was seen: the chunks held past the cut at the two forced unmounts of section 5 were 80
  and 40.

**A chunk that stays unstored while later ones are stored** (`dd8dd2716` and devel `a1898c463`, fcstor004, RDMA;
`repro.py stall`: one writer, 2 GiB in 1 MiB `write()`s, chunk 3's store held until the fault ends it after 8 s):

| | devel | Branch |
|---|---|---|
| longest `write()`, 3 untraced runs | 2.17, 0.30, 0.31 s | **6.38, 6.67, 6.69 s** |
| longest `write()`, 1 traced run | 1.43 s | 6.75 s |
| errno, `report-pressure` or `report-admission timeout` lines | none | none |
| during the hold (traced run, [`stall_timeline.py`](../../../scripts/evidence/k201/stall_timeline.py)) | after a pause of about 1 s, chunks go on being stored and published | 2005 chunks (251 MiB) stored in the first 1.5 s, none published; then no store and no `REPORT` until the release at 8.0 s |

- The writer's log shows `dcache-pressure ... failed=body` on both builds, at about 252 MiB live of a 256 to 288 MiB
  body budget (limit 384 MiB); the 2005 stored, unpublished chunks of the traced run are about those bytes. By
  reading, not traced in the run: a stored chunk's body leaves the cache only when the `REPORT` that publishes it is
  accepted (the commit path around `dcache_body_to_rdcache`, whose comment says why), so held chunks fill the budget
  and `write()` waits. The report room (8192 records, about 4095 chunks) was not reached. The budget is per mount, so
  by reading, not run, other files' `write()`s wait too.
- A stall longer than `write()`'s deadline: **not measured** (the fault ends at 8 s), neither is its errno.
- Two other ways did not keep a chunk unstored, so they say nothing about a pile-up: losing the first flush request
  of chunks 3 and 7 (`dropkick.py`, 3 runs of 2 GiB, untraced: the second mount's size passed both before `close()`;
  how long they waited is not known), and a flusher that never picks chunk 3
  ([`skip_chunk3.py`](../../../scripts/evidence/k201/skip_chunk3.py): in 3 traced runs another path stored it as the
  99th to 129th chunk; 3 untraced runs besides). In all these and in 5 plain runs per build (`repro.py strand`) every
  `write()` succeeded, longest 0.19 to 2.47 s (devel 0.25 to 2.41 s), with no `report-pressure` line; just before
  `close()` the second mount's size was 204 to 238 MB short on the branch and 63 to 119 MB on devel.
- **a2 or a1** (D70 names a1 as the fallback if the held-record memory proves bad; the decision is the
  coordinator's). Recommendation: keep a2. The memory is bounded and the wait ends with the stall. a1 would hold
  nothing in the cache but leaves chunk rows past the end of file after a discard.

## 7. A writer that stops calling

A writer writes 8 chunks, chunk 0's `PUT` is held about 6 s, then the writer makes no further call (`late`,
`late-timeout`).

| Build | A second mount sees, for 48 s |
|---|---|
| devel `fea6134da` (fstor007) | a size of 393,216 or 1,048,576 with zeros at chunk 0 |
| branch `fa2d08e6d` (fcstor004) | size 0; after the writer's `close()` all 1,048,576 bytes |

A landed `PUT` asks for no `REPORT` on either build, so the held records wait for the writer's next `write()`,
`fsync()`, `close()` or unmount. Open decision: whether a landed `PUT` below the cut should ask for one (a report-loop
change, K171's code).

## 8. K190: not gone

`read()` by client B while client A has truncated a file and is rewriting it can still return the full new length with
zero blocks inside and no errno. A local file system returns the new bytes or a shorter file. Baseline devel
`a1898c463`, branch `dd8dd2716`, fcstor004:

| Reproducer | devel | Branch |
|---|---|---|
| Mounted `rewrite` case, one chunk's flush held (section 2, RDMA) | FAIL 3/3 | PASS |
| Forced: one chunk record dropped from the `REPORT` (`read_truncate.py --parts midwrite`), 3 runs | zeros at chunk 8 in 9/9 files | zeros at chunk 8 in 9/9 files. **Not exercised by the rule**: the fault drops the record after the size is chosen |
| K017, 150 s, TCP, 6 runs each, alternating, with the send trace: reads of the new length with a zero block | 9 reads of 8 files, in 4 runs | 9 reads of 6 files, in 3 runs |

Cause of each of those 18 reads (`k017_inside.py` on the writer's log; every `REPORT` send is logged with its size
claim, its chunk records and its answer by `round_trace.py`). In 17 a range of zeros was first published more than
50 ms after the read that already saw the size past it; the 18th (devel, below) was claimed by a send that did not
carry the range. No read showed the sign of a read-path cause (all its rows published well before it).

| How the size passed the unpublished range | devel | Branch |
|---|---|---|
| the server took a `REPORT` in part: the only sends that had claimed that length were answered stale (`-14`) and carried the chunks it refused | 8 | 9 |
| a send claimed past unpublished chunks **without their records** (what the rule forbids) | 1 | 0 |

| Run, file | Zero chunks | Read, after the rewrite began | Last zero chunk applied, after the read |
|---|---|---|---|
| devel 2, `f001075` | 0-7 | 2.94 s | 0.38 s |
| devel 2, `f001547` | 0-7 | 0.57 s | 2.74 s |
| devel 4, `f001686` | 0-23 | 1.66 s | 1.71 s |
| devel 4, `f001789` (two reads) | 0-7 | 1.15, 2.58 s | 2.08, 0.65 s |
| devel 5, `f001458` | 0-7 | 0.17 s | 3.09 s |
| devel 5, `f001931` | 0-15 | 1.47 s | 1.83 s |
| devel 6, `f000706` (**no record sent**) | 0-3 | 0.05 s | 0.02 s |
| devel 6, `f001075` | 0-7 | 0.50 s | 2.75 s |
| branch 1, `f001075` (two reads) | 0-7 | 0.58, 2.37 s | 2.65, 0.86 s |
| branch 1, `f001458` (two reads) | 0-7 | 0.79, 2.52 s | 2.45, 0.71 s |
| branch 1, `f002306` | 0-7 | 2.46 s | 0.80 s |
| branch 3, `f002190` | 0-7 | 0.48 s | 2.77 s |
| branch 4, `f002073` (two reads) | 0-7 | 0.61, 1.32 s | 2.63, 1.92 s |
| branch 4, `f001840` | 0-7 | 2.45 s | 0.79 s |

- devel 6, `f000706`: a send answered 6 ms before the read claimed 3,304,629 bytes and carried chunks 24 and 25 only;
  chunks 0 to 23 were in another send, answered 19 ms after the read. One case in 6 runs. The analyzer first called it
  undecided because of that 19 ms; it now tests the claims before the timing.
- The other saved mismatches of the 12 runs (33 devel, 25 branch) are shorter than the version being written and hold
  no all-zero 128 KiB block. They were not examined further.

How the size gets out of a `REPORT` taken in part: the server packs each chunk record on its own and puts that
`REPORT`'s size claim on each (`host_pub_pack_inner`, `src/server/raft_host.c`); applying a record raises the size to
the claim (`publish_inner_as`, `src/meta/meta_apply/publish.c`); a record whose base no longer matches is refused
alone and the others commit (`host_report_once`). A learns `-14`, fetches and sends the refused chunks again. A
`REPORT` with a size and no chunk record changes nothing (`host_report_once`, `count == 0`), so the client cannot send
the size by itself afterwards, and it cannot lower a claim for a refusal it does not know of yet. A fix belongs in the
server (a `REPORT` raising no size past a record it refuses); none was designed or built. Why those records are refused
after the `ftruncate()` was not examined.

Earlier baselines, superseded: devel `9265e5116` and branch `757c2d8dd`, 6 runs each: 4 and 4 reads, all from a
`REPORT` taken in part. Before that (devel `fea6134da`), untraced and then partly traced runs showed such reads on both
builds.

## 9. Other checks

- fcstor004, `dd8dd2716`, gcc 11.5, Python 3.9.25: build with no compiler warning that devel `a1898c463` does not also
  give; 15 report-path unit tests PASS (`k188_written_end`, `k201_ordered_size`, `k122_report_loop`,
  `report_retry_eof`, `report_units_fast`, `k171_unit_gate`, `k171_held_unit_deadline`, `k38_report_bound`,
  `pub_units`, `append_prepared`, `pressure_cohort`, `report_pressure`, `report_resolved_retry`, `report_span_base`,
  `k38_stale_span_replay`); `py_compile` of the changed tests and scripts; `k171_unit_gate` and `k122_report_loop`
  with `EFS_TEST_TSAN=1`: PASS, no ThreadSanitizer warning.
- Mac: the tests that compile parts of `write.c` PASS, except `test_meta_flush_batch`, which fails to compile on devel
  `a1898c463` too (`pthread_condattr_setclock` under `-std=c99`), and `test_u1_flush_direct_mounted`, which needs
  arguments and a built tree (not run). `make docs-check` and `tests/test_make_test_recipe.py` (budgeted gate 1674 s of 1750 s): PASS.
- `make test`: **NOTRUN** on this head. Last run at `42cb83e9d`: 731 commands, 0 failures, 3 not run for host limits;
  that run had no socket filter, so its test daemons may have listened on ephemeral loopback ports outside the host's
  range (not checked).

## 10. Not covered

| Call | Condition | What it can return |
|---|---|---|
| `read()` after a forced unmount | a lost `write()` below a size already stored: far block first; a second writer of the same mount further along once its bytes are published (N-to-1 shared file from one mount) | zeros, no errno |
| same | a lost write into a never-stored gap below the stored end inside one 128 KiB block | zeros |
| same | a granted `O_APPEND` end that is still owed | not examined |
| same, and on a second mount | a file written by several mounts at once: one mount's cut does not bound another's claim | zeros |
| `read()` by another client, and after a forced unmount | a `REPORT` the server takes in part: the size is applied, refused chunks are resent (section 8). Zeros until the resend is applied (seen, up to 3.1 s after a read); if the resend is lost on a full store, zeros that stay (by reading, not run) | zeros, no errno |
| `read()` by another client | a full 128 KiB chunk whose flush request the background flusher loses (devel does too): stored by a later full-chunk `write()` (one chunk per request, first in table order), the dirty limit, `fsync()` or `close()`; with this rule the size stays before it. Not part of this change | the shorter file |
| same | an abandoned record (writeback error), or a cache entry owned by a writer state, which the cut search skips | later bytes may publish past it |
| `fsync()`, `close()` | a held round that ends busy inside its wait or flush | `EIO`, as before |
| `fsync()` | a writer at lower offsets that never stops: each round may find a new byte below | `EIO` after 16 rounds (not reproduced: `twoends`, `backwards`) |
| `stat()` | this mount's truncate racing a late reply of an older report (no path found by reading) | the published size too high |
| `write()` | a chunk's store stalls longer than the call's deadline while held chunks fill the cache or the report room (section 6) | not measured; by reading `EBUSY` for the report room |

The metadata cost of the per-file table was not measured on its own.

## 11. Reproduce

Scripts: [`scripts/evidence/k201/repro.py`](../../../scripts/evidence/k201/repro.py),
[`scripts/evidence/k201/after_unmount.py`](../../../scripts/evidence/k201/after_unmount.py),
[`scripts/evidence/k201/ior.sh`](../../../scripts/evidence/k201/ior.sh),
[`scripts/evidence/k201/k017_inside.py`](../../../scripts/evidence/k201/k017_inside.py),
[`scripts/evidence/k201/round_trace.py`](../../../scripts/evidence/k201/round_trace.py),
[`scripts/evidence/k201/stall_timeline.py`](../../../scripts/evidence/k201/stall_timeline.py),
[`scripts/evidence/k201/dropkick.py`](../../../scripts/evidence/k201/dropkick.py),
[`scripts/evidence/k201/skip_chunk3.py`](../../../scripts/evidence/k201/skip_chunk3.py).

From the repo root of the commit, Linux with libfuse 3 (`EFS_FUSE_PREFIX` names a private prefix). Members run on
127.0.0.1; `K201_PORTS` / `EFS_EVIDENCE_PORTS` bound the listeners. Output stays outside Git.

```
make -j16 all tests/faults/efsd tests/faults/fullwait-client
python3 tests/test_k201_ordered_size.py
EFS_EVIDENCE_PORTS=18200-18299 python3 scripts/evidence/k185/gate_ports.py tests/test_k201_mounted.py
TMPDIR=<dir> K201_PORTS=18200-18299 python3 scripts/evidence/k201/repro.py $PWD full3 full4 full6 seqfar farfirst overwrite slow down
TMPDIR=<dir> K201_PORTS=18200-18299 python3 scripts/evidence/k201/repro.py $PWD multi6-w1-nocap multi6-w2 multi6-w4 multi6-w4-nocap multi6-w4-nocap-q256
TMPDIR=<dir> K201_PORTS=18200-18299 K201_RECLAIM=90 EFS_GC_DBG=1 python3 scripts/evidence/k201/repro.py $PWD full4 seqfar
TMPDIR=<dir> K201_PORTS=18200-18299 python3 scripts/evidence/k201/repro.py $PWD late late-timeout seq header twoends backwards
TMPDIR=<dir> K201_PORTS=18200-18299 python3 scripts/evidence/k201/repro.py $PWD strand stall      # section 6
EFS_DCACHE_TRACE=1 TMPDIR=<dir> K201_PORTS=18200-18299 python3 scripts/evidence/k201/repro.py $PWD stall
python3 scripts/evidence/k201/stall_timeline.py <dir>/efs-k201-stall-*/stall/mnt-w.log
(cd <copy> && python3 <repo>/scripts/evidence/k201/dropkick.py && make -j16 all tests/faults/efsd tests/faults/fullwait-client)   # section 2
(cd <copy> && python3 <repo>/scripts/evidence/k201/skip_chunk3.py && make -j16 all tests/faults/efsd tests/faults/fullwait-client)
cp -a $PWD <copy> && (cd <copy> && python3 <repo>/scripts/evidence/k201/after_unmount.py)
K201_RDMA= bash scripts/evidence/k201/ior.sh <copy> <run dir>     # ior 4.0.0 and mpiexec under $HOME, see the script
make -j16 EFS_FAULTS=1 tests/faults/efsd efs-fuse efs-mgmt        # in a second copy, for the forced K190 case
python3 scripts/evidence/k185/read_truncate.py --work <empty dir> --parts midwrite
(cd <copy> && python3 <repo>/scripts/evidence/k201/round_trace.py && make -j16 all tests/faults/efsd)   # section 8: log every send
EFS_DCACHE_TRACE=1 python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k17/c1_one_host.py --seconds 150 --work <empty dir>   # in that copy
python3 scripts/evidence/k201/k017_inside.py <dir> ... $PWD/scripts/evidence/w125/w125_concurrent.py
python3 scripts/evidence/s6/k17_ab_report.py <dir> <dir>.log fixed new 1 $PWD/scripts/evidence/w125/w125_concurrent.py > <dir>.report
python3 scripts/evidence/k185/k17_past_end.py <parent of SRC-N dirs> $PWD/scripts/evidence/w125/w125_concurrent.py
```

Host: fcstor004, Linux 5.14.0-687.39.1.el9_8, 24 CPUs, 250 GB, XFS `/tmp` (`/dev/md0`), `mlx5_0`. Members use the
harness's buffered file stores under the run's `TMPDIR`; each case sets its own quota. Cleanup: the harnesses unmount
and stop their members; delete the run directories.

| Binary (sha256, first 16) | `efs-fuse` | `efsd` or `tests/faults/efsd` |
|---|---|---|
| devel `fea6134da` | `650d84a038769475` | faults `eedadc36172408fc` |
| devel fault build | `388ebe595489dac4` | faults `7416104d56dcb44f` |
| branch `42cb83e9d` | `939ab3debdf731f5` | `6b8d9e28…`, faults `091003ac619dbe3a` |
| branch `fa2d08e6d` | `65d7308b2f7affcc` | `c837bd979430d5ef`, faults `f17102904640a695` |
| branch `fa2d08e6d` fault build | `f6ceab40020e0a7a` | - |
| devel `9265e5116` | `97532e43be19` | `1681ad670bba`, faults `52ba4f1ad2c5` |
| devel `9265e5116` with the send trace | `19abe16a143b` | `cff63d7a9508`, faults `8e5888c31342` |
| devel `9265e5116` fault build | `82228a31ae79` | faults `388a791908e6` |
| branch `757c2d8dd` | `125d9dccddea` | `21c8e329c85f`, faults `866386bf51c1` |
| branch `757c2d8dd` with the send trace | `d6ad92635158` | `70dcd48ac0fe`, faults `c4d3f391fd74` |
| branch `757c2d8dd` fault build | `9d402320f1f5` | faults `385f3a1afcc1` |
| devel `a1898c463` | `b9ad9caabf51` | `62d213d6dad1`, faults `ec68973fe5f9` |
| devel `a1898c463` with the send trace | `da30a8c28f85` | `4c133b62b776`, faults `a85af318bdc2` |
| devel `a1898c463` fault build | `f97c97afda86` | faults `3fab2854e0a1` |
| devel `a1898c463`, `dropkick.py` / `skip_chunk3.py` | `c5d2ffaafb91` / `6532c683d223` | - |
| branch `dd8dd2716` | `398b48f10902` | `838a7a449a16`, faults `85fe500575e6` |
| branch `dd8dd2716` with the send trace | `567840e42958` | `97856498ae96`, faults `71a8b0072879` |
| branch `dd8dd2716` fault build | `10d8e7a90089` | faults `a50da7d6f77a` |
| branch `dd8dd2716`, `dropkick.py` / `skip_chunk3.py` | `4bd1ab07b326` / `f208f36dce0c` | - |

The devel trees take the branch's `scripts/evidence/k201/repro.py` and `tests/test_k201_mounted.py` (devel
`9265e5116` also `scripts/evidence/k185/{gate_ports,read_truncate}.py`). The runs of Nov 29 were one at a time except
the mounted test's parallel runs; `repro.py` and the mounted test used RDMA (auto, `mlx5_0`), K017 TCP.

Raw logs, outside Git on the author's Mac, listed in `/Users/mike/efs-artifacts/k176-20261128/SHA256SUMS`:
`k201/round1-fea6134da.tar.gz` (`c438c2c2b622c68a…`), `k201/round2-fea6134da-and-branch-c0072acdd.tar.gz`
(`e32a78f8c1ce8ebf…`), `k201/k201-fcstor004-logs-20261129.tar.gz` (`76c8dd8ccccc1f88…`: every fcstor004 run of this
page from `fa2d08e6d` on, logs without member stores).
