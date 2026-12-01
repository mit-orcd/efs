# K148: the 6 s of `rename()` and `fsync()` beside a stopped member (Dec 1)

Row: [K148](../k/K148.md). Release gate: NOTRUN. No code change.
**Verdict: TRACED. Both waits are the client's bound for a member that stops answering ([K106](../k/K106.md)): 1 s of
silence, then one 5 s exchange that gets no answer. Neither 6 s is a wait on the abandoned transaction** (that wait is
the 1.05 to 1.93 s of `fsync()`'s size report, ended by the early recovery).

## In POSIX terms

Three members; X is stopped with `SIGSTOP` while it holds mount A's `rename()` between prepare and decide, and runs
again only when mount B's `fsync()` has returned (case `stop` of `scripts/evidence/k189/split.py`).

| Call | Result | Time | Waits on |
| --- | --- | --- | --- |
| mount A `rename(D/s, D/F)`, sent to X | 0 | 6.05 s in the call | X's reply, until A declares X silent; then the same request to the new leader |
| mount B `fsync()` of `D/F` | 0; `pwrite()` had returned its full count | report time + 6.0 s | the size report (1.05 to 1.93 s), **then** X's answer to the durability request (`DATA_COMMIT`), until B declares X silent |

On disk after `fsync()`: the chunk is durable on the two running members and the stripe carries a degraded mark (logged
in the 6 runs below), which the rebuild clears when X returns (by reading;
`tests/test_k35_fsync_degraded.py` covers it). This is what POSIX requires of the two calls; the cost is time.

Recorded bounds: this is the wait [K106](../k/K106.md) put in place (probe after 1 s, one 5 s exchange; its invariant is
that nothing waits the 30 s transport timeout or fails, and its runs' slowest call took 6.5 s). The 3 s bound in
[K148](../k/K148.md)'s history is for a size report across a leader change, met here (1.05 to 1.93 s). No shorter
recorded bound on these two calls was found in those two rows; the rest of the register was not searched for one.

An operator sees it as: the first call of **each mount** that waits on a frozen member takes about 6 s. Mounts do not
share the verdict (one node cache per process). Within one mount the verdict marks the member down for 30 s, with a
background probe holding the mark, so later calls do not pay it again (by reading).

## Cause

`efs_client_conn_await_reply` (`src/client/node_cache.c`): a request that has heard nothing for `EFS_NODE_PROBE_MS`
(1 s) makes one real exchange with the member (connect and protocol declaration) bounded by `EFS_NODE_ADMISSION_MS`
(5 s). A stopped process's kernel accepts the connection and answers nothing, so the exchange runs its whole bound; the
member is then marked down and the waiting sockets are shut. `rename()` (identified by its operation id, so safe to
send again) goes to the next member. `fsync()` runs `efs_append_flush_report` first and `efs_client_data_commit`
second (`fuse_fsync_run`), so its 6 s starts only after the size report has been answered.

The row's earlier wording, "6 to 7.4 s after the report applied", is the time of the calls, not time after the report:
the older [page](../2026-11/k148-report-apply-wait-20261130.md) measured from the signal ("5.4 to 5.6 s into a stall"
is the same 6 s).

## Figures

From the 20 recorded runs of Dec 1 (`out/head-stop.log` of the [wave 206 hand-over](k148-resolve-handoff-20261201.md),
tree `43e61f059` with that page's test files; driver times, from the moment X holds the transaction):

| Quantity | min to max, s (20 runs) |
| --- | --- |
| `rename()` returns, after the hold | 6.048 to 6.055 |
| `fsync()` returns, after the hold, less the report time | 6.004 to 6.015 |
| `fsync()` returns, after the signal | 6.55 to 7.44 |

## The same in the mounts' own logs

Six further runs on devel `4002430fe` with the cluster directories kept, 6 of 6 `rename()` 0 (6.06 s in the call) and
`fsync()` 0 (6.56 to 7.00 s after the signal):

* Mount A: `node-waiter-cut: node=2 conns=1 dials=0 silent for the whole exchange bound`, 6.0 s after X took the
  transaction (run 1, from the driver's times).
* Mount B: the same line at the moment `fsync()` returns, later than mount A's by the report time in 6 of 6 (differences
  1.052 to 1.491 s, each within 0.02 s of that run's report time); then
  `fsync ... 2 of 3 durable; marked degraded for rebuild on return (rc=0)`, in all 6.
* `fsync-split flush_ms` (7.05 to 7.49 s) holds the report **and** the durability request; it does not separate them.
* Also in mount B, 0.15 to 0.59 s **before** its cut: `node-dial-silent: node=2 marked down, other dials ended=0`.
  Another of its requests had dialled X about 1.9 s after the hold (which request is not determined). That verdict marks
  the member down and ends other dials, but not requests already waiting for a reply (`node_mark_silent_locked`), so
  `fsync()` waited for its own exchange. Ending those waits too, for the requests that already allow the cut
  (`rpc_reply_wait_cut`, and `DATA_COMMIT`), would have saved that 0.15 to 0.59 s (by reading, not tried).

## Not changed

The 6 s is a configured bound and is the same for every client wait on a frozen member; it was not shortened. One order
change would overlap the two parts of `fsync()` without touching a bound: ask for durability while the size report is
outstanding (by reading, not tried; client code). It would save at most the report time.

## Not covered

Six members; RDMA; separate hosts; a member that is hung but not stopped (disk stall); two mounts' calls on one process.

## Method

fcstor011 (24 cores, RHEL 9.8, kernel 5.14.0-687.39.1.el9_8), three members and mounts on one host over loopback TCP,
private network and mount namespace, `/dev/infiniband` masked, buffered I/O, FUSE, fault build. Tree: devel `4002430fe`
(`efs-base-6ede10a1e.tar.gz` plus `git diff --binary 6ede10a1e 4002430fe -- . ':!graphify-out' | gzip -9` as
`RUNDIR/in/devel.patch.gz`); `tests/faults/efsd` sha256 prefix `08714c2f447f8f9d`, `efs-fuse` `9a36b8c9212f16cb`.
About 3 minutes, with [`split.py`](../../../scripts/evidence/k189/split.py) copied to `RUNDIR/in/`:

```sh
sh scripts/evidence/k219/build.sh RUNDIR devel
EFS_K189_KEEP=1 sh scripts/evidence/k189/split.sh RUNDIR devel 6 stop
```

Expected: `rename() was in the call 6.06 s` in each run; the mount logs under `RUNDIR/tmp/efs-k189-*/c/`. Clean up by
deleting `RUNDIR`. The 20-run figures come from the recorded driver lines of that earlier series (`43e61f059`, `efsd`
`adfe45e22b1c805f`, `efs-fuse` `d218c43fb1dbd41b`), not from this build.

## Evidence

fcstor011 `~/efs-artifacts/k148-stop-20261201/out.tar.gz` (driver and build output, the patch, scripts, member and mount
logs), `SHA256SUMS` sha256 `85ac029f59b2fa9a862bd67a91a666a436e531dd365287fc2c4a68b87dade3a7`. Stores and build trees
deleted (`PRUNED.txt` inside).
