# Which test shows the fix of each VERIFY row, and where it passed (Dec 24)

Reading only: no test was run for this page and no row file is changed. Rows: K012, K020, K075, K109, K122, K198, K217,
K220, K273, K329, K340, K341, K343, K367, K369, K399. Written on devel `ec4dee975078`.

**No passing trial below is on `ec4dee975078`, and all are trials (release rows not checked).** A pass of a unit or
reproducer test is not a pass of the row's Owed line: the second table says, per row, whether anything runs that.

Logs are under `~/orcd/scratch/efs/gate101/` on ORCD. Each was checked to be a whole run (`SMALL=0`).

| key | part | commit | log |
|---|---|---|---|
| P1 | 1, `make test-all`, fcstor004 | `05914b758928` | `05914b758928/p1/073323/src/timings.tsv` (command, exit code per line) |
| P1b | 1b, fault list | `f6af3d6335af` | `f6af3d6335af/p1b/055148/p1b-lines.txt` |
| P2 | 2, ASan list | `781232bcd450` | `781232bcd450/p2/014825/asan.out` |
| P3 | 3, TSan list | `ed972842550f` | `ed972842550f/p3/034241/tsan.out` |
| P6d | 6d, K109 cells | `f6af3d6335af` | `f6af3d6335af/p6d/054827/log.txt` |
| P10a | 10a, candidate groups | `f6af3d6335af` | `f6af3d6335af/p10a/054832/log.txt` |

None of these rows has a part 7 row (`scripts/evidence/gate101/part7-rows.tsv`). Parts 1c, 6a, 6b, 6c, 6e and 7 were not
found to run any of the tests named here.

## Reproducer and unit tests

Command: `python3 tests/<name>.py` or the named `tests/<binary>`, unless written otherwise. "from the row" marks what is
known only from a row or page, not from a log read today.

| row | test that shows the fix | gate part and pass |
|---|---|---|
| K075 | `tests/test_dir_migrate_route.py`, `tests/test_forward_once.py`, `tests/test_k075_k048_migrate_set.py` | P1: all three exit 0 |
| K122 | `tests/test_k122_late_report.py` (5 arms) and `tests/test_k122_late_report`, `tests/test_pub_stage`, `tests/test_k122_same_chunk.py` (6 arms), `tests/test_k122_report_loop.py`, `tests/test_k122_flush_direct.py` | P1: exit 0 (`4k-same` over its time bound, a reading). Report-loop and flush-direct also P2, P3 |
| K217 | `tests/test_k217_dropped_read.py`, `tests/test_k217_shapes.py`, `tests/test_k201_mounted.py window tail` | P1: exit 0 |
| K220 | `tests/test_write_privileges.py`, `tests/test_fuse_worker_options.py` | P1: exit 0. The by-hand `scripts/evidence/k220/mount_check.py --check` is in no gate part |
| K273 | `tests/test_k273_write_past_append.py` (mounted, in no make list); K273 block of `tests/test_append_prepared.py` | P10a: `ITEM K273 PASS`. P1: `test_append_prepared.py` exit 0 |
| K329 | `tests/test_k329_resume.py`; `tests/test_k329_stat.py` (in no make list) | P1: `test_k329_resume.py` exit 0. `test_k329_stat.py`: no pass found |
| K340 | `tests/test_k340_first_write` | P1: exit 0 |
| K341 | `tests/test_k341_read_round_start.py`, `tests/test_read_proof`, `tests/test_readindex_result.py` | P1: exit 0 |
| K343 | `tests/test_tsan_tsd_destructor.py` (TSan entry `tsan_tsd_destructor`) | **No pass**: P3 says NOTRUN (gcc 11.5 does not show the case; allowed). The amd red and green are from the row |
| K367 | `tests/test_k367_beat.py`, `tests/test_k367_retract.py` | P1: exit 0 |
| K369 | `tests/test_kv_compact_no_wait.py`, `tests/test_kv_flush_thread.py` | P1: exit 0 |
| K399 | `tests/test_raft` (cells added with `12df61f75`); `tests/test_follower_bound` (red on the old `raft.c`, from the row) | P1: both exit 0 |
| K012 | `tests/test_k106_accept_starved.py`; lost-reply `O_EXCL`: `scripts/evidence/k12/create_lost_reply.py` (group Ha) | P1 (`handover`), P2, P3; P10a: `ITEM Ha PASS`, 5 lost replies, no `EEXIST` |
| K020 | no test of the full-member case in any make list; `scripts/evidence/k20/distinct_hosts.py` | **No pass**: the full-member cell failed (from [its page](k020-distinct-752.md): `EIO`, not `ENOSPC`) |
| K109 | `tests/test_storage_fence_members.py`, `tests/test_k109_stalled_member_unmount.py`, `tests/live/k109_stalled_member_unmount.py` (4 forms) | P1 (both tests), P2, P3 (fence members); P6d: four forms rc 0 |
| K198 | no test of the bound; `scripts/evidence/k183/run.py` with `scripts/evidence/k198/maps.py` | no gate part. The soak readings are from the row |

