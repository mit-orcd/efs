# K190: `read()` returned zeros for a chunk written but not yet applied on an unused lane

**Tested: `claude/k190-reader-unused-lane`, fix `e2a28cc55`: mounted runs at `3154d2206` (devel `d7529ac5a` merged) and, for the timed series, `6027ed6cc` (devel `3244243f0` merged; between the two, devel changed client code only and the branch one comment and the scripts), each against that devel's server code. Verdict: PASS for this cause on intel2 (gcc 14.3.1), TCP, 3 members on one host, buffered I/O; gate (`make test-all`), sanitizers, RDMA and several hosts NOTRUN. K190 itself stays open: this fixes the reader only.** Row: [K190](../k/K190.md). Server only; no wire, log or store change.

## In POSIX terms

Client A `write()`s past the end of a file and the cluster decides the write is committed. Before every part of it is applied, client B `read()`s a 131072-byte chunk of it: B got 131072 bytes of zeros, no `errno`, below the size `stat()` reports. POSIX allows the old end of file or the new bytes. It happened with no fault injected (5 reads), and lasted as long as the part stayed unapplied (75 s watched, injected). With the fix `read()` waits and, if the part cannot be applied, returns `EBUSY` after 9.7 s; devel already did that for the other half of the chunks.

## Cause

`host_getchunks_collect` (`src/server/raft_host.c`) skipped every lane not set in the inode's `active_lanes` before it looked for a staged (decided, unapplied) publication. A lane in the other metadata group is activated by its own log entry before any publication. A lane in the inode's group gets its bit only from the commit itself, so its stage sat behind a bit still clear.

## Fix

- An inactive lane of the inode's group is read like an active one when a publication pins the inode (`efs_meta_pub_pinned`: one prefix scan per pass over the window, only if such a lane is in range).
- Why no pin means no committed stage there (by reading, and the fix depends on it): every stage's transaction also writes a pin on the inode shard; for a lane of the inode's group the pin's `PREPARE`, the decision, the lane's `RESOLVE` and `TXN_RETIRE` are entries of that one group's log, so a replica applies them in that order. The decision needs the pin's `PREPARE` applied (a split batch can apply a stage before the pin, but only an undecided one), and only `TXN_RETIRE`, proposed after every `RESOLVE` applied, removes the pin. A change to pin retirement or recovery that drops a pin earlier would reopen this.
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

`extend_reader.py 120`: A writes new files of 8 MiB in 1 MiB `pwrite()`s with an `fsync()` after each, so every write is the first use of its lanes; B `open()`s, `fstat()`s and `read()`s what the size grew by. Random content. Plain builds, one writer. Three series, the script gaining timers between them. Every run: no `read()` or `fsync()` error, no other wrong bytes, every file exact at its end.

| Series (source) | Run | B reads / `fsync()`s | reads with zeros | zero bytes | `pread()`: longest ms, count >= 50 ms | `open()` to end of `pread()`: longest ms, count >= 50 ms |
|---|---|---|---|---|---|---|
| 1 (`3154d2206`) | devel | 1768 / 1768 | **4** | 1048576 | not timed | not timed |
| 1 | devel | 1800 / 1800 | 0 | 0 | not timed | not timed |
| 1 | fix | 1764 / 1776 | 0 | 0 | not timed | not timed |
| 1 | fix | 1670 / 1680 | 0 | 0 | not timed | not timed |
| 2 (`6027ed6cc`) | devel | 1816 / 1816 | 0 | 0 | 29.6, 0 | not timed |
| 2 | devel | 1832 / 1832 | 0 | 0 | 24.5, 0 | not timed |
| 2 | fix | 1824 / 1824 | 0 | 0 | 24.8, 0 | not timed |
| 2 | fix | 1778 / 1784 | 0 | 0 | 50.1, 1 | not timed |
| 3 (`6027ed6cc`) | devel | 1832 / 1832 | 0 | 0 | 24.6, 0 | 88.4, 1 |
| 3 | devel | 1784 / 1784 | **1** | 262144 | 40.9, 0 | 91.1, 12 |
| 3 | fix | 1779 / 1784 | 0 | 0 | 69.0, 1 | 113.3, 14 |
| 3 | fix | 1741 / 1744 | 0 | 0 | 41.1, 0 | 110.2, 12 |

