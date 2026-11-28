# K194: an applied O_APPEND stayed half-finished for other clients (Nov 28 2026)

Verdict: **PASS on nuc (loopback TCP) for the eight two-client cases: devel `b3efcf2b8` fails six of them, the fix
passes all eight. NOTRUN: full gate, gcc 11, TSan, ASan, RDMA, across hosts.** Row [K194](../k/K194.md), related
[K188](../k/K188.md). Branch `claude/k194-append-completion`; product commits `85e011c2f`, `3e5dd5d27`, `0d4c90ab4`, `d00d34541`.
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

A's data was stored throughout.

Two more cases of the same unfinished or wrongly finished append:

- **A file lengthens again after `truncate()`** (case `relen`). B `pwrite()`s inside A's applied append and `fsync()`s,
  then `truncate(0)`; A `pwrite()`s 4 KiB at 0 and `fsync()`s. devel: `stat()` reports 131072 and `read()` returns
  126976 zero bytes past A's 4 KiB; that length is stored. A local file system and the fix: 4096.
- **A length covers appends not yet flushed** (case `lost`). While A has flushed neither of two appends (stopped), B
  `pwrite()`s inside the second and `fsync()`s. devel: a third client's `stat()` reports 135168 at once. Fix: 0 until
  A publishes. A local file system would report 135168 *with A's bytes there*; so here the fix differs from it too:
  B's `fsync()` returns 0 but its bytes inside A's open range raise no other client's size before A publishes. When A
  publishes, A's append replaces what B wrote there (publication order, also on devel).
