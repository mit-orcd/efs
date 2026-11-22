# K106: reply waits that still met a halted member (W5, Nov 20)

Verdict: **PARTIAL (unit part PASS, live part NOTRUN).** Linked item: row K106 (`docs/status/k/K106.md`), alpha 1.0 Stage 1.
Base: `merge-wave107` at `55df2f632`. Change: `src/client/inode_rpc.c` only (three functions), tests in `tests/test_k114_read_sites.py`.
The Linux gate and the live reproducer did not run: the ORCD helper refused every call (exit 254, the shared master pointed at `18.13.54.160`, not `18.13.54.20`).

## Inventory

Every receive in `src/client` that waits for a member's reply, by what it does when that member halts. "Cut" means `efs_client_conn_await_reply` runs before the receive: after `EFS_NODE_PROBE_MS` one real exchange; silence marks the member down and shuts the conn, so the receive fails and the caller repeats.

| Site | Request | Before | Now | Why |
|---|---|---|---|---|
| `rpc_send_recv_shard_once` (inode_rpc.c) | reads, op-id mutations | cut by `rpc_reply_wait_cut` | same | K106 a, K114 |
| `rpc_send_recv_dual_once` | dual-voter create | cut by `rpc_reply_wait_cut` | same | K114 fix 3 |
| `efs_client_rpc_readdir_cur` | READDIR | cut | same | K114 |
| `efs_client_rpc_getchunks_fileid`, `query_snapshot_rpc` | reads | cut | same | K114 fix 2 |
| `rpc_mkfs_exchange` (ticket, session, lease edge, degraded mark) | raft commands with identity | cut | same | waves 88, 89 |
| **`efs_client_rpc_writer_view`** | WRITER_VIEW (read) | **30 s, then `EFS_ERR_NET`** | cut, repeats on another voter | read, no state; used by the write repull path (write.c:1724) |
| **`efs_client_rpc_lane_writer_view`** | LANE_WRITER_VIEW (read) | **30 s, then `EFS_ERR_NET`** | cut, repeats on another voter | read, no state; also the first step of the admission view |
| **`efs_client_rpc_publication`**, submit and status | PUBLICATION, STATUS | **30 s, then `EFS_ERR_NET`** | cut, repeats on another voter | the host answers from the stored outcome for the digest ("submit itself reads the exact durable outcome before proposing", `publication_writeback.c`); the caller's progress re-reads the status, so a cut cannot become a reported failure of an applied publication |
| `efs_client_rpc_publication`, retire (`query_only=2`) | PUBLICATION_RETIRE | 30 s | **unchanged** | exact retirement is not shown replay-safe here; the test pins it uncut |
| `efs_client_rpc_lane_bootstrap` | LANE_BOOTSTRAP | 30 s | **unchanged** | creates lane state; no receipt read in the client, so a cut could report a failure for an applied bootstrap |
| revoke ladder (`RAFT_MKFS`, inode_rpc.c about 4366) and `session_revoke_submit` | session revoke | 30 s | **unchanged, by design** | a late BEGIN after FINISH raises the epoch again (`src/meta/session.c`); pinned raw by the existing `report` case |
| REPORT (`rpc_reply_wait_cut` is 0), report-sync receive (2 s recv timeout) | REPORT_CHUNKS | up to the budget | unchanged | K122 owns the cut; the 2 s synchronous receive is already bounded |
| `put_attempt_futile`, poll loop of `put_fragments_parallel_once` (write.c) | PUT fragment replies | ends the attempt on two refusals; the poll loop counts a down member failed | unchanged | waves 88, 96; not touched (W5 owns write.c, nothing found) |
| `commit_one` (data_commit.c) | DATA_COMMIT barrier | transport timeout | unchanged | owed on the row (COMMIT takes a fresh 60 s budget); not in this task |
| namespace.c STATUS refresh, support.c GET_FEATURES, node_cache.c `view_reply`, read.c fragment reads | background refresh, mount-time probes, fragment data | not inspected for halted-member waits | unchanged | not request paths of the row's invariant; read.c fragment reads were not traced |

## Change

Three `efs_conn_recv_msg` calls now run `efs_client_conn_await_reply` first, and on a failed receive they call `rpc_retry_peer` and loop again (`rpc_owner_conn_shard` skips a member that is marked down) instead of returning `EFS_ERR_NET`. No timeout, budget or attempt count changed; the loops keep their 8 attempts and the operation deadline. Publication retire keeps the old return.

## Tests

`tests/test_k114_read_sites.py` compiles the production text of each function against a silent member (every receive fails, as after a cut):

- `view`, `lane_view`, `publication`: hook once per attempt before the receive, then the second attempt goes to the other voter; `publication` runs submit, status and retire (retire: no hook, `EFS_ERR_NET`).
- `report`: the pinned list of hook callers is now nine, so a new uncut or newly cut receive fails there.

| Check | Result (Mac, `cc`) |
|---|---|
| base `55df2f632`: `view`, `lane_view`, `publication`, `report` | all four fail |
| this branch | all four pass |
| mutant: hook removed in `writer_view` | `view` and `report` fail |
| mutant: retire cut | `publication` fails |
| mutant: publication returns the error instead of repeating | `publication` fails |
| mutant: lane view returns the error instead of repeating | `lane_view` fails |

Rows added to `tests/budgets.tsv` and the `test-long` recipe in `Makefile`.

## Not verified

- No Linux build, `make test`, TSan or ASan run, and no live halt run: the host helper refused (exit 254). `tests/test_k106_halt_fsync_live.py` was not rerun, so the "request in flight longer than the bound" is shown by unit stubs, not by a real SIGSTOP.
- The unit stubs replace the node waiter; its behaviour is covered by the existing `test_node_waiter_cut.py` cases.
- The read-path of writer view in the live write repull was not measured; whether it was ever the 30 s in the row's failure counts is unknown.
- Owed on the row and untouched: REPORT cut (K122), COMMIT barrier at a freeze, a PUT with a marked member plus a second failing member, distinct-host and RDMA reruns.
