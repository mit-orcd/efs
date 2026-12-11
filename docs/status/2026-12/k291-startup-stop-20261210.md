# K291 (reserved): a stop during start-up leaves every root not clean

Dec 10. Verdict: **VERIFY**. Branch `claude/k291-startup-stop`, built on devel
`f000f5dcb`, then merged with devel `598346ee9`. K291 is reserved for another agent's row
([placeholder](../k/K291.md)); this page does not edit it. Line numbers are
those of this branch.

## Defect

A member (`efsd`) that is starting gets `kill(pid, SIGTERM)` or `SIGINT` after
it has rewritten each root's durability record `<root>/.efs-durable-epoch` as
"this boot, not clean". The signal had its default action, so the process died
without running the exit handler that restores the records. On the next start
the member answers every COMMIT with `EIO`, until recovery has read and hashed
every fragment file, although the cancelled boot accepted no write. On Dec 10
one ORCD member verified 15,058,680 fragment files for this reason.

## What the branch changes

Three commits by Michel Erb (the Codex hand-off, applied unchanged with
`git am`):

- SIGINT/SIGTERM set a stop flag from before the records change; the flag is
  checked after root init, after the record change, after the storage inventory
  and at the serving transition. A cancelled start-up exits 1 (a cancelled join
  exits 0) and the exit handler restores the records.

Added in review:

- The storage inventory polls the flag at every directory entry
  (`src/server/store.c:3103`). Without this a stop waited for the whole walk.
- Test cases: the walk is left, not finished; a stop between the record change
  and the join loop. The join case parks the process with a preload gate;
  the `server_test_member_exit` fault hook does not fit, because it calls
  `_exit` and delivers no signal. A stop during a pending join attempt or after
  admission is not tested.
- Catalogue: candidate group K291 and both sanitizer lists. Not in
  `make test-long`: its budget total is full at 1750 of 1750 s.

The inventory walk has one other caller, `server_compute_local_usage` from the
HELLO at `cluster.c:39`, used only when the member's own table row is missing;
start-up refuses without that row, so a cut-short count does not reach a peer in
any path found.

## Stop latency (amd)

One member, one root with 4,000,000 empty files, XFS on NVMe, warm cache,
TCP loopback, inventory 4.3 to 4.4 s. SIGTERM 0.5 s into the inventory:

| build | SIGTERM only | SIGTERM, then SIGKILL after 2 s |
| --- | --- | --- |
| devel `f000f5dcb` | dies in 0.001 s, root not clean | root not clean |
| hand-off `3c8342813` | exits 1 after 4.019 s, root clean | SIGKILL at 2.0 s, **root not clean** |
| this branch `38d419358` | exits 1 after 0.015 s, root clean | exits before the SIGKILL, root clean |

The 2 s grace is chosen to be shorter than this store's inventory; the Dec 10
controller's grace is not known.

## Review answers

### a. Blocking steps between the record change and the serving transition

`src/server/efsd.c`, after `server_put_sync_init` (1263) and before
`server_put_sync_serving` (1573):

| step | line | stop noticed during it? | worst case |
| --- | --- | --- | --- |
| meta-storage mkdir, retired-marker checks | 1270 | no | a few syscalls |
| member store open, boot counter | 1306, 1316 | no | a few fsyncs |
| `join_as_new` (store not yet a member) | 1367 | between attempts and every 100 ms of a pause | one attempt: discovery 1.5 s, or connect 2 s plus receive 30 s |
| `server_load_nodes` | 1388 | no | one small file |
| storage inventory | 1401 | **yes, now** (was: only after) | was unbounded in the number of files |
| quota check, usage file | 1428, 1476 | no | a few syscalls |
| reclaim journal replay | 1486 | no | up to 262,144 records, each may walk one inode's directory (`reclaim.c:1231`); not measured |
| listen | 1495 | no | immediate |
| `server_join_cluster` (only unformed, or one known node) | 1532 | no | connect 2 s plus receive 30 s |

After the serving transition and still before the "listening on" line:
`server_raft_host_start` (1581) opens the KV store and the Raft log
(`raft_host.c:15598`, `15605`). It does not poll the flag, and its duration was
not measured. A stop that lands there is handled by the serving shutdown after
it returns; a SIGKILL before that leaves the roots not clean.

### b. Deadlines

None bounds a stop during start-up. `EFS_SHUTDOWN_TOTAL_MS` (50 s, line 283) is
enforced only by `shutdown_bounded` (1749), after the accept loop, and counts
from the signal.

### c. Restoring the records at each new `return 1`: safe

- Before `atexit` is registered (1264) nothing has changed.
- The record sync threads are stopped and joined first (`store.c:2213` on).
- At the last return the reclaim threads are running. They never write the
  durability record, and their journal work is crash-safe.
- `server` is now static, so those threads cannot see a dead stack frame.
- A root whose previous record was not clean gets it back byte for byte and
  stays fenced (tested). A root with no previous record has it removed (tested
  by the join case). A root that took any write is skipped.
- Not changed, same on devel: if `server_put_sync_init` attaches one root and
  then fails on another, it returns before `atexit`, and the first stays not
  clean.

### d. What else the cancelled boot persisted: nothing that conflicts

Kept: the member incarnation (`boot.bin`, only moves forward), membership
learned during a join, `usage.bin` and the node table (advisory), reclaim
journal replay and deletes it had already accepted, root markers on a fresh
store. Raft and KV are not opened yet. The next boot reuses the record's boot
number; that number leaves the process only in PUT and COMMIT replies, and no
connection is accepted before the serving transition. The K110 history comes
back byte for byte, and the recovery identity check compares the record with the
running process only.

### e. Exit record, exit codes and the stop scripts

