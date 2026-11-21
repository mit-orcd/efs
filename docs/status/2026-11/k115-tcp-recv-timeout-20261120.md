# K115: a TCP receive honours the tighter of its receive timeout and the RPC deadline (Nov 20)

**Verdict: PASS. The test fails on the base and on the mutant and passes on the branch; build, `make test`, TSan and ASan pass on fstor007. Live-cluster effect NOTRUN.**
This page changes no K row, ledger line, checklist item or status README. K115 stays the coordinator's to judge.

Branch `claude/w3-k115-tcp-recv-timeout-1d8b59`, on top of `merge-wave107`.

## Cause (confirmed by a test)

`efs_recv_all` (`src/common/network.c`) with an RPC deadline set (`efs_net_set_deadline_ms`) read nonblocking and then `poll`ed for the time left to the deadline. It never looked at `SO_RCVTIMEO`, which `efs_conn_set_recv_timeout` and `efs_set_recv_timeout` set. The RDMA wait (`conn_rdma_frame`, `src/common/protocol.c`) caps each wait at `recv_timeout_ms` (30 s default), so the 2 s receipt query (`inode_rpc.c`, `efs_conn_set_recv_timeout(conn, 2000)`) and the `recv_ms` bound of a REPORT held on RDMA only. An earlier investigation (`scripts/evidence/fsync-freeze/tcp_deadline.c`) had shown the same thing on a private socketpair.

## Fix

In the bounded branch, before the `poll`, the wait is capped at `SO_RCVTIMEO` read with `getsockopt` (0 = none). Nothing else changed: no deadline, timeout or bound was raised, no sleep added. Semantics match `SO_RCVTIMEO` and the RDMA wait: the receive timeout is an idle bound per wait, so bytes that keep arriving restart it, and the RPC deadline still ends the whole receive. Without a deadline the path is unchanged (blocking `recv` with `SO_RCVTIMEO`). The error on expiry is `ETIMEDOUT`, as for the deadline.

## Test and mutant

`tests/test_tcp_recv_timeout.c` (new row in `tests/budgets.tsv`, in the `make test` recipe) runs the real `efs_recv_all` over a socketpair whose conn was set with `efs_conn_set_recv_timeout`:

| case | expected |
|---|---|
| timeout 300 ms, deadline 3 s, no data | `-1`, `ETIMEDOUT`, between 250 ms and 1.5 s (fails on the base: about 3 s) |
| timeout 30 s, deadline 300 ms | same, ended by the deadline |
| no socket timeout, deadline 300 ms | same, ended by the deadline |
| reply after 100 ms, timeout 1 s, deadline 3 s | received |
| four bytes 200 ms apart, timeout 500 ms, deadline 5 s | received (idle semantics, 800 ms total) |
| timeout 300 ms, no deadline | `-1` after about 300 ms (unchanged) |

Mutant: the cap `if (idle > 0 && idle < remaining)` replaced by `if (0)`. The test fails at the first case, as on the base.

## Callers checked

`efs_recv_all` is reached only through `src/common/protocol.c` (`efs_recv_*`, `recv_drain`, `seg_reply_recv_tcp`) and `src/server/handler.c`. The change matters only where a deadline is set and the socket timeout is shorter than the time left. Server handler threads and background threads carry no deadline (it is thread-local), so `handler.c` and the GC, DG and segment-rebuild batch timeouts (`HOST_GC_BATCH_IO_MS` 10 s, `DG_IO_MS` 5 s, `SR_IO_MS` 5 s) are unchanged. Callers that set a deadline:

