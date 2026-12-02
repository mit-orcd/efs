# K208: fsync() fails with EIO after 30 s while another mount shrinks the file back to back (Dec 2)

Row: [K208](../k/K208.md). Release gate: NOTRUN (live cluster gates deferred by the user).
**Verdict: FAIL, still open. On devel `2e7658d7f` (healthy three-member clusters, TCP, no hook), mount A `pwrite()`s 1 MiB and calls
`fsync()` while mount B `ftruncate()`s the file 4 KiB shorter, back to back for 30 s, cutting none of A's bytes: A's `fsync()`
returns -1 `EIO` after 30.0 s in 7 of 16 rounds (eight clusters at once) and in 5 of 10 rounds (one cluster alone). With one
shrink every 0.2 s (the row's own case) it does not reproduce: 0 errors in 3,776 `fsync()` calls, 104 rounds, longest 1.80 s.**

## In POSIX terms

Client A calls `pwrite(fd, 1 MiB, off)` (returns 1,048,576) and `fsync(fd)`. Client B calls `ftruncate()` on the same file again and
again (every call returns 0), each time to a size above A's byte range, so no byte of A is cut. POSIX expects A's `fsync()` to
return 0 once the bytes are stable: a truncate beyond the written range does not touch them. Here `fsync()` does not complete
while the shrinks continue (it takes as long as the storm: 18 to 30 s) and when the call's 30 s run out it returns -1 `EIO`. On
disk nothing is lost: after the `EIO` the next `fsync()` on the same descriptor returns 0 (0.00 to 0.03 s, the shrinks have ended),
a third mount's `read()` of the 1 MiB returns all 1,048,576 bytes equal to what was written (4 of 4 rounds), and `close()` returns
0. The bytes are published as soon as the shrinks stop; the error is a refusal to wait out a livelock, not a loss.

## Measured

Driver `scripts/evidence/k208/rounds.py` (branch `claude/k208-rate`), tree = `git archive 2e7658d7f` plus the driver, built on
intel1 (8 cores). Per round: mount A one file of 1 GiB, 1 MiB `pwrite()` at one of 8 places then `fsync()`, repeated until the
shrinking ends; mount B shrinks 4 KiB at a time. Burst round: 30 shrinks 0.2 s apart. Storm round: back to back for 30 s (21 to 36 shrinks per second here: 21 to 26 with eight clusters at once, 30 to 36 alone).

| cell | copies | rounds | fsync() calls | EIO | longest fsync() |
| --- | --- | --- | --- | --- | --- |
| burst (0.2 s gap) | 8 at once | 104 | 3,776 | 0 | 1.80 s |
| storm (30 s) | 8 at once | 16 | 27 | 7 rounds, each after 30.1 s | 30.34 s |
| storm (30 s) | 1 alone | 10 | 22 | 5 rounds, after 30.0 to 30.1 s | 30.14 s |
| storm (30 s), logs kept | 1 alone | 6 | 15 | 4 rounds, after 30.0 to 30.1 s | 30.10 s |

`pwrite()` returned the full 1 MiB and `ftruncate()` returned 0 in every call. Load does not matter (7 of 16 against 5 of 10). In
a storm round the first `fsync()` runs as long as the storm, up to 30 s: if the storm outlasts the call's 30 s it is `EIO`, else
it ends 0 when the shrinks stop.

## Where the 30 s go (one failing round, run with `EFS_REPORT_DBG=1`)

Mount A, `report-loop ino=4097 rounds=434 stale=434 busy=0 ms=30043 rpc_ms=1242 replay_ms=20158 sleep_ms=8621 recs=8 stuck=0
rc=-14`, then `report-sync-fail ... stage=report total_ms=30043 rc=-14` and `efs-fuse fsync: stale generation`. Sixteen quick
rounds are not the picture, 434 are: each REPORT is answered STALE (`rc=-14`), the mount pulls the row (2 to 15 ms), sends the 8
chunks of the record again (`report-stale: chunks=8 runs=1 committed=0 replayed=8`, 20 to 50 ms), waits about 20 ms and sends
the REPORT again: 69 ms per round on average. Not a busy wait and not D64's no-progress budget (`busy=0`, `stuck=0`): the loop
spends the call's whole 30 s deadline.
Server, member 1: `pub-stale why=authority ino=4097 ci=24 ... epoch=2847 want=b20 have=1` (the record's captured epoch 2847, the
file's 0xb20 = 2848, one shrink ahead, every time; rate-limited in the log). The refusal is the first check of the publish:
`efs_chunk_publish_epoch` (`include/efs/protocol.h`) answers `EFS_ERR_STALE` whenever a record that carries a captured epoch
differs from the file's current `content_epoch`, whatever byte range it covers; `host_pub_*` in `src/server/raft_host.c` notes it.
Every shrink raises `content_epoch`. In that run B shrinks every 30 to 34 ms, a round takes 69 ms: during each round at least one more
shrink lands, so the record is one epoch old when it arrives, every round, for as long as the shrinks run. With a gap of 0.2 s a
round fits between two shrinks (0 errors in 3,776 calls).
This is not the chain of the row's Disposition (a first step refused beside a shrink, the member records an abort, the same id
meets its own abort): no `resolve ... rc=-14` line, `stuck=0`; the refusal here is the plain epoch comparison, every time.
K211 piece 2 (send again under a new id inside the call's budget) changes the identity, not the epoch: a new id captured at
the pull still lags the file by the shrinks that land during the 69 ms that follow, so it cannot get one publication through.

## Where a fix would go (proposal, nothing built)

1. Principled, server: a record whose captured epoch is older than the file's may still be accepted when no truncate in between
   cut below the record's byte range (the shrinks above are all above A's bytes). That needs the history of recent truncates as
   `(epoch, new size)` in the file row (a short ring), compared in the same publish check and again in the apply-side fence
   (`efs_chunk_publish_epoch`, `host_pub_*` publish path in `src/server/raft_host.c`, `src/meta/meta_apply`): medium to large, a
   row layout change and so a member store version (`IDENT_VERSION` 6), no protocol version. The history cannot live in memory
   only: members must decide the same on every apply.
2. Small, client: the replay's 20 to 50 ms are the 8 chunk PUTs sent again each round; if the bytes are already stored and only
   the record's epoch is stale, send only the REPORT with the refreshed epoch (about 10 ms a round). It lowers the window but
   does not remove the livelock for shrinks closer than that. It lives in `src/client/write.c`'s REPORT loop, the K190 session's
   with K237: not touched, not proposed without the lead's word.
Neither is decided: the lead decides whether it is fixed before alpha or written as a limit (a shrink by another mount every
30 ms or faster, sustained for 30 s, cuts none of the writer's bytes, makes the writer's `fsync()` return `EIO`).

## Method

`TMPDIR=<dir> python3 scripts/evidence/k208/rounds.py ROUNDS CELLS` from the root of the built tree (`K208_STORM_ROUNDS`,
`K208_STORM_S`, `K208_GAP_S` as in its header): the 8-copy runs `rounds.py 13 burst,storm` with `K208_STORM_ROUNDS=2` at once with
one `TMPDIR` each, the single-copy run `rounds.py 0 storm` with `K208_STORM_ROUNDS=10`, and the log run the same with 6 rounds and
the post-`EIO` calls (next `fsync()`, third mount `read()`, `close()`). Raw output and the six daemon and mount logs outside Git:
intel1 `~/efs-artifacts/k208-storm-20261202/` (`SHA256SUMS` sha256
`acdb8d7355d8b5bf1bf27dbde6d24da4149dd2888ecea99430c368aeea5bf2ac`); run trees deleted.

## Limits

TCP, one host (intel1), three members on loopback, 16 storm rounds under load and 16 alone; the server lines are from one run
(one member's log is rate-limited). The shrink rate (21 to 36 per second) is that of this host: a faster host would need a
shorter gap. The cause is read from the logs and `protocol.h`, not proven by a changed build. RDMA not run.
