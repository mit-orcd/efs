# Two gate tests near their time limit: AO readdir and the u4 wait queue (Nov 25 2026)

Verdict: **AO readdir: cause of the 400 ms windows found in one sampled run (a LOOKUP waits for the Raft pump from
inside a KV scan, while the pump waits for that scan's lock); fixed on a branch on Nov 27 (K175 page). u4 wait queue:
a race abort in the witness is fixed and 55 of 55 repetitions pass on Linux under light load; the one reported failure
exited 1 after 0.3 s, so it was not a timeout.** Budgets and time limits unchanged. The AO cause is
[K175](../k/K175.md) (OPEN, blocks alpha: yes); in these runs a create stalls 400 ms and is answered BUSY. Client
latency, the callback audit and the fix are on the [K175 page](k175-scan-wait-20261127.md).

## AO readdir (`tests/test_ao_readdir_live.py`, budget 15 s)

Gate `timings.tsv` seconds (node9900 / fstor007): wave 124 17.2 / 10.9, wave 125 7.2 / 7.3, wave 126 9.8 / 15.7
(first fstor007 try 13.0). The gates delete passing tests' fixtures, so none of these runs has a phase breakdown.

Two retained fixtures from other runs of the test, read with `grep` only. Neither binary logs a commit
(`build=unknown`, "no git metadata"), so neither is a gate run or a known source:

| | slow | fast |
|---|---|---|
| host, run date | node9900, Nov 25 | fstor007, Nov 24 |
| tree, binary build time | `/tmp/efs-k170-f2` (another task's client change), 2026-11-25T21:00:30Z | `/tmp/efs-r1-w13`, 2026-11-24T18:46:27Z |
| total | 14.00 s | 8.62 s |
| daemon start to mount serving | 3.86 s | 3.34 s |
| mount serving to fourth member start (273 creates, listings, two leader moves) | 6.72 s | 1.87 s |
| fourth member start to the end | 3.42 s | 3.41 s |
| waits of 380 ms or more / distinct windows / time in them | 26 / 13 / 5.20 s | 0 / 0 / 0 |
| creates answered BUSY (`rc=-13`) | 8 | 0 |

Environment of both: the test's own fixture (4 loopback members, 3 started first, TCP, buffered mount, quota
1G, `--writers 2`, `EFS_FAULT_DIR_SPREAD_MIN=64`), fault daemon, load not recorded.

**The line that waits 400 ms** is `pthread_cond_timedwait` in `host_waiter_sleep`
([group_view.c:165](../../../src/server/group_view.c)), reached from the apply wait
([raft_host.c:5658](../../../src/server/raft_host.c); one grant is `HOST_READ_TRIES × HOST_TICK_US`, 80 × 5 ms)
and from the read-index wait ([read_proof.c:453](../../../src/server/read_proof.c), deadline at line 336).

What the slow log shows (`stall_windows.py` gives the window counts and durations, `lines_inside` and
`busy_at_window_end`; the `hint=` attribution, the idx/applied waiters and the gc-pass overlaps are from reading the
logs):

- No member logs a line inside any of the 13 windows (10 ms clear of both edges; n3 reports one dropped line).
- All 8 refused creates are logged by n1 within 10 ms of a window's end; 6 name n3 (`hint=2`), the group 2
  leader that logs the full waits, and 2 name n1 (`hint=0`). Group 0 leads on n1 in both samples.
- 12 windows have an apply waiter for the next index (`apply-sleep us=400xxx idx=N applied=N-1`, values read
  just before the sleep); one of them (ending 36.816) also has a waiter two entries ahead (`idx=936
  applied=934`), and the 13th has only a read-index waiter. The next window often starts as this one ends.
- n1's directory spread passes (`gc-pass`, all of it in `spread=`) of 405, 707 and 711 ms overlap 5 windows and
  end 6, 8 and 11 ms after a window's end; the other 8 windows have no long pass. By log time minus duration they
  start 1, 102 and 101 ms after a window opens, and an n3 read-index wait begins at each start (within 1 ms). So
  the last two did not open their window; that the pass's own read waits on n3 inside it is an inference.

The silence does not prove a blocked pump. The test creates in one directory, and Linux serializes creates in a
directory (not measured here), so one held create can stop all the others. The same `apply-sleep` lines under a
hashed create were seen in the [Nov 22 EIO study](create-eio-lookup-20261122.md), which calls them injected; this
test sets no sleep fault (`DIR_SPREAD_MIN` and the readdir pause file only).

## Cause of the windows (Nov 26, fstor007)

Source: tarball of `6ede10a1e` plus the diff of `a40ac6f97`, which changes no file under `src/server`, `src/kv` or
`src/meta`; devel `ced200c52` has the same server, KV and metadata files. Binaries built 2026-11-26T15:17:37Z, no git
metadata, sha256 `efsd` `aeed50d69b8d…`, `tests/faults/efsd` `c11f73f23259…`. One host, 96 CPUs, kernel
5.14.0-687.66.1.el9_8, libfuse 3.16.2; the test's fixture as above. Every run sets `EFS_RAFT_OBS=1 EFS_WRITE_PROF=1
EFS_READ_PROF=1`. The load runs had a `make -B -j32 all` loop beside them and a stack sampler on them.

| Run | 1-min load at start | Total s | Full-grant waits | Windows | Window s | Share | Creates BUSY, all at a window's end | Largest `pump_hold_max` |
|---|---|---|---|---|---|---|---|---|
| quiet1 | 4.01 | 11.41 | 21 | 10 | 4.40 | 39 % | 5 | 400.4 ms |
| quiet2 | 3.78 | 11.09 | 11 | 6 | 2.40 | 22 % | 4 | 400.2 ms |
| quiet3, quiet4 | 4.47, 3.93 | 8.69, 8.07 | 0 | 0 | 0 | 0 | 0 | at most 5.9 ms |
| par1 (four at once) | 4.74 | 9.88 | 0 | 0 | 0 | 0 | 0 | 11.5 ms |
| par2 | 4.74 | 9.93 | 1 | 1 | 0.40 | 4 % | 0 | 400.1 ms |
| par3 | 4.74 | 13.33 | 13 | 8 | 3.20 | 24 % | 4 | 400.2 ms |
| par4 | 4.74 | 13.08 | 22 | 9 | 4.00 | 31 % | 5 | 400.3 ms |
| load1 (sampled) | 3.68 | 16.92 | 22 | 10 | 4.40 | 26 % | 6 | 400.2 ms |
| load2, load3 (sampled) | 5.90, 6.41 | 9.43, 7.86 | 0 | 0 | 0 | 0 | 0 | 149.8 ms, 98.1 ms |

All 11 runs passed (exit 0). In the six runs with windows the largest `apply_max` is 400.1 to 400.4 ms and the largest
`persist_max` under 0.1 ms, every `admitted-read-timeout` line has `commit` equal to `applied`, and the full waits are
apply and read-index waits on one member (par2: a single read-index wait; par4: one of its 22 on a second member).
Some windows in these runs do have log lines inside them, unlike the slow run above (more is logged with the profilers
on).

**Stacks (load1 only).** In every sample of n2 inside a window (19 of 19, all 10 windows) both hold at once; no sample
of n1 (18) or n3 (21) inside a window shows either:

- a LOOKUP thread sleeps for a read-index proof from inside a KV scan:
  `server_raft_host_lookup` → `efs_meta_apply_getattr_rev` → `efs_txn_reduce_read_value_ex` → `lsm_scan_prefix` →
  `merge_scan` → `red_cb` → `host_txn_read_coord` → `host_txn_coord` → `host_read_index_admitted` → `host_waiter_sleep`;
- the pump thread waits for an rwlock write lock under `host_apply` → `efs_kv_lsm_apply_end` → `lsm_batch`.

Other threads of n2 queue for the read lock under `lsm_get` and `lsm_scan_prefix` in the same samples.

**By reading, the two wait for each other.** `lsm_scan_from` holds `view_rw` shared around `merge_scan`, which calls its
callback without releasing it ([kv_lsm.c](../../../src/kv/kv_lsm.c)). For a reduction record, `red_cb`
([txn.c](../../../src/meta/txn.c)) asks the coordinator group (a read-index first, unless the request already holds
that group's grant), and a read-index round is started, completed and
published by the pump ([read_proof.c](../../../src/server/read_proof.c)). The pump's apply publishes its batch under
`view_rw` exclusive (`lsm_lock`; the frames are inlined, and `writers` is already owned by the apply). The lock
prefers writers, so new readers of that member queue behind the pump. Nothing moves until the read-index wait expires
after one grant; the reader releases the scan, the pump applies, and the create that waited meanwhile is answered BUSY.
This also fits the earlier observations (apply waiters for the next index, windows with only a read-index waiter,
spread passes ending right after a window).

Limits: one sampled run. The five other runs with windows, and the node9900 run above, show the same log signature,
not the same stacks. `eu-stack` stops each member about ten times a second, so load1's 16.92 s is not a time to hold
against the 15 s budget; the unsampled runs show windows without it. None of the three `applied + 1` waits suspected
on Nov 25 (`host_lease_intent_wait`, `server_raft_host_lookup`, `server_raft_host_report` waiting on apply) is in a
window's stacks. The other scan callbacks were audited on Nov 27 ([K175 page](k175-scan-wait-20261127.md)).

Fix ([K175 page](k175-scan-wait-20261127.md), on a branch, code review owed): the decision is asked after the scan
has released its read section. No time limit or grant changes. The AO test's wall time was not measured again.

Reproduce (Linux with `eu-stack`; `yama/ptrace_scope` 0 on the host used):

```bash
make -j16 all efsd tests/faults/efsd tests/faults/symlink-replay-client
```

Run the test with a sampler beside it, then the two scripts on the retained fixture (`TMPDIR` a new directory):

```bash
( while sleep 0.1; do for p in $(pgrep -u $(id -u) -f "tests/faults/efsd .*$TMPDIR"); do echo "== $(date -u +%FT%T.%3N) pid $p $(tr '\0' ' ' < /proc/$p/cmdline)"; timeout 2 eu-stack -p $p; done; done > $TMPDIR/stacks.txt 2>&1 ) & SP=$!; EFS_RAFT_OBS=1 EFS_WRITE_PROF=1 EFS_READ_PROF=1 python3 tests/test_ao_readdir_live.py; kill $SP
```

In the directory the test prints: `grep -H . evidence/*.log > capture.txt`, then
`python3 scripts/evidence/ao/stall_windows.py capture.txt` and
[`window_stacks.py`](../../../scripts/evidence/ao/window_stacks.py) `capture.txt $TMPDIR/stacks.txt` (from the
repository root, with the paths adjusted). A run may have no window: repeat. Remove the fixtures with
`edelete --force --delete`.

Captures (fstor007 shared home `~/efs-artifacts/r2-20261126-w/`, `SHA256SUMS` sha256 `ad8951189967…`):
`ao-<run>.capture.txt`, `stacks-load<n>.txt`; `ao-load1.capture.txt` `b0ac9ef62e0d…`, `stacks-load1.txt`
`6e10eb3ffef4…`. The Nov 25 captures (outside Git, repository checkout `artifacts/ao-phase-20261125/`, sha256):
`ao-node9900-k170.txt` `97e69bc6e5adedbf2d8226e9c84426db100e2d399a2d87978a106215d7439d6d`,
`ao-fstor007-r1.txt` `e12219842088fa7f134f54386e68190016094f024e33edcccd7d091c8b6656df`.

## u4 wait queue (`tests/test_u4_wait_queue.py`, budget 5 s)

Tested source: `18d6a2d5d` (base devel `6ede10a1e`); Mac (Darwin 27.2.0, Apple cc), harness compiled from
`src/server/raft_host.c`; no cluster. Gate times for compile plus run were 0.1 to 0.2 s.

**The reported failure** is index 295 of another task's `make test` on node9900 (K170 run, head `12b5d017a`):
`timings.tsv` has `rc=1` after **0.3 s**, and `summary.txt` a `CalledProcessError` on
`wait_queue_witness.py`, not a `TimeoutExpired` (read with `grep` in `~/efs-artifacts/k170-20261124/final/`).
`final/u4-rerun.log` passes. That task's session confirms (its message, not re-read here) that no
`TimeoutExpired` was logged and the witness printed nothing; the case log and the temporary `build.log` and
`run.log` are gone. So the build or the queue run failed, and which one and why are unknown: the exit fits the
race below (its abort printed only to `run.log`) but does not show it was that. The witness now prints the
failing step's exit codes and log tail to stderr. No time limit was involved, and both 5 s limits stand.

**The race is in the witness, not in the product code it compiles.** The `efs_lock_blocked` stub aborted if lock
state was read while any receipt was visible. In the CANCEL stage the witness's main thread publishes the
receipt while the owner thread may be between its probe and that read: `SIGABRT` in 7 of 1,000 single runs, 13
of 3,000 with 64 parallel, 22 of 2,000 with stage marks, all in that stage. The product allows the same
interleaving and stays correct (`host_lock_wait`, [raft_host.c:18243](../../../src/server/raft_host.c); read from
code):

- Receipt arrives after the probe (line 18248) and the lock reads free: the owner proposes WAIT_GRANT. Apply
  returns the stored verdict first (`lock_grant` in [lock.c](../../../src/meta/lock.c)), and the probe after the
  proposal (18279) finishes with it. A cancel cannot undo a stored grant, or a grant a stored cancel.
- It reads blocked: the owner parks on a 50 ms timed wait (18315, `HOST_LOCK_WAIT_MS`) and probes again at the
  top of the loop; the cancel RPC also signals it (18432).

The stub now refuses only a lock read after the owner's own GRANT proof. After the fix: plain 20,000 single and
20,000 at 64 parallel, ASan+UBSan and TSan 2,000 and 2,000 each: 0 failures; slowest run 1.24 s (plain, 64
parallel). The three host mutants of `scripts/evidence/u4/local_receipts.py` (`recheck_proved_result`,
`fence_overrides_terminal`, `no_join`, applied by hand to a copy of `raft_host.c`) each abort in 300 of 300 runs.
`record.json` now carries `compile_s` and `run_s`.

Repetition on fstor007 (Nov 26, same host and tarball): 55 of 55 exit 0 (5 plain, 5 ASan+UBSan and 5 TSan quiet; 20,
10 and 10 beside the build loop), slowest `run_s` 0.13 s. The load was light: 1-minute load 3.6 to 6.4 on 96 CPUs, so
this is not a test of the witness on a saturated host.

Reproduce: `python3 tests/test_u4_wait_queue.py`; for repetition keep the binary with
`python3 scripts/evidence/u4/wait_queue_witness.py /tmp/efs-u4-raw` (a new directory outside the tree,
`EFS_TEST_SANITIZE=1` or `EFS_TEST_TSAN=1` for the sanitized builds), run `/tmp/efs-u4-raw/queue` in a loop, and
remove the directory.
