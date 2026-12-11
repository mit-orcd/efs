# K268: SIGTERM to a member took 29.5 s beside a hung metadata leader

Verdict: VERIFY (fix built and measured; landing and gate owed to the coordinator). Row: [K268](../k/K268.md), not blocking alpha.

## In process terms

A metadata leader hangs (SIGSTOP: its TCP connections stay open, nothing answers). A client's `mkdir()` or `rename()` reaches another member, which forwards a command to that leader; the call returns -1 `EIO`. The operator sends SIGTERM to the forwarding member. Expected: it exits in the time its own work needs (about 1 s). Seen: it exits after about 29.5 s, exit status 0, outcome `orderly`. No wrong bytes, no lost data.

## Cause

Stacks of the stopping member 5 s after SIGTERM, devel `168d066d0`:

- Main thread: `shutdown_drain` (`src/server/efsd.c`), the handler-drain phase, waiting for every connection handler to end.
- One connection handler: blocked in `recv()` under `host_rpc_submit`, called from `host_delegation_step` (the cross-group rights step added with K236), waiting for the hung leader's reply. Its only bound is the socket's 30 s receive timeout.

The stop already cuts peer connections (K223, `server_peer_pool_stop()`), but only in the `raft-host` phase, which starts after the drain returns.

## Fix

`host_reply_wait` (`src/server/raft_host.c`) replaces the blocking receive wait of a forward with 100 ms polls on the TCP socket or the RDMA event descriptor. Once this member is stopping, it dials the target: a new connection and hello, with the existing 2 s connect bound.

- No answer: the exchange is dropped, not sent again, and the caller gets the same `EIO` as after the 30 s timeout. The command's outcome is unknown either way.
- Answer: the member is alive; the reply is waited for as before, and the dial is repeated at most once a second.

The 30 s deadline is unchanged for a running member. Exit status and the forced-exit report (K001) are unchanged. No other thread shuts the descriptor.

This departs from the task's preferred design, a cut on the stop flag alone. The reason is reasoning, not a measured comparison: a plain cut turns a reply that a healthy leader is about to send into `EIO` during an ordinary rolling restart. The size of that is small in what was measured: in 72 healthy restarts only 2 forwards were still waiting 100 ms after the stop, so a plain cut would have failed at most those 2, and would exit in about 1 s instead of 2.2 s. Why not the local leader view: a stopping member hears no more Raft traffic, so its view can keep naming the hung leader. A first version that used the view still took 29.6 s.

Cost: a member stopped beside a hung leader exits in about 2.2 s, not 1 s. Every forward, stopping or not, now makes one `poll()` before its receive, and one more per 100 ms it stays unanswered; no latency comparison was run.

## Results

Source: devel `168d066d0` against this branch (the fix as in `cea16904a`). After merging devel `8a0e0adb2` (K283, also in `raft_host.c`) the forced case ran again on amd: TCP 5 of 5 at 2.07 to 2.83 s, RDMA 3 of 3 at 2.22 to 2.77 s. After merging devel `10242b326` (head `2a2b68ed0`): TCP 5 of 5 at 2.17 to 2.92 s, RDMA 3 of 3 at 2.27 to 2.87 s. All tables measured `git archive` trees of those two commits, built with `make all efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client` without `EFS_FAULTS=1`; only the runs on the merged head used `EFS_FAULTS=1`. Three members and the mounts on one host, stores on the data volume.

- fcstor003: TCP, private libfuse (`make libfuse`), stores on `/data1/07`.
- amd: TCP, and RDMA over soft RoCE `rxe0` (functional only), system libfuse (`EFS_FUSE_PREFIX=`), stores under `/data1/efs/runs/k268-stop`.

Forced case (`tests/test_k268_stop_forward.py`: the forward is certain to be in flight), seconds from SIGTERM to exit:

| Host, transport | devel | fix |
| --- | --- | --- |
| fcstor003, TCP | 8 of 8 slow: 29.75 to 29.95 | 8 of 8: 2.17 to 2.77 |
| amd, TCP | 8 of 8 slow: 29.6 to 31.2 | 10 of 10: 2.17 to 2.83 |
| amd, RDMA (`rxe0`) | 3 of 3 slow: 29.61 to 29.82 | 3 of 3: 2.12 to 2.72 |

In every run `stat()` returned -1 `EIO` and `fsync()` did not succeed.

The row's reproducer (`scripts/evidence/k236/tell_leader_lost.py ordinary-stop`, 24 `mkdir()`/`rename()`, hits by timing): 

| Host | devel | fix |
| --- | --- | --- |
| fcstor003, TCP | 7 of 10 slow: 29.2 to 29.65 | 0 of 10 slow: 0.61 to 2.27 |
| amd, TCP | 7 of 10 slow: 29.25 to 29.67 | not run with the final build |

Every call that was blocked at the SIGTERM returned -1 `EIO`.

