# Facts: four findings nobody had run (truncate beside writers, late PUT, `link()` size, dead appender; Nov 29 2026)

Purpose: turn four statements that existed only by reading the code (session notes of K190, K201, K204, K205) into
measurements. No product code changed, nothing fixed. Related rows: [K129](../k/K129.md), [K188](../k/K188.md),
[K204](../k/K204.md), and the rows filed from this page: [K206](../k/K206.md), [K207](../k/K207.md),
[K208](../k/K208.md); decisions D70, D71, D72 ([decisions](../decisions.md)). The
[follow-up](#follow-up-the-cause-rename-and-no-put-delay) at the end adds a `rename()` loss and locates the cause of
item 3.

## In POSIX terms, with verdicts

| item | claim | verdict |
|---|---|---|
| 1 | a shrinking `ftruncate()` beside multi-chunk writes is nearly always refused | **PASS** (refuted): `ftruncate()` returned 0 in 4741 of 4741 calls |
| 1 | the writer beside another mount's truncates | **FAIL**: its next `fsync()` takes 2.4 to 3.2 s; with a truncate every 0.2 s and 1 MiB writes, one `fsync()` returned `EIO` after 30 s in 4 of 4 runs |
| 2 | a late PUT leaves cut bytes that a later extend shows: `ftruncate()` | not reproduced in the rounds run; the claimed window (a flush restarted between the truncate's flush and its apply) **NOTRUN** |
| 2 | the same with `write()` beside `open(O_TRUNC)` | **FAIL**: size 0, `fsync()` 0, and a later extend shows the written bytes (22 of 40 and 12 of 40 rounds, slow PUTs) |
| 3 | `link()` can show a short file after `fsync()` | **FAIL**: unflushed writes are cut off the file, `fsync()` returns 0 (120 of 120), when the mount still holds the new name |
| 4 | bytes another client synced beside a dead appender are lost | **PASS**: 70 of 70 present after the fence, 20 of them with that client killed too |
| 4 | `fsync()` 0 for bytes nobody can read | **FAIL** until the fence: size and `read()` on every mount, the writer's own included, stop at the old size |
| 3 | follow-up: plain `rename()` of a file with unflushed writes | **FAIL**: same loss, `fsync()` 0, one mount: in the mount root and between directories, 60 of 60 per shape |
| 4 | size after the fence | open question under D70: up to the end of the last touched 128 KiB record, 122880 and 65536 bytes past the last written byte, reading zeros |

## Tested

- Source: devel `5ec369398` (base tarball `6ede10a1e` plus `git diff --binary 6ede10a1e 5ec369398`), built with
  `make -j24 all tests/faults/efsd` (gcc 11.5.0). sha256: `efsd`
  `6ed8b7141b12755bba5c432ede6383b1a51d846bae21b59f8e283f8341f38629`, `efs-fuse`
  `59fc4d293b96d28d09816ca686ff21901e3b546ce127a380a8555d863fc507d4`, `efs-mgmt`
  `04cbc98523214df2c5fe2be320a3fdd15cb7fc4d0795ed33eac03a93689c76c4`, `tests/faults/efsd`
  `76c7cdcd33751eb20a0a09dd311c18bc1e779a5eaaf84bb96c2d3336ef4b5187`.
- Host `fcstor010` (24 cores, Python 3.9.25, private copy of libfuse). 3 members and 2 to 3 FUSE mounts on loopback,
  ports 19400 to 19499, TCP (RDMA not used), 64 GiB store quota, buffered I/O, harness `tests/k33_daemons.py`. The
  fault build runs items 1 to 4; only item 2 sets a fault variable (`EFS_FAULT_DEST_FILE`, slow PUT). Series of
  different items overlapped on the host.

## Reproduce

From the root of such a built tree, with `LD_LIBRARY_PATH` for libfuse and `TMPDIR` set. Each script's header states
its cells, options and counters. No script judges; each prints `FACTS ...` lines.

```
EFS_EVIDENCE_PORTS=19400-19499 sh scripts/evidence/facts/run_truncate.sh OUT_DIR
P='python3 -u scripts/evidence/k185/gate_ports.py'
EFS_EVIDENCE_PORTS=19450-19499 $P scripts/evidence/facts/late_put.py
EFS_EVIDENCE_PORTS=19450-19499 $P scripts/evidence/facts/link_size.py --rounds 20
EFS_EVIDENCE_PORTS=19450-19499 $P scripts/evidence/facts/dead_appender.py --runs 5
EFS_EVIDENCE_PORTS=19450-19499 $P scripts/evidence/facts/dead_appender.py --runs 5 --cells far,inside,straddle,nosync,killb-far,killb-inside,killb-straddle
EFS_EVIDENCE_PORTS=19450-19499 $P scripts/evidence/facts/dead_appender.py --runs 5 --cells straddle,killb-straddle,below
EFS_EVIDENCE_PORTS=19400-19499 $P scripts/evidence/facts/truncate_beside.py --seconds 60 --dbg --cells multi:same:0:above:1:8,multi:same:50:above,multi:other:0:above:1:8:ac,multi:other:20:burst,multi:other:20:burst,multi:other:20:burst
```

Scripts: [`lib.py`](../../../scripts/evidence/facts/lib.py) (3 members and mounts),
[`truncate_beside.py`](../../../scripts/evidence/facts/truncate_beside.py),
[`run_truncate.sh`](../../../scripts/evidence/facts/run_truncate.sh),
[`late_put.py`](../../../scripts/evidence/facts/late_put.py),
[`link_size.py`](../../../scripts/evidence/facts/link_size.py),
[`dead_appender.py`](../../../scripts/evidence/facts/dead_appender.py). They delete the member stores and stop their
processes themselves; delete `TMPDIR` afterwards.

## 1. `ftruncate()` beside writers

3 members, no fault, 60 s per cell. Writers `pwrite()` 1 MiB (8 chunks of 128 KiB, forming publication units) or 128 KiB
with `fsync()`; each `ftruncate()` shrinks 4 KiB far above the written bytes. Asked rates 5, 20, 50 per second held only
where the same mount truncated; from another mount the stall below slows the writer (2.5 to 11 writes per second in the
one-thread cells that `fsync()` every write, the 0.2 s cells aside; 15 to 33 with 8 threads).

- Healthy series, 22 cells: **every `ftruncate()` returned 0** (2467 calls, longest 64 ms). Multi-chunk and
  single-chunk alike, including 8 writer threads over two mounts, `ftruncate(fd, 0)` beside an appender, and a call
  every 0.2 s.
- Slow-disk series (5 ms added to every member `fsync`, `EFS_RAFT_DBG=1`): 744 of 744 returned 0 (longest 921 ms),
  8 cells up to 8 writer threads over two mounts and a call every 0.2 s. The server gave up on 159 truncate requests,
  all `-14` (state moved), none `-13` (busy); the client retried them. `write()`/`fsync()` reach 10.1 s in the 0.2 s cells.
- Healthy series with server reasons logged: 1530 of 1530 returned 0, including 8 unpaced threads on the
  truncating mount (106 writes per second, 6405 publication units, no request refused). Three more runs of the 0.2 s
  1 MiB cell: one writer `fsync()` `EIO` in each.
- After each truncate **from another mount** the writer's next `fsync()` takes 2.4 to 3.2 s (client
  `report-stale ... pull_ms=3151`), against a median of 2 to 8 ms. Same mount: no stall (max 3 to 54 ms).
- A call every 0.2 s, 1 MiB writes: one `fsync()` `EIO` after 29,995 ms (`report-sync-fail ... stage=report`) in each
  of 4 runs (17 `fsync()` 0, 1 `EIO` per run); the 128 KiB twin, one run, 0 of 83. This breaks the invariant of
  [K38](../k/K038.md) (no `EIO` for a write on a healthy cluster) with another trigger. Cause of the stall not traced.
  The client log of one run shows the next report replaying 16 chunks, which suggests the failed 8 were kept; the bytes
  were not checked.
- No status command or log shows the age of the oldest publication mark or the retire latency. Polling pin keys with
  `efs-mgmt kvdigest` was too slow under load to measure a lifetime.

## 2. A PUT beside a truncate

256 KiB synced base, 4 KiB writes each into its own chunk above it, one truncating call to 4096 (`O_TRUNC`: 0), then
`fsync()`, `close()`, read on a third mount, `ftruncate()` upward from a second, read again.

| cell | rounds | result |
|---|---|---|
| `open(O_TRUNC)` beside a writer, small cache, PUT 200 ms | 40 | 22 rounds, 825 of 1285 overlapping writes read back after the extend |
| `open(O_TRUNC)`, a thread closing a dup in a loop, PUT 200 ms | 40 | 12 rounds, 672 of 1564 |
| `ftruncate()` with the same mount's flush in its PUT (3 s) | 20 | 0 after 2.3 s; nothing comes back |
| the same, PUT 12 s | 5 | **`EBUSY` after 8.0 s**, file not cut |
| `ftruncate()` beside the writer, same mount | 40 | nothing comes back (33 overlapping writes only) |
| `ftruncate()` from another mount (held, dirty, running writer) | 80 | 0; the writer's earlier unpublished writes land afterwards and the file grows back, the [K188](../k/K188.md) behaviour |

All reappearing writes overlapped the `open()`; none that had returned before it came back (0 of 4831). Both `fsync()`
and `close()` returned 0 in all 80 `O_TRUNC` rounds. Which flush stored them was not traced.

## 3. `link()` and the size

20 rounds per cell and per length (4 KiB, 1 MiB, 8 MiB). Short size only when A's own table still named the new link
(A created it, B removed or renamed it) **and** A's bytes were unflushed: 60 of 60 after an unlink, 60 of 60 after a
rename; `stat()` on A is short at once, `link()` and `fsync()` return 0, every mount shows the short file after
`close()`. Extending from B shows the written bytes again in all 120: they are stored above the size. The other six
cells (including the same stale name with the bytes flushed first): 0 of 360. By reading, not instrumented: the
`link()` fallback in `efs_client_link` overwrites the cached size that bounds the next size report (traced in the
follow-up).

## 4. A dead appender

Session K184 ran the first row's shape on devel `35329a2ce` (3 of 3, intel2; its note `k184-e5-devel.md` is outside the
repository): no synced byte lost, the same result. The table below adds the other calls and offsets.

