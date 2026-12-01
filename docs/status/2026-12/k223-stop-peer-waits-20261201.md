# K223: SIGTERM to efsd beside a frozen member (Dec 1)

Row: [K223](../k/K223.md). Release gate: the change passed in wave 207 (`244e1dc48`, the lead's run); follow-ups NOTRUN.
**Verdict: PASS for the lead's acceptance: 0 forced stops of 112 beside a frozen member and every orderly stop 5.1 to
5.6 s (all under 10 s). Devel in the same series: 5 forced of 112, orderly 35.1 to 35.6 s. Over RDMA (follow-up run):
0 forced of 20, orderly 5.2 to 5.6 s.**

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

* Follow-ups (`b7698e7f1`): the stop also wakes every caller waiting for a busy pool slot (before, each dropped
  connection woke one, which returned without waking the next, and the others slept up to 5 s while the stop joined
  their threads), and a dial the stop refuses no longer calls `connect()` first.

## Result

`--sigstop` case (node 3 stopped, then `SIGTERM` to node 1), 8 runs at once per tree, trees interleaved, unsampled.

| | devel `09c8e12f6` | this change |
|---|---|---|
| stops | 112 | 112 |
| forced (exit 3, `raft-host`) | 5 | **0** |
| orderly stop, s: min / median / max | 35.1 / 35.3 / 35.6 | **5.1 / 5.2 / 5.6** |
| `tests/test_k109_stalled_member_unmount.py` alone, 3 runs, s | 78.6, 75.5, 76.3 | **48.1, 48.0, 46.3** |

All 224 runs: the only 5 failures are devel's forced stops. The gate's row for the K109 test (125 s) is unchanged.

## Over RDMA (follow-up run)

The same `--sigstop` case with the RDMA transport on hardware (node9900, `mlx5_0`; members and mount on its loopback
addresses, TCP carrying the setup), one cluster at a time, the two trees interleaved.

| | before K223 (`09c8e12f6`) | with the follow-ups (`b7698e7f1`) |
|---|---|---|
| stops | 20 | 20 |
| forced (exit 3, `raft-host`) | 2 | **0** |
| orderly stop, s: min to max | 34.8 to 35.3 (18) | **5.2 to 5.6** (20) |

All three members logged `transport rdma: rdma on mlx5_0` in all 40 runs, and no log records a failed upgrade; in this
mode `peer_connect` destroys a connection whose upgrade fails, so the formed clusters' peer connections were RDMA. Whether
a particular stop caught an exchange waiting on the completion queue is not measured; by reading, an RDMA reply wait
polls the connection's TCP socket and ends when it reads end of file (`message_pause`, `tcp_retired` in
`src/common/rdma.c`), which a local `shutdown()` produces. The host was not quiet: the wave 208 gate ran on it from
08:30:20 EST to past the end of the series (08:28:52 to 08:44:45).

