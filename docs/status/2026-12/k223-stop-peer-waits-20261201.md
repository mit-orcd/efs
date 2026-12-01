# K223: SIGTERM to efsd beside a frozen member (Dec 1)

Row: [K223](../k/K223.md). Release gate: NOTRUN (the lead gates the landing).
**Verdict: PASS for the lead's acceptance: 0 forced stops of 112 beside a frozen member and every orderly stop 5.1 to
5.6 s (all under 10 s). Devel in the same series: 5 forced of 112, orderly 35.1 to 35.6 s. RDMA NOTRUN.**

## In operator terms

`SIGTERM` to a storage daemon while another member is stopped so that it accepts connections and answers nothing
(`SIGSTOP`, a hung host): an orderly stop took about 30 s longer than usual, and some stops ended at the 50 s bound
with `shutdown: outcome=forced rc=3 phase=raft-host` and exit status 3. The steps before it (`put_sync`,
`reclaim_journal`, `usage_flush`) were logged done in every captured case: no data effect seen. Expected: exit status 0,
promptly.

## Cause

The host stop joins its threads, and each could be waiting on the frozen member:

| Thread | Wait | Receive bound |
| --- | --- | --- |
| Raft sender | hello of a new connection | 30 s |
| GC (segment probe) | hello of a new pooled connection | 30 s |
| GC (segment probe) | probe on a pooled connection | 5 s |
| membership (notice pump) | hello of a new pooled connection | 30 s |

A first fix that cut only the sender's dial was measured and dropped: of its first 24 stops, 2 still took 45 s with the
GC probe's dial on its stack (sampled at 10 s, which lengthens the wait) and 7 ended at about 10 s; the one log read of
those showed a GC pass of 5.4 s (superseded run, archived).

## Change

* `server_peer_pool_stop()` (`src/server/peer_pool.c`), called first in the `raft-host` stop phase
  (`src/server/efsd.c`): shuts every socket whose handshake is running (one list in `peer_connect`: pooled and private
  dials alike) and every checked-out pooled connection, and from then on starts no handshake and hands out no
  connection. A pooled connection is shut only while its descriptor is still its own socket (the check
  `efs_conn_destroy` makes). The owners see a network error, as after any broken connection.
* `efs_recv_all` (`src/common/network.c`, its own commit): a wait that no byte has ended keeps the time it began.
  After `EINTR` (a signal; a stop and continue of the process) it waits only what `SO_RCVTIMEO` has left, with or
  without an RPC deadline, and ends with `EAGAIN` (no deadline) or `ETIMEDOUT` (deadline) as before. Timeout values
  and the uninterrupted path are unchanged. Cost: one monotonic clock read per such wait.

## Result

`--sigstop` case (node 3 stopped, then `SIGTERM` to node 1), 8 runs at once per tree, trees interleaved, unsampled.

| | devel `09c8e12f6` | this change |
|---|---|---|
| stops | 112 | 112 |
| forced (exit 3, `raft-host`) | 5 | **0** |
| orderly stop, s: min / median / max | 35.1 / 35.3 / 35.6 | **5.1 / 5.2 / 5.6** |
| `tests/test_k109_stalled_member_unmount.py` alone, 3 runs, s | 78.6, 75.5, 76.3 | **48.1, 48.0, 46.3** |

All 224 runs: the only 5 failures are devel's forced stops. The gate's row for the K109 test (125 s) is unchanged.

## What the receive change does to callers

