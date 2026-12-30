State of Dec 30, 2026. The figures are of that date; the linked tables are written from the rows and are current.

# Where EFS stands

EFS is a distributed file system that a program uses through a mount, with ordinary POSIX calls.

## Released

| Release | Released | Notes |
| --- | --- | --- |
| Alpha 1.0 | Dec 21, 2026 | [1.0 notes](../release-notes/alpha-1.0.md) |
| Alpha 1.0.1 | Dec 28, 2026 | [1.0.1 notes](../release-notes/alpha-1.0.1.md) |
| Alpha 1.0.2 | Dec 29, 2026 | [1.0.2 notes](../release-notes/alpha-1.0.2.md) |
| Alpha 1.0.3 | Dec 29, 2026 | [1.0.3 notes](../release-notes/alpha-1.0.3.md) |

The dates and commits are in the [release roadmap](release-roadmap.md). Alpha 1.0.3 is a speed release. Repeated reads of files that one mount has to itself were 1.4 to 7 times as fast as in 1.0.2 ([1.0.3 notes](../release-notes/alpha-1.0.3.md#reading)).

## In work: alpha 1.0.4

Alpha 1.0.4 is the bug fix release ([D243](decisions.md)). It holds repairs, also those that need long tests ([release roadmap](release-roadmap.md)). It also takes metadata database code, first the part that changes nothing for a normal server ([D253](decisions.md)). The tech lead finishes it ([D248](decisions.md)). It is being finished these days.

## Open rows

There are [685 K rows](index/k-by-state.md). [307](index/k-by-area.md) of them are not closed: [281 OPEN](index/k-by-state.md), [17 VERIFY](index/k-by-state.md) and [9 DECIDED](index/k-by-state.md). By the release or package in which their Track line places them:

| Group | Open rows |
| --- | ---: |
| Placed in 1.0.4 | [33](index/k-by-release.md) |
| Placed in a package 1.0.5 to 1.0.14 | [29](index/k-by-release.md) |
| Placed in 1.1 or a later release | [43](index/k-by-release.md) |
| Placed only in a release that is out (1.0.2 or 1.0.3) | [0](index/k-by-release.md) |
| Placed in no release | [202](index/k-by-release.md) |

A row placed in several is counted in the first group that fits. The groups by area are in [open rows by area](open-by-area.md).

## Before you use alpha 1.0.3

1. Use disposable data on a trusted network ([1.0.3 notes](../release-notes/alpha-1.0.3.md)).
2. There is no rolling upgrade. Stop every mount and every server, install the new build everywhere, and start every server again. Do not use `server.sh init` or `--init-cluster` on an existing cluster ([1.0.3 notes](../release-notes/alpha-1.0.3.md#upgrading-from-102)).
3. There is no supported way back to 1.0.1. A 1.0.1 server refuses a store that 1.0.2 has served ([1.0.2 notes](../release-notes/alpha-1.0.2.md#upgrading-from-101), which the 1.0.3 notes keep in force).
4. A mount that an operator shuts out while it is still running may answer `read()` of a file it had to itself with older bytes, for up to 1 s. After that, `read()` returns `EIO` ([1.0.3 notes](../release-notes/alpha-1.0.3.md#one-new-limit)).
5. A `write()` or `writev()` that the kernel sends as more than one request is not atomic against another mount's `write()` with `O_APPEND`. Bytes can be lost or records torn, and every call returns success. This is a stated limit since 1.0 ([1.0.2 notes](../release-notes/alpha-1.0.2.md#known-problems), K388).

Rare defects that are parked are listed in [known errors](known-errors.md). For example, `rename()` in a loop while members restart one at a time returned `-1 EIO` once, in 1 run on one host; 0 times in 20 runs and 180 restarts since (K337).