## The Owed lines

| row | Owed (short) | does anything run it | smallest run, host kind |
|---|---|---|---|
| K075 | member reading of which group serves a lane | no | cannot run now: the `efs-mgmt` status line it needs is not built (from the row) |
| K122 | sticky `g_wb.err`, refusal visibility, mounted refusal test, throughput (Alpha 1.2) | no | no such test exists yet (from the row) |
| K217 | a real stuck flush (two STALE rounds on an uncommitted base) | no | needs a server STALE hook that does not exist (from the row). Related, not the stuck path: `tests/test_k217_set_cells.py`, in no make list, no gate pass found; mount host |
| K220 | rate with 8 processes; a mount by real root | no | real root: cannot run now (privileged). Rate: a physical host held alone, after K224 (from the row) |
| K273 | a counter at the room-wait deadline, then the load cell on a larger host; RDMA, direct I/O, sanitized client | no | the counter is not built (from the row); `tests/test_k273_load.py` is in no list |
| K329 | (d), (c), (a)+(b); forced sustained-delay cell (every apply +2.5 s) | no | no apply-delay hook found in `src/server/raft_host.c` on devel. The row also decides it by its own cell on amd: cannot run now (ORCD only until Jan 10) |
| K340 | mounted retry after a member restart; a rate where the store walk is the limit; `make test-all` | **`make test-all` yes (P1, at `05914b758928`)**; the other two no | rate: `tests/measure/k340_one_writer.py`, physical host held alone, stores on `/data1`. Retry: no script found |
| K341 | a leader pass holding the host mutex 400 ms or more, decided by the K342 rerun | no | the K342 series (seven mounts, natural election): private cluster on ORCD hosts; not tried here |
| K343 | a gate on a host whose toolchain reports | no (P3 NOTRUN) | cannot run now: needs gcc 15 / libtsan (amd) |
| K367 | qualification run; natural-election series on the fixed head | no | same K342 series as K341 |
| K369 | the K342 rerun with K367 | no | same series |
| K399 | the mounted face; effect on K367 | no | `scripts/evidence/k387/k399_sight.py` (scratch sighting: `EFS_STORE_ROOT`, `TMPDIR`, `EFS_EVIDENCE_PORTS`), mount host; not run, and the row says there is no hook. `scripts/evidence/k399/` not read |
| K012 | the historical trigger (unknown); the candidate run; netem loss arm | no | trigger: no run shows it. netem: needs `tc` with sudo on the VMs, cannot run now |
| K020 | the full-member cell again once K481 is fixed; 5 to 8 members | no | **waits on K481, OPEN**. Then `scripts/evidence/k20/distinct_hosts.py`, distinct ORCD hosts |
| K109 | production caps, several mounts at once; RDMA | no: P6d is loopback, fault caps, TCP | `scripts/evidence/k109/distinct_hosts.py` (clean arm, three launched members), distinct hosts; production caps and RDMA have no script found |
| K198 | 12 h run (beta gate, D168); 3 million files on one mount | no | not an alpha run; a physical host held alone |

