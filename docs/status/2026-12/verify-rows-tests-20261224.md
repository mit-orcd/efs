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
