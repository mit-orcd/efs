# K205 path a and K204: one member stopped, forwarded commands and leftover transaction records (2026-11-29)

Rows: [K205](../k/K205.md), [K204](../k/K204.md). Diagnosis only: no `src/` change, no fix built.

## Verdicts

| Question | Verdict |
|---|---|
| K205 path a over TCP (intel1) | Forward wait reproduced in 6 of 12 runs; **0 of 12** runs gave `write()`/`fsync()`/`close()` an errno or short count (longest `write()` 30.7 s). |
| K205 over RDMA (fcstor006) | **10 of 12 FAIL** (`write()` `EAGAIN` or short count after about 30 s). 9 carry the client's lost PUT-ticket exchange to the stopped member (path b, session K171). **1 (`stall-3-2-3-3`) is path a alone.** 2 PASS. |
| "A member forwarding a mutation waits 30 s and does not pick again after the election" | **Confirmed.** |
| K204 forced | **FAIL**: `ftruncate()` (shrink) returned `EBUSY` after 8.0 s, **9 calls in 130 runs with a leader stopped** (9379 calls); **0 in 40 runs with a graceful leader transfer** (1765 calls). |
| K204 = the K205 forward? | **1 of 9 yes; the others are leftover transaction records** (below). |

All 24 K205 runs: every `fsync()` and `close()` returned 0, and the sampled read-back on a fresh mount had the accepted size and 0 wrong MiB.

## What the application sees

* `write()`, 1 MiB, one member of three stopped: -1 `EAGAIN`, or 1,048,528 of 1,048,576 bytes, after about 30 s. A healthy quorum should accept the full count; the descriptor is not `O_NONBLOCK`.
* `ftruncate(fd, 4096)` on a 2 MiB file, one member stopped 10 s: -1 `EBUSY` after 8.0 s. POSIX has no `EBUSY` for `ftruncate()`, expects success once a quorum serves, and expects a failed call to leave the file unchanged. In **4 of the 9** a fresh mount then read 4096 bytes: the call failed and the file was cut.

## K205 path a

`host_remote_cmd_impl` (`src/server/raft_host.c:5377`) waits `EFS_IO_TIMEOUT_MS` (30 s) for a mutation's reply (`:5417-5419`). Its routing deadline (400 ms, `:5390`) is taken before the receive, so a failed 30 s exchange returns the error (`:5420-5421`) and is never sent again. Nothing ends the exchange when the group elects another leader.

Waits logged by members that were running, all by member 1 to the stopped member (lines a stopped member logs about its own forwards measure its freeze and are ignored):

| Run | Command, group | Wait | New leader at the end of the wait | Effect |
|---|---|---|---|---|
| TCP `stall-1-3-3-2` | 88 TXN_BATCH, 2 | 30495 ms | member 2 | REPORT outcome unknown, `write()` 29.95 s |
| TCP `stall-2-3-3-3` | 88, 2 | 30311 ms | **member 1, the forwarder** | same, 29.95 s |
| TCP `stall-3-1-3-1` | 88, 0 | 30197 ms | member 2 | same, 30.7 s |
| TCP `stall-3-2-3-2` | 6 DECIDE, 0 | 30100 ms | **member 1, the forwarder** | same, 29.95 s |
| TCP `stall-3-1-3-3`, `stall-3-2-3-1` | 83 TXN_RETIRE, 0 | 30.2 to 30.4 s | member 1, member 2 | background |
| RDMA `stall-3-2-3-3` | 88 sub 7 (batched RESOLVE), 0 | 30001 ms | member 2 | mount `report-sync-fail rc=-13`; `write()` `EAGAIN` 30.05 s and a short count 31.04 s |

The TCP matrix ran before the batch sub-command was printed. Why TCP shows no errno (reading and logs, partly inference): the forward still waits the full 30 s, but the mount's reply-wait cut ends its own exchanges with the stopped member within seconds, which RDMA does not have (path b). Three TCP calls ended at 29.95 s, under the 30 s bound by 50 ms.