| caller | deadline | socket timeout | effect |
|---|---|---|---|
| `inode_rpc.c` receipt query (`efs_conn_set_recv_timeout(conn, 2000)`) | caller's | 2 s | now bounded at 2 s on TCP, as intended (K115) |
| `inode_rpc.c` `recv_ms` (REPORT and others) | caller's | `recv_ms` | now bounded on TCP, as on RDMA |
| `inode_rpc.c` default | FUSE request 30 s, `data_commit.c` sweep 60 s | 30 s (`EFS_IO_TIMEOUT_MS`) | an idle wait over 30 s now ends at 30 s on TCP, as it already did on RDMA. Only the 60 s sweep can exceed it |
| `raft_host.c` `host_remote_cmd` (read-only proof, `io_ms`) | read budget | `io_ms` | bounded by the tighter, as RDMA |
| `raft_host.c` peer sends (`HOST_SEND_IO_MS` 250 ms) | whatever the caller holds | 250 ms | the comment there already says every conn kind; TCP now follows |
| `raft_host.c:1092` `host_sender` (250 ms) | none: its own thread; the only `efs_net_set_deadline_ms` sites in the file are `host_remote_cmd` (5122) and `host_formation_notify` (14240), neither on this thread | 250 ms | no deadline: unchanged (the 250 ms bound was already applied by the blocking receive) |
| `raft_host.c:11388` `host_expiry_delete` via `host_rpc_submit` (1000 ms) | none: the expiry thread, sole caller (11432) | 1 s | unchanged |
| `raft_host.c:14588` `host_member_add_forward` (5000 ms) | none: a server handler thread; `host_formation_notify` is a different function and does not call it | 5 s | unchanged |
| `raft_host.c:14786` `host_notice_pump` (2000 ms) | none: the membership thread | 2 s | unchanged |
| `cluster.c` heartbeat probe, `packer.c` `pk_probe` | `EFS_HEARTBEAT_MS`, 1 s | default 30 s | deadline tighter: unchanged |
| `peer_pool.c`, `read_index_pair_remote.h`, `session_revoke.c`, `node_cache.c`, `read.c`, `ops.c`, `write.c`, `data_commit.c` | 5 s to 30 s | default 30 s | deadline tighter or equal: unchanged |
| `efs_mgmt.c` verdict loop | `EFS_IO_TIMEOUT_MS` | set to the time left | equal: unchanged |
| `efs_set_recv_timeout` with other values (mgmt, tests/live, `efs_fuse/main.c`) | none on those threads | any | no deadline: unchanged |

Read, not run: the raft_host sites above hold no deadline, so `efs_recv_all` takes its unbounded path there.

No caller found that relied on a TCP receive outliving its own receive timeout. The one behaviour change with reach is the 60 s `data_commit.c` sweep, whose idle wait on TCP is now cut at 30 s, the same as RDMA. **The one behaviour change:** a COMMIT silent for more than 30 s on TCP under the 60 s sweep (`data_commit.c:432`) is now cut at 30 s and retried once on a fresh connection (`commit_one`, `data_commit.c:316-320`, inside the same deadline). COMMIT is idempotent and a verifier or error reply is never retried, and RDMA already behaves this way.

With no deadline a receive timeout still gives `EAGAIN`, not `ETIMEDOUT` (blocking `recv`; predates this branch, unchanged); the test now asserts it.

## Checks

| check | where | exit | note |
|---|---|---|---|
| `tests/test_tcp_recv_timeout.c`, base `network.c`, Mac shim for `SOCK_CLOEXEC`/`pipe2` and the RDMA stubs (investigation only) | Mac | 1 | FAIL at the first case |
| same, branch | Mac | 0 | OK |
| same, mutant `if (0)` | Mac | 1 | FAIL |
| `make -j16 all`, `make -j16 efsd`, new test, `gen_settings.py --check` | fstor007 (96 cores, load about 1), source `0f4280a43` | 0, 0, 0, 0 | |
| `make test`, first run | fstor007 | 2 | `tests/test_net_receive_deadline.py` extracts `efs_recv_all` from the source and did not know the new `recv_timeout_ms`; the test now extracts it too (it still passes with the cap) |
| `make test`, rerun with that test fix; `python3 tests/test_make_test_recipe.py` | fstor007 | 0, 0 | |
| `tests/sanitizer_check.sh tsan` | fstor007 | 0 | 70 run, 0 failed, 823 s |
| `tests/sanitizer_check.sh asan` | fstor007 | 0 | 84 run, 0 failed, 534 s |
| `sh scripts/rebuild-code-graph.sh`, `python3 tests/test_code_graph.py` | Mac | 0, 0 | 13 tests OK |

Raw logs: `~/efs-artifacts/k115-20261120/` on fstor007 with `SHA256SUMS` (first-run logs; the rerun is `test2.log`, `recipe2.log`). Trees under `/tmp/efs-k115-*` deleted. Reproduce: copy the branch with `git archive`, then run the commands in the table.

## Not verified

Live-cluster behaviour (receipt query and REPORT bound over a real TCP mount), node9900, and the sanitizer runs used the source before the test-file fix (product source identical).
