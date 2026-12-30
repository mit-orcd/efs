# K550: a member that takes no connect (Dec 30, 2026)

Item: [K550](../k/K550.md), repair (C). Branch `claude/104-k550`. Code tested: `ebab7ba592e3` (the repair on
`claude/104` with the server join). Later commits on the branch add this page only.

## What the repair does

A waiting request is cut, and a PUT gives a member up, only when both hold: this wait has had no reply for
`EFS_NODE_ADMISSION_MS` (5 s), and the member's probe ended at its connect bound (`EFS_CONNECT_TIMEOUT_SEC`, 2 s). The probe
runs after `EFS_NODE_PROBE_MS` (1 s). No new timer. The mark (`node_noconn`) is not the down mark: an open connection still
carries PUTs. Any reply ends it. A call cuts a member once until it answers, never cuts when no other member is unmarked, and
`read()` and `DATA_COMMIT` are not cut.

A PUT gives a member up only if two other copies are stored or still possible, so no second member is given up by this path.
The missing copy is recorded as after a silent mark (degraded mark, rebuilt by the server).

## Calls that wait long on purpose

| Call | Cut by the mark | What it does then | Source (`src/client/inode_rpc.c`) |
|---|---|---|---|
| `flock()` that waits (`EFS_FLOCK_WAIT`, `RETAINED`) | no | unchanged | `rpc_reply_wait_cut`, line 1316 |
| parked delegation `NEXT` | yes, once per thread and mark | the request is lost: ask another voter (8 attempts). The watcher thread calls it; no program call gets the result | line 5822; `efs_client_conn_await_reply` at line 2824 |
| session register and session commands | yes | the same loop as a lost exchange: another voter until the existing budget ends | `session_command_reply`, line 2832 |
| put ticket, degraded mark | yes | another voter; `EFS_ERR_NET` only after the existing 8 attempts or budget | lines 3535-3545, 3649-3659 |
| `REPORT` | only with a publication identity | resent with that identity, answered from its receipt | line 1330 |
| mutation without an identity | no | unchanged | line 1291 |
| `DATA_COMMIT` | no | unchanged | `data_commit.c` line 360; `node_cache.c` line 1556 |

The cut needs another unmarked member and is one per thread and mark, so it cannot use up a retry loop by itself
(`conn_await` in `src/client/node_cache.c`).

## Results on a mount

`scripts/evidence/k550/cell.py`, three loopback daemons and one `efs-fuse` mount on fcstor003 (TCP, `/data1/02` stores).
Member 3 is stopped and its listen queue filled.

| Call | Without the repair | With it |
|---|---|---|
| `stat()`, `mkdir()`, `open(O_CREAT)`, `rename()`, `unlink()` | 30.06 s | 6.06 s |
| `fsync()` | `EIO` after 30.05 s | 0 after 10.07 s |
| `read()`, file not in the mount's cache | 6.06 s | 6.01 s |
| `fsync()`, member stopped while it holds the COMMIT | 0 after 62.02 s | 0 after 60.01 s |

The 10.07 s `fsync()`, from the mount log and the cell's list of new connections to member 3:

- 0 to 6 s: the flush waits on requests to member 3 until the cut (`node-noconn-cut` at 6.0 s). That the flush's own request
  is among them is read from the times; the log does not name the caller.
- 6.09 to 8.07 s: the PUT's connect to member 3 ends unanswered; the chunk is acknowledged degraded.
- 8.11 to 10.07 s: the COMMIT's connect to member 3 ends unanswered; the other chunks are marked degraded.

The third copy afterwards: `efs-mgmt status` shows 3 degraded chunks with member 3 out and 0 three seconds after `SIGCONT`.
With the member killed instead (`cell.py kill`): the calls take 2.25 to 2.31 s, `fsync()` 0.91 s, and the count is 0 two
seconds after the restart.

The 60 s `fsync()` is one bound, not two of 30 s: `efs_client_data_commit` gives the COMMITs 60000 ms
(`data_commit.c` line 564). With the queue full the probe cannot connect, so it does not mark the member silent and the K106
waiter cut does not fire; the COMMIT waits for that bound. Not changed by this repair.

## Reproduce

On a Linux host with FUSE, in a built tree, with `EFS_STORE_ROOT`, `TMPDIR` and `EFS_MOUNT_ROOT` set as the host's rules
require:

```bash
make -j16 all tests/faults/efsd tests/faults/fullwait-client
```

```bash
python3 scripts/evidence/k550/cell.py full 1
```

Arms: `room` (queue not full), `full`, `kill`; `K550_KINDS=fsync-commit` with `full 1 held` for the COMMIT figure. The
"without" column is the same cell on the branch's base. Function arms: `tests/test_k106_backlog_full.py`
(`full open held allmarked late clear give twice`, run by hand).

## Not covered

- RDMA: every figure is TCP.
- A healthy cluster with one slow 3 s connect has no arm of its own.
- The probe's pacing (one in flight, the next not before 1 s) is by source only.
