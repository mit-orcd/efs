# K272: O_APPEND write() beside unpublished pwrite()s (Dec 7)

Item [K272](../k/K272.md), blocks alpha. Verdict: fix on `claude/infallible-gates-53156a`, scoped checks PASS; stops at VERIFY.

## In POSIX terms

One mount, descriptor A `pwrite()`s and extends the file, descriptor B (`O_APPEND`) `write()`s 4096 bytes, `fsync(B)`
returns 0. Expected: B's bytes after A's. Devel `2421127f5`: `st_size` 4096.

- The file holds B's 4096 bytes at offset 0, over A's first 4096. The writing mount, a second mount and a new mount
  all read that.
- A's data did reach the members: in a traced 1 MiB run all eight chunks were uploaded and their records accepted;
  only the size was published as 4096 (chunk 0 uploaded again with B's bytes).
- No call fails. A sync REPORT or close of A before the append hides it, as does the background REPORT when it
  catches up (8 x 128 KiB: red when the pwrite()s are back to back, green when the writer pauses).

## Cause

The append offset is the metadata leader's reservation, made from the sizes it has been told: published sizes and its
own reservations. A `pwrite()`'s growth is told only by a later REPORT. The client sent the reservation first, wrote
at the granted offset and set its size to the granted end. Admission (`efs_client_append_stage_enter`) published first
only for multi-chunk units, so one-chunk requests passed. `append_end_offset` (the coordinator's guess) is not on this
path: its only caller is the `SEEK_END` base of a byte-range lock.

Since `029814387` (Aug 21), the first reservation path, which sends no flush first (read from the code, not bisected by
a run). Measured red on `d552e5cf8` and `72710b74a` by the K260 session.

## Fix

A cache entry whose bytes grew the file without a reservation is marked `unreserved` until a REPORT applies them. The
append admission treats such an entry, or a queued write-back job of the file, like a pending unit: publish the file,
then reserve. Appends alone never mark an entry.

## Results

amd (gcc 15.2.0, private libfuse 3.18.3), 3 members, TCP, two mounts, `EFS_FAULTS=1`, buffered I/O, 1 GiB quota per
member, stores on local NVMe under $HOME. Tested source: devel `2421127f5` against `98c4d155f` (product change
`4cbdad8b4`; `fa64d2590` renames the mark and moves it into padding). SHA-256 prefixes, devel / fix: `efs-fuse` e5f51134559264a5 / 756a4ad6dde05d73, `efsd`
2cc79d695051dc4d / dacb9cad255cc24c, `efs-mgmt` 5dcc76c7a8eec39c / 0eb66445ce445ad2.

| Check | devel | fix |
|---|---|---|
| `tests/test_k272_append_second_fd.py 10` | FAIL: chunks, chunks+stat, piece, piece+stat, sparse, sparse+stat (120 reports) | PASS, 180 case runs (7 s per 5 rounds) |
| `tests/test_append_prepared.py` K272 block | assertion fails | PASS, also under TSan |
| `tests/test_append_stage_order.py` write-back case | assertion fails | PASS, also under TSan |

`fstat(B)` and `lseek(B, 0, SEEK_END)` before the append are right on both. `ftruncate(B)` then append is right on both.

```bash
make -j16 EFS_FAULTS=1 efs-fuse efs-mgmt tests/faults/efsd
```

```bash
TMPDIR=$HOME/tmp python3 tests/test_k272_append_second_fd.py 10
```

Clean up: the test removes its cluster directory; remove the build tree afterwards.

`make -i test` on `fa64d2590`: fails the stack frame limit of `src/meta/txn.c` (`res_cb` 12976), as devel does, and
`test_k38_swept_hint_live.py` (trigger not met; also seen in a disturbed devel run), `test_k90_unmount_enospc.py` and
`test_k102_removed_inode_flush.py` (busy unmount) and `test_b6_room_claimant.py` (`first unlink: ledger 4194304,
want 4128768`). Devel's one clean run failed only the frame limit. Repeated alone, devel fails these too:

| Test | devel | fix |
|---|---|---|
| k90, 10 runs | 2 pass, 8 busy unmount | 10 pass |
| k102, 40 runs | 31 pass, 8 busy unmount, 1 other assertion | 28 pass, 11 busy unmount, 1 `ENOSPC` |
| b6 room claimant, 25 runs alternating | 6 pass, 16 ledger, 3 other | 5 pass, 17 ledger, 3 other |

The k90 and k102 rows were taken on `98c4d155f`, the b6 row on `fa64d2590`. Another session's screen ran on amd for
part of the time.

After the rename that gave `fa64d2590`, the mounted test passes 10 rounds there and on that head merged with devel
`05819f4e8` (D92); the sliced harnesses pass on both. Binaries of `fa64d2590`: `efs-fuse` a0e82bf2a972c0ae, `efsd`
c288c321cdfc630d, `efs-mgmt` 79448a39162b5c6f. `struct dcache_ent` stays 776 bytes.

## Not fixed here: a refused REPORT (separate defect, no row yet)

`write(B, 100)` on `O_APPEND`, not yet published, then an extending `pwrite()` through A (two chunks at 100, 1000
bytes at 100, or 1000 bytes at 512 KiB), then `fsync(A)` or a second `write(B)`. The member answers
`report-receipt ... rc=-35 phase=unit` until the client gives up. Through B alone, or with `fsync(B)` between, it
passes. Reproduce with `python3 scripts/evidence/k272/refused_report.py` (about 2 minutes per failing case; exit 1). The
table below is from the script's first form on `98c4d155f`; its present form on devel gives the same for
`fsync-two-chunks` and `again-far`.

| Case | devel | fix |
|---|---|---|
| `fsync(A)`, three shapes | `EIO` after 122 s | `EIO` after 122 s |
| second `write(B)`, two chunks | `EIO` | `EIO` |
| second `write(B)`, one chunk and far | success, bytes lost | `EIO` after 122 s |

The K272 invariant therefore does not hold for "append, extending `pwrite()`, append": the fix turns silent loss into
`EIO`. One earlier run of the one-chunk shape passed on the fix, so that shape is intermittent. No row of the K
register, decision or known error was found for it (searched `phase=unit`, `REPORT_ABORTED`, append barrier).

## Limits

- A workload that alternates an extending `pwrite()` with an `O_APPEND` `write()` now publishes once per append.
- Every extending write() takes one more cache slot lock, on the path K260 measures. No rate measured.
- Every mounted case is sequential: an appender beside a thread that keeps extending the file is untested.
- Write-back job path only (the direct cache copy refused): a background REPORT between the job's upload and its size
  update would leave the entry unmarked. Not reproduced.
- Another mount's `pwrite()`s not yet published are outside this fix.
- The write-back half of the fix (the `efs_wb_pending` check, the mark in `write_chunks_no_replicate`) is covered by
  a stubbed harness only, not mounted.
- The harness's uploaded-but-unreported chunk sets the entry's fields by hand; the index sweep it runs is real.
- Not run: RDMA, direct I/O, `make test-long`, ASan and Valgrind builds.
- `tests/test_append_prepared.py --mutations` fails on devel and here (its `unit freeze` anchor is stale).
