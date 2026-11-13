# K120 blocking FLOCK retry: local reproduction

**Purpose / verdict:** K120, **FAIL** on pinned devel `eeadf00d3d6d7c06f4c8721bb3bc39759af17bc3`: two identical blocking waits are queued and both submit a GRANT after the holder releases. This is a confirmed server wait-queue duplicate with controlled KV and Raft seams. A full transport retry and live TCP close experiment remains **NOTRUN**.

## Identity and environment

- Source: pinned devel commit above; no production code changes. Test asset: `scripts/evidence/k120/k120_wait_duplicate.py` on branch `codex/k120-flock-retry`.
- Build: the script extracts the unmodified `host_lock_wait` and its queue helpers from `src/server/raft_host.c`, then compiles them with Apple clang 21.0.0 (`-std=c11 -Wall -Wextra -Werror -pthread`) against this commit's `include/` headers. No daemon binary is used.
- Host: local macOS 25.6 arm64. One in-process leader, two pthread connection-call equivalents, one inode, one exclusive FCNTL range, one owner/session, one initially conflicting holder. The KV conflict and Raft proposal calls are deterministic seams. No network transport, cluster, persistent store, mount, RDMA, buffered/direct data I/O, file fixture, or quota is involved.

## Reproduction and result

From the repository root, run `python3 scripts/evidence/k120/k120_wait_duplicate.py`. No prerequisites beyond Python 3, a C11 compiler, and pthreads. The script compiles in a temporary directory and removes it on completion. Deadline: 200 ms to observe each queued waiter; threads are joined after release. Expected baseline output:

```
K120 baseline: identical WAITs queue twice and both propose GRANT
```

The first call queues while a holder conflicts. The harness treats its requester as disconnected, sends the identical second call, and checks that the queue contains two waiters. After release, both calls return `EFS_OK` and the proposal seam records two GRANTs. This is the exact leader-memory queue and wait loop, with the transport and storage replaced. No raw run artifacts are retained.

In the client, `rpc_send_recv_shard` in `src/client/inode_rpc.c` drops a connection after a failed receive and retries the same FLOCK request. In the server, `host_lock_wait` has no connection argument or disconnect check, and it removes a waiter only on fence, leader loss/shutdown, or a completed grant/result. Thus the test's second call represents a retry after a disconnected first caller; the assertion about TCP close behavior is based on this call path, not on a live network run. An unbounded blocking call can outlive the socket that carried it. The script does not prove how often this happens in a deployed cluster or whether a particular transport reports closure elsewhere before the grant.

## Remaining dependency

The permanent fix needs a server-side way to associate a WAIT with a request identity and stop or join the old waiter before a delayed retry can grant. The owner is `src/server/raft_host.c`, reserved in wave 92 for K128/K132; this sub-session cannot edit it. A client-only retry change cannot remove a waiter already waiting on the server. A future fix needs a regression that fails at this baseline and passes with one effective grant, plus a real connection-close/timeout test and the wave 92 gates. No merge or deployment verdict follows from this reproduction.
