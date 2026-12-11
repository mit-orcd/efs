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

Why a dial and not the stop flag alone: cutting every forward at the stop would turn replies that a healthy leader was about to send into `EIO` during an ordinary rolling restart. Why not the local leader view: a stopping member hears no more Raft traffic, so its view can keep naming the hung leader. A first version that used the view still took 29.6 s.

Cost: a member stopped beside a hung leader exits in about 2.2 s, not 1 s; a forward still unanswered after 100 ms costs one extra poll per 100 ms.

## Results

Source: devel `168d066d0` against this branch (the fix as in `cea16904a`). After merging devel `8a0e0adb2` (K283, also in `raft_host.c`) the forced case ran again on amd: TCP 5 of 5 at 2.07 to 2.83 s, RDMA 3 of 3 at 2.22 to 2.77 s. Builds: `make EFS_FAULTS=1`-style targets `all efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client`. Three members and the mounts on one host, stores on the data volume.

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

To see whether the fix causes errors there, a scratch build that logged every dial ran 8 more healthy runs (72 restarts) on amd: it dialled twice, both answered, and cut nothing. The one `EIO` on fcstor003 was not traced.

The leader resumed right after SIGTERM (`tell_leader_lost.py stop-resume`, so the dial is answered): `fsync()` and `stat()` succeed on both trees, TCP and RDMA, exit 0.7 to 2.3 s.

Whether it blocks a rolling restart: it delays one. On devel the stop of the forwarding member took 29.3 to 29.8 s in 17 of 21 runs; every restart completed and the cluster served again.

## Tests

- `tests/test_k268_stop_forward.py`: mounted, candidate group `K268`; red on devel in all 19 forced runs above, green on the fix. Eight copies at once on amd: all pass in 43 s, slowest exit 3.0 s.
- `tests/test_remote_cmd_halted_peer.py`: a forward the stop cut is not sent again; fails with that line removed.
- Four other harnesses that compile slices of these functions got stubs.
- `make -i test` on amd, devel `8a0e0adb2` and merged head `ed1cf2e30`: the same four commands fail on both (`test_build_libfuse.py`, `test_k33_setup.py`, `test_tmpdir_hygiene.py`, `test_qualify_driver.py`).
- `make docs-check` passes.

## Reproduce

```bash
make -j16 EFS_FAULTS=1 all efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client
```

```bash
EFS_STORE_ROOT=/data1/efs/runs/<run> python3 tests/test_k268_stop_forward.py 8
```

For RDMA add `EFS_TRANSPORT=rdma EFS_RDMA_DEV=<device> EFS_TEST_HOST=<its IPv4 address>`. The other scripts take the same `EFS_STORE_ROOT`. Each cleans up its own cluster; delete the run directory afterwards.

## Not checked

- `host_inode_rpc_peer` (forwarded inode requests such as HOLD and flock) has its own receive with the 30 s bound and was not changed; no run showed it holding a stop.
- Forwards under a deadline (reads, about 400 ms) are not dialled.
- A target that is itself stopping refuses the dial, so a forward to it is cut: two members stopped at once.
- A healthy target too loaded to answer a hello in 2 s is cut the same way.
- Six or nine members, multi-host RDMA, and hardware RDMA were not run.
- The row's timing reproducer was not run with the final build on amd or over RDMA; the forced case was.
