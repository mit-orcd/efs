# DATA_COMMIT asks every storage root before it waits (Dec 4)

Performance work from the coordinator's serial-wait review; it blocks nothing in alpha 1.0. Piece 1 of the
`commitroots` task. **Verdict: PASS for the failing case and the unchanged contract (harness, mutants, the barrier
tests); a small measured gain on xorinox, where every usable root shares one file system: median `fsync()` 7% lower with 4 roots (about 8 ms of 115); with 2 roots the ranges overlap (inside the noise), none with 1 (below). Roots on separate devices not measured.**
Pieces 2 (`retire_some` batching) and 3 (the acceptance `fsync`) were counted on xorinox and **dropped** by the
coordinator's rules; see their sections below. No code for either.

Tested source: branch `claude/commit-roots-92b79e`, cut from devel `6166005c2`; head named in the hand-over. Host:
xorinox (16 threads, Rocky Linux, Python 3.12, gcc), `make -j16 all efsd test-bins`.

## What a program sees

`fsync(fd)` or `fdatasync(fd)` of written data ends in a DATA_COMMIT request to every storage node that holds the
file's unproven fragments; the node replies after `server_put_sync_commit`. That function waited for each storage
root in turn: ask root 0's syncer thread for a barrier (`syncfs` of the root, then the root's durability record
written and `fdatasync`ed), wait until it ends, then ask root 1, and so on. With N roots on separate file systems the
reply, and so the `fsync`, waited for the sum of N barriers. It now asks every active root first and then waits for
each, so the reply waits for the slowest barrier. Return values are unchanged: 0 when every root's barrier
completed, `EIO` when any root's barrier failed or the root is in error, stopped or recovery-uncertain.

## The change (`src/server/store.c`)

