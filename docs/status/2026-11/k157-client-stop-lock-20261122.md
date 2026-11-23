# K157: `client.sh stop` returns while the old efs-fuse still holds the mount lock (Task X3)

**Verdict: fix on branch `claude/x3-k157-client-stop-lock`; reproducer on fstor007 (TCP, 6 members on one host): devel
`620c46c37` failed the remount ("another efs-fuse already holds") in 2 of 3 runs, the fix in 0 of 3. Cause CONFIRMED on the real
path. Not merged. K row: coordinator.** Three runs per tree is a small sample: the devel pass shows the race is lost only
sometimes, and the fix's 3 passes alone would not prove it; the proof is the cause (below) plus the deterministic `threads` test.

## Cause

`client.sh start` takes `.efs-<name>.lock` with `flock` on descriptor 9 and the daemonized `efs-fuse` inherits it. A flock lives
as long as the open file description, and the description lives as long as the process's descriptor table: all threads share it.
`client_processes.py alive()` read the state of the **thread-group leader** only and treated `Z` as gone. When `efs-fuse` exits,
the leader can reach `Z` while another thread is still tearing down, so `retire` returned, `client.sh stop` said "Client stop
finished", and the lock was still held until the last thread left.

## Fix

`alive()` (`scripts/client_processes.py`): a zombie leader is still the process while any other thread of it is not `Z`/`X`
(`/proc/<pid>/task/*/stat`). A thread that vanishes before its stat is read (non-leader threads are reaped on exit) says nothing
about the others: the `try` is inside the loop and the loop continues (review finding: with the `try` around the loop one missing
thread made `alive()` return False). The wait is on that event, the 0.1 s poll of `await_exit` is unchanged, no sleep and no bound
was added or raised. The existing stall (30 s without a change of the stop record) and 600 s deadline now also cover a client whose
threads do not leave: a failed stop with the existing message, nothing is killed.

`cmd_stop` (`scripts/client.sh`) fails closed: after a successful retire it probes the lock once with `flock -n` and returns 1 with
a message if it is still held (a process that inherited descriptor 9 and is not the stopped client, for example a recorder, is
invisible to the process check). The probe takes and drops the lock at once and is a single non-blocking call, not a wait.

## Reproducer on the real path (fstor007)

Command (both trees, alternating devel, fix, devel, fix, devel, fix; `scripts/evidence/k157/alternate.sh`, which also records
`scripts/evidence/k157/lock_watch.py` output):

```
python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-6 --gates d4-progress,posix-durability \
    --candidate <sha> --work <dir> --out <dir> --port-base 31740 --private-port-base <n>
```

| Run | Tree | d4-progress | posix-durability remount |
|---|---|---|---|
| 1 | devel `620c46c37` | PASS | **FAIL** "another efs-fuse already holds ..." |
| 2 | fix `bd1cc8c1a` | PASS | PASS |
| 3 | devel `620c46c37` | PASS | PASS |
| 4 | fix `bd1cc8c1a` | PASS | PASS |
| 5 | devel `620c46c37` | PASS | **FAIL** "another efs-fuse already holds ..." |
| 6 | fix `bd1cc8c1a` | PASS | PASS |

(Run order within the script is devel-1, fix-1, devel-2, fix-2, devel-3, fix-3; devel-2 is the devel pass.) Per tree: devel 2 of 3
failed the remount, fix 0 of 3. `qualify.py` overall result is NOTRUN for a gate subset; the gate lines are the verdict. TCP failed
on devel, so RDMA was not run.

What the watcher saw at the moment `client.sh stop` returned (20 ms sampling of `/proc`; it reads `/proc/locks`, it never tries the
lock):