Method: node9900 (192 cpus, RHEL 9.8, kernel 5.14.0-687.39.1.el9_8, gcc 11.5.0), no namespaces, buffered I/O, FUSE,
ports 19201 to 19203 and 19299. Trees built as under Method with [`build.sh`](../../../scripts/evidence/k219/build.sh)
`RUNDIR 'pre head'`, then [`rdma-stop.sh`](../../../scripts/evidence/k223/rdma-stop.sh) `RUNDIR 20` (it sets the
driver's transport to `rdma`; `EFS_RDMA_DEV=mlx5_0`). About 17 minutes. `tests/faults/efsd` sha256 prefix `pre`
`6aa7a0c3bb3fc264`, `head` `262fb87c5f9a93bb`; `efs-fuse` `f63367795a538b31`, `0b7571ade4734bba`. Evidence:
node9900 `~/efs-artifacts/k223-followups-20261201/rdma.tar.gz` (patches, scripts, build, per-run driver, member and
mount logs; no stores), sha256 `75d0a52911a5ef0d500558e97dd43c77a606e7bd82c496ced62ac91322a28c5e`. Run directory
deleted.

## Checks of the follow-ups

fcstor011, devel `f12ce47fc` against `ed4e452a1` (`b7698e7f1` is the product change; `ed4e452a1` fixes the new test stub,
which did not compile under `-Werror` in a first run whose harness, sanitizer, mutant and `make test` lines are void).

| Check | Result |
|---|---|
| `tests/test_peer_pool_deadline.py` on devel's `peer_pool.c` | FAIL at the first new assertion (`connect()` after the stop) |
| the same on the change | PASS, 0.14 s |
| 12 mutants of `mutants.py`, 12 killed; among them the broadcast removed (the three waiters time out) and the check before `connect()` removed | PASS |
| the harness 40 times under ThreadSanitizer, 40 times under ASan/UBSan | 40 of 40 clean each |
| `tests/test_declaration_gate_handler.py` (also includes `peer_pool.c`) | PASS |
| `tests/test_k109_stalled_member_unmount.py` alone, 3 runs | PASS, 46.6 to 47.3 s |
| the five stop-path sanitizer entries listed under Tests, TSan and ASan | 1 of 1 each |
| `make -k -j16 test` | exit 0, 489 s |

The TCP series of 112 was not repeated; the RDMA series above ran on `b7698e7f1`.

New cases in the harness: three callers waiting for a slot of one class all return at the stop, none by its 5 s bound;
a stop that begins during `connect()` starts no handshake; after the stop no `connect()` is made (the earlier assertion
allowed it). On the earlier code the harness fails first on that last assertion. The case of a stop during `connect()`
does not test this change (by reading, `peer_dial_begin` already refused that handshake); it is kept because only it
reaches that refusal. To check: remove the case, apply the `handshake after stop` replacement of `mutants.py`
and run the harness: exit 0, the mutant survives (with the case, it fails on the case's assertion). Measured Dec 1 on
`130dc88b0` (the archived script applies to that commit), fcstor011 `~/efs-artifacts/k223-followups-case-20261201/`
(`case45.sh`, its output, the patches), `SHA256SUMS` sha256
`de761b389357a1b2b73ed637c56e66f778fda5ff614497d1dc554d6653e00d15`.

**PASS** on the commit that carries that comment (`0ce05b609`: devel `14e68cbd0`, the comment and the paragraph above;
no product change), fcstor011, gcc 11.5.0, Python 3.9.25: `py_compile` and the harness; the harness 40 of 40 clean under
ThreadSanitizer and 40 of 40 under ASan/UBSan; `mutants.py` 12 of 12 killed, `handshake after stop` on the case's
assertion. Full gate NOTRUN. Reproduce: [`build.sh`](../../../scripts/evidence/k219/build.sh) `RUNDIR head`, source
`RUNDIR/env`, then in `RUNDIR/head` run `python3 tests/test_peer_pool_deadline.py` (40 times each with
`CC="gcc -fsanitize=thread -fno-sanitize-recover=all"` and with `-fsanitize=address,undefined`) and, in a private network
namespace, `python3 scripts/evidence/k223/mutants.py RUNDIR/head`; delete `RUNDIR`. `tests/faults/efsd` sha256 prefix
`3f4b55b16d2f5238`, `efs-fuse` `75dc35d6a3a7fcf4`. fcstor011 `~/efs-artifacts/k223-case-20261201/checks.tar.gz`,
`SHA256SUMS` sha256 `3c7832a6607799cb61ed87c55d3a699e2c1bfb422e311e34351066ddfcccb356`.

Commands: [`followups.sh`](../../../scripts/evidence/k223/followups.sh) `RUNDIR` (its header lists the inputs; build
and patches as under Method, `devel` and `head`). About 15 minutes. The `head` tree of the checks was built from a patch
without `docs/`, which fails the settings inventory check, so `make test` ran on a tree from the full patch (`full`, same
commit). `tests/faults/efsd` sha256 prefix devel `f258028c6186eb9f`, head `23d41178700ab874`, full `e45f4b9f954267e1`;
`efs-fuse` `31026ab039083de4`, `49899d7e4eaa5c0e`, `51e67349b41db660`. Evidence: fcstor011 `~/efs-artifacts/k223-followups-20261201/`, `SHA256SUMS`
sha256 `4ba14da33ca003f7457e41ef41fcffbf7b06af797660dae8f583aec3793b4f8a` (`checks.tar.gz`, `rdma.tar.gz`, and the void
first run as `superseded-harness-compile.tar.gz`). Run directories deleted.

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

This is about signal stops only. A VM pause or a suspend delivers no signal, and without `EINTR` a wait ends when it
did before.

## A finisher item cut by the stop (by reading)

The finisher is the background thread that resends a transaction's unanswered resolve messages ([K148](../k/K148.md)).
The stop ends the peer waits first, joins the recovery thread, and only then stops the finisher, so for that while an
item that needs another member gets one of two answers (`host_rpc_submit`, `host_remote_cmd_impl`). A checkout the pool
refuses is busy: the finisher retries it, logs nothing, and returns when the host stops it. An exchange cut after the
400 ms routing window is an I/O error: on a resolve or a decision it logs `txn-finish ... (recovery)`, drops the item
and retires nothing (a cut younger than the window is tried again and ends as busy). A resolve for a group this member
still leads can still apply meanwhile. The queue is in memory and is gone at exit. What the
transaction left is in replicated state (the decision record, intents on shards not yet resolved), so nothing is lost:
the leader of each shard's group finds it once the mark made when the record was applied is 5 s old, resolves it with
the recorded verdict (an undecided one is aborted) and retires it; a restarted member marks every shard and walks them
once. Until then a call that meets an intent is answered busy; a size report so blocked may start the recovery sooner.

## Not covered

* A `connect()` already running when the stop begins still ends only at its own bound (2 s).
* A dial the stop refuses still counts toward the peer's down mark; left so: no log or status line shows the mark, and
  outside the pool the only reader that can still run is the leader hint (the packer's thread is joined earlier; the
  static call graph has paths to the hint from raft host threads being joined, not confirmed per thread), which only
  chooses the member a hint names, while the stopped pool refuses every new checkout and dial.
* RDMA beyond the series above: separate hosts, and a forced case of a stop during an RDMA exchange.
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
