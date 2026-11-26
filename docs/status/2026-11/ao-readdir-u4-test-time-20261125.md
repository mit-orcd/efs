# Two gate tests near their time limit: AO readdir and the u4 wait queue (Nov 25 2026)

Verdict: **AO readdir: NOTRUN for a fix.** One slow retained run spends 5.2 s of 14.0 s in 13 windows where
metadata waiters run their whole 400 ms grant; the cause of the windows is not found. **u4 wait queue: one test
defect fixed (a race abort); the reported 5 s timeout is not reproduced.** Budgets unchanged. No K row. Blocks
alpha: not decided; if the windows are a product wait cycle, creates stall for 400 ms and answer BUSY.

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

What the slow log shows: in each window the group 2 leader (n3) logs `apply-sleep us=400xxx idx=N applied=N-1`,
usually with `read-sleep` waiters on the same index (`pending=0` before they slept); no member logs anything
else; the other waiters wake and work resumes when the grant expires, and a create is answered BUSY and retried.
Group 0 leads on n1 and group 2 on n3 in both samples, so leader placement alone does not explain it. The same
lines under a hashed create were seen in the [Nov 22 EIO study](create-eio-lookup-20261122.md), which calls them
injected; this test sets no sleep fault (`DIR_SPREAD_MIN` and the readdir pause file only).

Checked by reading, none shown to be the cause: `host_propose` releases its Raft-disk sync hold before it
forwards to a remote leader; `host_command_cohort_flush` holds it only over locally led entries. A multi-record
REPORT keeps its hold across remote submits (documented in the code); the captures log no REPORT record counts, so
that path is neither shown nor excluded.

Time with a known size that both samples pay outside the windows, if the windows stay unexplained: two 1.00 s gaps
before formation (a joiner retries every second), about 1.0 s from the fourth member's start to its join, and its
shutdown at the end (`elapsed_ms` 883 and 988).

Next measurement: the same test with `EFS_RAFT_OBS=1`, quiet, under build load and several at once. `raft-obs:` gives
`pump_hold_max`, `lock_wait_max`, `drain_max`, `persist_max` and `apply_max` per 5 s window. Small values while
waits reach 400 ms mean the pump cycles without committing; values near 400 ms mean it is blocked.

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

Tested source: `18d6a2d5d` (base devel `6ede10a1e`); Mac (Darwin 27.2.0, Apple cc), harness
compiled from `src/server/raft_host.c`; no cluster. Gate times for compile plus run were 0.1 to 0.2 s.

- **Race abort (fixed).** The harness aborted when lock state was read while any receipt was visible. In the
  CANCEL stage the main thread publishes the receipt while the owner may be between its probe and the read:
  `SIGABRT` in 7 of 1,000 single runs, 13 of 3,000 with 64 parallel, 22 of 2,000 with stage marks, all in that
  stage. The seam now refuses only a lock read after the owner's own GRANT proof.
- **After the fix:** plain 20,000 single and 20,000 at 64 parallel, ASan+UBSan and TSan 2,000 and 2,000 each:
  0 failures. Slowest run 1.24 s (plain, 64 parallel), 1.17 s (TSan, 64 parallel). The three host mutants of
  `scripts/evidence/u4/local_receipts.py` (`recheck_proved_result`, `fence_overrides_terminal`, `no_join`,
  applied by hand to a copy of `raft_host.c`) each abort in 300 of 300 runs.
- **The 5 s (provisional change).** No log of the reported failure was found. Two limits of 5 s existed: the
  witness on the run alone, and the test file around compile plus run. The second is removed; the first stays.
  No measurement shows the compile near 5 s (0.06 to 0.11 s here, 0.1 to 0.2 s for the whole test in the gates),
  so the removal is not shown to address the failure; which command the `TimeoutExpired` named decides it. If it
  was the run, the item is open: no hang was seen above. Whether an aborting binary (the race) exits slowly
  enough on a Linux host to cross 5 s is not measured. `record.json` now carries `compile_s` and `run_s`. Timing
  under load on a Linux host: NOTRUN.

Reproduce: `python3 tests/test_u4_wait_queue.py`; for repetition keep the binary with
`python3 scripts/evidence/u4/wait_queue_witness.py /tmp/efs-u4-raw` (a new directory outside the tree,
`EFS_TEST_SANITIZE=1` or `EFS_TEST_TSAN=1` for the sanitized builds), run `/tmp/efs-u4-raw/queue` in a loop, and
remove the directory.