| Run | Leader at stop return | Its tasks | Lock | Time to free |
|---|---|---|---|---|
| devel-3 (FAIL) | `Z` | one thread `R` (running) | held by the old client | free 0.09 s after the stop returned; the remount ran before that and failed |
| devel-1 (FAIL) | `Z` | one thread `R` | the watcher followed the other mount's lock in this run (see limits), so the lock time is not read; the leader was `Z` with a running thread from 0.05 s before the stop returned until it was reaped 0.2 s after | leader gone 0.2 s after the stop returned; remount failed 0.0 s after |
| fix-1, fix-3 | `Z` / `R` (leader gone or a task still running) | one thread | free **before** the stop returned (`locks=-` on the line before `stop=0`) | none: the stop waited |
| fix-2 | `R` | one thread | free before the stop returned | none |

So the cause holds on the real path: the stop returned while the leader was a zombie and one thread still ran, the lock was still
held, and it was free 0.1 to 0.2 s later. The remount in the next gate step starts within 0.0 to 0.1 s of the stop, which is why it
loses the race in some runs. The K row's "about 2 s" was **not** reproduced: the real-path window here is 0.1 to 0.2 s. The earlier
page text that put the 2 s down to RDMA teardown was a guess and is withdrawn; where the 2 s of the dry runs comes from is not
measured (not run: RDMA hosts, other loads).

Limits: fstor007 is a shared host (load 12 to 60, other sessions' clients); `stop=` counts every `client.sh stop` on the host, so a
value above 1 is other sessions. The watcher picks the first `.efs-*.lock` under the run directory, which in `loopback-6` can be
either mount's; devel-1 followed the wrong one. libfuse 3.16 is the system's 3.10.2 replacement from a prefix without its own
`fusermount3` (the setuid `/usr/bin/fusermount3` is used); the binary under test was built from the exact tree with
`EFS_FUSE_PREFIX`. Buffered I/O, TCP, 6 members on one host, quota default.

## Tests

| Test | Devel | Fix |
|---|---|---|
| `tests/test_client_processes.py`: synthetic zombie leader with a live thread (alive), with only zombie threads or none (not alive), a thread listed before a live one whose stat is gone (alive); real process `threads` | FAIL | PASS, 15.0 to 15.1 s |
| `tests/test_client_stop.py`: new cases, a held lock after a successful retire fails the stop (`PROCESS:retire` ran, rc != 0); a free lock stops rc 0 | FAIL (no probe) | PASS |
| `tests/test_k157_stop_lock.py`: smoke test, three TCP members, `client.sh` start, 16 writers for 8 s, stop, lock probed, immediate start, stop | PASS on node9900 (client exits in 0.5 to 0.7 s there) | PASS, 15 to 17 s |
| `scripts/evidence/k157/mutants.py`: zombie leader is gone; PID reuse unchecked; a thread gone before its stat ends the check; zombie thread counted as running; no lock probe after retire | KILLED 5 of 5 | |

The smoke test does not fail on devel on node9900; the failing devel evidence is the `threads` case and the fstor007 runs above.
`tests/budgets.tsv`: new row for the smoke test (25 s, `test-long`).

## Reproduce

```
python3 tests/test_client_processes.py && python3 tests/test_client_stop.py     # Linux, /dev/fuse
make efsd tests/faults/efsd && python3 tests/test_k157_stop_lock.py [rounds]    # K157_LOAD_S, K157_BIG tune the load
python3 scripts/evidence/k157/mutants.py [LOG]
sh scripts/evidence/k157/alternate.sh ARTIFACT_DIR 3 TREE_DEVEL:620c46c37 TREE_FIX:<fix sha> [PORT_BASE]
```

Raw logs stay out of Git: `~/efs-artifacts/x3-k157-20261122/` on node9900 (unit and mutant runs) and fstor007 (`q/`, the six
runs: run logs, gate logs, `*-watch.log`), each with `SHA256SUMS`. Remote trees deleted. Tested sources: devel `620c46c37`, fix
`bd1cc8c1ad75` (code head; this page is the next commit).

Not verified: RDMA; any load beyond `d4-progress` and `posix-durability`; whether the 2 s of the dry runs ever occurs (0.1 to 0.2 s
was measured); the merged-devel `make test-all`.
