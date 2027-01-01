# efs 1.0.5.0 alpha (draft, not released)

Draft. Nothing here is released, tagged or tested on the joined head yet. Every claim names its K row or decision. Items
marked **to confirm on the joined head** are read from a branch that is not yet on devel; **GAP** marks what is not
written yet.

## Upgrading from 1.0.4

- **Stores of 1.0.4 and earlier are not opened.** A server refuses them at start with "identity.bin is of another version
  (16, this build reads 19)" and changes nothing in them. There is no take-over: format a new cluster (D265). The
  identity version is 19 (`src/server/member_store.c`, the same on devel and on both astra branches).
- **The protocol number is 35** (1.0.4: 32). Read from `include/efs/protocol.h` on `astra/ior-write-path-20261231`
  (04333e81ca), which adds 34 (counted names and CREATE targets on metadata RPCs) and 35 (optional directory rollups in
  counted inode replies). Devel and `astra/consolidate-105` (052a293675) still say 33. **To confirm on the joined head.**
  As in 1.0.4: stop every mount and every server, install 1.0.5.0 everywhere, then start the servers and mount again.
  There is no rolling upgrade and no mixed cluster.

## Changes

- **Metadata engine.** 1.0.5.0 starts using the isolated metadata engine (D264). The consolidation branch
  `astra/consolidate-105` is included in 1.0.5.0 (D266). What the engine changes for an operator is **GAP**. The repairs that came
  with the consolidation (D266) are listed below. K671 (what was left in 1.0.5) is in 1.0.5.1 (D264).
- **EBUSY becomes EIO** ([K517](../status/k/K517.md)). Errno change: a reply that carried `EBUSY` where Linux lists none now returns `EIO`, for readlink(), readdir(), getxattr() and the other calls of the mount, when the servers gave no answer within the call's wait and when a client is stopping. unlink(), rmdir() and rename() are covered too. The one exception is the limit of two `.find` searches, which still returns `EBUSY`. Evidence: a mounted outage run with ten calls PASS, Astra's own run (Astra 107 closing page). POSIX suites are owed after `12b5d45943` and are not run.

## Repairs from the consolidation (D266)

- **Full store, flush refused.** The exact refusal of a snapshot reaches the `fsync()` or `close()` that waits on it, and the
  owner keeps its retry. The 30 s wait that ends in `EIO` is not re-timed after the change. ([K481](../status/k/K481.md))
- **Placement after three "full" answers.** A `write()` or `fsync()` no longer returns `ENOSPC` when three servers
  answered full while another server that was not asked still has room; the next placement is tried, and a silent
  server renews no mark. ([K413](../status/k/K413.md))
- **`fsync()` with a refused connection.** A server that refuses a new connection while it holds a `fsync()` commit
  no longer holds the call for 60 s: the wait is cut on a fresh refusal, and a queued reply is still used. One run of
  the held-commit case (TCP, three members, one stopped during `fsync()`) returned 0 after 5.4 s with equal bytes; the
  refused-dial branch is covered by its unit only. ([K683](../status/k/K683.md))
- **Fragment read errors on a member.** A member that cannot read a fragment from its drive logs the error with its path
  and errno and counts it apart from "not found". ([K677](../status/k/K677.md))
- **Fragment longer than written.** Its bytes are read as before, and the extra length is reported once in the log
  rather than on every read. ([K592](../status/k/K592.md))
- **Background flush after a refusal for good.** A mount whose uploads a server refused for good parks its retry until
  progress (a successful store or a foreground write), instead of retrying without a pause. The rate of the retry
  before the repair is not re-measured. ([K429](../status/k/K429.md))
- **`efs-bench` with no server.** Network mode against a port with no listener prints `BENCH_FAIL` and exits 1; it no
  longer prints success. ([K670](../status/k/K670.md))
- **Removing a name that shares a table.** A name removed from a table shared with other rows no longer runs on into the
  flat-table path. ([K674](../status/k/K674.md))
