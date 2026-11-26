# Two gate tests near their time limit: AO readdir and the u4 wait queue (Nov 25 2026)

Verdict: **AO readdir: NOTRUN for a fix.** One slow retained run spends 5.2 s of 14.0 s in 13 windows where
metadata waiters run their whole 400 ms grant and no member logs a line; the cause is not found. **u4 wait queue:
a race abort in the witness is fixed; the one reported failure exited 1 after 0.3 s, so it was not a timeout.**
Budgets and time limits unchanged. No K row. Blocks alpha: not decided; in the slow run a create stalls 400 ms
and is answered BUSY.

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

Candidates from the code, none shown to be on this path:

- Three waits ask for `applied + 1`, an entry that exists only if someone proposes one:
  `host_lease_intent_wait` (raft_host.c:15601), `server_raft_host_lookup` (18861) and `server_raft_host_report`
  (27850). The first and third test their blocked condition and then read `applied`: an apply landing between
  the two leaves them waiting for a following entry, for the whole grant if none comes. LOOKUP compares
  `applied` with the value its own pass saw and does not have that gap. The `idx=936 applied=934` waiter is none
  of these three (one asking for 936 had already read 935, and `applied` does not go back): it waits for an index
  it was given.
- A multi-record REPORT keeps its Raft-disk hold across remote submits (documented in the code); the captures
  log no REPORT record counts. `host_propose` releases its own hold before forwarding, and
  `host_command_cohort_flush` holds one only over locally led entries.

Time with a known size that both samples pay outside the windows, if the windows stay unexplained: two 1.00 s gaps
before formation (a joiner retries every second), about 1.0 s from the fourth member's start to its join, and its
shutdown at the end (`elapsed_ms` 883 and 988).

Next measurement (NOTRUN): the same test with `EFS_RAFT_OBS=1 EFS_READ_PROF=1`, quiet, under build load and
several at once. A stack sample of n3 inside a window names the caller of the wait. `admitted-read-timeout` prints
`commit` and `applied` at expiry: equal means the entry waited for never committed, `commit` ahead means apply
did not run. `raft-obs:` (`pump_hold_max`, `persist_max`, `apply_max`) says whether the pump was blocked, and its
`wait_timeouts_own` against `wait_timeouts` separates waits for the waiter's own entry from the other apply waits.

Reproduce:

```bash
make -j16 all efsd tests/faults/efsd
```

```bash
TMPDIR=/tmp/efs-ao-tmp EFS_RAFT_OBS=1 python3 tests/test_ao_readdir_live.py
```

The test prints `AO retained fixture <dir>` and, per check, `at_s`. Then, in that directory,
`grep -H . evidence/*.log > capture.txt` and `python3 scripts/evidence/ao/stall_windows.py capture.txt`. Remove
the fixture with `edelete --force --delete`.

Captures used above (outside Git, repository checkout `artifacts/ao-phase-20261125/`, sha256):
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
`record.json` now carries `compile_s` and `run_s`. Repetition under load on a Linux host: NOTRUN.

Reproduce: `python3 tests/test_u4_wait_queue.py`; for repetition keep the binary with
`python3 scripts/evidence/u4/wait_queue_witness.py /tmp/efs-u4-raw` (a new directory outside the tree,
`EFS_TEST_SANITIZE=1` or `EFS_TEST_TSAN=1` for the sanitized builds), run `/tmp/efs-u4-raw/queue` in a loop, and
remove the directory.