| caller | signal | wait | SIGKILL |
| --- | --- | --- | --- |
| `scripts/server_processes.py` `stop-file` (used by devops `nuc-efs/stop.sh`, cluster `orcd-test.py`) | SIGTERM | 60 s | never |
| cluster `cluster.sh` stop | `systemctl stop`, else `pkill -TERM` | 40 s | the script refuses; systemd's own stop timeout may send it (not checked) |

A cancelled start-up writes no exit record. `stop-file` does not see the exit
code, so it reports "outcome unknown" and exits 4; `stop.sh` runs under
`set -e` and therefore stops there, leaving later members running. This is the
same as on devel, where the killed process also wrote none.

The rollout controller with the 20 s listener deadline is in neither the devops
nor the cluster repository. `start.sh` (180 s) and `cluster.sh` start (300 s)
send no signal when they give up. **Which signal the Dec 10 controller sent, and
when it escalated, is not known.**

### f. Signal safety and races

The handler calls `clock_gettime` and does atomic operations only. `g_server`
is set (1055) before the handlers are installed (1255), so there is no window
between them; a signal before 1255 kills the process before any record changes.
`startup_begin_running` publishes `running` and then reads the flag, both
sequentially consistent, so a concurrent handler always leaves `running` 0. A
signal after it takes the serving shutdown and the accept loop is not entered.
A second signal changes nothing: only SIGKILL ends the process sooner.

## Does this cover the Dec 10 incident?

- Controller sent SIGTERM and waited a moment: yes, if the member was in the
  inventory (the exit is then prompt).
- Member was in reclaim replay, a join call or Raft replay: only if the
  controller waited for that step to end.
- Controller sent SIGKILL: no. SIGKILL cannot be handled; the roots stay not
  clean, by design.

## Findings and whether they stop the landing

| finding | stops the landing? |
| --- | --- |
| A cancelled start-up writes no exit record, so `stop.sh` aborts at that member | no: same as devel |
| Reclaim replay, the join calls and the Raft/KV open do not poll the flag | no: a stop there is later, not worse than a kill; no red-before, so no fix |
| The Dec 10 controller's signal is unknown | no for the code; yes for claiming the incident is fixed |

To settle the incident two facts are needed: the signals the controller sent
(with their times), and the `storage-inventory: ... elapsed_ms=` line in that
member's log.

## Tests

On amd (Linux, Python 3.14.4), stores under `/data1/efs/runs/k291ss`.

Red before, `tests/test_startup_signal.py`:

- devel, `--expect-legacy`: `stock-dirty [(2, 0, 0), (2, 0, 0)]`, `K291 stock
  control reproduced default SIGTERM and dirty markers`. The same with SIGINT
  substituted for SIGTERM.
- devel, normal mode: rc 1, `AssertionError` at the first stop (the process
  died instead of reporting the signal).
- hand-off `3c8342813` with this branch's test: rc 1 at
  `assert "storage-inventory:" not in log.read_text()`.
- this branch: `after-term [(1, 1, 0), (1, 1, 0)]`, `after-int [(1, 1, 0),
  (1, 1, 0)]`, `after-kill [(3, 0, 0), (3, 0, 0)]`, `after-uncertain-term
  [(3, 0, 0), (3, 0, 0)]`, COMMIT `EIO` then `ok` after recovery,
  `join-cancelled exit 0, record removed`, `PASS`.

Eight copies at once, three rounds: all pass, 4.3 to 5.9 s each. A 10 s
`tests/budgets.tsv` row would take the test-all model from 1750.00 s to
1751.50 s of 1750 s, so the test is listed as not wired and runs as candidate
group K291.

Other checks:

- On the merged head, only `test_startup_signal.py` on amd and the Mac catalogue
  and slicing checks were run. Everything below ran before the merge.
- `make -i test` on amd, branch (`fd84a1a48`) against devel `f000f5dcb`: the
  same two recipe lines fail in both, `test_k33_setup.py`
  (`AttributeError: 'NoneType' object has no attribute 'pid'`) and
  `test_tmpdir_hygiene.py` (bare `mkdtemp()` in `tests/test_store_durability.c`).
- `tests/test_store_durability`, `test_shutdown_bounded.py`,
  `test_heartbeat_shutdown.py`, `tests/test_reclaim`, `tests/test_store_gc`:
  PASS on amd.
- TSan and ASan, entries `startup_signal` and `heartbeat_shutdown`: PASS.
- Candidate group K291's command: PASS, 18 s with its build.
- Mac: the tests that slice `efsd.c` or `store.c` pass, except two that need
  Linux or a built `libefs.a`. `gen_settings --check`,
  `test_env_inventory.py`, `test_sanitizer_run.py`, `test_code_graph.py`,
  `make docs-check`: PASS.

## Reproduce

Build on Linux, with `EFS_STORE_ROOT` set to a run directory on the data volume:

```
make -j16 EFS_FAULTS=1 efs-mgmt tests/faults/efsd
python3 tests/test_startup_signal.py
python3 tests/test_startup_signal.py --expect-legacy    # on a devel build
EFS_SAN_ONLY="startup_signal heartbeat_shutdown" bash tests/sanitizer_check.sh tsan
python3 scripts/evidence/k291/stop_latency.py "$EFS_STORE_ROOT/lat" 4000000 2 BASE/efsd FIXED/efsd
```

`stop_latency.py` needs the `lat` directory to exist and makes its store there;
delete the run directory afterwards.

## Not checked

- ORCD hosts, RDMA, a cold cache, more than one root in the latency runs.
- The duration of reclaim replay, the join calls and Raft replay under a stop.
- A stop during Raft replay on this branch.
- The Dec 10 controller's source and signals.
- `make test-long` and the whole sanitizer lists; Python 3.9 execution (syntax
  only, with macOS Python 3.9.6; amd has 3.14).
