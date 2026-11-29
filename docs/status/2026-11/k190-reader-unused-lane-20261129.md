# K190: `read()` returned zeros for a chunk written but not yet applied on an unused lane

**Tested: `3154d2206` on `claude/k190-reader-unused-lane` (fix `e2a28cc55`, devel `d7529ac5a` merged), against that devel's `src/`. Verdict: PASS for this cause on intel2 (gcc 14.3.1), TCP, 3 members on one host, buffered I/O; gate (`make test-all`), sanitizers, RDMA and several hosts NOTRUN. K190 itself stays open: this fixes the reader only.** Row: [K190](../k/K190.md). Server only; no wire, log or store change.

## In POSIX terms

Client A `write()`s past the end of a file and the cluster decides the write is committed. Before every part of it is applied, client B `read()`s a 131072-byte chunk of it: B got 131072 bytes of zeros, no `errno`, below the size `stat()` reports. POSIX allows the old end of file or the new bytes. It happened with no fault injected (4 reads), and lasted as long as the part stayed unapplied (75 s watched, injected). With the fix `read()` waits and, if the part cannot be applied, returns `EBUSY` after 9.7 s; devel already did that for the other half of the chunks.

## Cause

`host_getchunks_collect` (`src/server/raft_host.c`) skipped every lane not set in the inode's `active_lanes` before it looked for a staged (decided, unapplied) publication. A lane in the other metadata group is activated by its own log entry before any publication. A lane in the inode's group gets its bit only from the commit itself, so its stage sat behind a bit still clear.

## Fix

- An inactive lane of the inode's group is read like an active one when a publication pins the inode (`efs_meta_pub_pinned`: one prefix scan per pass over the window, only if such a lane is in range). Every stage's transaction also writes a pin on the inode shard, and only `TXN_RETIRE`, proposed after every `RESOLVE` applied, removes it (by reading).
- The final authority check of `server_raft_host_getchunks` also compares `active_lanes`: a lane first used while the window was read makes it capture the window again (4 attempts, then BUSY, as for the other fields).
- An inactive lane of the other group is still skipped and its group is not contacted.

## Mounted proof, injected

`stuck_stage.py stuck-extend`: A `fsync()`s 1 MiB, B reads the whole file once, A `pwrite()`s 1 MiB behind it and `fsync()`s; every member refuses one record's stage at apply (`late_loss_hooks.py`). Chunk 8 is on a lane of the inode's group, chunk 9 on one of the other group; neither lane was used before. D is a mount that had not touched the file. C acts after the 75 s of reads. One run a cell.

| | devel, chunk 8 | fix, chunk 8 | devel, chunk 9 | fix, chunk 9 |
|---|---|---|---|---|
| B `read()`, for 75 s | **zeros**, no error, 0.02 s | `EBUSY` after 9.69 s, every attempt | `EBUSY` 9.69 s | `EBUSY` 9.69 s |
| D `read()` | **zeros** | `EBUSY` 9.69 s | `EBUSY` 9.70 s | `EBUSY` 9.70 s |
| `stat()` size | 2097152 | 2097152 | 2097152 | 2097152 |
| C `ftruncate(4096)` | `EBUSY` 8.00 s | `EBUSY` 8.00 s | `EBUSY` 8.00 s | `EBUSY` 8.00 s |
| C `pwrite()` + `fsync()` into the chunk | `EIO` 60.01 s | `EIO` 19.36 s | `EIO` 19.37 s | `EIO` 19.37 s |
| A `fsync()` | `EIO` 30.00 s | `EIO` 17.73 s | `EIO` 17.73 s | `EIO` 17.73 s |
| A `close()` | `EIO` 30.00 s | `EIO` 30.00 s | `EIO` 30.00 s | `EIO` 30.00 s |
| Refusal removed: B reads new after | 0.78 s | 3.21 s | 0.17 s | 4.83 s |

The last row is recovery's retry timing: chunk 9 runs the same code on both trees and gave 0.17 and 4.83 s.

**Behaviour change to note:** on the inode group's lanes, writers now get `EIO` sooner (17.7 s for A, 19.4 s for C; devel 30 s and 60 s), the same times both trees give on the other group's lanes. The client path behind it was not traced. A stage that stays unapplied for longer than that but does apply was not run.

## No injection: does it happen by itself?

`extend_reader.py 120`: A writes new files of 8 MiB in 1 MiB `pwrite()`s with an `fsync()` after each, so every write is the first use of its lanes; B `stat()`s and `read()`s what the size grew by. Random content. Plain builds.

| Run | files | B reads | reads with zeros | zero bytes | `read()`/`fsync()` errors, other wrong bytes, files wrong at the end |
|---|---|---|---|---|---|
| devel 1 | 221 | 1768 | **4** | 1048576 | 0 |
| devel 2 | 225 | 1800 | 0 | 0 | 0 |
| fix 1 | 222 | 1764 | 0 | 0 | 0 |
| fix 2 | 210 | 1670 | 0 | 0 | 0 |

