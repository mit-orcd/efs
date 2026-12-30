# EFS alpha 1.0.4: release notes

**Alpha 1.0.4, tag `v1.0.4-alpha`.** Use disposable data on a trusted network, as with [alpha 1.0](alpha-1.0.md). It is a
repair release. The code tested is that of commit `376482a5d582`; the tagged commit differs from it in files under
`docs/` and `scripts/` only. The [1.0.3 notes](alpha-1.0.3.md) stay true unless this page says otherwise.

## Upgrading from 1.0.3

A 1.0.3 store opens: one run wrote with 1.0.3, opened the store with `376482a5d582`, found all 66,209 entries equal and
kept the later changes over a remount ([release run](../status/2026-12/release-run-104-20261230.md), three members and
one mount on one host, TCP). The protocol number is 32 (1.0.3: 28). Stop every mount and every server, install 1.0.4
everywhere, then start the servers and mount again. There is no rolling upgrade and no mixed cluster. **Do not use
`server.sh init` or `--init-cluster` on an existing cluster.** A way back to 1.0.3 was not tried.

## Repairs

- A metadata server that fell behind could stay behind while writes went on. Covered in part: the leader no longer
  records a snapshot point with no export queued. Left: a failed export and a restarted leader still stall (units).
  ([K461](../status/k/K461.md))
- After `rewinddir()` a directory listing returned names already removed. It now reads the directory
  again. ([K522](../status/k/K522.md))
- Two `efs-fuse` starts on one mount point at the same moment: the refused one could unmount the serving mount, and
  `stat()` then failed `ENOTCONN`. It is now refused before it mounts. Left: a bind or listen failure after the mount
  still unmounts by path; two starts with another `TMPDIR` or lock are not covered. ([K535](../status/k/K535.md))
- Client part only: `read()` failed `EIO` after about 11 s when fragments were not reached. It
  now retries until 30 s pass without progress (at most about 60 s). The server part (K677) is left.
  ([K559](../status/k/K559.md))
- After a power loss a metadata server could refuse to start because its store was ahead of its log. A server no
  longer applies past what its store has synced. A store already ahead is not repaired by this.
  ([K567](../status/k/K567.md))
- `efs-bench --size` past its buffer pool exited 1 on a healthy cluster. Writes now wait for room, a failed run prints
  no rate, and a run that stores nothing for 60 s ends. ([K578](../status/k/K578.md))
- A data race at a metadata server's start was removed. No program saw an effect. ([K579](../status/k/K579.md))
- With two metadata followers behind, `stat()`, lookup, `readlink()` and `open(O_CREAT)` could fail `EIO` after about
  30 s. They are now answered. ([K583](../status/k/K583.md))
- `write()` of a new chunk returned `EIO` when two of the servers first chosen refused, although others were up. It is
  now placed again. Left: with servers powered off or silent the call can still fail `EIO`. Not shown on a mount.
  ([K585](../status/k/K585.md))
- `fsync()` or `close()` of a new file could return `EIO` and leave it empty when another mount
  looked the name up during the create. The create no longer takes back rights it gave up.
  ([K587](../status/k/K587.md))
- RDMA, by reading: a call could wait to its bound and fail `EIO` or `EBUSY` after a missed wake-up. The missed
  wake-up is removed. ([K588](../status/k/K588.md))
- While a server stopped, `fsync()` could fail `EIO`; it now asks another server and returns 0. The same cut of `mkdir()`, `rename()`, `link()`, `unlink()`, lock, xattr and report forwards is retried too.
  ([K589](../status/k/K589.md))
- `unlink()` or `rename()` sent again could return `EIO` although the change was made; the
  request is now sent on to a server that can read the verdict. Not shown on a mount. ([K590](../status/k/K590.md))
- By reading: after a recovery pass, `open(O_CREAT)`, `mkdir()`, `rename()`, `link()` or `unlink()` of a name could
  answer `EBUSY` with no time bound. The recovery mark is now kept. ([K591](../status/k/K591.md))
- By source: a confirmed change could be lost in a power cut after a leader change. A leader now counts its own copy
  only when synced. ([K601](../status/k/K601.md))
- A second `SIGTERM` or a `SIGHUP` during an unmount ended `efs-fuse` before it revoked its session, and other mounts
  got `EIO`. Once an unmount has begun, `SIGTERM`, `SIGHUP` and `SIGINT` are ignored, so a second one of these no
  longer ends `efs-fuse` early. ([K614](../status/k/K614.md))