Not done: part logs were read by their result and item lines, not test by test beyond the exit code; `scripts/evidence/`
directories of the rows were listed, not all read.

## Small runs, devel `ec4dee975078` (Dec 24, after the tables above)

All passed; no rerun was needed. ORCD, private three-member clusters over TCP, no privileged command. Runs 1 to 3 on
fcstor005 (stores and `TMPDIR` under `/data1/03/vb85`, mounts `/tmp/efs/mounts/vb85`); logs in
`~/orcd/scratch/efs/verify-bca85/`.

| run | build | verdict | time | log |
|---|---|---|---|---|
| `tests/test_k329_stat.py lag` | `make EFS_FAULTS=1` | `PASS K329 lag`: 16 of 16 files stored beside each lagging follower | 8 s | `k329-lag.log` |
| `... busy` | same | `PASS K329 busy`: 16 `stat()` each return 12288, slowest 12.4 s (group held 12 s) | 28 s | `k329-busy.log` |
| `... signal` | same | `PASS K329 signal`: 5 s after `SIGINT`, 1 and 8 of 16 `stat()` still waiting (the test allows this) | 20 s | `k329-signal.log` |
| `... silent` | same | `PASS K329 silent`: 285 questions, longest answered after 405 ms | 18 s | `k329-silent.log` |
| `tests/test_k217_set_cells.py` (1 round) | plain, with `tests/faults/fullwait-client` | `K217 set cells: PASS (0 of 5 differ)` | 4 s | `k217.log` |

None of the two tests has a control arm. These are not the Owed cells of K329 (forced apply delay) or K217 (real stuck
flush).

`scripts/evidence/k387/k399_sight.py` (plain build plus the two print lines of
`scripts/evidence/k387/member_listener.py lines`; ports 21000-21099; logs `k399-control.log`, `k399-experiment.log`).
It prints observations, not PASS or FAIL, has one fault shape (member 1's `accept()` fails while its frames still go
out), and is not a red-before without a run on a tree without the check-quorum fix.

- **Control** (frames held, `accept()` works): member 1 led both groups for 90 s at unchanged terms; 0 failed calls,
  longest 0.3 s.
- **Experiment:** member 1 logged `leader steps down: no quorum heard within 200 ticks` for both groups about 1 s after the
  holds; member 3 led both at term 2; 0 failed calls; **the longest call took 21.7 s** and only one call ended in the
  first 10 s. The cause of that stall, after the new leader was up, was not looked at.

K109, clean arm on distinct hosts (`scripts/evidence/k109/distinct_hosts.py`, method of
[the Dec 23 page](k109-tcp-distinct-hosts-760.md), seed and members fcstor008, fcstor010, fcstor011, client fcstor006,
port 31770, stores `/data1/07/vb85k`, the fault-cap stall on fcstor011): **`PASS 3/3`**, revoke 9 to 10 ms, stop about
0.22 s, `storage-fence: member=3 floor=2 check=0 rc=-15` on the seed. Logs `~/orcd/scratch/efs/verify-bca85/k109/`
(`driver.log`, one log per host). Still not shown: production caps, several mounts at once, RDMA.

Why the two tests are in no make list (reasons recorded in `tests/test_make_test_recipe.py`):

- `test_k217_set_cells.py`: "no budgets row yet". 4 s and no privilege, so it fits `test-long`.
- `test_k329_stat.py`: `test-long` had no room; the recorded reason says candidate group K329 runs it, but
  `scripts/candidate_groups.tsv` has no K329 group on this devel, so nothing runs it. 74 s here and no privilege, so it
  belongs in a list.

## The 21.7 s call of the K399 fault run: what the kept logs show (a reading for the K399 row)

Logs: `c/mnt-*.log`, `c/n1.log` to `c/n3.log` of the fault run, `/data1/03/vb85/t/efs-k399-nfjtyhc7` on fcstor005.
The script keeps no per-call times, so which calls took 21.7 s and when they started is inferred. Times are UTC, Dec 24.