- devel: 5 of 10832 reads returned zeros, in 2 of 6 runs. Fix: 0 of 10556. The rate is low, so the fix runs are weak evidence by themselves; the injected case carries the claim.
- Each devel read had two whole chunks of zeros out of eight, even-numbered (lanes of the inode's group): series 3 prints them, `f78`: `pread(1048576, 2097152)`, 64 zero blocks in chunks 16 and 18, returned in 10.8 ms. The four of series 1 had the same byte count between the first and last block of a three-chunk span (chunks 56 to 58 in three files, 40 to 42 in one).
- What a reader pays in the window: on the fix the longest look took 113.3 ms (devel 91.1 ms); 26 looks of 3520 reached 50 ms (devel 13 of 3616, 12 of them in one run). The fix runs often made a few fewer reads than `fsync()`s (devel never), which fits reads held past the next write; no single wait was attributed to the window.

## Re-check after the wave 160 merge (`72625e3af`)

Devel `22d7a1f73` merged: it changes `raft_host.c` in the forwarded-command path (`host_rpc_submit`, new functions before `host_remote_cmd`, `host_fence_rpc`) and `group_view.c`; no overlap with the collector or `server_raft_host_getchunks`. It now cuts a forwarded `DECIDE`, `RESOLVE`, `DROP` or `TXN_RETIRE` at a leader change and sends it again; by reading that does not move `TXN_RETIRE` ahead of a `RESOLVE`, which the pin gate depends on (the apply side was not traced again).

- Unit cases and the five mutants on the Mac: PASS. `make test` on VM efs1: rc 0 (472 s), `test_txn_stack_frames.py` PASS.
- `stuck_stage.py stuck-extend` on the merged tree with hooks (intel2), fix only, one run a chunk: chunk 8 and chunk 9 alike, B and D `read()` `EBUSY` after 9.68 to 9.70 s (every attempt for 75 s), C `ftruncate()` `EBUSY` 8.00 s, C write `EIO` 19.37 and 19.38 s, A `fsync()` `EIO` 17.73 s, `close()` `EIO` 30.00 s; refusal removed, new bytes after 4.83 and 2.41 s.
- Binaries (`efsd`, `efs-fuse`, `tests/faults/efsd`, with hooks): `23564bbc5fb7680c` `8b774566ef589f33` `7752b54a91af70fd`. Captures: `~/efs-artifacts/k190-reader-merged-20261129/` (`SHA256SUMS` sha256 `79c7cb7161b3b63929d826b0fab1d67b019ba52bb2e042f9039f8898fb9300cb`; `intel2-logs.tar.gz` sha256 `516961fffcafe4a9acdcabfdfe3f6cbc0c75f16775d7c3d83f2d48b205f5908d`).
- Not rerun on this head: the zeros check without injection and the small-file read times.

## Cost to a small file

`small_read.py 1500 3`: 1500 files of 4 KiB, then three fresh mounts each open, read and close every file once. Three runs a tree, alternating.

| | per-file median, ms (9 passes) | mean of the pass means, ms |
|---|---|---|
| devel | 4.633 to 4.694 (median 4.662) | 4.795 |
| fix | 4.611 to 4.720 (median 4.661) | 4.796 |

No difference visible at this size. The scan's cost on a large metadata store (many segment files) was not measured. While a file is pinned, each pass reads up to 32 more chunks (two point reads each).

## Unit cases

`test_getchunks_collect_retry.py`: a committed stage on an unused lane of the inode's group gives BUSY; an undecided one is noted for the recheck; the other group's lane is neither scanned, read nor contacted; without a pin one scan covers the window and active lanes are still returned; with a pin only the inode group's 32 lanes are read; a failed scan fails the read. `test_stage3_getchunks_proofs.py`: an `active_lanes` change during the window repeats it. The five mutants of `reader_mutants.py` (branch dropped, widened to both groups, no skip without a pin, scan per chunk, no recheck) each fail an assertion.

`make test` on VM efs1 (Fedora 42, aarch64): rc 0 at `e2a28cc55` (482 s), `3154d2206` (489 s) and `6027ed6cc` (501 s). `test_txn_stack_frames.py` PASS there and on intel2 (x86_64).

## Not covered

- No mounted run with several writers on one file against the fix (NOTRUN).
- Gate, sanitizers, RDMA, several hosts, leaders on separate hosts (NOTRUN).
- Other places also pass over inactive lanes (`grep 'active_lanes &' src`: `append*.c`, `lanes.c`, `pins.c`, `tsweep.c`, `packer.c`, `query_disk_incremental.h`, three more in `raft_host.c`). Whether any of them can meet a stage on an unused lane was not examined.
- A window with one mapped chunk is collected once, as on devel; atomicity of a multi-chunk `write()` as one `read()` sees it was not tested.

## Reproduction

intel2, x86_64, kernel 6.12.0-211.67.1.el10_2, gcc 14.3.1, Python 3.12.15, 8 CPUs, FUSE, TCP on 127.0.0.1, project CFLAGS. Trees from `git archive` of the commits above; "devel" is that tree with `src/server/raft_host.c` from the devel it names (the only `src/` or `include/` difference).

```sh
# each tree
make -j8 efsd efs-fuse efs-mgmt tests/faults/efsd
python3 scripts/evidence/k190/extend_reader.py 120
python3 scripts/evidence/k190/small_read.py 1500 3
# unit mutants, in the repository
python3 scripts/evidence/k190/reader_mutants.py
# stuck cases: in a copy of each tree
python3 scripts/evidence/k190/late_loss_hooks.py . && make -j8 efsd efs-fuse efs-mgmt tests/faults/efsd
python3 scripts/evidence/k190/stuck_stage.py stuck-extend
K190EV_RESOLVE_ODD=1 python3 scripts/evidence/k190/stuck_stage.py stuck-extend
```

On a shared host, confine the harness's ports with a `sitecustomize.py` on `PYTHONPATH` that redirects `bind()` to port 0 (18800 to 18899 here); each command was bounded to under 300 s. The scripts remove their clusters.

Series 3 used `extend_reader.py` of `82d578e3c`. Binaries at `3154d2206` (sha256, first 16: `efsd`, `efs-fuse`, `tests/faults/efsd`): devel `dbced597b080d951` `2fc3057a20cd4635` `ebc6116b7974e6ea`; fix `ab3fddd9beb9c587` `caf6b2631bdbf00e` `8033f9641294cd58`; devel with hooks `8cf5340733a8d226` `00b63b1b87d259ed` `213d2b576b7c4fdf`; fix with hooks `467079970d2f6c44` `3b578c6b261198a6` `52baa67d49cdd792`. At `6027ed6cc`: devel `d5149ed0852b875f` `e2f5e80a96f9ffbf` `4ecb98ad309494c2`; fix `1f1999763f1c7f05` `9e54a403887ea5e9` `f77f95832e36004a`.

Raw logs, unit logs and runner scripts, on the author's Mac: `~/efs-artifacts/k190-reader-20261129/` (`SHA256SUMS` sha256 `4f8da977715175104096e02ec20a118d85b4e148308e1bc1a125ef1f56260ab5`; `intel2-logs.tar.gz` (series 1 and the stuck cases) sha256 `fe5fecfefe8b136f1cc80c39273dcfc25db869055f18002e865fe1dacf48c7d0`; `intel2-logs-2.tar.gz` (series 2 and 3) sha256 `df72c1ac876dfbc6e7f4e282b47fe2726cd664a1cfe0131e719f9560d08c5604`). Two attempts that ran nothing are inside or beside them: `logs/failed-nofaults/` (the plain trees lacked `tests/faults/efsd`) and one ssh login that stalled on the network (`task-outputs/bc8j5euei.output`).