A call differs from before only when it is interrupted **and** its reply comes later than the timeout counted from the
start of the wait: it now ends where an uninterrupted call ends. That includes a process stopped for longer than the
timeout: after it continues, a receive whose bytes are already queued returns them, any other fails at once, where it
waited one more full timeout before. Nothing in `src/` sets timers or `pthread_kill`; the interrupts are the operator's
stack dump on efs-fuse (`SIGUSR1`, which sends `SIGUSR2` to every thread), `SIGINT`/`SIGTERM`, and ptrace stops
(`strace`, debuggers, stack samplers). Inventory by reading (a subagent's trace, spot-checked; none forced):

| Side, wait | Socket timeout; RPC deadline | When it ends in timeout | Can end earlier than before |
| --- | --- | --- | --- |
| client: pool dial hello and RDMA upgrade; member probe | 30 s; admission or probe deadline (at most 5 s) | connection dropped; member may be marked silent | no, the deadline is tighter |
| client: mount discovery, protocol check, bootstrap status | 3 s to 30 s; none seen | next member; the mount fails if none answers | yes |
| client: metadata, readdir, REPORT, receipt query, DATA_COMMIT replies | 30 s (receipt 2 s); the operation's | drop, retry another member, else `EFS_ERR_NET`/`BUSY` | only with no deadline or one past the socket's |
| client: PUT and GET replies | 30 s (single fragment at most 2 s, bounded by its deadline); the operation's | member's failure noted, next fragment or error | only with no deadline or one past 30 s |
| efs-mgmt: status, version, note, commands | 2 s or 30 s; none | command fails or member shown not up | yes |
| server: reads on accepted connections | none | not applicable | no |
| server: Raft sender | **250 ms**; none | connection destroyed, frames counted lost, Raft resends | **yes** |
| server: config note; expiry delete forward | 250 ms; 1 s; none seen | ignored; `BUSY`, retried next pass | yes |
| server: forwards (mutation, resendable, inode request) | up to 30 s, the resendable one less near the end of its budget; mostly none seen | connection dropped, `EFS_ERR_IO` or `BUSY`; routing retries | yes; read-only forwards (400 ms deadline) no |
| server: peer hello | 30 s; the caller's | dial fails, counts toward the pool's cooldown | only with no deadline |
| server: join, gossip, packer segment RPCs, GC and rebuild, fence, recovery scan | 5 s to 30 s; none seen | drop, retried by the owner | yes |
| server: heartbeat, packer probe | 30 s; 2 s and 1 s deadlines | miss | no |

"None seen": a search of the deadline setters, not a walk of every caller's thread.

## Not covered

* RDMA: an upgraded connection keeps its TCP socket, which the stop shuts; that this ends an RDMA completion wait was
  not shown. NOTRUN.
* Peer waits in earlier stop phases (rejoin, recovery, packer) and in the handler drain are as before.
* The stop now also cuts exchanges its own threads have with healthy members.
* Other receive loops (`efs_send_all`, RDMA waits) were not looked at for the same restart.
* Established connections outside the pool are not shut: the Raft sender's waits are bounded by 250 ms; the heartbeat
  and the storage-session fence keep their own stop paths, unchanged.

## Tests

| Test | devel's sources | with the change |
|---|---|---|
| `tests/test_tcp_recv_timeout.c`: a 1 s receive interrupted every 100 ms ends in 0.95 to 1.5 s, without and with a longer deadline; bytes that arrive after interruptions are returned; one late signal does not extend it | FAIL (ends late) | PASS, 6.0 s (was about 3 s; row ceiling 30 s) |
| `tests/test_peer_pool_deadline.py`: a pooled and a private dial in the hello and a checked-out connection are shut, an idle one is not; nothing starts afterwards; a new pool dials again; a hello answered during the stop is not handed out; `sd_raft` calls the stop before its joins | FAIL (the call is missing) | PASS, 0.14 s |

No new gate test and no budget row. On the host: `make -k -j16 test` exit 0 (486 s), which runs all 22 cases of
`test_node_waiter_cut.py`; the other 13 harnesses that name `efs_recv_all`, `efs_conn_declare`, `efs_recv_msg`,
`peer_connect` or `sd_raft` each exit 0 (the same loop ran the waiter harness without its case argument, exit 1,
usage only). `k109_stalled_member`, `stop_blocked_stderr`, `k205_forward_cut_live`, `heartbeat_shutdown` and
`storage_fence_members` under ThreadSanitizer and ASan: 1 of 1 each. The peer pool harness has no sanitizer entry; run
by hand, ThreadSanitizer first reported its own stub's counter (fixed in `5d0e822b5`), then 40 of 40 clean under
ThreadSanitizer and under ASan/UBSan.

The final head `c0e4f3c64` adds the descriptor check (after the series; over TCP it shuts the same sockets, so the
series was not repeated). On it: `make -k -j16 test` exit 0 (489 s); `test_shutdown_bounded.py` and
`test_peer_pool_deadline.py` PASS; the peer pool harness 40 of 40 under ThreadSanitizer and ASan/UBSan; the K109 test
once, PASS in 47 s; all 10 mutants of [`scripts/evidence/k223/mutants.py`](../../../scripts/evidence/k223/mutants.py)
(handshake or exchange not shut, a stale descriptor shut, a handshake or checkout after the stop, a late dial handed
out, the flag never cleared, either receive path restarting its timeout, progress keeping the old wait) killed their
harness. `efsd` sha256 prefix `071bedd111b2a429`, `efs-fuse` `f4a9777d1130455c`.

## Method

fcstor011 (24 cores, RHEL 9.8, kernel 5.14.0-687.39.1.el9_8, gcc 11.5.0, Python 3.9.25), three members and a mount on
one host over loopback TCP, each run in private network, PID and mount namespaces, buffered I/O, FUSE. Trees:
`efs-base-6ede10a1e.tar.gz` plus `git diff --binary 6ede10a1e <commit> -- . ':!graphify-out'`; `devel` is `09c8e12f6`,
`head` is `067bcbc25`; `5d0e822b5` changes only the peer pool
harness (copied into `head` for the 40-run sanitizer loops). Built with [`build.sh`](../../../scripts/evidence/k219/build.sh) `RUNDIR 'devel head'`; all
checks run by [`scripts/evidence/k223/chain.sh`](../../../scripts/evidence/k223/chain.sh) `RUNDIR` (its header lists the inputs; the series
script is `git show e8514eb5a:scripts/evidence/rejoin-wait/k109-rep.sh`). About 40 minutes. Series, unsampled:
`K109_CASE='--sigstop --runs 1 --keep' bash k109-rep.sh 14 8 <devel tree> <head tree>`. The stop time printed by the
driver runs from `SIGTERM` to process exit and includes up to 5 s of a parked exit record that the test injects.
Sha256 prefixes: `tests/faults/efsd` devel `9ce35d2f11c40d89`, head `ccddda9d56aaee3b`; `efs-fuse`
`521f395526e3d913`, `7d434585d3bb9e8d`. Clean up by deleting `RUNDIR`.

## Evidence

fcstor011 `~/efs-artifacts/k223-20261201/`: `final.tar.gz` (patches, scripts, build, series results and per-run logs,
test and sanitizer logs; no cluster stores) and `superseded.tar.gz` (the sender-only run and the first run of the wider
change) and `final-head.tar.gz` (`c0e4f3c64`); `SHA256SUMS` sha256
`915ae004f88bacaa2a72d3738d46a549ad5d8e82232c0ad794ed39427be2b83a`. Run directories deleted.
