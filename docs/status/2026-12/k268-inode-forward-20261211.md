# K268, second part: SIGTERM beside a hung leader on the inode forward path

Verdict: VERIFY (fix built and measured; landing owed to the coordinator). Row: [K268](../k/K268.md), not blocking alpha. First part: [the forwarded-command path](k268-stop-forward-20261211.md).

## In process terms

Six members. A member that holds neither metadata group forwards every inode request to a member that does. That leader hangs (SIGSTOP: connections stay open, nothing answers) while a request is waiting on it, and the operator sends SIGTERM to the forwarding member. Expected: it exits in about the time its own work needs. Seen on devel: about 30 s, exit status 0, outcome `orderly`. The request was then sent to another member and answered. No wrong bytes, no lost data.

## Cause

Stacks 5 s after SIGTERM on devel `198074942`: the main thread in `shutdown_drain`; one connection handler in `recv()` under `host_inode_rpc_peer` ← `host_inode_forward` ← `server_raft_host_flock`, on the connection to the hung leader. `host_inode_rpc_peer` had its own receive, bounded only by the 30 s socket timeout.

Requests the heartbeat cut covers (reads, identified HOLD and flock; `host_inode_resendable`) were not held: a forwarded `GETATTR` was cut and the member exited in 1.7 s. The wait needs a request outside that list (used here: `F_GETLK`) and a pooled connection to the leader already open (without one the member is in a dial, which has its own 2 s bound).

## Fix

`host_inode_rpc_peer` waits for the reply in `host_reply_wait`, the poll-and-dial of the first part: once the member is stopping it dials the target, and no answer to the hello ends the wait. After such a cut the thread forwards nothing further, so the callers' loops do not send the request to the next member. The request is answered `NOT_PRIMARY`, the same answer as when every member fails.

The flag that records the cut is not cleared by an inode forward, so for the rest of the stop that thread forwards no other inode request either, to a healthy member included. It can only be set while the member is stopping. A background thread that was cut this way (orphan delete, pack-object read) sees each later forward fail as unreachable; an orphan delete's records wait for a later run.

A target that answers a new hello but never replies still holds the stop for the full 30 s, as in the first part.

## Results

Source: devel `198074942` against `f4f6ac5e3`. amd, six members on one host, `EFS_FAULTS=1`, stores under `/data1/efs/runs/k268-inode`, TCP and soft RoCE `rxe0` (functional only).

Six-member forced case (`tests/test_k268_stop_forward.py 1 six`), seconds from SIGTERM to exit:

| Transport | devel | fix |
| --- | --- | --- |
| TCP | 8 of 8 slow: 29.76 to 30.13 | 10 of 10: 2.12 to 2.27 |
| RDMA (`rxe0`) | 3 of 3 slow: 29.65 to 29.67 | 5 of 5: 2.12 to 2.17 |

The request was answered OK after 30 s on devel and `NOT_PRIMARY` at the exit on the fix. The three-member case of the first part still passes on the fix (TCP 3 of 3, RDMA 3 of 3, 2.1 to 2.8 s).

The heartbeat cut still works through the new wait (`scripts/evidence/k268/inode_cut.py`: hung leader, a forwarded `GETATTR`, no member stopping; three runs a tree on each transport): every forward was cut at the missed probe and answered OK by another member, after 2.1 to 4.0 s on devel and 3.3 to 4.0 s on the fix. `tests/test_k205_forward_cut.py` passes on both (TCP).

## Latency of the added poll

`scripts/evidence/k268/forward_latency.py`: 10,000 `F_GETLK` requests one at a time to the member that holds no group, so each is one forward with no Raft commit. fcstor004, TCP, load under 2, both leaders on member 2, eight alternating runs a tree (80,000 forwards each).

| Client-side time, µs | devel | fix |
| --- | --- | --- |
| p50, median of 8 runs (range) | 69.3 (66.2 to 71.6) | 68.6 (66.6 to 72.2) |
| p99, median of 8 runs (range) | 77.9 (74.0 to 81.4) | 77.6 (76.2 to 81.2) |

The difference is smaller than the spread between runs of one tree. The forwarded-command path got the same wait in the first part and was not timed separately. RDMA latency was not measured.

## The `rename()` EIO in a healthy rolling restart

Not reproduced. fcstor003, TCP, devel `198074942` with `scripts/evidence/k268/dial-log-patch.py`: 20 runs of `rolling.py healthy 3`, 180 restarts. No `EIO`; the only errors were `rename()` `EBUSY`; every exit within 2.5 s. The wait log has 4 forwards that reached their 400 ms read deadline on running members (no error reached the client) and 1 dial during a stop, which was answered. Nothing was cut. The one unrecorded time-bound line in the first part's run 9 was most likely such a read deadline. With the first part's 90 logged restarts that is 270 without a recurrence. The one `EIO` stays unexplained.

## Tests

- `tests/test_k268_stop_forward.py` now runs both cases (8 copies at once on amd: all pass, 59 s, slowest exit 2.9 s); candidate group `K268` runs it, members now 6.
- `tests/test_k168_hint_down.py` (live, forwards past a stopped member) passes on the fix.
- `tests/test_host_read_deadline.py`: a wait the stop ended drops the connection and nothing further is forwarded; fails with the early return removed.
- Other harnesses that compile `host_inode_rpc_peer` get stubs from `tests/csrc.py`.
- `make -i test` on amd, devel `198074942` and `f4f6ac5e3`. Fail on both: `test_build_libfuse.py`, `test_k33_setup.py`, `test_qualify_driver.py`. Only on devel: `test_k171_progress.py`, `test_rdma_segmented burst-asym` and `churn`. Only on the fix: `test_client_metadata_authority.py`, a 10 s timeout of one of its mutant binaries under the full run; it compiles no server source and passed 6 of 6 alone on each tree.
- `make docs-check` passes.

## Reproduce

```bash
make -j16 EFS_FAULTS=1 efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client
```

```bash
EFS_STORE_ROOT=/data1/efs/runs/<run> python3 tests/test_k268_stop_forward.py 1 six
```

For RDMA add `EFS_TRANSPORT=rdma EFS_RDMA_DEV=<device> EFS_TEST_HOST=<its IPv4 address>`. The cut check is `python3 scripts/evidence/k268/inode_cut.py <built tree>`, the latency run `python3 scripts/evidence/k268/forward_latency.py <built tree>`. Each cleans up its own cluster.

## Not checked

- The forced case drives one request type (`F_GETLK`). The other callers of `host_inode_rpc_peer` (publication, chunk report, writer view, mkfs) share the changed wait but were not held on a hung member.
- A target that answers the hello but never replies.
- No system call through a mount reaches this path in the test (a mount's client asks the leader directly), so what the call returns after such a cut was not observed. Apart from `test_k168_hint_down.py`, no existing test with four or more members ran on the fix.
- A forward under a caller's deadline is not dialled; it ends at that deadline.
- Nine members, several hosts, hardware RDMA.