Each of the 4 devel reads had 262144 zero bytes between the first and last block of a three-chunk span: chunks 56 and 58 in three files, 40 and 42 in one (for example `f139`: `pread(1048576, 7340032)`, zero blocks 7340032 to 7729152). Even chunk numbers are lanes of the inode's group. So the window between two `RESOLVE`s is real on a healthy cluster. The rate is low (4 of 3568 reads, all in one run), so the two fix runs are weak evidence by themselves; the injected case carries the claim. The fix runs made slightly fewer reads than `fsync()`s (1764 of 1776, 1670 of 1680), devel as many; not examined.

## Cost to a small file

`small_read.py 1500 3`: 1500 files of 4 KiB, then three fresh mounts each open, read and close every file once. Three runs a tree, alternating.

| | per-file median, ms (9 passes) | mean of the pass means, ms |
|---|---|---|
| devel | 4.633 to 4.694 (median 4.662) | 4.795 |
| fix | 4.611 to 4.720 (median 4.661) | 4.796 |

No difference visible at this size. The scan's cost on a large metadata store (many segment files) was not measured. While a file is pinned, each pass reads up to 32 more chunks (two point reads each).

## Unit cases

`test_getchunks_collect_retry.py`: a committed stage on an unused lane of the inode's group gives BUSY; an undecided one is noted for the recheck; the other group's lane is neither scanned, read nor contacted; without a pin one scan covers the window and active lanes are still returned; with a pin only the inode group's 32 lanes are read; a failed scan fails the read. `test_stage3_getchunks_proofs.py`: an `active_lanes` change during the window repeats it. Five mutants (branch dropped, widened to both groups, no pin gate, scan per chunk, no recheck) each fail an assertion.

`make test` on VM efs1 (Fedora 42, aarch64): rc 0 at `e2a28cc55` (482 s). `test_txn_stack_frames.py` PASS there.

## Not covered

- Other places also pass over inactive lanes (`grep 'active_lanes &' src`: `append*.c`, `lanes.c`, `pins.c`, `tsweep.c`, `packer.c`, `query_disk_incremental.h`, three more in `raft_host.c`). Whether any of them can meet a stage on an unused lane was not examined.
- A window with one mapped chunk is collected once, as on devel; atomicity of a multi-chunk `write()` as one `read()` sees it was not tested.

## Reproduction

intel2, x86_64, kernel 6.12.0-211.67.1.el10_2, gcc 14.3.1, Python 3.12.15, 8 CPUs, FUSE, TCP on 127.0.0.1, project CFLAGS. Trees from `git archive 3154d2206`; "devel" is that tree with `src/server/raft_host.c` from `d7529ac5a` (its only `src/` or `include/` difference).

```sh
# each tree
make -j8 efsd efs-fuse efs-mgmt tests/faults/efsd
python3 scripts/evidence/k190/extend_reader.py 120
python3 scripts/evidence/k190/small_read.py 1500 3
# stuck cases: in a copy of each tree
python3 scripts/evidence/k190/late_loss_hooks.py . && make -j8 efsd efs-fuse efs-mgmt tests/faults/efsd
python3 scripts/evidence/k190/stuck_stage.py stuck-extend
K190EV_RESOLVE_ODD=1 python3 scripts/evidence/k190/stuck_stage.py stuck-extend
```

On a shared host, confine the harness's ports with a `sitecustomize.py` on `PYTHONPATH` that redirects `bind()` to port 0 (18800 to 18899 here); each command was bounded to under 300 s. The scripts remove their clusters.

Binaries (sha256, first 16: `efsd`, `efs-fuse`, `tests/faults/efsd`): devel `dbced597b080d951` `2fc3057a20cd4635` `ebc6116b7974e6ea`; fix `ab3fddd9beb9c587` `caf6b2631bdbf00e` `8033f9641294cd58`; devel with hooks `8cf5340733a8d226` `00b63b1b87d259ed` `213d2b576b7c4fdf`; fix with hooks `467079970d2f6c44` `3b578c6b261198a6` `52baa67d49cdd792`.

Raw logs and runner scripts, on the author's Mac: `~/efs-artifacts/k190-reader-20261129/` (`SHA256SUMS` sha256 `8a7b88f0b0a4c77d940928ba9e8f4193355ce9399ce847b8999d4ed921482330`; `intel2-logs.tar.gz` sha256 `fe5fecfefe8b136f1cc80c39273dcfc25db869055f18002e865fe1dacf48c7d0`; `logs/failed-nofaults/` inside holds a first series that did not start: the plain trees lacked `tests/faults/efsd`).
