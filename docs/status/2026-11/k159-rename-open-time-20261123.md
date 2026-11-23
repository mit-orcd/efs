# K159 step 1 and the run time of `tests/test_k131_rename_open.py` (Nov 23 2026)

Purpose: wave 117 gate found `tests/test_k131_rename_open.py` over its 30 s budget on both hosts (34.5 s and 36.4 s; 21.3 s and
24.7 s in the gate of `1a5edb137`). Verdict: CAUSE FOUND, NOT A DEFECT OF THE WAIT; the extra time is the price of step 1 and
needs a user decision. The budget was not changed.

## Method

- Host node9900 (Linux x86_64, 192 cores, load 3 to 8 during the runs), 3 loopback members, 2 mounts, TCP transport, FUSE.
  The source was `cp -a` of one built tree per bisect point, each patched forward with `git diff --binary` between the points
  (base `ba` = `1a5edb137`; the later points `bb` to `bf` were patched from the previous one; `bi` and `bj` from `bd`).
- Bisect over the first-parent merges of `merge-wave117` between `1a5edb137` and `89dde88a6`: `1a5edb137`, `4e0b3d640`
  (devel `c60946b3f`), `941b2c3fc` (K153), `e165478a0` (K159 step 1), `8d8c05cf2` (K161), `ac745c3f6` (K156 follow-up).
  `make -j16 all tests/faults/efsd`, then `python3 tests/test_k131_rename_open.py` three times per point, interleaved
  (point a, b, c, d, e, f, repeat). All exits 0.
- Single mode: `K131_MODES=<mode> K126_ROUNDS=500 python3 scripts/evidence/k126/rename_open.py`, two runs per mode on `941b2c3fc`
  and `e165478a0`.
- Instrumented tree `bi` (`e165478a0` plus a stderr line after every lookup wait of more than one pass and every
  `host_lease_intent_wait`), `K126_KEEP=1`, O_TRUNC mode and O_RDONLY mode, 500 rounds.
- Renamer timing: the driver patched to time each `os.rename`. Attempt count: `raft-host: rename guard attempt begin` lines in
  the member logs (faults build) of an O_TRUNC run on `941b2c3fc` and on `e165478a0`.
- Tree `bj`: `e165478a0` with the lease-intent wait switched off (`0 &&` in front of the call), whole test three times.
- Raw logs: node9900 `~/efs-artifacts/x5-k159-20261123/` (`times.txt`, `t-*`, `modes/`, `inst/`, `lat/`, `att/`, `nolease/`,
  `SHA256SUMS`). Not committed.

## Bisect (test seconds, three runs; rename phase; successful opens; ESTALE, all four readers)

| point | test s | rename phase s | opens | ESTALE |
|---|---|---|---|---|
| `1a5edb137` | 22.3 25.7 24.0 | 7.8 | 7.6k to 8.5k | 114 to 186 |
| `4e0b3d640` devel | 25.1 21.8 20.9 | 7.1 to 7.6 | 7.2k to 7.8k | 139 to 149 |
| `941b2c3fc` K153 | 25.2 26.8 23.4 | 7.4 to 7.6 | 7.0k to 7.9k | 86 to 127 |
| `e165478a0` K159 step 1 | 38.0 34.8 36.3 | 16.4 to 19.8 | 27k to 34k | 0 to 14 |
| `8d8c05cf2` K161 | 33.3 38.5 35.7 | 20.2 to 22.0 | 33k to 37k | 0 to 8 |
| `ac745c3f6` K156 follow-up | 35.7 29.8 42.7 | 16.7 to 24.4 | 28k to 40k | 0 |

The step is `941b2c3fc` to `e165478a0`; no other merge changes it. ESTALE per 1,000 renames (the test does 1,000 renames: f and
g, 500 rounds) is 86 to 186 before step 1 and 0 to 14 after. `89dde88a6` itself was not run (it is `ac745c3f6` plus docs and the
K156 stop check).

## Where the time goes

1. One reader mode at a time (500 rounds, rename phase): rdonly 2.5 to 2.6 s against 2.7 to 2.8 s, wronly 2.7 to 2.9 against
   2.8 to 2.9, creat 2.7 to 2.8 against 2.8 to 3.0, **trunc 6.3 to 6.7 against 19.8 to 20.1**. Only O_TRUNC slows down.
2. Per `rename()`: the 500 renames over `f` (read by the other three modes) cost 2.1 s against 1.6 s. The 500 renames over `g`
   (the file only the O_TRUNC reader opens) cost **14.4 s against 2.5 s** (median 12 ms against 3 ms; 94 of 500 over 40 ms; max
   495 ms against 58 ms).
3. A rename is a guarded PREPARE and starts over when a version it captured changed. O_TRUNC runs: **5,933 rename guard
   attempts with step 1 against 1,328 without** for the same 1,000 renames, about 5.9 and 1.3 per rename.
4. The waits themselves are cheap: in the instrumented O_TRUNC run 1,369 lease-intent waits, all ended by the guard clearing,
   about 1.0 ms each (1.4 s of an 18 s run), and no lookup wait at all; in the O_RDONLY run 51 lookup waits, 0.6 ms on average
   (30 ms in all) and one lease wait of 0.3 ms.