- `put_sync_commit_root` is split into `put_sync_commit_ask` (under the root's `mu`: compute `want` exactly as
  before, set `want_now` and broadcast when the root holds unsynced fragments) and `put_sync_commit_wait` (under the
  root's `mu`: the same wait loop and the same return rule). `put_sync_commit_root` is now ask then wait; the stop
  path (`server_put_sync_stop`) and the unit tests still call it. The two helpers are new functions beside the two
  the brief names.
- `server_put_sync_commit`: pass 1 reads each slot's state under `put_sync_mu` (as before), counts it and calls
  `put_sync_commit_ask`; pass 2 calls `put_sync_commit_wait` for each slot pass 1 found active. `roots` is the same
  count.

Nothing inside one root changed: the syncer thread, `put_sync_barrier_locked` (`syncfs`, then the record write and
its sync, the K110 taint rule after a failed barrier), the epoch and boot rules (K110, D49; D42 F22 and F23).

## Why every `want` still covers what was acknowledged before the call

- A PUT is acknowledged after `put_sync_note` returns (`finish_fragment_put`): the fragment is counted in its root's
  `cur_frags` under that root's `mu` before the reply leaves. So for every fragment acknowledged before the
  DATA_COMMIT arrived, the count happened before pass 1 takes that root's `mu`.
- `want` is computed under the same `mu` from the same fields as before: `seq` when the root has unsynced fragments
  (the open epoch holds them), `seq - 1` when only an in-flight barrier holds them, `durable_seq` otherwise. A
  failed barrier moves its fragments back into `cur_frags`; nothing leaves the count without becoming durable.
  `durable_seq` only grows within a boot. So `durable_seq >= want` still implies every fragment counted at pass 1 is
  durable, for each root.
- Before the change, root k's `want` was computed later (after roots 0..k-1 were waited for) and so also covered
  fragments acknowledged *during* the call. No caller relies on that: the client counts a fragment durable only when
  its acknowledgement was received before the COMMIT was sent (`stripe_prove` snapshots
  `node_acked[node]` into `target` before sending; header of `src/client/data_commit.c`), root 0 already had this
  narrower `want`, and the local caller `dg_put_fragment` (`raft_host.c`) stores its fragment synchronously before
  the call. The reply's K110 history (`server_put_sync_history`) is read after pass 2, from the predecessors'
  ring, which this change does not touch.
- It never reports less: `EFS_OK` needs `durable_seq >= want && !error && !recovery_uncertain` for every active root,
  the same predicate, evaluated after that root's wait as before.

Locks: pass 1 holds `put_sync_mu`, then each root's `mu`, one at a time and never together, as before. Pass 2 holds
one root's `mu` across its `pthread_cond_wait`, as before. No new lock, no new order, nothing held across a wait that
was not held before.

## Test that failed on devel

`tests/test_put_sync_commit_roots.py` slices `server_put_sync_commit` and every `put_sync_commit_*` helper out of
`store.c` and runs them against stub roots whose stub syncer makes root 0 durable only after every other active root
has been asked (`want_now` seen). Each root has its own epochs (root i: open epoch `5+3i`, in flight `4+3i`, durable
`3+3i`). The sliced code's `pthread_cond_wait` is counted per root, and each stub barrier ends in two steps, each only
after the call waits on that root: first the in-flight epoch, then, after the call waits again, the open epoch. Each
root's `durable_seq` is recorded the moment `server_put_sync_commit` returns, before any further step may run, and
must reach the root's open epoch. So a wait with another root's `want`, on another root, or for the in-flight epoch
alone fails every time, not by timing. Cases: 2 and 3 roots, a failed barrier, a recovery-uncertain root, a stopped
root, idle roots; an unattached and a non-async slot must be neither asked nor counted; 20 rounds. Mutexes and
condition variables are initialised once. The bound is test-side (2 s, scaled by `sanitize_env.timeout` under a
sanitizer); it only ends a call that never returns.

| source | result |
|---|---|
| devel `6166005c2` (`git show 6166005c2:src/server/store.c > /tmp/devel-store.c`) | FAIL 20 of 20: `the call did not return; roots asked before root 0 became durable: 1 of 2`; with the two-root case removed, `1 of 3` (first harness) |
| this branch | PASS: `2 of 2`, `3 of 3` |
| mutant 1: pass 1 skips root 1 (`want[i] = i == 1 ? 0 : put_sync_commit_ask(...)`) | killed 20 of 20: `1 of 2` |
| mutant 2: root 1 asked in pass 2 instead (serial again for that root) | killed 20 of 20: `1 of 2` |
| mutant 3: pass 1 skips root 0 | killed 20 of 20: `root 0 durable_seq 3 < 5 when the call returned` (reported durable without a barrier) |
| mutant 4: pass 2 waits with `want[0]` for every root | killed 20 of 20: `root 1 durable_seq 6 < 8 when the call returned` |
| mutant 5: pass 2 waits with `want[i] - 1` | killed 20 of 20: `root 0 durable_seq 4 < 5` and `root 1 durable_seq 7 < 8 when the call returned` (the in-flight epoch only) |
| mutant 6: pass 2 always waits on root 0 (`&put_sync_roots[0]`) | killed 20 of 20: `the call did not return; ... 2 of 2` (root 0 never reaches root 1's `want`; nobody waits on root 1) |

Count of one call: roots asked before the first wait, 1 on devel, N (all active roots) on the branch. The table was run on xorinox (gcc 14.3.1) against the strengthened harness, each source 20 times (`EFS_PUT_SYNC_COMMIT_ROUNDS=1` per run); every run of a source failed on the same line. Each kill is by the recorded state, not by timing, except a call that never returns, which the test-side bound ends. Also run once on the Mac (clang) with the same results.

Reproduce a row: write the source to a file and run `EFS_PUT_SYNC_COMMIT_SOURCE=<file> python3
tests/test_put_sync_commit_roots.py`. The mutants are the replacement lines above applied to the branch's
`store.c` (mutant 2 also replaces `want[i]` in the pass-2 call by `i == 1 ? put_sync_commit_ask(&put_sync_roots[i])
: want[i]`; mutants 4 to 6 change only the pass-2 call: `want[0]`, `want[i] - 1`, `&put_sync_roots[0]`).

## What was run (xorinox, branch tree; devel `6166005c2` tree for the baseline)

| command | exit |
|---|---|
| `make -j16 all`, `make -j16 efsd`, `make -j16 test-bins` | 0, 0, 0 |
| `python3 tests/test_put_sync_commit_roots.py` | 0 |
| `make -i test` (every recipe line run) | 8 failing lines, the same 8 as on devel: `test_k161_retained_create_parent`, `test_append_cohort`, `test_forward_once`, `test_report_session_apply`, `test_k190_cut`, `test_append_extent`, `test_append_prepare_batch`, `test_publication_persistence` (slicing tests on raft_host/append code; devel's own) |
| barrier tests: `test_k110_barrier_history`, `./tests/test_store_durability`, `test_shutdown_stuck_worker`, `test_read_proof_shutdown`, `test_server_processes`, `test_k33_payload`, `test_shutdown_bounded`, `test_rebuild_local_authority`, `test_k106_commit_cut`, `test_k170_open_flush`, `test_k171_commit_wait`, `test_not_running_reply`, `test_k106_inflight_live.py commit / report / reportrewrite` | 0 each, none NOTRUN |
| `python3 tests/test_make_test_recipe.py`, `python3 scripts/gen_settings.py --check`, `python3 tests/test_sanitizer_run.py` | 0, 0, 0 |
| `EFS_SAN_ONLY="put_sync_commit_roots k110_barrier_history" bash tests/sanitizer_check.sh tsan`, then `asan` | 0 (2 run, 0 failed), 0 (2 run, 0 failed) |
| eight copies at once, three rounds (budget row) | 0; 0.14 s, 0.14 s, 0.13 s each round; row kept at the 5 s fast-suite placeholder, provisional |
| after the review round (strengthened harness): plain; eight copies at once, three rounds; `EFS_SAN_ONLY="put_sync_commit_roots"` tsan, asan; `test_sanitizer_run.py` | 0; 0 (0.15 s, 0.15 s, 0.15 s); 0 (1 run, 0 failed), 0 (1 run, 0 failed); 0 |
| `EFS_TEST_TSAN=1 EFS_PUT_SYNC_COMMIT_ROUNDS=200`, eight at once | 0, no ThreadSanitizer warning |

On the Mac: the sliced tests (`test_put_sync_commit_roots`, `test_rebuild_local_authority`, `test_shutdown_bounded`,
`test_k106_commit_cut`, `test_k170_open_flush`, `test_k171_commit_wait`, `test_not_running_reply`) 0; the others
stop at "build first" (Linux only). `sh scripts/rebuild-code-graph.sh`, `python3 tests/test_code_graph.py`,
`make docs-check` 0; the regenerators changed nothing.

## Measured `fsync()` latency

`scripts/evidence/commitroots/fsync_roots.py ROOTS 50 4096` on xorinox: three members on loopback, each member with
ROOTS roots (the script asserts each member logged ROOTS attached roots), one client writing 4 MiB at the end of one
file before each `fsync()`. Every root is under `$HOME/efs-commitroots/tmp`: **one file system**
(`/dev/mapper/rl-home`, XFS, on the one disk a test may use). tmpfs cannot be a root (fragment I/O is `O_DIRECT`;
efsd refuses storage without it), `/data1` (the second disk) is off-limits on this host, and the root file system is
outside the task's prefix. Three alternating rounds, median of 50 calls each after five warm-up calls; all 900 calls
returned 0. `efs-mgmt sync-status` before and after the timed calls: every root of every member ran 50 barriers in
50 calls, so every call asked every root. Load average 0.9 to 5.7, from the three members and the client themselves
(nothing else of this user running; `uptime` before each run in the raw log).

| roots per member | devel `6166005c2` median ms (3 rounds) | branch median ms (3 rounds) |
|---|---|---|
| 1 | 108.4, 94.0, 101.0 | 96.8, 102.4, 101.2 |
| 2 | 105.6, 111.8, 104.8 | 103.8, 106.1, 100.9 |
| 4 | 112.8, 114.0, 121.0 | 106.4, 109.9, 103.3 |

Devel grows with the root count (means 101, 107, 116 ms), the branch stays nearly flat (100, 104, 107 ms). Only
the 4-root ranges do not overlap; the 2-root difference is inside the noise. On one
file system the second and later `syncfs` of a COMMIT find little left to write, so the sum the change removes is
small: about 8 ms with four roots. Roots on separate devices, each paying a full `syncfs`, are the case the change
is for, and are not measured here.

With 64 KiB per `fsync()` (the first two passes, `measure-run1.txt`, `measure-run2-64k.txt`) each call left
unsynced fragments on one root per member only (sync-status: each of 4 roots ran a barrier on about one call in
four), so the two-pass path waited for one barrier either way and the medians (18 to 25 ms) did not differ.

## Limits

- Roots on separate devices not measured, the case the change is for. It needs a host with two or more data disks a
  test may use; a second root on xorinox's root file system would share the same NVMe and prove nothing.
- 2 roots: the medians overlap (devel 104.8 to 111.8 ms, branch 100.9 to 106.1 ms), inside the noise. Only the
  4-root ranges do not overlap (devel 112.8 to 121.0, branch 103.3 to 109.9).
- `tests/test_store_durability` (whole `store.c`, real syncer threads) has no sanitizer entry; it ran plain.
  `k110_barrier_history`, which also runs the real syncers, ran under tsan and asan.
- No gate run; the coordinator's.

## Piece 2: `retire_some` batching dropped (K count)

The design (`retire_some` in `src/server/reclaim.c`: per retired segment, one `state_write` and one directory sync
under `rj.mu`) proposed one state write per batch of segments. A batch only helps if one call retires more than one
segment (K > 1). Rule set by the coordinator: if K > 1 in fewer than 1 of 20 retiring calls, piece 2 is dropped.
**Verdict: dropped. K > 1 in 0 of 189 retiring calls. No code.**

Method:
- An evidence patch, [`scripts/evidence/commitroots/retire_k_patch.py`](../../../scripts/evidence/commitroots/retire_k_patch.py),
  applied only to a copy of the branch tree on xorinox and never committed into `src/`. It adds one telemetry line
  per `retire_some` call that ran the root sync or retired a segment: K, and the time `rj.mu` was held in that call.
  The held time excludes the sync but includes re-acquiring the lock after it, so it is slightly high.
- The load, [`scripts/evidence/commitroots/retire_k.py`](../../../scripts/evidence/commitroots/retire_k.py)
  `30000 150 16`, built with `make tests/faults/efsd efs-fuse efs-mgmt`:
  - three loopback members, one root each, on `/home` (XFS);
  - 16 threads create 30000 files of 4 KiB through one FUSE mount, in 125.5 s;
  - `shutil.rmtree` removes them, in 115.1 s;
  - the run waits until every member's `reclaim_retired` equals `reclaim_accepted` and its journal is empty. That
    took 5 s after the delete.

Results:
- **Records:** every member accepted and retired 40101 records, about 2.4 segments' worth of 16384.
- **Distribution:** all three members together logged 252 lines. 63 calls synced and retired nothing (K = 0). 189
  calls retired 1 segment (K = 1). No call retired 2 or more. Another 14128 calls (4731, 4693 and 4704 per member)
  had nothing to sync.
- **`rj.mu` held per K = 1 call:** median 20.8, 21.3 and 21.3 ms per member, maximum 31.4 ms. For K = 0: median 5.2
  to 6.1 ms.
- **Segment size:** 55 to 71 segments retired per member, about 600 records each, so no segment filled to 16384. The
  current segment is sealed by the 1 s idle rule whenever the leader's GC passes leave a gap, and it retires on its
  own.
- **Trials before the run:** 5000 files on 1 thread: 57 retiring calls, all K = 1. 4000 files on 8 threads: 36
  retiring calls, all K = 1.

Limits: one host and one load shape (create, then delete everything). A load that keeps the journal busy without a
1 s gap, while deleters lag a whole segment behind, could still give K > 1; none was seen. Raw output:
`k-trial-5000.txt`, `k-trial-4000x8.txt`, `k-run-30000.txt`, `k-build.log` in the raw-log directory below.

## Piece 3: reclaim acceptance `fsync` under `rj.mu`, dropped (count)

The design (`journal_append_locked` in `src/server/reclaim.c`: one `fsync` of the journal segment per acceptance
batch, under `rj.mu`) had two possible changes: option 1, `fdatasync` for record appends, and option 2, a group commit
outside `rj.mu`. The coordinator set two rules:

- Option 1 is built only if the append sync under `rj.mu` is at least 5% of the delete phase's wall time on some
  member, and an A/B of `fsync` against `fdatasync` lowers it by more than the spread of the rounds.
- Option 2 is reported for a ruling only if acceptance calls overlap in at least 1 of 20 calls.

The fence install stays under `rj.mu`, and the 1 s idle seal is not changed.

**Verdict: dropped.** The append sync is 2.35 to 2.53% of the delete wall time (below 5%, so no A/B was run), and
acceptance calls overlap in 0 of 324 calls on every member. No code.

Method:
- An evidence patch, [`scripts/evidence/commitroots/accept_count_patch.py`](../../../scripts/evidence/commitroots/accept_count_patch.py),
  applied together with the K patch only to another copy of the branch tree on xorinox, never committed into
  `src/`. It:
  - times every `pthread_mutex_lock(&rj.mu)` and sums the wait per caller: acceptance, deleters,
    `reclaim_undeleted` (the disk-full answer of a PUT), and other (checkpoint, retirement, status);
  - logs one line per acceptance call: items, append sync time, segment opens and their time, fence-install time,
    and whether another acceptance call was already inside;
  - prints cumulative totals each second, including the I/O time per retired segment (`state_write`, `unlink`,
    directory `fsync`).
- The same load as the K count, `retire_k.py 30000 150 16`: create 30000 files of 4 KiB in 170.7 s, then
  delete them with `shutil.rmtree` in 116.0 s. The script reports from the delete start to the drained journal.
- **Reclaim lag:** from the last `unlink()`/`rmdir()` returning until every member's journal is empty, polled
  every 0.5 s. It was **1.5 s**, so reclaim keeps up with deletes on this host.

Per member, from the delete start to the drained journal (delete wall time 116.0 s):

| member | acceptance calls (overlapping) | items (median per call) | append sync under `rj.mu` (median per call) | segment opens (time) | retired segments (I/O) | fence install | `rj.mu` waits: acceptance, deleters, `reclaim_undeleted`, other | the first three, share of delete wall time |
|---|---|---|---|---|---|---|---|---|
| n1 | 324 (0) | 35963 (42) | 2936 ms, 2.53% (9.2 ms) | 41 (1092 ms) | 41 (834 ms) | 4 ms | 423, 631, 0, 504 ms | 0.91% |
| n2 | 324 (0) | 35963 (42) | 2726 ms, 2.35% (9.0 ms) | 41 (1163 ms) | 41 (857 ms) | 4 ms | 504, 570, 0, 338 ms | 0.93% |
| n3 | 324 (0) | 35963 (42) | 2812 ms, 2.42% (9.1 ms) | 46 (1252 ms) | 46 (917 ms) | 5 ms | 480, 604, 0, 384 ms | 0.93% |

What a program could see:
- No full-disk PUT waited on `rj.mu` (`reclaim_undeleted` 0 ms; the disk was not full).
- Deleters and acceptance waited for the lock for under 1% of the delete phase.
- Free space trailed the last `unlink()` by 1.5 s.

Segment churn, the open (4 syncs) plus the retirement (3 syncs) of segments of about 800 records, cost about 1.9
to 2.2 s per member: about as much `rj.mu` time as the 2.7 to 2.9 s of append syncs. It was reported, not changed, as
ruled. The same run's K count adds 196 retiring calls, all with K = 1. Over both runs, K > 1 in 0 of 385.

Limits for pieces 2 and 3:
- One host (xorinox, one XFS file system on NVMe), and one load shape: 30000 files of 4 KiB created and then
  deleted through one FUSE mount, with three loopback members.
- Acceptance counted 6430 items per member before the delete started. They are outside the window and are not in
  the table.
- A host with slower syncs, a busier journal, a full disk (PUTs waiting in `reclaim_undeleted`) or more group leaders
  (overlapping acceptance) is not measured.

Raw output: `acc-run-30000.txt` and `acc-build.log` in the raw-log directory below.

## Raw logs

Outside Git, on xorinox: `$HOME/efs-artifacts/commitroots-20261204/` (build and test logs of both trees,
`measure-run1.txt`, `measure-run2-64k.txt`, `measure.txt` (4 MiB), `mutants.txt` and the control logs, sanitizer runs; the review round's `r1b-results.txt`, `r1b-mut-<source>.log`,
`r1b-plain.log`, `r1b-eight-*.log`, `r1b-san-*.log`; the piece 2 K count `k-*.txt`, `k-build.log`; the piece 3 count `acc-run-30000.txt`, `acc-build.log`),
`SHA256SUMS` (117 files) sha256 `9f1d6382bd47c7671571daf75c24ba27f551ab327e5bfe65f74a57ff86745ede`.

## Scripts

- [`scripts/evidence/commitroots/fsync_roots.py`](../../../scripts/evidence/commitroots/fsync_roots.py)
  `ROOTS [CALLS [KIB]]`: three loopback members, each with ROOTS roots under `TMPDIR`; one client writes KIB KiB and
  times `fsync()`, CALLS times after five warm-up calls; checks the attached root count, prints the barriers each
  root ran during the timed calls, any non-zero result, then median, p90 and max. Needs `tests/faults/efsd`,
  `efs-fuse`, `efs-mgmt` and `/dev/fuse`. The timing loop: `for rep in 1 2 3; for n in 1 2 4; for tree in devel
  branch`, each run in its own tree.
