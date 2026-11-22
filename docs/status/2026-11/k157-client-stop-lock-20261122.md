# K157: `client.sh stop` returns while the old efs-fuse still holds the mount lock (Task X3)

**Status: FIXED on branch `claude/x3-k157-client-stop-lock` (see Evidence). Cause CONFIRMED with real processes; not reproduced
end to end on node9900 (TCP). K row: coordinator.**

## Cause

`client.sh start` takes `.efs-<name>.lock` with `flock` on descriptor 9 and the daemonized `efs-fuse` inherits it. A flock lives
as long as the open file description, and the description lives as long as the process's descriptor table: all threads share it.
`client_processes.py alive()` read the state of the **thread-group leader** only and treated `Z` as gone. When `efs-fuse` exits,
the leader can reach `Z` while another thread is still tearing down (the kernel frees the address space and then the
descriptor table in the last thread out), so `retire` returned, `client.sh stop` said "Client stop finished", and the lock was
still held until the last thread left. The K157 row's lock watch (about 2 s after the stop) fits.

Proof with real processes (`tests/test_client_processes.py`, new case `threads`): a daemon stand-in takes a `flock`, its
main thread calls `pthread_exit` (leader becomes `Z`) while a second thread keeps the descriptor for 1 s. On devel `retire` returns
at once and `flock(LOCK_NB)` on the file raises `BlockingIOError` (`r4-unit-live-devel.log`); on the fix `retire` returns when the
last thread has gone and the lock is free (`r5-unit-*.log`).

## Fix

`alive()` (`scripts/client_processes.py`): a zombie leader is still the process while any other thread of it is not `Z`/`X`
(`/proc/<pid>/task/*/stat`). The wait is on that event, the existing 0.1 s poll of `await_exit` is unchanged, no sleep and no bound
was added or raised. The existing stall (30 s without a change of the stop record) and 600 s deadline now also cover a client whose
threads do not leave: that is a failed stop with the existing message, nothing is killed.

## Where the time goes (second finding)

Not reproduced here. On node9900 the old client left within the stop's 0.5 to 0.7 s at 466 MB RSS and 68 threads (a 60 s small-file
load plus 6 x 64 MiB written files; `r3-devel-big.log`), so the lock was free at the stop's return on devel too (`r1`, `r2`, `r3`:
15 stops, none held). The 2 s of the dry runs is therefore kernel teardown on those hosts (the RDMA hosts register client memory,
and unmapping registered memory is slow), not client code: the client's own stop phases (flush, settle, revoke) are over before the
stop record says `done`. Not measured: an RDMA host, and the 6-member `d4-progress` load of the dry runs (10 minutes, 600 MB).

## Tests

| Test | Devel | Fix |
|---|---|---|
| `tests/test_client_processes.py`: synthetic zombie leader with a live thread (alive), with only zombie threads or none (not alive); real process `threads` (see above) | FAIL (both) | PASS, 15.0 to 15.1 s |
| `tests/test_k157_stop_lock.py`: three TCP members, `client.sh` start, 16 writers (small files, every eighth unlinks an older one) for 8 s, `client.sh stop`, lock probed the instant the stop returns, immediate start, stop | PASS (lock free: the teardown is fast on this host) | PASS, 15 to 17 s |
| `scripts/evidence/k157/mutants.py` (pre-fix rule; PID reuse unchecked; zombie thread counted as running) | KILLED 3 of 3 | |

The end-to-end test does not fail on devel on this host because the client exits fast here; the deterministic proof is the `threads`
case. One mutant tried and dropped: counting the leader's own task entry is equivalent (the leader is `Z`, so it never counts).
`tests/budgets.tsv`: new row for the end-to-end test (25 s, `test-long`).

## Reproduce

```
python3 tests/test_client_processes.py                 # needs Linux and /dev/fuse (the real-process case)
make efsd tests/faults/efsd && python3 tests/test_k157_stop_lock.py [rounds]   # K157_LOAD_S, K157_BIG tune the load
python3 scripts/evidence/k157/mutants.py [LOG]
```

Tested source: the head of the branch (commit hash in the report), node9900, TCP, buffered I/O, 3 members. Raw logs: node9900
`~/efs-artifacts/x3-k157-20261122/` (`SHA256SUMS`), not in Git; the dry-run reproducer of the K row
(`qualify.py run ... --gates d4-progress,posix-durability`) was NOT rerun: remaining gate for the owner of K157.