- `unlink()` of a last link could remove a file another client had just opened; its `pread()` and `pwrite()` then
  failed `ENOENT`. The open file now stays. ([K626](../status/k/K626.md))
- `efs-mgmt raft-mkfs` sent while the cluster formed by itself answered "not formed". It now
  answers as for a formed cluster. ([K629](../status/k/K629.md))
- `efsd` started by `server.sh` ended when its terminal ended. It now stays up.
  ([K630](../status/k/K630.md))
- `unlink()`, `link()` or `rename()` sent again returned `ENOENT` when the parent directory was gone, although the
  first copy succeeded. It now returns 0. `rmdir()`, a plain create, `symlink()` and
  `mknod()` sent again are covered too. `mkdir()` in a directory just removed by another
  process no longer writes log entries from an unread row (K679). Not shown on a mount. ([K652](../status/k/K652.md))
- The server log no longer calls a stopped server answering, or an answering server silent, around a metadata image.
  ([K653](../status/k/K653.md))
- After a refused allocation, thread or merge, a metadata store could go on and differ from the others or crash (units
  and reading only). It now refuses further changes, the open or the entry. ([K662](../status/k/K662.md))
- A failed `fstat()` of the Raft log at start was taken for an empty log, so confirmed files could be missing. The
  server now refuses to start and names the error. Left: damaged-record replay, the durable mark and the zero KV log
  header. ([K663](../status/k/K663.md))
- On a full store, the last `close()` of a file whose appended bytes do not fit returns `ENOSPC`. Those bytes are now
  dropped and the file keeps its stored length on every mount; before, other mounts saw the grown size and read zeros
  there. Bytes before the first one that did not fit stay. A `pwrite()` that overwrites appended bytes not yet stored,
  without extending the file, is discarded together with them (by source, not run). The cases where the size still
  moves are in [K625](../status/k/K625.md).
- A member that took no new connection could be left unmarked and a call to it waited 30 s. "Such a server" below is one
  that takes no new connection: `fsync()` can return 0 with two of three copies about 10 s after such a server went
  silent; the third is owed and made up when it answers. A request already sent to that server is cut after 5 s and sent
  again under its identity, as for a server marked down today. ([K550](../status/k/K550.md))
- `read()`, `stat()` or a listing could return zeros, earlier bytes or an earlier state while a metadata server imported a
  snapshot image. An importing server no longer answers from it. By source and units; not seen on a mount before the
  repair. ([K664](../status/k/K664.md))
- A mount an operator fenced while it was running is now stopped sooner: a mount that can be reached is stopped within
  1 s, usually at once. ([K675](../status/k/K675.md))
- `read()` returned `EIO` after 16 s when the metadata server asked for the file's size was slow to answer. It now waits
  30 s in all. ([K684](../status/k/K684.md))
- `rename()` of a directory over an empty directory could remove a file another process had just created there, although
  `open()` had returned a descriptor. Now, when the file is created first, it stays and `rename()` returns `ENOTEMPTY`
  or `EEXIST`. [K681](../status/k/K681.md) stays OPEN for the rest.
- `link()` of a symbolic link while its only name was being removed: both calls returned 0 and the new name answered
  `EIO`. Now both calls still return 0: the `unlink()` or `rename()` removes one name only, and the name `link()` made
  works. [K682](../status/k/K682.md) stays OPEN for the rest.
- A growing `fallocate()` ended 8 s after its start while the servers did not answer. It now ends as `truncate()` does,
  30 s after the last completed metadata call. [K541](../status/k/K541.md) stays OPEN for the rest.
- A metadata server refused memory while it applied an entry could count the entry as applied with a shorter result than
  the others; it now refuses the entry. A store whose compaction thread cannot start no longer opens, and a failed merge
  run without that thread stops further metadata changes. [K580](../status/k/K580.md) stays OPEN for the rest.

## Known limits

- A `read()` of bytes whose members are only silent now waits for them up to 30 s (about 60 s at most, when one more
  good fragment arrives) instead of failing after about 14 s. Such reads hold fetch workers and FUSE threads: beside 80
  waiting readers a healthy file took 12.0 s to read (15.4 s before). A `read()` whose metadata side ran out of time now
  waits its 30 s too and ends `EIO` where it was `EBUSY`. ([K559](../status/k/K559.md))