A opens `O_APPEND`, appends 1 MiB, `fsync()`, 1 MiB more, is SIGKILLed. 5 runs per cell; fence = `raft-session fence`
of the holder `raft-append-holders` names (A).

| B's call | before the fence | after |
|---|---|---|
| `pwrite()` above the published size + `fsync()` | both succeed; `fstat()` old size; `pread()` ends at it | bytes there, 70 of 70 |
| `pwrite()` under the size + `fsync()` | readable at once | unchanged |
| `pwrite()` at exactly the reserved end (2 MiB) | `fsync()` and `close()` `EIO` after 30 s | not there (reported) |
| `write()` with `O_APPEND` | `EIO` after 25.5 s (K129's published limit) | |
| `ftruncate()` up or down | `EBUSY` after 8.0 s (10 of 10) | retry returns 0 |

A's synced bytes were intact after every fence. Bytes above an old size read as zeros after an extend (D71 held).

## Limits and open

- One host, loopback, TCP; no member fault, no leader change. Item 2 rates above are with the injected PUT delay (without it: see the follow-up).
- Not forced: item 2's exact window (a flusher restart between a truncate's flush and its apply) for `ftruncate()`.
- Item 1 "never refused" does not say a call never met a publication mark.
- Raw logs: `fcstor010:~/efs-artifacts/facts-20261129/`, `SHA256SUMS` sha256
  `783c7cc3a3021adb3e85808b7a5e086103fcd72e016e93e6513689665d20e113` (series logs, and the member and mount logs of the
  runs as `item-logs-*.tar.gz`). Host run trees deleted. Scripts first committed in `71e63a9c3`; the killed-client cells
  and the `pread()` length in `dead_appender.py` were added after.

