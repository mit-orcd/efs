# K201: after a forced unmount, accepted bytes that were lost give a shorter file, not zeros (Nov 28 2026)

Verdict: **PASS** on one host for the shapes in sections 2 to 4: where devel `fea6134da` returned zeros below the file
size, the branch's files end before the first lost byte. **One shape still reads zeros** (a lost write below a size
already stored, `farfirst` in section 4). **[K190](../k/K190.md) is not gone** (section 8). Full gate and a multi-host
cluster: **NOTRUN**. Rule: [D70](../decisions.md), built as "hold the records past the cut" (a2 of the design). Item:
[K201](../k/K201.md), blocks alpha; the rows stay the coordinator's. In the K190 runs the size passes unstored chunks
by another way, which this change does not close: [a `REPORT` the server takes in part](#8-k190-not-gone).

Tested source, branch `claude/k201-ordered-size`: sections 2 and 8 and the second run of section 4 at `757c2d8dd`
(devel `9265e5116` merged), compared with devel `9265e5116`; sections 3 to 7 at `fa2d08e6d` (devel `4e872f068` merged)
or the commit named there, before that merge. No protocol change, no sleep, no bound or budget raised.

## 1. The defect and the change, in POSIX terms

| Call | Condition | devel returns | Local file system | Branch returns | Stored data |
|---|---|---|---|---|---|
| `stat()`, `read()` after remount | sequential writer on a full store, forced unmount, a later chunk was stored | a size that covers the lost ranges; `read()` there: full count of zeros, no errno | the written bytes (space is reserved at `write()`) | a size that ends at or before the first lost byte; `read()` there returns 0 bytes | lost chunks never stored; chunks stored past the cut are not published and are deleted |
| `stat()`, `read()` on a second mount | writer still mounted, a lower chunk not stored yet | a size past that chunk, zeros inside | the bytes, or a shorter file | the size stops before that chunk (not when the server takes a `REPORT` in part, section 8) | none |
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

| Case | devel `fea6134da`, 3 runs each | Branch `fa2d08e6d` |
|---|---|---|
| `new`: new file, chunk 0 held | FAIL 3/3: size 1,048,576 with zeros | all five cases: PASS 40/40 under 4 runs in parallel and 3/3 alone |
| `killed`: the writer is then killed | FAIL 3/3: a fresh mount sees size 1,048,576 | (as above) |
| `rewrite` (K190's shape): `O_TRUNC`, chunk 3 held | FAIL 3/3: size 1,048,576, zeros at chunk 3 | (as above) |
| `overwrite`, `hole` | PASS 3/3 (unchanged behaviour) | (as above) |

The test is new in `make test-long`. The unit case `tests/test_k201_ordered_size.py` covers the cut of a partly stored
chunk and the forced unmount's discard.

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
- Pile-up: report room was never short. The chunks held past the cut at the two forced unmounts of section 5 were 80
  and 40 (160 and 80 records of 8192). **a2 is kept; nothing seen calls for a1.**
- By reading, not run: held records stay charged to the mount-wide report room (8192 records, about 4095 chunks, 512 MiB
  at 128 KiB). One chunk whose `PUT` stays unanswered while later chunks keep landing fills it (about 3 s at the rates
  above); then every `write()` and `create` of the mount waits, and after 30 s returns `EBUSY`. Devel publishes the
  later records and does not wait there.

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
zero blocks inside and no errno. A local file system returns the new bytes or a shorter file. In the runs below the
zeros ended when A's resend was applied, 0.45 to 3.12 s after the read.

| Reproducer | devel `9265e5116` | Branch `757c2d8dd` |
|---|---|---|
| Mounted `rewrite` case, one chunk's flush held (section 2, RDMA) | FAIL, see section 2 | PASS, see section 2 |
| Forced: one chunk record dropped from the `REPORT` (`read_truncate.py --parts midwrite`), 3 runs | zeros at chunk 8 in 9/9 files | zeros at chunk 8 in 9/9 files. **Not exercised by the rule**: the fault drops the record after the size is chosen |
| K017, 150 s, TCP, 6 runs each, alternating, with the send trace: reads of the new length with a zero block | 4 reads of 4 files, in 4 runs | 4 reads of 3 files, in 2 runs |

Cause of each of those 8 reads (`k017_inside.py` on the writer's log; every `REPORT` send is logged with its size
claim, its chunk records and its answer by `round_trace.py`):

| Cause | devel | Branch |
|---|---|---|
| the size B got covered an unpublished range: the only sends that had claimed that length before the read were answered stale (`-14`), and the server had refused chunks inside the zeros | 4 | 4 |
| a send claimed past an unpublished chunk without carrying its record (the rule broken) | 0 | 0 |
| every zero chunk was applied before the read (size right, rows missing for another reason, such as the read path) | 0 | 0 |

| Run, file | Zero chunks | Read, after the rewrite began | Last zero chunk applied, after the read |
|---|---|---|---|
| devel 1, `f002190` | 0-7 | 1.89 s | 1.36 s |
| devel 3, `f001550` | 8-15 | 1.47 s | 1.78 s |
| devel 4, `f001478` | 0-7 | 2.56 s | 0.67 s |
| devel 5, `f001075` | 0-7 | 0.36 s | 2.87 s |
| branch 3, `f001840` | 0-7 | 0.13 s | 3.12 s |
| branch 3, `f001840` (a second read) | 0-7 | 2.44 s | 0.80 s |
| branch 3, `f001075` | 0-7 | 1.07 s | 2.18 s |
| branch 6, `f001550` | 0-15 | 2.85 s | 0.45 s |

The other saved mismatches of the 12 runs (42 devel, 44 branch) hold no all-zero 128 KiB block: they are shorter (41
and 43) or longer (1 and 1) than the version being written. They were not examined further.

How the size gets out: the server packs each chunk record of a `REPORT` on its own and puts that `REPORT`'s size claim
on each (`host_pub_pack_inner`, `src/server/raft_host.c`); applying a record raises the size to the claim
(`publish_inner_as`, `src/meta/meta_apply/publish.c`); a record whose base no longer matches is refused alone and the
others commit (`host_report_once`). A learns `-14`, fetches and sends the refused chunks again. A `REPORT` with a size
and no chunk record changes nothing (`host_report_once`, `count == 0`), so the client cannot send the size by itself
afterwards, and it cannot lower a claim for a refusal it does not know of yet. A fix belongs in the server (a `REPORT`
raising no size past a record it refuses); none was designed or built. Why those records are refused after the
`ftruncate()` was not examined.

Before the merge of `9265e5116` (devel `fea6134da`, branch `fa2d08e6d`): untraced K017 runs gave such reads in 3 files
in 2 of 5 devel runs and 6 files in 4 of 6 branch runs, cause not recorded; 4 later traced runs each gave 9 branch
reads in 3 runs and 2 devel reads in 2 runs, all with chunks refused in a `REPORT` the server took in part. A first
version of the analyzer looked only at successful sends and is not used.

## 9. Other checks (fcstor004, `fa2d08e6d`, gcc 11.5, Python 3.9.25)

- 13 sliced report-path unit tests (`k201_ordered_size`, `append_prepared`, `k122_report_loop`, `k171_unit_gate`,
  `k171_held_unit_deadline`, `k188_written_end`, `k38_stale_span_replay`, `pub_units`, `pressure_cohort`,
  `report_pressure`, `report_resolved_retry`, `report_retry_eof`, `report_span_base`): PASS.
- ThreadSanitizer, `k171_unit_gate` and `k122_report_loop`: PASS.
- The new test also passed 16 of 16, 8 copies at once (5.8 to 7.9 s; its budget row says 10 s).
- `make docs-check` and `tests/test_make_test_recipe.py` (budgeted gate 1633 s of 1750 s): PASS on the Mac.
- `make test`: 731 commands, 0 failures, 3 not run for host limits, at `42cb83e9d`; **not run** on the merged head. That
  run had no socket filter, so its test daemons may have listened on ephemeral loopback ports outside the host's range
  (not checked).

## 10. Not covered

| Call | Condition | What it can return |
|---|---|---|
| `read()` after a forced unmount | a lost `write()` below a size already stored: far block first; a second writer of the same mount further along once its bytes are published (N-to-1 shared file from one mount) | zeros, no errno |
| same | a lost write into a never-stored gap below the stored end inside one 128 KiB block | zeros |
| same | a granted `O_APPEND` end that is still owed | not examined |
| same, and on a second mount | a file written by several mounts at once: one mount's cut does not bound another's claim | zeros |
| `read()` by another client, and after a forced unmount | a `REPORT` the server takes in part: the size is applied, refused chunks are resent (section 8). Zeros until the resend is applied (seen, up to 3.12 s after a read); if the resend is lost on a full store, zeros that stay (by reading, not run) | zeros, no errno |
| `read()` by another client | a full 128 KiB chunk whose flush kick is dropped (section 2): not sent until the next full-chunk `write()`, `fsync()` or `close()`; with this rule the size stays before it. Not part of this change | the shorter file |
| same | an abandoned record (writeback error), or a cache entry owned by a writer state, which the cut search skips | later bytes may publish past it |
| `fsync()`, `close()` | a held round that ends busy inside its wait or flush | `EIO`, as before |
| `fsync()` | a writer at lower offsets that never stops: each round may find a new byte below | `EIO` after 16 rounds (not reproduced: `twoends`, `backwards`) |
| `stat()` | this mount's truncate racing a late reply of an older report (no path found by reading) | the published size too high |
| `write()` | held records fill the report room (section 6) | `EBUSY` |

The metadata cost of the per-file table was not measured on its own.

## 11. Reproduce

Scripts: [`scripts/evidence/k201/repro.py`](../../../scripts/evidence/k201/repro.py),
[`scripts/evidence/k201/after_unmount.py`](../../../scripts/evidence/k201/after_unmount.py),
[`scripts/evidence/k201/ior.sh`](../../../scripts/evidence/k201/ior.sh),
[`scripts/evidence/k201/k017_inside.py`](../../../scripts/evidence/k201/k017_inside.py),
[`scripts/evidence/k201/round_trace.py`](../../../scripts/evidence/k201/round_trace.py).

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

The trees of devel `9265e5116` take the branch's `scripts/evidence/k185/{gate_ports,read_truncate}.py`,
`scripts/evidence/k201/repro.py` and `tests/test_k201_mounted.py`. A build with 8 jobs ran on the host during part of
the section 8 K017 runs.

Raw logs, outside Git on the author's Mac, listed in `/Users/mike/efs-artifacts/k176-20261128/SHA256SUMS`:
`k201/round1-fea6134da.tar.gz` (`c438c2c2b622c68a…`), `k201/round2-fea6134da-and-branch-c0072acdd.tar.gz`
(`e32a78f8c1ce8ebf…`), the fcstor004 logs not yet archived