- A fenced mount that cannot be reached can still answer `read()` with bytes another mount has since replaced for up to
  1 s; `stat()`, `write()` and `close()` there, and `read()` of bytes that mount has not yet saved, can still succeed for
  up to 30 s. A file several mounts use at once is as in 1.0.3. ([K675](../status/k/K675.md))
- A metadata server that is **always** about 20 s late still gives `EIO` at 30 s. ([K684](../status/k/K684.md))
- If every member's reply to a `mkdir()` is taken back for the whole call (each one was installing a metadata image
  while it answered), the call ends `EIO` after about 38 s (30 s retry deadline, then 8 s identity resolve), and the
  directory may nevertheless exist. During an image install, calls through a mount on the importing member completed fewer
  rounds (54 against 66, one run each), none failed; with no install no difference was seen (six pairs, median 0.995 of
  the build without the repair). ([K664](../status/k/K664.md))
- Full store: rejecting a remainder of many chunks costs up to three calls per ticket while the file's append stripe is
  held; a mount that ends before that pass leaves a plain `CLOSE`, so the size can move as before. When the give-back is
  kept after the tickets were rejected and a plain `CLOSE` follows, the bytes are stored later (by source only; no run
  has had that state). ([K625](../status/k/K625.md))
- After a last `close()` that failed with `EIO`, appended bytes stay unstored: other mounts see the grown size without
  them until the writing mount can store them. (K686)
- `fsync()` can return 0 when only one good copy of a chunk is left: one copy known to be missing and a second damaged
  afterwards with nothing reporting it. A later `read()` returns `EIO`. ([K479](../status/k/K479.md))
- `fsync()` returns `EIO` about 30 s after the servers stop taking new connections (every member starved, in the test).
  The listed test `k106_accept_starved` failed so in 1.0.4's address-checker run, 30.7 s after the first refused
  connection. 1.0.2's run page records its address-checker part (part 2) as PASS and names no red for this entry; 1.0.3 ran
  only the entries that hold a touched file, and no record there says this one ran. The test starves every member, a case the K550 repair does not claim to cover: it
  covers one such member. ([K538](../status/k/K538.md))
- `unlink()` of a symbolic link, or `rename()` onto a directory or symbolic link, can return `EBUSY` when the attributes
  of the object being removed keep changing (a time stamp is enough), until the passes run out. Linux does not fail
  these calls for that. By source, not run. ([K681](../status/k/K681.md), [K682](../status/k/K682.md))
- `test_k211_turn_content` is a known red: the first writer's bytes differ at two offsets (4194304 and 9437024 in this
  release's run) after every call returned success. ([K388](../status/k/K388.md))
- By source, not run: `chown()` of a set-user-ID or set-group-ID file by a caller with `CAP_CHOWN` who is not its owner
  and lacks `CAP_FOWNER` returns `EPERM` where Linux returns 0; nothing is changed. (K687)

- `test_k208_shrink_beside_fsync.py` can end "tested nothing": it needs a shrink to land in a short gap by chance. This
  is a limit of the test, not of the product. In a control of ten runs on one idle host, each alone, alternating this
  tree and 1.0.3 (`fa53680e6cfe`), the situation it looks for came up in 4 of 5 runs on each; the other two runs, one on
  each side, ended "tested nothing". No `pwrite()`, `fsync()` or `ftruncate()` returned an error, and the longest
  `fsync()` per cell was at most 0.005 s ([level 2 run](../status/2026-12/level2-104-20261230.md#k208-control-run-guards-timing-s-4-of-5-103-4-of-5)).
  (K690)

## Build and test

- The test runner could rebuild binaries while tests used them and mix build ids in one run. One id is now read per
  run and such a rebuild is refused. ([K577](../status/k/K577.md))

## What was tested

- [Release run](../status/2026-12/release-run-104-20261230.md) on `376482a5d582`: the thread-checker and address-checker
  lists and the 1.0.3-store cell passed; one entry of each list is not a plain pass (named there).
- [Level 2 run](../status/2026-12/level2-104-20261230.md) on the same tree: **FAIL** on `make test-all` for
  `test_k208_shrink_beside_fsync.py` beside the listed known red `test_k211_turn_content`. The K208 red is classed as the
  test's timing (K690, under Known limits): it came under that run's 8 jobs, but the test also missed on an idle host. The mounted rows and
  the POSIX suites over TCP and RDMA passed; the K585 and K590 cells are NOTRUN, and K652 has no mounted cell.
- Not tested: power loss and host failure.