Reading (the invalidating write was not traced): before step 1 a reader that met the lease-edge BUSY slept 50 ms
(`rpc_writer_retry_pause`), which left the renamer about four renames alone. Now the reader waits for the RESOLVE and re-opens at
once; its OPEN edge and its truncate write the inode the next rename has just captured, so that rename's guard fails and it
captures again. A tight O_TRUNC loop on the file being replaced is the worst case.

## The lease-intent wait is not the cost to remove

`bj` (step 1 without `host_lease_intent_wait`, lookup wait kept): the test takes 11.8 to 14.5 s and **fails**: O_RDONLY ESTALE 48 of
843, 47 of 846, 40 of 790 opens (about 5.5 %, bound 1 %). The lease wait is what takes ESTALE from about 5 % of the read opens
to 0; it cannot be dropped and keep the K131 gate.

## Options (the user's decision)

1. Keep step 1 as merged. ESTALE on the four modes is 0 to 14 per 1,000 renames instead of 86 to 186; the test takes 35 to 43 s
   because its O_TRUNC reader now completes four times more truncates against a file that is being replaced, and every rename
   over it retries. Cost: the gate test needs more time (a budget decision) or less work (split the O_TRUNC mode into its own
   test with its own budget, or fewer rounds for that mode); neither is a code fix.
2. Take the lease-intent wait out (lookup wait only). The test takes about 12 s, and the K131 gate fails on ESTALE (about 5 %
   of read opens against the 1 % bound), so the invariant "a rename over a name is atomic for a concurrent open" gets worse
   again. Not recommended.

Not examined: which write bumps the version the rename captured (inode row of the OPEN edge or of the truncate), and whether the
rename's retry could wait for the apply that changed it instead of re-capturing at once. That would be a rename-path change, not a
K159 one, and was not tried.

## Trace of the retries (Nov 23, second part)

Tree `e165478a0` + docs (`b385d8b59`), faults build, O_TRUNC mode, 500 rounds (1,000 renames), `K126_KEEP=1`, log lines added at
the end of `server_raft_host_rename_at`, in `host_prep` and in `host_propose_wait` (not committed; tracing only).

- 6,318 rename guard attempts for 1,000 renames (6.3 per rename). 5,510 end STALE in the first trace run (5,314 in the second),
  4 end BUSY, 1,000 end OK. Every failing attempt had passed the K126 victim compare (no "victim refused" line at all), and the
  victim inode row version was unchanged when the attempt ended (5,363 of 5,514 failures `nver` = `nver_now`).
- The STALE comes from one command: `DECIDE_GUARD` (command byte 98) on group 2, 5,201 times with a 67-byte body and 113 times with
  63 bytes; no PREPARE (`host_prep`) was refused. That is the K121 stage 4 guard: `host_ug_capture` took the victim's lane
  images, the PREPAREs were applied, and the decision compares the captured lanes (revision, size) again at apply
  (`efs_meta_apply_decide_guarded`). A truncate that applied between the capture and the decision moves them, the decision is
  STALE, the transaction aborts and the client re-runs the rename.
- The retry loop is the client's (re-lookup, new victim tuple, resend); the server has no loop to change.

Can the guard be narrowed? Not safely. It exists for K126 and K121 (`docs/status/k/K126.md`, `K121.md`): a RENAME whose caller was
told it failed must never take effect after a later acknowledged write to the file it replaces
(`tests/test_k126_victim.py`: the first copy is held on a member, the caller gets EBUSY, the application writes, the held copy is
released). The member cannot tell that copy from a live first send, so the compare covers every copy. A truncate is an acknowledged
write: if the guard ignored a change of size or revision to zero, the late copy would replace the file and the application's
acknowledged truncate would vanish. The window is capture to decision, three Raft rounds (about 2.5 ms measured); the O_TRUNC loop
completes a truncate about every 2 ms, so about 80 % of the attempts meet one (1 - 1/6.3). A server-side re-capture inside the
handler does not help: the caller's tuple no longer matches (K126 refuses it), so the client has to re-observe anyway.

What remains is the window. Fewer rounds between capture and decision would lower the odds; that is a change of the transaction's
shape (pin the lanes in the first PREPARE round instead of after it), not a guard change, and was not attempted.

## Step 2 evidence for the user's decision (Nov 23, node9900)

Purpose: K159 step 2 (the retried LOOKUP takes the OPEN lease, branch `claude/x5-k159-fix`). Verdict for the kernel question:
PASS (the pin survives). Step 2 itself stays unmerged. Tested source: `c7979130e` (step 2 on the first form of step 1) against
`7a7743187` (step 1 alone, the branch merged into wave 117); the later step 1 edits of devel (K156 stop check in the lookup wait) are
not in either. Host node9900, Linux 5.14.0-687.el9, 3 loopback members, 2 mounts, TCP, FUSE; trees: `c7979130e` shipped as one
gzipped tree, the step 1 tree = that tree plus the gzipped diff `c7979130e` to `7a7743187`, the trace tree = that tree patched on
the host. Raw logs: `~/efs-artifacts/x5-k159-20261123/s2/` (SHA256SUMS in the parent directory); not committed.

