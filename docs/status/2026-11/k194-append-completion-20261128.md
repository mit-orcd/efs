# K194: an applied O_APPEND stayed half-finished for other clients (Nov 28 2026)

Verdict: **PASS on nuc (loopback TCP) for the six two-client cases: devel `b3efcf2b8` fails four of them, the fix
passes all six. NOTRUN: full gate, gcc 11, TSan, ASan, RDMA, across hosts.** Row [K194](../k/K194.md), related
[K188](../k/K188.md). Branch `claude/k194-append-completion`; product commits `85e011c2f`, `3e5dd5d27`, `0d4c90ab4`.
Wire change: protocol 7, so mixed builds refuse each other.

## What an application sees on devel

Healthy cluster, two clients, one file opened with `O_APPEND`. Client A's `write()` and `fsync()` succeed; inside the
client the flush was answered "stale" (another change got in first) although A's record was stored. A writes nothing
more. Then, while any client holds the file open:

| Client B | devel `b3efcf2b8` | fix | A local file system |
|----------|-------------------|-----|---------------------|
| `stat()` after A's `fsync()` | old size (0) | 131072 | new size |
| `write()` with `O_APPEND` | `EIO` after 25.9 s | 4096 after under 0.02 s | returns at once |
| `truncate()` | `EBUSY` after 8.0 s | 0 within 0.01 s | returns at once |

A's data was stored throughout. A second defect found while reading, now reproduced (case `lost`): while A's second
append is in flight (A stopped), B `pwrite()`s inside that range and `fsync()`s; devel then reports the file as long as
A's second append, which A has not written. B writes nothing wrong; the size counts bytes that are not there.

## Cause

The server completes an append reservation from a flush answered OK, from the close step, or from a fence. A flush
answered STALE completed nothing, and the client sends nothing more for records it was told are applied. The
completion pass for several reservations (catch-up) completed every writer's rows up to the flushing client's size.

## Fix

- A STALE flush runs the completion pass for each of its files whose records in the request are all published. If that
  pass fails, the answer is BUSY, so the identical resend runs it again
  ([failure route](../../how-it-works/failure-routes.md#raft-host-report-resolve)). Every file of a request is
  resolved, not the first 32.
- Catch-up completes only the requester's reservations.
- The client's owed end (K188) travels beside the written size with the content epoch of the grant; the server counts it
  only for a file still at that epoch, so an end from before a `truncate()` changes no length. The append reply carries
  the epoch. The client's mirror of the 32-file limit, its drop on OK and the floor under its cached size are removed.

Not changed: B still polls (400 attempts, about 26 s, then `EIO`) when A is alive but does not publish.

**Remaining:** a client that stops between the apply and the completion (or gives up while the answer stays BUSY)
leaves the append open until no client holds the file open, or until its session is fenced.

## Evidence

nuc: 8 cores, kernel 6.12.0-211.67.1.el10_2, gcc 14.3.1, three members and the mounts on loopback TCP, store and
`TMPDIR` on the home disk, ports pinned to 18900-18999. The STALE answer is forced with the test fault
`EFS_FAULT_REPORT_STALE_FILE`; how often real load produces it was not measured.

```bash
make -j8 efs-fuse efs-mgmt efsd tests/faults/efsd
```

```bash
python3 tests/test_k188_held_append.py
```

One budget row of 30 s replaces the two 15 s rows of `rewrite` and `cut`: three rows (the new cases separate) put the
gate model over its 1750 s bound once merged with devel `e4553e67b`.

| Check | Result |
|-------|--------|
| six cases, devel `b3efcf2b8` with the new test | `rewrite`, `cut` PASS; `open`, `closed`, `stale-cut`, `lost` FAIL as above |
| six cases, fix | PASS, 11 s |
| all six, one cluster and shared mounts (the committed form): five runs alone; five beside `scripts/evidence/k188/disk_load.sh` | PASS, 6.2 to 7.3 s; PASS, 19.1 to 21.6 s |
| devel `b3efcf2b8` with the committed test | the same four cases FAIL |
| `test_append_transaction`, `test_append_cleanup`, `test_meta_apply`, `test_declaration_gate` (nuc) | PASS (RDMA frame path NOTRUN) |
| live, fix: K110, K129 idle and dead, K137 shared and hold, K142, K114 `append`, K188 flush after truncate, K42 reap, append sequence, K106 `report` and `reportrewrite`, K38 two, REPORT step-down, K122 late report (first variant) | PASS, 16 of 16 commands |
| the other four K122 variants, the rest of the gate | NOTRUN |
| `python3 tests/test_k194_report_resolve.py` (resolve rules, ten source mutants) | PASS, ten killed |
| `python3 scripts/evidence/k188/owed_mutants.py` (client owed-end rules) | 12 of 12 killed |
| tests that read the changed sources, Mac | pass, or fail the same way on a devel copy (Linux-only); those 33 on nuc pass, three of them excepted because they need arguments |

**Appends per second** (`scripts/evidence/k188/append_rate.py --appenders N --seconds S`, four alternated runs per
tree; rule: slower beyond noise when a median is lower by more than the larger max-to-min spread):

| appenders, store, run length | devel median (runs) | fix median (runs) | verdict |
|------------------------------|---------------------|-------------------|---------|
| 1, disk, 10 s | 35 (35, 35, 35, 33) | 34 (35, 34, 34, 34) | not slower |
| 16, disk, 10 s | 124.5 (136, 123, 126, 122) | 129.5 (129, 127, 132, 130) | not slower |
| 1, tmpfs, 6 s | 123 (112, 123, 123, 134) | 123.5 (118, 124, 134, 123) | not slower |
| 16, tmpfs, 6 s | 475 (489, 442, 481, 469) | 467.5 (460, 490, 475, 410) | not slower |

Four runs do not exclude a cost of a few percent. The added work: one inode-row read per append reservation, and in a
STALE flush one ticket read per record of a file with an open append.

Raw logs and binary hashes: `/Users/mike/efs-artifacts/k194-append-completion-20261128/` (`SHA256SUMS`). On a shared
host pin the ports first (`ports_patch.py` with the captures). Remove the run tree afterwards.
