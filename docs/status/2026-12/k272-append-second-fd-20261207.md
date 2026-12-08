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
  catches up (8 x 128 KiB: red when the pwrite()s are back to back, green when the writer pauses or traces).

## Cause

The append offset is the metadata leader's reservation, made from the sizes it has been told: published sizes and its
own reservations. A `pwrite()`'s growth is told only by a later REPORT. The client sent the reservation first, wrote
at the granted offset and set its size to the granted end. Admission (`efs_client_append_stage_enter`) published first
only for multi-chunk units, so one-chunk requests passed. `append_end_offset` (the coordinator's guess) is not on this
path: its only caller is the `SEEK_END` base of a byte-range lock.

Since `029814387` (Aug 21), the first reservation path, which sends no flush first (read from the code, not bisected by
a run). Measured red on `d552e5cf8` and `72710b74a` by the K260 session.

## Fix

A cache entry whose bytes grew the file without a reservation is marked `unsized` until a REPORT applies them. The
append admission treats such an entry, or a queued write-back job of the file, like a pending unit: publish the file,
then reserve. Appends alone never mark an entry.

## Results

amd, 3 members, TCP, two mounts, `EFS_FAULTS=1`, buffered I/O, 1 GiB quota per member, store on local NVMe under $HOME.

| Check | devel `2421127f5` | fix |
|---|---|---|
| `tests/test_k272_append_second_fd.py 10` | FAIL: chunks, chunks+stat, piece, piece+stat, sparse, sparse+stat (118 reports) | PASS, 180 case runs |
| `tests/test_append_prepared.py` K272 block | assertion fails | PASS |
| `tests/test_append_stage_order.py` write-back case | assertion fails | PASS |

`fstat(B)` and `lseek(B, 0, SEEK_END)` before the append are right on both. `ftruncate(B)` then append is right on both.

```bash
make -j16 EFS_FAULTS=1 efs-fuse efs-mgmt tests/faults/efsd
```

```bash
TMPDIR=$HOME/tmp python3 tests/test_k272_append_second_fd.py 10
```

## Not fixed here: a refused REPORT (separate defect, no row yet)

On devel: `write(B, 100)` on `O_APPEND`, not yet published, then a `pwrite()` through A that extends the file (1000
bytes at offset 100, or two chunks anywhere past it), then `fsync(A)`: `EIO` after 90 to 120 s, with no second append.
Through B alone (all `O_APPEND`), or with `fsync(B)` between, it passes. Seen on the member side:
`report-receipt ... rc=-35 phase=unit` until the client gives up.

With a second `write(B)` after it: devel returns success and loses bytes. With the fix, the `pwrite()` in the same chunk
reads back right; the one at offset 512 KiB ends in `EIO` from `write()` (the publication before the reservation is the
refused one).

## Limits

- A workload that alternates an extending `pwrite()` with an `O_APPEND` `write()` now publishes once per append.
- Every extending write() takes one more cache slot lock. No rate measured.
- Write-back job path only (the direct cache copy refused): a background REPORT between the job's upload and its size
  update would leave the entry unmarked. Not reproduced.
- Another mount's `pwrite()`s not yet published are outside this fix.
- Not run: RDMA, direct I/O, `make test-long`, sanitizer builds of the client.
