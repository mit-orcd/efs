# K550: a member that takes no connect (Dec 30, 2026)

Item: [K550](../k/K550.md), repair (C). Verdict: **PASS** on the runs below; review and merge are not done. Branch
`claude/104-k550`. Product code tested: `3ade490e06`; later commits change tests, cell scripts and this page. "Without the
repair" is `claude/104` at `4cfe00f5aa3a`. Builds: `make` on each host, x86-64 Linux, FUSE daemon I/O defaults; TCP unless a
line says RDMA (fcstor003, `mlx5_2`).

## What the repair does

A waiting request is cut, and a PUT gives a member up, only when both hold: this wait has had no reply for
`EFS_NODE_ADMISSION_MS` (5 s), and the member's probe ended at its connect bound (`EFS_CONNECT_TIMEOUT_SEC`, 2 s). The probe
runs after `EFS_NODE_PROBE_MS` (1 s). No new timer. The mark (`node_noconn`) is not the down mark: an open connection still
carries PUTs. Any reply ends it. Each time the mark is set from clear it gets a new number (one counter for all members, set under the
member's `conn_lock`), and a thread cuts once per number, so a live member that is only slow is cut once and a later outage
is cut again. It never cuts when no other member is unmarked.
`read.c` is unchanged (its fragment reads are not cut; the metadata requests a `read()` sends are, and are asked again), and
`DATA_COMMIT` is not cut.

A PUT gives a member up only if two other copies are stored or still possible, so no second member is given up by this path.
The missing copy is recorded as after a silent mark (degraded mark, rebuilt by the server).

## Calls that wait long on purpose

| Call | Cut by the mark | What it does then | Source (`src/client/inode_rpc.c`) |
|---|---|---|---|
| `flock()` that waits (`EFS_FLOCK_WAIT`, `RETAINED`) | no | unchanged | `rpc_reply_wait_cut`, line 1316 |
| parked delegation `NEXT` | yes, once per thread and mark | the request is lost: ask another voter (8 attempts). The watcher thread calls it; no program call gets the result | line 5822; `efs_client_conn_await_reply` at line 2824 |
| session register and session commands | yes | the same loop as a lost exchange: another voter until the existing budget ends | `session_command_reply`, line 2832 (exchange at 2862) |
| put ticket, degraded mark | yes | another voter; `EFS_ERR_NET` only after the existing 8 attempts or budget | lines 3555-3565, 3669-3679 |
| `REPORT` | only with a publication identity | resent with that identity, answered from its receipt | line 1330 |
| mutation without an identity | no | unchanged | lines 1291-1334 |
| `DATA_COMMIT` | no | unchanged | `data_commit.c` line 360; `node_cache.c` line 1556 |

Metadata reads that are cut, and what a lost reply does there:

| Request | After the cut | Line |
|---|---|---|
| `GETATTR`, `LOOKUP` and the other shard requests | another voter | 1482 |
| `GETATTR` sent ahead by `read()` | `read.c` line 3039 takes it as not answered and reads by the ordinary path | 2501 |
| `READDIR` | `transport_retry` | 2615 |
| writer view, lane writer view | another peer | 2737, 3808 |
| `GETCHUNKS` | another voter; `EFS_ERR_NET` only on the last attempt | 4020 |
| publication | another peer | 3733 |
| query snapshot | another member; a pinned one is not cut | 5598 |

These are the lost-reply paths the silent-mark cut already takes.

The cut needs another unmarked member and is one per thread and mark, so it cannot use up a retry loop by itself
(`conn_await` in `src/client/node_cache.c`).

### The defect found before the join (`0c321f58ec`)

The thread remembered the member it had cut and forgot it only on a reply that it got itself, never over RDMA: its wait in a
later outage of that member was not cut. Red first: `test_k106_backlog_full.py again` and `again-rdma` 12 s at `ebab7ba592e3`,
7 s with the fix; `twice` and `twice-rdma` (live slow member, one mark, cut once) pass on both.

On a mount, `scripts/evidence/k550/twice.py` (one FUSE worker, `max_threads=1`, two outages of member 3, one `stat()` in each):

| Over RDMA | First outage | Second outage |
|---|---|---|
| without the fix (`ebab7ba592e3`, one run) | 7.06 s | **`EIO` after 30.00 s** |
| with the fix (3 runs of 5 reached the cut twice) | 7.06 to 7.16 s | 7.06 s |

In the other 2 runs the second `stat()` ended at 2.00 s with no cut line (exit 2, NOTRUN): that is the connect bound, so
it dialled and did not wait on an open connection (read from the time; the log does not say). Over TCP the second outage
ended at 2 s on both trees: the TCP mounted cell does not show the defect.

## Results on a mount

`scripts/evidence/k550/cell.py`, three loopback daemons and one `efs-fuse` mount on fcstor003 (TCP, `/data1/02` stores).
Member 3 is stopped and its listen queue filled. Over RDMA the queue exists too (a member is dialled over TCP first):
`full` with the fix took 6.16 to 6.22 s, `fsync()` 10.07 s, the right bytes.

| Call | Without the repair | With it |
|---|---|---|
| `stat()`, `mkdir()`, `rename()`, `unlink()` | 30.00 to 30.06 s | 6.06 s |
| `open(O_CREAT)` | 30.0 s (6.01 s in one run of four) | 6.06 s |
| `fsync()` | `EIO` after 30.05 s | 0 after 10.07 s |
| `read()`, file not in the mount's cache | `EIO` after 16.00 s in 3 runs of 4; the right bytes after 6.01 s in one | the right bytes after 6.01 to 6.06 s, 4 runs of 4 |
| `fsync()`, member stopped while it holds the COMMIT | 0 after 62.02 s (one run) | 0 after 60.01 s (one run) |

With room in the queue (`room`), every call takes 5.14 to 5.16 s with the repair and 5.20 to 5.25 s without it: the silent
mark ends those, as before.

The 10.07 s `fsync()`, from the mount log and the cell's list of new connections to member 3:

- 0 to 6 s: the flush waits on requests to member 3 until the cut (`node-noconn-cut` at 6.0 s). That the flush's own request
  is among them is read from the times; the log does not name the caller.
- 6.09 to 8.07 s: the PUT's connect to member 3 ends unanswered; the chunk is acknowledged degraded.
- 8.11 to 10.07 s: the COMMIT's connect to member 3 ends unanswered; the other chunks are marked degraded.

The third copy afterwards: `efs-mgmt status` shows 3 degraded chunks with member 3 out and 0 three seconds after `SIGCONT`.
With the member killed instead (`cell.py kill`, run at `ebab7ba592e3`): the calls take 0.71 to 0.73 s (an earlier run: 0.91 to 2.31 s), and the
count is 0 two seconds after the restart.

The 60 s `fsync()` is one bound, not two of 30 s: `efs_client_data_commit` gives the COMMITs 60000 ms
(`data_commit.c` line 564), and the mount log has no line between 7 s and 60 s. With the queue full the probe cannot connect,
so it does not mark the member silent and the K106 waiter cut does not fire; the COMMIT waits for that bound. Without the
repair the first degraded mark lands at the same time and the other two 2.00 s later, one connect bound. Not changed by this
repair; no row among K106, K109 and K567 covers it.

## Every voter unreachable

`cell.py all`: all three members stopped with full queues, one call at a time. Every call ends `EIO`, each request at its own
bound: 30.0 s (lookups), 31.2 to 32.8 s (`fsync()`, flush), 16.0 s (`read()`, K684), the same without the repair. `stat()` of
an absent name takes 60 s, two lookup requests, also without the repair. The cell does not print the marks, so it does not
show that all three were marked; no `node-noconn-cut` line appears. The function arm `allmarked` sets the mark on the only
other member and asserts that the wait is not cut and runs to the harness's 12 s receive bound; it asserts no errno.

## Member-fault and sanitizer runs at `3ade490e06`

| Run | Result |
|---|---|
| One member stopped: `test_k106_halt_fsync_live.py` (`SIGSTOP`) | 11,616 operations, 0 errors, longest `fsync` 5.09 s |
| `test_k106_inflight_live.py` `commit`, `report`, `reportrewrite` | ok in 6.09, 6.14, 6.19 s |
| `test_k109_stalled_member_unmount.py` | exit 0 |
| TSan, the 27 `node_cache.c` entries of `tests/sanitizer_check.sh` | 27 run, 0 failed |
| Units and slicers of the changed client files | 356 runs, 5 non-zero: `test_code_graph.py` (no graph in a source archive), `test_k106_backlog_full.py` (needs an arm), `test_k249_slot_put_mounted.py` and `test_u1_flush_direct_mounted.py` (need `--work --out`), `test_k527_refused_later.py` (the open row K527) |
| `test_k106_backlog_full.py`, twelve arms (at `fb53b41bab`) | all exit 0 |

A killed member is `cell.py kill`, above, cited from `ebab7ba592e3`: a refused connect clears the mark and that rule did
not change since. Raw logs are not committed. They are on fcstor003 (`/data1/02/104-c60d/k550c-3ade490e0643`,
`k550c-fb53b41bab7a`, `k550c-ebab7ba592e3`, `k550c-base`) and fcstor006 (`/data1/02/104-c60d/k550-3ade490e0643`).

## Reproduce

On a Linux host with FUSE, in a built tree, with `EFS_STORE_ROOT`, `TMPDIR` and `EFS_MOUNT_ROOT` set as the host's rules
require:

```bash
make -j16 all tests/faults/efsd tests/faults/fullwait-client
```

```bash
python3 scripts/evidence/k550/cell.py full 1
```

Two outages over RDMA: `EFS_TRANSPORT=rdma EFS_TEST_HOST=<InfiniBand address> EFS_RDMA_DEV=mlx5_2 python3
scripts/evidence/k550/twice.py`. Arms of `cell.py`: `room` (queue not full), `full`, `kill`, `all`; `K550_KINDS=fsync-commit` with `full 1 held` for the COMMIT figure. The
"without" column is the same `cell.py` in a tree of `4cfe00f5aa3a`; `K550_KINDS=read` repeats the read alone. Function arms: `tests/test_k106_backlog_full.py`
(`full open held allmarked late clear give twice slow again again-rdma twice-rdma`, run by hand).

## Not covered

- RDMA: `full` and `twice.py` only; the member-fault cells and `room`, `kill`, the held COMMIT are TCP.
- Two of three members unreachable has function arms only (`give`, `allmarked`), no mount run.
- The probe's pacing (one in flight, the next not before 1 s) is by source only.