### Does the pin survive the kernel's second LOOKUP? Yes, 90 of 90

Method: trace tree = `c7979130e` with the two server waits of step 1 switched off (so OPEN meets ESTALE often; step 2 needs an
ESTALE to arm), `K159P` stderr lines in `lookup_pin_open_done`, the retried LOOKUP and `k159_pin_put`, and libfuse `-d` on mount B
(every request with opcode, nodeid and pid). `K131_MODES=rdonly K126_ROUNDS=900`, then 300 in an earlier run (14 events, same result).

Every ESTALE OPEN (90 of 90, one reader pid) was followed by exactly this, all in the reader's pid:
`OPEN nodeid=A` answers ESTALE (arms the pid) - `LOOKUP` of the directory - `LOOKUP` of `f` (armed: internal open, `pin_put` ino B) -
`BATCH_FORGET` (the kernel drops its reference to A) - second `LOOKUP` of `f` (armed again: `pin_put` ino B, replacing the first
reference) - `OPEN nodeid=B` - answered 0 and the pin ended. In all 90 events the second LOOKUP happened, the OPEN named the pinned
inode, and it succeeded. The FORGET came between the two LOOKUPs and did not drop the pin (FORGET no longer touches it).

Not verified: other kernels, a non-zero `entry_timeout`, a multi-threaded application whose threads walk with different pids (the
FUSE request carries one pid), a hard-linked or renamed-in-flight walk deeper than one directory.

### ESTALE, step 1 against step 2 (same host, 3 rounds each, interleaved, exit codes all 0)

`K131_MODES=rdonly,wronly,trunc,creat K126_ROUNDS=1000` (2,000 renames: f and g), opens 58k to 73k per run:

| round | step 1 ESTALE (per 1,000 renames) | step 2 ESTALE | test seconds s1 / s2 | load average before s1 / s2 |
|---|---|---|---|---|
| 1 | 1 (0.5) | 0 | 36.5 / 38.2 | 1.3 / 8.7 |
| 2 | 2 (1.0) | 0 | 34.3 / 34.1 | 10.1 / 8.1 |
| 3 | 16 (8.0) | 0 | 46.1 / 37.5 | 8.5 / 7.8 |

`K131_MODES=rdonly K126_ROUNDS=5000` single reader (about 17,500 opens): 0, 0, 0 for both. The O_TRUNC mode slows both alike
(see above); step 2 does not change the time.

The step 2 numbers come from the first form of step 1 plus step 2; they say step 2 removes the residue of step 1 in these runs (0
of about 185,000 opens against 19 of about 194,000), not that the merged form behaves the same. Three runs each is a small sample.

### K165: truncating readers on one file (step 1, `K131_MODES=trunc,...`, 500 rounds = 1,000 renames, 2 runs each)

Run time includes the 500 renames over `f` (about 2 s). Guard attempts counted from the members' `rename guard attempt begin` lines.

| readers | seconds | guard attempts per rename | renames over `g`: median / p90 / max ms | over 40 ms of 500 |
|---|---|---|---|---|
| 1 | 21.9, 23.3 | 6.0, 6.8 | 10.8 / 70 / 918 and 15.6 / 94 / 1,077 | 89, 110 |
| 2 | 27.1, 46.8 | 7.7, 12.8 | 21.2 / 109 / 623 and 33.6 / 210 / 834 | 153, 233 |
| 4 | 31.2, 28.7 | 8.6, 7.7 | 34.1 / 127 / 561 and 28.8 / 112 / 395 | 213, 185 |

Load average before the runs 5.6 to 7.7. No rename failed or hit its deadline in any run (all exit 0; the slowest single rename was
1.08 s). The cost is bounded in these runs: 6 to 13 attempts per rename, and it did not grow from two to four readers; renames
over `g` take 11 to 34 ms at the median and 0.4 to 1.1 s at worst. Not examined: more than four readers, readers on several
files, a rename loop that is itself slower than 3 ms, a cluster under other load.

### What merging step 2 into devel `72c7fcea2` takes

Merged devel into `claude/x5-k159-fix` as `4aa0dc9b0`. Twelve files conflicted, none of them step 2's own client files
(`lookup.c`, `lookup.h`, `ll_run.c`, `main.c` merged without a conflict): all were the first form of step 1 against its reviewed form
(`raft_host.c` lookup wait, `raft-host-map.md`, the `test_k159_lookup_replaced.py`, `test_k131_rename_open.py` and
`test_lookup_replacement.py` tests, the page) or lists that two branches both extend (Makefile, budgets, two READMEs with their test
counts, the function-list stubs of `test_lookup_errno.py` and `test_lookup_parent_authority.py`). Resolution: devel's version for
step 1, step 2's pieces kept. After it the Mac-runnable K159, lookup and open tests pass, `make docs-check` and
`tests/test_code_graph.py` pass. Not done: a Linux build and the gate on the merged head, and the measurements above on it.