## Follow-up: the cause, `rename()`, and no PUT delay

Same host, topology and scripts (cells added). Two builds:

| series | source | `efsd` / `efs-fuse` / `tests/faults/efsd` sha256 |
|---|---|---|
| `link-calls`, `link-trace`, `link-trace-lines`, `late-nodelay` | `5ec369398`, rebuilt | `1a347e164a91...` / `8538fd901b09...` / `5600044e4c1c...` |
| `head-link`, `head-cross` (overlapping in time), `head-cross2`, `head-live` | `5ec369398` plus `git diff --binary 5ec369398 97fdf39c0 -- src include tests Makefile` | `69d0392ae5c4...` / `bd9c1c14df4f...` / `5664af2fb76c...` |

The second diff changes no file under `src/client/`, `include/` or `src/meta/metadata.c`. `link_size.py` gained its
`mvdir`/`lndir`, `mvup` and `live` cells between the `head-*` series; earlier cells did not change.

```
P='python3 -u scripts/evidence/k185/gate_ports.py'
L="$P scripts/evidence/facts/link_size.py --rounds 20 --cells"
export EFS_EVIDENCE_PORTS=19450-19499
$L synced+rename,dirty+rename,stale-dirty+rename,stale-ren+rename,stale-dir+rename,dirty+rename@own,dirty+rename@other,append+rename,append+rename@own,dirty+recreat,stale-dirty+recreat,stale-ren+recreat,stale-dir+recreat,stale-dirty,stale-dir,dirty@own,stale-dirty@own
$L dirty+rename,dirty+rename@own,stale-dirty+rename@own,stale-ren+rename@own,stale-dir+rename@own,dirty@own,stale-dirty@own,stale-dirty
$L synced+mvdir@own,dirty+mvdir@own,synced+lndir@own,dirty+lndir@own
$L dirty+mvdir,dirty+mvup@own,append+mvdir@own,synced+mvdir,synced+mvup@own,synced+mvdir@own
$L live+rename,live+rename@own
$P scripts/evidence/facts/link_trace.py     # needs gdb and ptrace permission; the second run added --lines
$P scripts/evidence/facts/late_put.py --no-delay --cells otrunc-bg,otrunc-close,otrunc-plain --rounds 40
```