`host_inode_rpc_peer` forwards wait 30 s the same way by reading; the one seen on a running member was RPC 177 (`EFS_MSG_PUT_ORPHAN_DELETE`, garbage collection).

## K204: three causes

Counts per series (stop = SIGSTOP of the named group's leader for 10 s):

| Series | Runs | `ftruncate()` calls | `EBUSY` |
|---|---|---|---|
| group 0 transfer / group 2 transfer | 20 + 20 | 868 + 897 | 0 + 0 |
| group 0 stop, first | 20 | 1374 | 7 (runs 5, 12, 13, 14) |
| group 2 stop | 20 | 845 | 1 (run 10) |
| group 0 stop, traced | 20 | 1639 | 0 (longest 7.72 s) |
| group 0 stop, traced | 70 | 5521 | 1 (run 50) |

**M1, undecided pins of the stopped member's truncate (run 50, traced; run 5 by the same shape).** Member 1 stops while its truncate holds pins (a transaction with 9 parts, no decision). The mount waits 6 s for member 1, retries on member 2, and member 2's pin PREPARE is refused 16 times per attempt (`pin=16`, pending record `decision=0`, age 7.0 s). The mount gives up at 8.0 s. Recovery aborts the transaction at age 9.9 s (`HOST_REC_AGE_NS` 5 s plus a 5 s re-arm). 2.1 s after the failed call the resumed member 1 logs `truncate-end rc=0`: **its request ran on and cut the file**.

**M2, the retained pin of a committed publication (shown by trace; 6 `EBUSY` of the first series attributed by signature).** A publication (`fsync()`) is decided COMMIT and its coordinator stops before TXN_RETIRE. `truncate_lazy_inner` refuses every shrink with `BUSY` while such a pin exists (`efs_meta_pub_pinned`, `src/meta/meta_apply/append.c:384`). Traced: `propose=16` with a pending record `pin_only=1 decision=1` on the inode's shard (calls of 4.4 and 2.3 s). The recovery pass skips that record (`raft_host.c:10907`) and leaves it to the decision sweep, which reads 256 decision keys, deleted ones included, per pass of at least 5 s: sweeps at age 23.9 s and 60.4 s were logged, with pages of 0 live records before them. In the first series, runs 12 to 14 are one episode on one cluster: `EBUSY` six times over about 50 s, also while all members were running, forwarded TRUNCATE entries answered `BUSY` in milliseconds, and the first success right after the 60.4 s sweep. That series did not record pending records, so the attribution is **inferred**.

**M3, the K205 forward (group 2 stop, run 10).** Member 1, running, applied the truncate, then forwarded the batched RESOLVE to group 2's stopped leader and waited 10013 ms, until that member resumed (reply `NOT_PRIMARY`, not sent again). `truncate-end rc=0 ms=10022`; the mount's single attempt ran out at 8.0 s: `EBUSY`, file already 4096 bytes.

In the windows examined for M1 and M2 (runs 50 and 12 to 14) no running member waited 1 s or more on a forward, so a forward cut does not fix them.

The original K204 sighting (intel2) is **not attributed**: its mount log shows `EBUSY` after the 8 s bound (`retry-stop type=63 attempts=6 last_status=5 elapsed_ms=7997`, not "about 1 s"), group 2 changed leader 0.5 s before the call, and nothing records pending transactions.

## Not shown, limits

* No fix built or tested. Replay safety below is from reading, not from a test.
* The traced series add a scan of all 4096 shards' pending records after a failed truncate (at most once per 5 s per member) and a line per incomplete decision page. The first and traced series' rates are therefore not comparable.
* One host per cluster (three members and the mounts on the same machine); application I/O buffered; RDMA only on fcstor006.
* The RDMA path-b failures were classified by their log lines, not analyzed further.

## Replay safety of forwarded commands (by reading)

| Command | Safe to send again | Ground |
|---|---|---|
| DECIDE 6 | yes | same decision answers OK, a different one `PROTO` (`txn.c:1367-1421`) |
| RESOLVE 7, DROP 8, also batched in 88 | yes | a second apply finds no records and answers OK (`txn_resolve_acc`, `efs_txn_drop` `txn.c:1248`) |
| TXN_RETIRE 83 | yes | already retired answers OK; after the 60 s retention `NOT_FOUND` (`txn.c:1470`) |
| PREPARE 5, also batched in 88 | only the exclusive and exact-value kinds | same transaction answers OK (`txn.c:416`, `:497`); guard, reduce and publication kinds **not verified** |
| TRUNCATE 15 | not claimed | duplicate handled by decision and receipt, but the publication-pin refusal (`append.c:384`) comes before the receipt lookup (`:390`) |
| all others (REPORT_PUBLISH 41, guards 97/98, ticket batch 91, ...) | not verified | |
| empty command (ReadIndex), 40 | read-only | already bounded |

## Environment and identity

Source: `src/` equal to devel `08e7fd97e` in every build, plus the diagnostic `scripts/evidence/k205/trace_forward.py` applied to a copy of the tree (never committed to `src/`). Drivers use `tests/k33_daemons.py`: three `tests/faults/efsd` (`--quota 32G --writers 2`), one `efs-fuse` mount for the writers, a second for read-back.

| Series | Host, transport | Script commit | `efsd` (tests/faults), `efs-fuse` sha256 |
|---|---|---|---|
| K205 TCP matrix | intel1, TCP loopback, ports 18700-18799 | `7a98ab93c` | `023e2f09…`, `3e4a4014…` |
| K204 transfers and first stops | intel1 | `1e6101ab6` | `516284d8…`, `dcebb5d2…` |
| K204 traced 20 and 70 | intel1 | the commit adding this page | `c3096322…`, `4a9a82e5…` |
| K205 RDMA matrix | fcstor006, `mlx5_0`, ports 18400-18499 | tree `1e6101ab6`, runner `f58665191` | `11e4035e…`, `8f55aeb0…` |

## Reproduce

In a copy of the checkout (Linux, FUSE, three free ports per cluster):

```
python3 scripts/evidence/k205/trace_forward.py <tree>
make -C <tree> -j16 efsd efs-fuse efs-mgmt tests/faults/efsd
sh <tree>/scripts/evidence/k205/run_matrix.sh <tree> <out> 18700-18799 3 "1:3:3 3:1:3 2:3:3 3:2:3"
sh <tree>/scripts/evidence/k205/run_truncate.sh <tree> <out> 18700-18799 20 "0:transfer 2:transfer 0:stop 2:stop"
sh <tree>/scripts/evidence/k205/run_truncate.sh <tree> <out> 18700-18799 70 "0:stop"
```

The runners call `scripts/evidence/k205/stopped_forward.py` (K205) and `scripts/evidence/k205/truncate_change.py` (K204). A K205 placement is `<leader of group 0>:<leader of group 2>:<member stopped>`; each run writes for 3 s, stops the member 40 s, then 15 s more. A K204 run loops `pwrite(2 MiB)`, `fsync`, `ftruncate(4096)` while the leader changes once, at a different offset per run. RDMA: export `EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_0`; on ORCD hosts set `EFS_K205_RM` to the edelete command and use `EFS_FUSE_PREFIX` for the build. Each run takes 1.5 min (K205) or about 12 s (K204). The runners delete the stores and end with a listener count. K204's failures are timing-dependent: 0 to 7 per 20 to 70 runs.

## Raw logs (outside Git)

`/Users/mike/efs-artifacts/k205-20261129/` with `SHA256SUMS`: `intel1-tcp-logs.tar.gz` (`8590ccae…`; directories `m` TCP matrix, `a` one trial run, `t`, `t3`, `t4` truncate series, `binaries.sha256`), `fcstor006-rdma-matrix.tar.gz` (`6ca7a059…`). Both hosts' run trees were removed afterwards; no process, listener or mount of these runs remained. The K204 sighting was read from `client-evidence.tar.gz` of the K190 session (`ee591437…`), a copy extracted read-only.
