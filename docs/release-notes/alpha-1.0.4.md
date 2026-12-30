# EFS alpha 1.0.4: release notes (draft)

**DRAFT: not released.**

This page lists only repairs that have a commit on one of four branches: `grok/104` (head `7f06a1b9b1`, base
`v1.0.2-alpha`); `claude/104-server` (head `bae6423a80`, `grok/104` plus more, without 1.0.3); `claude/104` (head
`57813e3ac2`, `grok/104` and `v1.0.3-alpha`); `claude/104-k559` (head `b52caa8c10`, contains `v1.0.3-alpha`, without
`grok/104`). Heads as read on Dec 29 while work on them went on. None is on devel or marked FIXED, no run of them
all together on top of 1.0.3 was read, and the list will change. Accepted by reading, with no test verdict yet: K535,
K567, K579, K583, K585, K588, K589, K590, K591, K601, K614, K626, K629, K630, K662 and K663. K578 is accepted by code reading, its second reading is open. The others are not accepted.

## Repairs

- A metadata server that fell behind could stay behind while writes went on. Covered in part: the leader no longer
  records a snapshot point with no export queued. Left: a failed export and a restarted leader still stall (units).
  ([K461](../status/k/K461.md))
- On `claude/104`: after `rewinddir()` a directory listing returned names already removed. It now reads the directory
  again. ([K522](../status/k/K522.md))
- Two `efs-fuse` starts on one mount point at the same moment: the refused one could unmount the serving mount, and
  `stat()` then failed `ENOTCONN`. It is now refused before it mounts. Left: a bind or listen failure after the mount
  still unmounts by path; two starts with another `TMPDIR` or lock are not covered. ([K535](../status/k/K535.md))
- On `claude/104-k559`, client part only: `read()` failed `EIO` after about 11 s when fragments were not reached. It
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
  now placed again. Left: with servers powered off or silent the call can still fail `EIO`.
  ([K585](../status/k/K585.md))
- On `claude/104`: `fsync()` or `close()` of a new file could return `EIO` and leave it empty when another mount
  looked the name up during the create. The create no longer takes back rights it gave up.
  ([K587](../status/k/K587.md))
- RDMA, by reading: a call could wait to its bound and fail `EIO` or `EBUSY` after a missed wake-up. The missed
  wake-up is removed. ([K588](../status/k/K588.md))
- While a server stopped, `fsync()` could fail `EIO`; it now asks another server and returns 0. On `claude/104-server`
  the same cut of `mkdir()`, `rename()`, `link()`, `unlink()`, lock, xattr and report forwards is retried too.
  ([K589](../status/k/K589.md))
- On `claude/104-server`: `unlink()` or `rename()` sent again could return `EIO` although the change was made; the
  request is now sent on to a server that can read the verdict. ([K590](../status/k/K590.md))
- By reading: after a recovery pass, `open(O_CREAT)`, `mkdir()`, `rename()`, `link()` or `unlink()` of a name could
  answer `EBUSY` with no time bound. The recovery mark is now kept. ([K591](../status/k/K591.md))
- By source: a confirmed change could be lost in a power cut after a leader change. A leader now counts its own copy
  only when synced. ([K601](../status/k/K601.md))
- A second `SIGTERM` or a `SIGHUP` during an unmount ended `efs-fuse` before it revoked its session, and other mounts
  got `EIO`. Once an unmount has begun, `SIGTERM`, `SIGHUP` and `SIGINT` are ignored, so a second one of these no
  longer ends `efs-fuse` early. ([K614](../status/k/K614.md))
- `unlink()` of a last link could remove a file another client had just opened; its `pread()` and `pwrite()` then
  failed `ENOENT`. The open file now stays. ([K626](../status/k/K626.md))
- On `claude/104-server`: `efs-mgmt raft-mkfs` sent while the cluster formed by itself answered "not formed". It now
  answers as for a formed cluster. ([K629](../status/k/K629.md))
- On `claude/104-k559`: `efsd` started by `server.sh` ended when its terminal ended. It now stays up.
  ([K630](../status/k/K630.md))
- `unlink()`, `link()` or `rename()` sent again returned `ENOENT` when the parent directory was gone, although the
  first copy succeeded. It now returns 0. On `claude/104-server` `rmdir()`, a plain create, `symlink()` and
  `mknod()` sent again are covered too. On `claude/104-server`, `mkdir()` in a directory just removed by another
  process no longer writes log entries from an unread row (K679). ([K652](../status/k/K652.md))
- The server log no longer calls a stopped server answering, or an answering server silent, around a metadata image.
  ([K653](../status/k/K653.md))
- After a refused allocation, thread or merge, a metadata store could go on and differ from the others or crash (units
  and reading only). It now refuses further changes, the open or the entry. ([K662](../status/k/K662.md))
- A failed `fstat()` of the Raft log at start was taken for an empty log, so confirmed files could be missing. The
  server now refuses to start and names the error. Left: damaged-record replay, the durable mark and the zero KV log
  header. ([K663](../status/k/K663.md))

## Known limit (placeholder)

Placeholder until the sentence arrives with the code of K675 (decision D255). Nothing here is marked repaired. A mount
cut off from the members can return older bytes for up to 1 s after an operator fenced it; a mount that can be reached
is stopped at once; `stat()` and `read()` calls not served from memory keep the 30 s.

## Build and test

- The test runner could rebuild binaries while tests used them and mix build ids in one run. One id is now read per
  run and such a rebuild is refused. The Linux run of this is still owed. ([K577](../status/k/K577.md))

## What was tested

Only what the reports on `grok/104` show; for the other three branches no run results were read.

- Unit tests and cells, mostly one run each, mostly on fcstor003 over TCP. [K614](../status/k/K614.md) ran on fcstor004;
  several units ran only on the Mac. Mounted cells ran for only some rows.
- `make test` against `v1.0.2-alpha` on fcstor003, one run each. At `f7c1d3ccfd`: base 977 with 0 FAIL, branch 988 with
  1 FAIL. At `e3a0d74c85`: base 978 with 0 FAIL, branch 989 with 4 FAIL (two committed red tests of open rows, in three
  entries, and one count check, updated in `7f06a1b9b1`, then run on the Mac only). 3 NOTRUN on each side both times.
  The full comparison was not rerun after `7f06a1b9b1`.
- The K106 "all starved" cell fails now and then with two `fsync()` `EIO` after 30 s; it did so once on the base too. With
  one or two runs per commit it says nothing about any repair.
- No RDMA run over a link. No release run.
