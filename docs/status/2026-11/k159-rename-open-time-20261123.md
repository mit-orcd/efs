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
