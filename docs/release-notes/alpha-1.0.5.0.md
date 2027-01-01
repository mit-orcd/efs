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
  `astra/consolidate-105` is included in 1.0.5.0 (D266). What the engine changes for an operator, and the rows of the
  consolidation, are **GAP**: to be written from the joined head. K671 (what was left in 1.0.5) is in 1.0.5.1 (D264).
- **EBUSY becomes EIO** ([K517](../status/k/K517.md), open). Many calls returned `EBUSY` when the servers gave no answer
  within the call's wait, and several calls of a client that is stopping. Linux lists no `EBUSY` for them; a program
  expects `EIO`. Now one mapping where replies are sent turns these into `EIO` with a rate-limited log line. `unlink()`,
  `rmdir()` and `rename()` are covered too, since `EBUSY` there told a program something false about the name. The one
  exception is the limit of two `.find` searches, which still returns `EBUSY`. Its POSIX suites are owed after the
  repair commit `12b5d45943`, an ancestor of `astra/consolidate-105`; the row stays OPEN until then (to confirm on the
  joined head).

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