Rolling restart beside a hung leader (`scripts/evidence/k268/rolling.py hung`, amd, TCP; 8 threads creating, making and renaming; the other group's leader is stopped first, then the third member, each restarted before the next): 

| First stop (the forwarding member, calls blocked) | devel, 21 runs | fix, 40 runs |
| --- | --- | --- |
| Slow (about 29.5 s) | 17 | 0 (slowest 2.6 s) |
| Calls that returned `EIO` | 4, in 2 runs | 11, in 7 runs |
| Calls that returned `EBUSY` | 56 | 22 |

The second stop took at most 2.1 s on both. Every exit was status 0, `orderly`; every restart served again; every name a successful call made was present at the end. The `EIO` share of runs is higher on the fix (7 of 40 against 2 of 21); on these counts that is not distinguishable from chance, and `EIO` is what a forward cut with an unknown outcome returns. One further run of the fix printed no result line (the loop kept only that line, so the reason is lost); 20 runs after it all completed.

On fcstor003, 3 runs a tree: devel's first stop 29.55 to 29.6 s in 3 of 3, the fix's 2.22 to 2.32 s; two calls returned `EIO` on the fix, none on devel.

Healthy control (`rolling.py healthy 3`: 9 restarts a run, no hung member, 3 runs a tree on each host): exits at most 2.1 s on both trees and every successful call's name was present afterwards.

| Host | devel errors | fix errors |
| --- | --- | --- |
| amd | `rename()` `EBUSY` 13 | `rename()` `EBUSY` 3 |
| fcstor003 | `rename()` `EBUSY` 2 | `rename()` `EBUSY` 6, `EIO` 1 |

To see whether the fix causes errors there, a scratch build that logged every dial (`scripts/evidence/k268/dial-log-patch.py`) ran 8 more healthy runs (72 restarts) on amd: it dialled twice, both answered, and cut nothing. The same logged build then ran 10 healthy runs (90 restarts) on fcstor003: no `EIO` (`rename()` `EBUSY` only), no dial and no cut; run 9 logged one forward that reached its time bound, with no error at the client. The log line was not kept, so it is unknown whether this was a 400 ms read deadline or a full 30 s wait on a stopping member. **The one `EIO` seen on fcstor003 did not recur and is not explained.**

The leader resumed 0.1 s after SIGTERM (`tell_leader_lost.py stop-resume`): `fsync()` and `stat()` succeeded in all 12 runs (3 a tree on TCP, 3 on RDMA), exit 0.7 to 2.3 s. The reply can arrive before any dial there, so the evidence that an answered dial keeps the forward is the two dials in the logged runs above.

Whether it blocks a rolling restart: it delays one. On devel the stop of the forwarding member took 29.3 to 29.8 s in 17 of 21 runs; every restart completed and the cluster served again.

## Tests

- `tests/test_k268_stop_forward.py`: mounted, candidate group `K268`; red on devel in all 19 forced runs above, green on the fix. Eight copies at once on amd: all pass in 43 s, slowest exit 3.0 s.
- `tests/test_remote_cmd_halted_peer.py`: a forward the stop cut is not sent again; fails with that line removed.
- Four other harnesses that compile slices of these functions got stubs.
- `make -i test` on amd, devel `10242b326` and merged head `2a2b68ed0`: the same four commands fail on both (`test_build_libfuse.py`, `test_k33_setup.py`, `test_tmpdir_hygiene.py`, `test_qualify_driver.py`).
- `make docs-check` passes.
- The fcstor003 numbers are all from the fix before the devel merges (`cea16904a`); only amd was rerun on the merged head.

## Reproduce

```bash
make -j16 EFS_FAULTS=1 all efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client
```

```bash
EFS_STORE_ROOT=/data1/efs/runs/<run> python3 tests/test_k268_stop_forward.py 8
```

For RDMA add `EFS_TRANSPORT=rdma EFS_RDMA_DEV=<device> EFS_TEST_HOST=<its IPv4 address>`. The other scripts take the same `EFS_STORE_ROOT`. Each cleans up its own cluster; delete the run directory afterwards.

## Not checked

- **Limit of the dial:** a target that answers a new hello but never sends the reply still holds a stopping member for the full 30 s. A cut on the stop flag alone would not. No run produced this on purpose.
- The forward that reached its time bound in fcstor003 run 9: which bound, and whether its member was stopping.
- The one `rename()` `EIO` in a healthy rolling restart on fcstor003 (above): 10 logged runs did not repeat it.
- **K268 is fixed for the forwards that go through `host_rpc_submit` only.** `host_inode_rpc_peer` (forwarded inode requests when this member does not host the group, as with six or nine members; also publication, chunk-report and writer-view requests) has its own receive with the 30 s bound and was not changed. Read from the code, not run: its heartbeat cut stops with the stop, so a hung target there can still hold the drain.
- The added `poll()` was not measured for latency.
- Forwards under a deadline (reads, about 400 ms) are not dialled.
- A target that is itself stopping refuses the dial, so a forward to it is cut: two members stopped at once.
- A healthy target too loaded to answer a hello in 2 s is cut the same way.
- Six or nine members, multi-host RDMA, and hardware RDMA were not run.
- The row's timing reproducer was not run with the final build on amd or over RDMA; the forced case was.