| time | step | log |
|---|---|---|
| 13:09:49.65 | member 1 holds one raft frame from each follower | n1 |
| 13:09:49.90 | member 1: `accept-starved: set` | n1 |
| 13:09:50.67 | member 1 steps down on both groups, no quorum heard within 200 ticks: **1.0 s** | n1 |
| 13:09:51.28 | member 3 leader of group 0, term 2 (group 2 about the same): **0.6 s** | n3 |
| 13:09:51 to 13:10:10.59 | the mount logs nothing: **about 19 s** | mount |
| 13:10:10.59 | a dial to member 1 gets no answer to its protocol declaration; member 1 marked down, **3 waits on it ended** (`node-dial-silent`) | mount |
| 13:10:11.40 | first writes acknowledged degraded, without member 1's fragment: **0.8 s** | mount |

So the election is not the cost: the calls waited on member 1, which was still connected but did not answer them, until
the mount marked it down. The declaration bound is 5 s (`EFS_NODE_ADMISSION_MS`, `src/client/node_cache.c`), so the dial
that marked it began near 13:10:05.6. **Why nothing marked member 1 in the roughly 14 s before that is not in the logs.**
By source, a waiting request probes the member every 1 s and does not mark it while it has answered something else since
the probe began (`efs_client_conn_await_reply`); whether that happened here is not shown. It would take a run with
per-call times and a print on that path. Nothing failed, and 21.7 s is under the 30 s no-progress bound.

## A wait on a member that takes no new connection: the source reading and a red unit

**By source** (devel ec4dee975078, `src/client/node_cache.c`), **not seen** on a cluster.

- A request waiting on a held connection probes the member every 1 s (`efs_client_conn_await_reply`, :1405, :1435), one
  exchange of at most 5 s (`node_exchange`, :805). Only the verdict SILENT marks the member down and ends the waits
  (:1456-1461). Otherwise the connection's receive bound, 30 s, ends the wait (:1426).
- A connect that runs out its 2 s (the member's listen backlog is full) is SILENT only if the member is already mute
  (:851), else FAILED. So a member whose backlog fills before any silent verdict is never marked by a waiter.
- A reply of any kind counts as a sign of life, before its status is read (`src/client/inode_rpc.c:1476`, :2418). That
  is the designed rule (K106); K538 is about replies it does not count.

**Unit** `tests/test_k106_backlog_full.py`, branch `claude/k106-backlog-red`, commit 622b5d07f399, not in any list.
Run on fcstor005 (Dec 24, a loopback listener, no daemon, Python 3.9) from that commit's `git archive` (kernel 5.14.0-687.39.1.el9_8, plain build, listen backlog 0 in the full arm, 64 otherwise). The declaration is a stub that ends at the exchange's deadline, and the 10 s limit of the assert is my choice. The head `bce45f43c8` adds only the recipe exemption. The unit shows how long the waiter holds the request, not what the calling syscall then returns or takes:
`python3 tests/test_k106_backlog_full.py full|open|held`.

| arm | member | what ended the wait | time | result |
|---|---|---|---|---|
| full | backlog full, checked: a further connect timed out after 2.0 s | the receive bound; every probe FAILED; never marked | 30.0 s | **RED** (asserts < 10 s) |
| open | backlog with room, declaration unanswered | the probe's SILENT verdict, marked down | 6.0 s | PASS |
| held | as open, and the member's other replies noted every 500 ms | the receive bound; every probe SILENT, mute, not marked | 30.0 s | no assertion |

Proof that the red is the stated one: the same commit with :851 reading `if (unconnected)` alone ends the full arm at
3.0 s. That is a check of the unit, not a proposed repair. A member that answers declarations and never one request is
already pinned by `tests/test_node_waiter_cut.py noreply` (the receive bound), and the held shape by its `answers_exchange`, both with scaled times. Owed if the unit is wired: the held arm's stop flag is a plain `volatile` and it has had no tsan run.
Raw output: `~/orcd/scratch/efs/verify-bca85/k106bl/622b5d07f399.*.txt` on the ORCD home.