- **If A dies instead** (case `lost-killed`, same steps, A's client killed). Fix: B's `fsync()` returns 0, B and a third
  client see size 0 and read nothing, still so 35 s later; nothing releases it by itself (K129: the operator fences the
  dead session). After `efs-mgmt raft-session ... fence`: size 135168 and B's bytes read back. devel: 135168 with B's
  bytes at once, because B's flush completed the dead client's reservations. So B's bytes are stored, not lost, but
  stay unreadable until the fence. A local file system shows them at once.

## Cause

The server completes an append reservation from a flush answered OK, from the close step, or from a fence. A flush
answered STALE completed nothing, and the client sends nothing more for records it was told are applied. The
completion pass for several reservations (catch-up) completed every writer's rows up to the flushing client's size.

## Fix

- A STALE flush runs the completion pass for each of its files whose records in the request are all published. If that
  pass fails, the answer is BUSY, so the identical resend runs it again
  ([failure route](../../how-it-works/failure-routes.md#raft-host-report-resolve)). Every file of a request is
  resolved, not the first 32.
- Catch-up completes only the requester's reservations. Its command always names the writer; the form without one is
  refused.
- The client's owed end (K188) travels beside the written size with the content epoch of the grant; the server counts it
  only for a file still at that epoch, so an end from before a `truncate()` changes no length. The append reply carries
  the epoch. The client's mirror of the 32-file limit, its drop on OK and the floor under its cached size are removed.

Not changed: B still polls (400 attempts, about 26 s, then `EIO`) when A is alive but does not publish.

**Remaining:** a client that stops between the apply and the completion (or gives up while the answer stays BUSY)
leaves the append open until no client holds the file open, or until its session is fenced. While the completion keeps
failing, A's `fsync()` returns `EIO` after 30 s although its data is stored, and others see the old size.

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

One budget row of 35 s replaces the two 15 s rows of `rewrite` and `cut`: separate rows for the new cases put the gate
model over its 1750 s bound once merged with devel `e4553e67b`; the one row gives 1746 s merged.

| Check | Result |
|-------|--------|
| eight cases, devel `b3efcf2b8` with the committed test | `rewrite`, `cut` PASS; `open`, `closed`, `stale-cut`, `lost`, `relen`, `held` FAIL (`held`: A's `fsync()` returned 0, no completion tried, B saw size 0) |
| eight cases, fix | PASS; `held`: A's `fsync()` waited while the completion failed and returned 0 after 0.08 s once it could succeed |
| fix, `test_k188_held_append.py held-kept` (completion fails for good; not in the gate) | A's `fsync()` `EIO` after 30.00 s, B saw size 0 |
| `test_k188_held_append.py lost-killed` (observation, not in the gate), devel and fix | as above: devel 135168 at once; fix 0 until the operator fence, then 135168 with B's bytes |
| eight cases, five runs alone; five beside `scripts/evidence/k188/disk_load.sh` | PASS, 6.5 to 7.4 s; PASS, 23.5 to 25.8 s |
| `test_append_transaction`, `test_append_cleanup`, `test_meta_apply`, `test_declaration_gate` (nuc) | PASS (RDMA frame path NOTRUN) |
| live, fix: K110, K129 idle and dead, K137 shared and hold, K142, K114 `append`, K188 flush after truncate, K42 reap, append sequence, K106 `report` and `reportrewrite`, K38 two, REPORT step-down, K122 late report (all five variants) | PASS, 20 of 20 commands |
| the 195 fast Python tests that read `raft_host.c` or `append.c` (nuc) | PASS |
| the rest of the gate | NOTRUN |
| `python3 tests/test_k194_report_resolve.py` (resolve rules, ten source mutants) | PASS, ten killed |
| `python3 scripts/evidence/k188/owed_mutants.py` (client owed-end rules) | 12 of 12 killed |
| tests that read the changed sources, Mac | pass, or fail the same way on a devel copy (Linux-only); those 33 on nuc pass, three of them excepted because they need arguments |

**After merging devel `e4553e67b`** (`7d5b30cc5`; the table above ran before it), nuc, same commands: eight cases,
197 fast Python tests reading `raft_host.c` or `append.c`, the first 14 live commands of the list above, and
`test_append_transaction`, `test_append_cleanup`, `test_meta_apply`, `test_txn`, `test_declaration_gate`: all PASS.
REPORT step-down and K122 not repeated. Binaries: `efsd` `5f65aeab`, `efs-fuse` `f6b6d03a`, fault `efsd` `222c3652`.

**Appends per second** (`scripts/evidence/k188/append_rate.py --appenders N --seconds S`, four alternated runs per
tree; rule: slower beyond noise when a median is lower by more than the larger max-to-min spread):

| appenders, store, run length | devel median (runs) | fix median (runs) | verdict |
|------------------------------|---------------------|-------------------|---------|
| 1, disk, 10 s | 35 (35, 35, 35, 33) | 34 (35, 34, 34, 34) | not slower |
| 16, disk, 10 s | 124.5 (136, 123, 126, 122) | 129.5 (129, 127, 132, 130) | not slower |
| 1, tmpfs, 6 s | 123 (112, 123, 123, 134) | 123.5 (118, 124, 134, 123) | not slower |
| 16, tmpfs, 6 s | 475 (489, 442, 481, 469) | 467.5 (460, 490, 475, 410) | not slower |

Four runs do not exclude a cost of a few percent. The added work: one inode-row read per append reservation, and in a
STALE flush one ticket read per record of a file with an open append. Measured before `d00d34541`, which made that row
read a local one; not measured again.

Binaries of the final runs (sha256 prefixes): fix, server sources of `d00d34541`: `efsd` `4c0cdc25`, `efs-fuse`
`769135ec`, fault `efsd` `d81a942e`; devel `b3efcf2b8`: `efsd` `badb3667`, `efs-fuse` `b3bc0eac`, fault `efsd`
`2e2dda06`. Raw logs and full hashes: `/Users/mike/efs-artifacts/k194-append-completion-20261128/` (`SHA256SUMS`,
its own sha256 `8411dfecf8be915c`). On a shared
host pin the ports first (`ports_patch.py` with the captures). Remove the run tree afterwards.
