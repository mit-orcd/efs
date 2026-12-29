# EFS alpha 1.0.3: release notes

**DRAFT: not released.** The release head is `b1e8ac72db`. The release tests ran on `fa53680e6c`; `b1e8ac72db` changes tests only
(`src` and `include` are the same tree).

**Alpha 1.0.3, tag `v1.0.3-alpha`.** Use disposable data on a trusted network, as with [alpha 1.0](alpha-1.0.md). It is a
performance release: two changes in the client's reading. The [1.0.2 notes](alpha-1.0.2.md) stay true unless this page says
otherwise.

## Upgrading from 1.0.2

Servers and stored format are unchanged since 1.0.2 (no source difference); only the mount program differs (`git diff
v1.0.2-alpha fa53680e6c -- src/server src/common src/meta include/efs/protocol.h` is empty). A server refuses a server
of another build, so all servers change together; there is no rolling upgrade. A mount is checked by its protocol number
(28 in both), so a 1.0.2 mount is not refused: change every mount too. A 1.0.3 mount on 1.0.2 servers has not been run.

1. Unmount every mount, on every client host: `./scripts/client.sh stop /mnt/efs`.
2. Stop every server, on every server host: `./scripts/server.sh stop /data/efs`.
3. Install the 1.0.3 build on every server host and every client host.
4. Start every server with `./scripts/server.sh ADDR:PORT STORAGE`. **Do not use `server.sh init` or `--init-cluster` on an
   existing cluster.**
5. Mount again.

- **Coming from 1.0.1:** follow the [1.0.2 steps](alpha-1.0.2.md#upgrading-from-101) with the 1.0.3 build, and read their
  warning first. There is no supported way back to 1.0.1.

## Reading

**GAP: figures of the comparison with 1.0.2.**

- A file that only this mount has to itself asks the servers for its attributes at most about once per second while it
  reads, not at every `read()` (K668). A file read less often than once per second gains nothing. It applies to a
  `read()` that ends inside the file, when the mount holds the data's places already and has nothing unsaved for the
  file; otherwise the mount asks as 1.0.2 did. A file that several mounts have open is read as before.
- A mount remembers up to 1,024 files it has read instead of 64 ([K424](../status/k/K424.md), first part). The memory
  for this grows from 3.5 KiB to 56 KiB per mount. Two files can still share a place, by their inode numbers, and push
  each other out.

## One new limit

A mount that an operator shuts out (`efs-mgmt raft-session ... fence`) **while it is still running** may answer `read()` of a
file it had to itself with older bytes. The check of the mount's right is at most 1 s old when a `read()` begins to be
answered; the reply itself may come a little later. After that `read()` returns `EIO`. The longest time seen was 0.75 s
from the return of another mount's `write()`, over four runs over TCP and one over RDMA on one host, on `77081af75f`,
before the age limit below was added ([run page](../status/2026-12/k668-kept-view-20261229.md)). The same 1 s (`EFS_READ_KEPT_ATTR_MS`) limits how old the attributes a
`read()` answers from may be. A page of an `mmap()` mapping that is read from the servers in that
time is such a `read()` (by reading the code, not run).

`stat()` and `fstat()` on such a mount can answer from what it holds for up to 30 s, as in 1.0.2. No other mount sees wrong
data ([POSIX subset](../using/alpha-1.0-posix.md), P40).

## Also know

- A mount that has a file to itself may read a piece of it from the place where it was before the servers moved it, until that
  place is removed; the content is the same. The servers move no piece of an open file today.

## Known problems

Everything under [Known problems of 1.0.2](alpha-1.0.2.md#known-problems), and the limits it carries from earlier releases,
stays: this release changes no server code and repairs none of those entries. One of them can last a little longer:

- **K664** (the open part of [K631](../status/k/K631.md), under which the 1.0.2 notes list it): with 1.0.3 a wrong answer
  about an open file lasts at most 1 s longer than with 1.0.2. While a server takes over metadata from another it can give
  an older state; 1.0.2 asked again at the next `read()`, 1.0.3 may answer from what it noted. Seen in units only
  ([run page](../status/2026-12/k668-kept-view-20261229.md)).
- **K672:** an `open()`, `stat()` or other call that is already waiting for a server when the mount is shut out returns -1 `EIO`
  only after up to 30 s. By the code it is the same in 1.0.2.

**GAP:** whether the 1.0 limit on eight readers of eight files ([K424](../status/k/K424.md), L63 in the
[1.0 notes](alpha-1.0.md)) still holds with 1.0.3 is not measured.

## What was tested

The release run, on `fa53680e6c` (page `gate103-run-20261229.md`). **GAP: its results and the link to the page.**

- `make test-all` on one host, and the RDMA lines.
- Q3T and Q3R with the POSIX suites.
- K109; k14 over TCP and RDMA; c5.
- The read rows K473 and K485/K482.

The comparison with 1.0.2. **GAP: its results.**

Everything else is cited from 1.0.2, because no server, common, metadata or protocol code changed.

- A `read()` held across another mount's recall of the file (K668): unit, no mounted form ([run page](../status/2026-12/k668-kept-view-20261229.md)).