- **Stop with calls in flight.** A mount that gets SIGTERM while calls are in flight now reports the number of active FUSE callbacks once; before, it printed nothing for a minute and more. ([K483](../status/k/K483.md); Astra's own Linux unit run)
- **`fallocate()` at the file size ceiling.** `fallocate()` and `posix_fallocate()` past the size at which `ftruncate()` gives `EFBIG` now fail with `EFBIG` and grow nothing; before, the file could grow one byte past it. ([K676](../status/k/K676.md); Astra's own unit and mounted runs)
- **Timed waits on a wall clock.** Metrics, staging eviction, ticket admission and writeback drain now wait on a monotonic clock: a clock stepped by the system no longer shifts these five waits. ([K408](../status/k/K408.md); Astra's own run: 27 units, TSan and ASan PASS)
- **Invalid qualification modes (test tool, not the file system).** The qualification driver refuses two unsupported test-only modes before dispatch and exits with usage, status 2. ([K530](../status/k/K530.md); Astra's own unit run)
- **Still open from the consolidation.** These rows have a repair on devel but are not shown to be repaired, or a revert removed it:
  [K271](../status/k/K271.md) and [K356](../status/k/K356.md) and [K608](../status/k/K608.md) (their perf commits are reverted on devel);
  [K467](../status/k/K467.md) (repair not run; the unit fails as expected); [K464](../status/k/K464.md), [K551](../status/k/K551.md),
  [K588](../status/k/K588.md) (no named PASS); [K570](../status/k/K570.md), [K604](../status/k/K604.md), [K634](../status/k/K634.md),
  [K665](../status/k/K665.md), [K667](../status/k/K667.md), [K279](../status/k/K279.md) (speed or count, not timed; K665, K667 and K279 were
  not kept by their packages per their Tracks); [K564](../status/k/K564.md) (two unit command failures); [K466](../status/k/K466.md) (log lines only).
  [K391](../status/k/K391.md) and [K505](../status/k/K505.md): the correctness parts of the fragment index are in, the restart upload
  and drive lookup speeds are not shown. [K355](../status/k/K355.md): the per-root delete cost is not shown on a cell.
  [K435](../status/k/K435.md) and [K638](../status/k/K638.md): repaired in part; the row's cost is not measured.
  [K568](../status/k/K568.md), [K581](../status/k/K581.md), [K553](../status/k/K553.md): written up, no repair.
## Known issues

- **Not decided: stat() and rename() return ENOMEM on a mount that has written many files** ([K693](../status/k/K693.md),
  open, release not decided; it does not block alpha). With memory free, a client's 8 MiB metadata budget fills, because
  collision nodes of the write path stay charged after reuse. Measured at `7a1711b8fcea` with 24 writers that keep every
  file: 4 to 31 failed calls per run, the first after 212,304 to 742,269 files written. `rename()` stops at its lookup, so
  no data is affected and the same call works later. Nothing the application can do. Whether unmount or unlink frees the
  charge is not measured.
- **A `write()` split by the kernel can mix with another mount's `O_APPEND` write()** ([K388](../status/k/K388.md), open).
  A `write()` of more than 1 MiB, or from an unaligned buffer, can be sent as several requests; against another mount's
  `O_APPEND` write() to the same file, bytes are lost or records torn, and all calls return success. This is a stated
  1.0 limit (D155, D156); the fix is planned for alpha 1.2 (D157). `test_k211_turn_content.py` is the known red of the
  same row; its state on the joined head is **to confirm**.

## Performance

- **GAP: performance lines.** The measurement series on the joined head is not finished, so no figure is stated here.
  The performance branch's code goes into 1.0.5.0 (D267, `astra/ior-write-path-20261231`, 04333e81ca). Its gains are to
  be written from the finished series on physical hosts, with the conditions of each figure.

## What was tested

- **Not yet.** The release run is planned in [the run plan](../../review-20261217/in/105-release-run-plan.md) (D268): unit
  lists, checker lists, one mounted run of each path 1.0.5.0 changed, the four POSIX suites over TCP and RDMA, and the
  cells its decisions and rows name. Level 2 on the joined commit is owed before a release is cut from it (D264).
- Not tested: power loss and host failure.
