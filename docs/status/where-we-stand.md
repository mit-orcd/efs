State of Jan 2, 2027, with the 1.0.5.0 release. The counts of open rows are of Dec 30, 2026; the linked tables are written from the rows and are current.

# Where EFS stands

EFS is a distributed file system that a program uses through a mount, with ordinary POSIX calls.

## Released

| Release | Released | Notes |
| --- | --- | --- |
| Alpha 1.0 | Dec 21, 2026 | [1.0 notes](../release-notes/alpha-1.0.md) |
| Alpha 1.0.1 | Dec 28, 2026 | [1.0.1 notes](../release-notes/alpha-1.0.1.md) |
| Alpha 1.0.2 | Dec 29, 2026 | [1.0.2 notes](../release-notes/alpha-1.0.2.md) |
| Alpha 1.0.3 | Dec 29, 2026 | [1.0.3 notes](../release-notes/alpha-1.0.3.md) |
| Alpha 1.0.4 | Dec 30, 2026 | [1.0.4 notes](../release-notes/alpha-1.0.4.md) |
| Alpha 1.0.5.0 | Jan 2, 2027 | [1.0.5.0 notes](../release-notes/alpha-1.0.5.0.md) |

The dates and commits are in the [release roadmap](release-roadmap.md). Alpha 1.0.4 is a repair release ([1.0.4 notes](../release-notes/alpha-1.0.4.md)); K593 is not in it. Its level 2 run is FAIL on `make test-all`, and the notes say why ([what was tested](../release-notes/alpha-1.0.4.md#what-was-tested)).

## Open rows

There are [690 K rows](index/k-by-state.md). [309](index/k-by-area.md) of them are not closed: [284 OPEN](index/k-by-state.md), [16 VERIFY](index/k-by-state.md) and [9 DECIDED](index/k-by-state.md). By the release or package in which their Track line places them:

| Group | Open rows |
| --- | ---: |
| Placed in a package 1.0.5 to 1.0.14 | [29](index/k-by-release.md) |
| Placed in 1.1 or a later release | [45](index/k-by-release.md) |
| Placed only in a release that is out (1.0.2 to 1.0.4) | [31](index/k-by-release.md) |
| Placed in no release | [204](index/k-by-release.md) |

A row placed in several is counted in the first group that fits. The groups by area are in [open rows by area](open-by-area.md).

## Before you use alpha 1.0.5.0

1. Use disposable data on a trusted network. 1.0.5.0 does not open the stores of 1.0.4 or earlier: format a new cluster ([1.0.5.0 notes](../release-notes/alpha-1.0.5.0.md#upgrading-from-104)).
2. There is no rolling upgrade and no mixed cluster. Stop every mount and every server, install 1.0.5.0 everywhere, then start the servers and mount again. Use `server.sh init` or `--init-cluster` once, for a new cluster only.
3. On a mount that has written several hundred thousand files, `stat()` and `rename()` can fail with `ENOMEM`; the notes give a workaround ([1.0.5.0 notes](../release-notes/alpha-1.0.5.0.md#known-issues), K693).
4. A fenced mount that cannot be reached can still answer `read()` with bytes another mount has since replaced for up to 1 s; `stat()`, `write()` and `close()` there can still succeed for up to 30 s ([1.0.4 notes](../release-notes/alpha-1.0.4.md#known-limits), K675).
5. A `write()` or `writev()` that the kernel sends as more than one request is not atomic against another mount's `write()` with `O_APPEND`. Bytes can be lost or records torn, and every call returns success. This is a stated limit since 1.0 ([1.0.2 notes](../release-notes/alpha-1.0.2.md#known-problems), K388).

Rare defects that are parked are listed in [known errors](known-errors.md). For example, `rename()` in a loop while members restart one at a time returned `-1 EIO` once, in 1 run on one host; 0 times in 20 runs and 180 restarts since (K337).