Script: [`link_trace.py`](../../../scripts/evidence/facts/link_trace.py) (gdb on the unchanged `efs-fuse`).

### `rename()` (60 rounds per shape: 20 each of 4 KiB, 1 MiB, 8 MiB unflushed; every call and `fsync()` returned 0)

| shape | file short afterwards | source |
|---|---|---|
| root to root, no target | 60 of 60, 60 of 60 | both |
| root to root, over a live target | 60 of 60 | `97fdf39c0` |
| root to root, `O_APPEND` writer; stale target (unlinked, renamed away, was a directory) | 60 of 60 each | `5ec369398` |
| subdirectory to subdirectory (also `O_APPEND`), root to subdirectory, subdirectory to root | 60 of 60 each | `97fdf39c0` |
| inside one subdirectory: no target (own or the other mount's directory, `O_APPEND`) | 0 | both |
| inside one subdirectory: live target, or stale file name | 0 of 60, 0 of 120 | `97fdf39c0` |
| inside one subdirectory: stale directory name | 60 of 60 | `97fdf39c0` |
| `fsync()` before the call (root, and the three directory-crossing shapes) | 0 of 300 | both |

Every short round showed the written bytes again after another mount extended the file: stored above the size.

`link()`: a stale target gave 60 of 60 (root, both builds; subdirectory, `5ec369398`) and 59 of 60 in a subdirectory on
`97fdf39c0` (the one round was short in `stat()` at once and whole at the next read; not traced). A stale directory name
in the root: 60 of 60. No stale name, in a subdirectory or into another: 0. `unlink()` then `creat()` of a stale name:
0 of 240 (`unlink()` answers `ENOENT`).

### Cause (`src/client/ops.c`)

When the server has accepted a `link()` or `rename()` and the mount's repeat of it on its own table fails for any
reason, the fallback (`efs_client_link` lines 2192 to 2195, `efs_client_rename_at` 2024 to 2031) writes the server's
reply over the file's cached row, size included. That size lacks the unflushed bytes, and it caps what the next size
report claims (`write.c` 2418, 2918, 2950), after which nothing is left to raise it.

- `link()`, stale name: `efs_export_link` returns `EXIST` (seen with gdb).
- `rename()` in the root: `efs_export_rename` looks for the root directory's row in the file's shard table and returns
  `INVAL` (gdb shows the value; the line, `metadata.c` 3361 to 3363, is by elimination).
- Between directories, and onto a stale directory name: the same fallback by reading; counts agree, not traced.

Proposed fix, neither built nor tested: in both fallbacks keep the cached row's `size`, `content_epoch` and `mtime`
when the row exists (as `setattr_rpc_dual_apply` does).

### `open(O_TRUNC)` without the PUT delay

Plain `efsd`, no fault variable, 40 rounds per cell, `5ec369398`: bytes came back after the extend in **4 of 40** rounds
(small writer cache; 30 of 190 overlapping writes), **2 of 40** (all default settings; 5 of 175) and 0 of 40 (dup-close
loop; only 33 overlapping writes). The delay raises the rate; it is not needed.

### Limits and logs

Directory renames, `renameat2` flags, `O_APPEND` with `link()`, and `unlink()`+`creat()` in a subdirectory were not
run. Logs: `fcstor010:~/efs-artifacts/facts-20261129/follow/`, its `SHA256SUMS` sha256
`ee6fd5fd3bd05a42d7dd82d0dc2c3306ae30edae73fb79e96f124f68df31faea`. Host run tree deleted.
