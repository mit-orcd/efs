# K106 (b): one unanswered connection hello marks a stopped member

Dates: Nov 30 to Dec 1 2026. Branch `claude/k106-hello-wait-7a67a5`, first measured on devel `af2ca471a` (wave 188), then
with devel `928afd40d` and `d0b45490d` merged. Row
[K106](../k/K106.md) (VERIFY, blocks alpha), the part its Owed line calls wait (b). The ruling this builds is the
coordinator's on the design note: option B, the queued-reply guard, the backlog rule, new budget rows, the per-PUT
mark kept. Its third item, as received on Dec 1:

> 3. The readable-reply guard (silent only if a zero-timeout poll finds nothing readable) and the backlog rule for a
> member already marked (a connect that uses the whole local bound counts as still silent): yes to both, each with a unit
> case and a mutant.

The design note had described the backlog rule and not proposed it. It also gave the bound as 5 s; a connect's own bound
is 2 s, and the code uses that (see [What changed](#what-changed)).

## Verdict

**PASS on one host for the list the ruling names; not gated.** The whole list ran last with devel `8e31fc39d` merged
([`bba544b82`](#merged-with-devel-8e31fc39d-the-head-handed-over)); the sanitizers ran last on `d1b57d6af`. No call paid a
second 5 s for the same stopped member in 62 forced runs (`d639cfa26`). Under the 400 ms pulse the `d0b45490d` build has
0 `node-dial-silent` lines and 0 degraded stripes by the group leaders' counters (4 runs). One cost to weigh: the branch
marks a member stalled **5.5 s** by a single dial in some runs (12 of 30). Both trees leave a few stripes degraded at
5.5 s (alternating runs: branch 6 of 15, devel 3 of 15; all branch runs: 11 of 30), and the members
[rebuild them](#a-55-s-stall-rebuild-without-a-client-call) within about 2 s of the first report, with no client call.

**Correction.** Degraded counts measured before `d0b45490d` was merged read only one of the mount's two messages for a
degraded stripe, so they are lower bounds. Wherever this page says devel marked nothing at 5.5 s, it means no
`node-waiter-cut` line: devel's other mark, after four failed dials, prints nothing, so whether devel marked the member
was **not measured**.

## In POSIX terms

One member of three or six is stopped (`SIGSTOP`, a hung host: its kernel accepts TCP, nothing answers). Every call
below returns success before and after, with the same bytes and names; only the time differs. On disk nothing changes:
a write with a member away is still acknowledged as a degraded stripe and rebuilt on the member's return.

| Call and condition | Before | After |
|---|---|---|
| A call whose request goes to the stopped member on a connection the mount already holds (first call after the stop) | about 6 to 7 s | unchanged |
| `open()` on a second mount, the file's writer process just killed, member stopped (six members) | 15.0 s in 9 of 24 runs (three 5 s waits in a row) | 24 runs: 0.001 to 0.002 s in 13, 5.0 s in 11, never longer; no mount waits twice |
| A second `fsync()` 20 s after the stop | 5.0 s in 4 of 10 runs (all calls started together), 1 of 10 alone | under 0.04 s: 0 of 20 runs at 4.5 s or more (10 per transport) |
| A second `fsync()` 60 s after the stop, on an idle mount | 5.0 s in 1 of 6 runs | under 0.05 s at 40, 45, 50 and 60 s: 0 of 18 runs at 4.5 s or more |
| A member that is slow but alive (stopped 400 ms every 2 s, under 16 writers) | not rerun on devel here | no member marked, no degraded stripe (leaders' counters, `218094740`), 0 errors |

"Before" is devel `d60ecf587` on the same host with the same drivers.

## What changed

One function marks a member silent, for both ways of finding it (`node_mark_silent_locked`,
`src/client/node_cache.c`): TCP accepted, and the connection hello (the protocol declaration) unanswered for the whole
5 s local bound.

- **A dial** that had that bound to itself marks the member at once, for every thread of the mount (before: it only
  counted one of the four failures that mark a member, and remembered the silence for the current operation). The
  client logs `node-dial-silent: node=N marked down, other dials ended=M`.
- **The probe** of a marked member asks again as soon as its verdict is silent and the mark stands, so the mark cannot
  run out while the member stays silent. A refusal ends the loop and the mark expires as before; an answer clears it.
- **Queued reply:** at the bound, a reply already readable is not silence (the client was late, not the member).
- **Full backlog:** for a member already marked and already seen silent, a connect that uses its whole own bound
  counts as still silent. That bound is `EFS_CONNECT_TIMEOUT_SEC`, **2 s**; the design note said 5 s, which was wrong.
- Beyond the ruling, two points the review should look at: a dial that first **waited for a pool slot** had only part
  of the 5 s for the hello and counts one failure as before; and a **waiter's** silent verdict now goes through the
  same function, so it also starts the probe.
- Unchanged: no timeout, bound or constant; the caller's own shorter deadline marks nothing; the per-PUT mark stays
  (delete it after the K171 cap removal has landed, as its own commit).

## Tested source and builds

First round: binaries from the tree of `d639cfa26`, built on
fcstor013 from `git archive` of `6ede10a1e` plus `git diff --binary 6ede10a1e <head> -- . ':(exclude)graphify-out'`;
5,086 blobs checked against `git ls-tree`, 0 differ; GCC 11.5.0, 11 warnings (devel: 11); libfuse 3.16.2.

| Binary | Branch (SHA-256, first 16) | Devel `af2ca471a` |
|---|---|---|
| `efs-fuse` | `bc9e5d096db7472e` | `b603b1b29225d822` |
| `efsd` | `f76e076842bcf2a2` | `f74bca78c9bef320` |
| `tests/faults/efsd` | `fa7fc945280270af` | `09e1f860d10755ea` |
| `efs-mgmt` | `2a610ad52358778a` | `86fdce9766e2461f` |

### Merged with devel `8e31fc39d` (the head handed over)

K220 documents and wave 197 (a test and the test harness), no product change; the one conflict was the graph. `src/`,
`include/` and `Makefile` are identical to `218094740` below. Build `bba544b82` (5,194 blobs, 0 differ, 10 warnings);
`efsd` `9383c61cbbf73b55`, `tests/faults/efsd` `5d43d577fc67cd18`, `efs-fuse` `c9cf98fbf8fac561`, `efs-mgmt`
`ca7896324595eeb1`.

| Ruled run, build `bba544b82` | Result |
|---|---|
| The 22 waiter-cut scenarios of the make recipe | 22 of 22 |
| `test_k114_false_cut.py`, 7 kinds, TCP and RDMA | 14 of 14, each call 6.05 to 6.12 s, 0 `node-dial-silent` |
| `test_k106_halt_fsync_live.py`, 3 rounds per transport | 6 of 6, 36,364 to 40,956 calls, 0 errors, longest 6.06 to 6.17 s, 0 `node-dial-silent` |
| `healthy_load.py` (16 writers), `leader_moves.py`, 400 ms pulse, TCP and RDMA | 4 of 4, 0 errors, 0 `node-dial-silent`, leaders' counters pending 0, rebuilt 0, retired 0; 366 / 352 and 285 / 272 ops/s |
| `test_k34_stop_put.py`, `test_k35_fsync_degraded.py` (TCP, RDMA), `test_k35_placement.py` | 5 of 5 |

### Merged with devel `d0b45490d`

Waves 195 and 196 changed `write.c`, `inode_rpc.c` and `efs_fuse/main.c`, not `node_cache.c`. One merge conflict
besides the graph: the generated count line of `diagnostics.md`, regenerated. The build is `218094740` (the merge
`b3a058793`, its graph commit and test drivers; 5,186 blobs, 0 differ, 10 warnings, devel's own count); `efsd` `310d8ea623804c40`,
`tests/faults/efsd` `5c96bfdd8fbaced2`, `efs-fuse` `7c167a61b53d4f90`, `efs-mgmt` `d9a5b83c0eed94ee`. Devel
`d0b45490d`: `efsd` `e3801e9af6b60de7`, `efs-fuse` `868209e431a74042`, `efs-mgmt` `f0db431bb34b5c94`.

| Ruled run that reaches the client, build `218094740` | Result |
|---|---|
| The 22 waiter-cut scenarios of the make recipe | 22 of 22 |
| `test_k114_false_cut.py`, 7 kinds, TCP and RDMA | 14 of 14, each call 6.05 to 6.12 s, 0 `node-dial-silent` |
| `test_k106_halt_fsync_live.py`, 3 rounds per transport | 6 of 6, 36,988 to 40,532 calls, 0 errors, longest 6.07 to 6.12 s; 1 `node-dial-silent` in 1 run (a member really stopped) |
| `healthy_load.py` (16 writers), `leader_moves.py`, 400 ms pulse, TCP and RDMA; drivers `3afe4824e` | 4 of 4, 0 errors, 0 `node-dial-silent`, leaders' counters pending 0, rebuilt 0, retired 0; 373 / 362 and 289 / 276 ops/s |

The other unit tests, mutants, sanitizers, K34/K35, the forced runs, 13 mounts, the in-flight and read-site tests and
`make test` were **not rerun** on this head.

### A 5.5 s stall: rebuild without a client call

[`rebuild_after_stall.py`](../../../scripts/evidence/k106/rebuild_after_stall.py): three members, one mount with 16
writers, member 3 (leader of both groups) stopped for 5.5 or 8 s while a second mount starts. The writers stop at the
`SIGCONT`; both mounts are unmounted as soon as their last calls return; only `efs-mgmt status` at member 1 is polled
(every 0.2 s) until it counts 0. Build `218094740` against devel `d0b45490d`, TCP. A run's stripes are the members'
`rebuilt ino=` lines.

| | Branch 5.5 s | Devel 5.5 s | Branch 8 s | Devel 8 s |
|---|---|---|---|---|
| Runs | 30 | 15 | 6 | 3 |
| Runs with `node-dial-silent` | 12 | no such line in devel | 3 | no such line in devel |
| Runs that left degraded stripes | **11** (second set: 6 of 15) | **3** | 6 | 3 |
| Stripes per such run | 1 to 15 (72 in all) | 1 to 10 (12) | 2,529 to 2,797 | 2,534 to 2,648 |
| Count back to 0, after the `SIGCONT` | 0.1 to 1.5 s | 0.1 to 1.4 s | 8.6 to 12.6 s | 8.4 to 11.2 s |
| Marks retired by a rewrite / left pending | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |

- **No client call is needed:** the group leader's GC pass rebuilds (`host_rebuild_pass`). In four of the second set's
  5.5 s branch runs the count was still above 0 after both mounts were gone; in every 8 s run of the second set more than
  2,000 stripes were rebuilt with no mount.
- From the first degraded report of the mount to count 0: 0.2 to 2.0 s in the 5.5 s branch runs.
- The first reports come 5.0 to 5.5 s after the `SIGSTOP` on both trees. Whether devel marked the member in those runs
  was not measured (its four-dial mark logs nothing). 6 against 3 of 15 alternating runs (11 of 30 against 3 of 15 with
  the first set) is too few to say the change makes degraded stripes more frequent.
- Every stripe a mount named was rebuilt. A rebuild attempt failed once in some 8 s runs (`failures=1`, both trees) and
  the count still reached 0.
- First set (branch, 15 + 3 runs): the driver compared the rebuilt count with only the PUT acknowledgement lines and
  called 6 runs FAIL (`rc=1`). Their kept logs show both messages together equal the rebuilt stripes in the three 5.5 s
  runs (14, 6, 6, the same object generations); in the three 8 s runs every named stripe was rebuilt, and the capped log
  (100 lines a second, the last summary not printed) names fewer. The driver now compares by stripe. Second set (15 + 3
  per tree, alternating): 0 failed.

In `write()`/`fsync()` terms: the call returned success with the data on 2 of the 3 members. Until the rebuild, losing
one of those two would lose acknowledged data; these runs measure that window as ending within 2 s of the first report
(5.5 s stall), and 8 to 13 s after the member's return when about 2,600 stripes are owed (8 s stall).

**The two messages:** `put_fragments ... degraded acknowledgement, fragment` (a PUT) and `... 2 of 3 durable; marked
degraded for rebuild on return` (a `COMMIT`). [`degraded.py`](../../../scripts/evidence/task-gg/degraded.py) counts
both and reads the leaders' counters; the load drivers print both. Before it, the drivers counted the first only.

### Devel `928afd40d` merged

Devel `928afd40d` (waves 191 to 194) was merged afterwards (`e10feb40e`; one conflict, in
`tests/test_node_waiter_cut.py`: devel's shared harness build beside the renamed scenarios). It changes no line of
`node_cache.c`, but it changes `write.c` (the PUT replay and pool also stop for a cancelled operation) and server code.
So the build and the list below ran again on `d1b57d6af` (`e10feb40e` plus documents and the graph; 5,173 blobs, 0
differ; `efs-fuse` `434aa51ca3392961`, `efsd` `491829fa83473113`):

| Run on `d1b57d6af` | Result |
|---|---|
| Unit list with the 22 waiter-cut scenarios, 15 mutants (on `e10feb40e`); scenarios twice with the harness cache | pass |
| TSan and ASan+UBSan unit runs (24 each), `sanitizer_check.sh` TSan (12 entries) and ASan (`member_view`) | pass |
| `test_k114_false_cut.py`, 7 kinds, TCP and RDMA | 14 of 14 |
| `test_k34_stop_put.py`, `test_k35_fsync_degraded.py` (TCP, RDMA), `test_k35_placement.py` | pass |
| `healthy_load.py`, `leader_moves.py`, 400 ms pulse, one round per transport | 4 of 4, 0 errors, 0 `node-dial-silent`, 0 degraded |
| `test_k106_halt_fsync_live.py`, 3 rounds per transport | 6 of 6, 0 errors, longest 6.07 to 6.12 s, 0 `node-dial-silent` |

The "0 degraded" of this table read the PUT message only.

The ASan call first failed because the runner asked for `waiter_cut_*` entries, which devel's script now refuses (they
are TSan entries only); rerun with `member_view` alone it passes. **The forced runs, the stop runs, the 13-mount
measurement, the in-flight and read-site tests and `make test` are from `d639cfa26`** and were not rerun.

## Environment

fcstor013: 24 cores, 250 GiB, kernel 5.14.0-687.39.1.el9_8, one host; every member and mount on loopback. Three members
for the live tests and the 13-mount measurement, six for the forced runs. TCP, and RDMA over `mlx5_0` (25 Gb/s) where
stated (the tests that pin TCP run through [`live_over.py`](../../../scripts/evidence/k205b/live_over.py), which sets
the transport and requires every mount to log RDMA up). Stores under `/tmp/efs-k106-b2/tmp` (first round; later heads under `-b4`, `-b5` and devel `-dev5`); default client I/O; quota
16 GiB (halt test), 8 GiB (load scripts), 4 GiB (13 mounts), the tests' own defaults otherwise. Listeners on ports
20000 to 20099. One test at a time.

## Reproduce

Scripts as run (host paths inside): build [`b`](../../../scripts/evidence/k106/fcstor013/k106-fcstor013-b.sh), chain [`all`](../../../scripts/evidence/k106/fcstor013/k106-fcstor013-all.sh), unit tests [`unit2`](../../../scripts/evidence/k106/fcstor013/k106-fcstor013-unit2.sh), namespace runs
[`net`](../../../scripts/evidence/k106/fcstor013/k106-fcstor013-net.sh), live tests [`live`](../../../scripts/evidence/k106/fcstor013/k106-fcstor013-live.sh), forced runs [`forced`](../../../scripts/evidence/k106/fcstor013/k106-fcstor013-forced.sh), 13 mounts [`m13`](../../../scripts/evidence/k106/fcstor013/k106-fcstor013-m13.sh), last stage [`mt`](../../../scripts/evidence/k106/fcstor013/k106-fcstor013-mt.sh).
Put them in `$HOME`, the base archive at `$HOME/efs-base-6ede10a1e.tar.gz`, and for each of `/tmp/efs-k106-b2` (branch)
and `/tmp/efs-k106-dev` (devel) a `patch.gz` and `blobs.txt` made with the two commands above. Then, in a `screen`:
`k106-fcstor013-all.sh first` (builds, unit tests, mutants, smoke), `k106-fcstor013-all.sh rest` (everything below),
`k106-fcstor013-mt.sh` (`make -i test` and the dialling stops). Cleanup: delete the two `/tmp/efs-k106-*` trees.

For the `928afd40d` merge (`d1b57d6af`), one tree `<dir>`: `k106-fcstor013-b.sh <dir>`, then `k106-fcstor013-net.sh <dir> san`, then
`k106-fcstor013-live.sh <dir> live false-cut k34k35 final-load final-halt`. The ASan step of `net.sh` reports "unknown
selected entries" on that head; run it as `EFS_SAN_ONLY=member_view bash tests/sanitizer_check.sh asan`.

For the head merged with `d0b45490d`: a tree `<branch>` and a tree `<devel>` built with `b.sh`;
`k106-fcstor013-live.sh <branch> smoke smoke`, `k106-fcstor013-live.sh <branch> live units false-cut final-load
final-halt`; copy `rebuild_after_stall.py`, the three `task-gg` drivers and `k205b/live_over.py` into `<devel>`; then
[`rb`](../../../scripts/evidence/k106/fcstor013/k106-fcstor013-rb.sh) `<branch> <devel>` (about 25 minutes).

For `bba544b82`: one tree `<dir>` built with `b.sh`, then
`k106-fcstor013-live.sh <dir> live units false-cut final-load final-halt k34k35` (about 12 minutes).

## Results

### Unit tests, mutants, sanitizers

- Waiter-cut scenarios (all 22 the make recipe runs), `test_node_probe_exchange.py`, `test_node_reprobe.py`, `test_conn_checkout_budget.py`,
  `test_put_drain.py`, `test_address_parser.py`, `test_declaration_gate_handler.py`, `test_resolver_deadline.py`,
  `test_put_retry_budget.py`, `test_k35_placement.py`, `test_member_view`: all pass.
- Red before: against devel's `node_cache.c`, `dial_marks`, `dial_all_threads`, `dial_first`,
  `test_node_probe_exchange.py` and `test_conn_checkout_budget.py` fail.
- [`mutants_hello.py`](../../../scripts/evidence/k106/mutants_hello.py): unchanged source passes, 15 of 15 mutants
  killed (a mutant that does not compile counts as survived). The 5 mutants of `scripts/evidence/k205b` were killed on
  the pre-merge tree.
- TSan and ASan+UBSan of the node_cache unit tests, and the `sanitizer_check.sh` entries `member_view` and
  `waiter_cut_*`: pass (12 TSan entries, 1 ASan entry). TSan found one data race in the new probe harness itself
  (not in the product), fixed.
- The make recipe still named the three removed scenarios (found by the first `make test`, fixed in this branch).
- `make -i -j8 test` on `d639cfa26` inside a private network namespace (own loopback, no host port): every command ran,
  15 failed there. 14 of them need a mount, the RDMA device or a plain `make` output and pass outside it, one at a
  time: `test_client_stop.py`, `test_client_ready.py`, `test_stop_dirty_drain.py`, `test_k38_swept_hint_live.py`,
  `test_k190_swept_base_live.py`, `test_rdma_xprt`, the seven `test_rdma_segmented` cases and
  `test_txn_stack_frames.py`. The 15th is `test_declaration_gate` ([not run](#not-run-limits)).
- Budget rows: `dial_marks`, `dial_all_threads`, `dial_first`, 5 s each (measured 0.17 s), replacing the three rows of
  the scenarios they replace; net 0 s; modeled gate 1,720 of 1,750 s on `d639cfa26`, 1,721 s (223 rows) with `928afd40d` merged.

### The live tests the ruling names

Branch `d639cfa26` (later heads have their own tables [above](#merged-with-devel-d0b45490d)).

| Test | Transport | Result | `node-dial-silent` | Degraded |
|---|---|---|---|---|
| `test_k114_false_cut.py`, 7 kinds | TCP, RDMA | 14 of 14 pass, each call 6.06 s, effect once | 0 | n/a |
| `healthy_load.py`, 16 writers, 400 ms pulse (29 pulses a run) | TCP, RDMA | 12 of 12, 0 errors, 349 to 370 ops/s | 0 | 0 |
| `leader_moves.py`, 400 ms pulse, 10 moves | TCP, RDMA | 6 of 6, 0 errors, 267 to 286 ops/s | 0 | 0 |
| `test_k106_halt_fsync_live.py` | TCP, RDMA | 10 of 10, 0 errors in 31,000 to 40,000 calls a run, longest 6.07 to 7.31 s | 1 line in 1 run (a member really stopped) | n/a |
| `test_k34_stop_put.py`, `test_k35_fsync_degraded.py` | TCP, RDMA | pass | n/a | as the tests require |
| `test_k35_placement.py` | unit | pass | n/a | n/a |
| `test_k106_inflight_live.py` commit, report, reportrewrite (2 verdicts) | TCP, RDMA | 6 of 6, 6.04 to 6.13 s | 0 | n/a |
| `test_k114_read_sites_live.py` getchunks, query, mkdir | TCP, RDMA | 6 of 6, 6.06 to 6.12 s | 0 | n/a |

The Degraded column read the PUT message only. The load runs labelled `healthy4` in the runner also used 16 writers (the script's default), so there are 6 runs per
transport at 16 writers and none at 4.

### One stop just under and just over 5 s, under load

The degraded columns here read only the PUT message: **lower bounds**. The
[rebuild runs](#a-55-s-stall-rebuild-without-a-client-call) count the stripes.

[`healthy_load.py`](../../../scripts/evidence/task-gg/healthy_load.py), 16 writers, TCP, three members, the leader
stopped once for the given time; 3 runs per cell and tree (branch `d639cfa26`, devel `af2ca471a`). "Second mount" also mounts a second client as the stop
begins. No call failed in any run.

| Stop | Second mount | Marks, branch | Mark lines, devel (a four-dial mark prints none) | Degraded stripes, branch / devel | Longest call |
|---|---|---|---|---|---|
| 4.5 s | no | none | none | 0 / 0 | not recorded |
| 5.5 s | no | none | none | 0 / 0 | not recorded |
| 4.5 s | yes | none | none | 0 / 0 | 4.64 to 4.65 s |
| 5.5 s | yes | `node-dial-silent` in 1 of 3 | none | 1, 0, 0 / 0 | 5.59 to 5.68 s |
| 8 s | yes | `node-waiter-cut` 3 of 3, also `node-dial-silent` in 1 | `node-waiter-cut` 3 of 3 | 2481, 2195, 1204 / 1876, 2583, 1325 | 6.12 to 7.53 s |

- The rows without a second mount do not record the longest call, so those runs do not show by themselves that the stop
  was felt; the rows below them do.
- No PUT degraded line appeared after the `SIGCONT` in any run: the mark cleared within about 1 s (the log is capped at 100
  such lines a second; there is no line for a cleared mark).
- The second mount came up only after the `SIGCONT` in all 18 of its runs, both trees, and never marked: a new mount's
  chain of waits (row F of the [halted-member facts page](k106-k202-k205-halted-member-calls-20261130.md)), unchanged
  here. So these runs do not exercise a second mount's own dial inside the stop.

### Forced runs of the reproduction

Drivers of [`scripts/evidence/halted-member/`](../../../scripts/evidence/halted-member/), six members,
summarised by [`forced_summary.py`](../../../scripts/evidence/k106/forced_summary.py). Branch `d639cfa26`; "before" is devel
`d60ecf587`. All 62 runs exit 0; no wrong
byte, name or errno. The pass criterion is that no call pays a second 5 s for the same stopped member.

| Group (runs per transport) | Second call starts | Parts per transport | At 4.5 s or more | Longest, TCP / RDMA |
|---|---|---|---|---|
| every call of the harness started together (5) | +20 s | 70 | 0 | 0.037 / 0.032 s |
| `write_fsync` alone (5) | +20 s | 10 | 0 | 0.017 / 0.034 s |
| `write_fsync` alone (2) | +40 s | 4 | 0 | 0.020 / 0.039 s |
| `write_fsync` alone (2) | +45 s | 4 | 0 | 0.015 / 0.033 s |
| `write_fsync` alone (2) | +50 s | 4 | 0 | 0.016 / 0.048 s |
| `write_fsync` alone (3) | +60 s | 6 | 0 | 0.015 / 0.032 s |

The same harness cell, every call started together, before (devel `d60ecf587`) and after, 10 runs each: the second
`fsync()` at 4.5 s or more went from 4 of 10 to 0 of 10; every other call is where it was (the first `fsync()` and
`write()` of an append at about 7.0 s, a cold `read()` at 5.0 s, all second calls under 0.04 s).

The first pass (calls started 1 s after the stop, on connections the mounts already held) still takes up to 7.06 s:
that is the waiter's verdict, which this change does not alter.

Open after abort (12 runs per transport): the second mount's `open()` took 0.001 to 0.002 s in 13 runs and 5.002 to
5.007 s in 11 (5 s in 6 of 12 TCP runs and 5 of 12 RDMA runs). In every run the second mount logged at most one unanswered hello and had at
most one call of 4.5 s or more: either the `open()` is the call that finds the member silent, or an earlier dial had
already marked it. One TCP run never dialled the stopped member from that mount.

### Thirteen mounts, one member stopped for ten minutes

[`mounts13.py`](../../../scripts/evidence/k106/mounts13.py): three members, 13 mounts, TCP, the member that leads both
metadata groups stopped for 600 s; every mount runs one round a second (create, 4 KiB `write()`, `fsync()`, `close()`,
`stat()`, then `open()` and `read()` of another mount's file). Connection attempts are counted from `ss` samples of the
sockets towards the stopped member's port (5 a second).

| | Branch `d639cfa26` | Devel `af2ca471a` |
|---|---|---|
| Member's listen backlog (512) full after | 161 s | 162 s |
| `efs-fuse` connects to it, all 13 mounts, before full | 2.5 to 2.6 /s | 2.5 to 2.6 /s |
| the same, after full | **6.46 /s** | 5.34 /s |
| the two other members' connects to it, before / after full | 0.55 / 1.05 /s | 0.55 to 0.58 / 0.85 /s |
| First call of each mount after the stop | 13 calls, 6.06 s | 13 calls, 6.06 s |
| Calls of 1.9 s or more from +60 s until the backlog is full | 0 of 9,191 | 0 of 9,282 |
| Calls of 1.9 s or more after the backlog is full | **0 of 39,585**, longest 0.041 s | **300 of 33,242**: `fsync()` 203, `read()` 97; 2 or 4 s; first at +192 s |
| Calls of 4.9 s or more after the first | 0 | 0 |
| Errors | 0 | 0 |

So no call pays 5 s or 2 s after the backlog is full. A connect to the member then fails after the 2 s connect bound,
not 5 s; each mount has one such connect running at a time, which is the 13 x 0.5 = 6.5 per second measured. Each mount
logged one `node-waiter-cut` and no `node-dial-silent`: the waiter found the member first. Devel's first 2 s call
comes 30 s, one mark's lifetime, after the queue filled: read from that timing and the code, its probe's timed-out
connect says nothing there, the mark runs out and callers dial in line (the backlog rule removes this).

## Not run, limits

- Whether devel marks a member at a 5.5 s stall (after four failed dials): it logs no line for that mark.
- The rebuild runs are TCP, one host, three members, with the writers stopped at the `SIGCONT`; a rebuild under
  continuing load was not timed. The 4.5 s stall was not re-measured with the corrected count.
- No `make test-all` or `test-long` as a whole, and no gate.
- `test_declaration_gate`: its TCP frame path passed inside the namespace; its RDMA part did not run (no RDMA device
  there, and outside it the test opens a loopback listener on a kernel-chosen port, outside this host's allotment).
- One host, loopback, one RDMA device. No two-host network run. The 13-mount measurement and the stop runs are TCP
  only; `test_k106_halt_fsync_live.py` and the other tests that pin TCP ran RDMA through `live_over.py`.
- The load runs are at 16 writers only (the runner's `healthy4` label also ran 16).
- Before devel `af2ca471a` was merged, a first `make test` and sanitizer pass ran on this host without
  `EFS_EVIDENCE_PORTS`, so daemons its tests started may have listened outside ports 20000 to 20099. The runs above on
  `d639cfa26` set it, or ran in the namespace.
- The 5 mutants of `scripts/evidence/k205b` were run on the pre-merge tree only (devel's two later waves do not touch
  `node_cache.c`).
- A member that is slow rather than stopped, for longer than 5 s, was only forced with `SIGSTOP`.
- Raw logs: `fcstor013:~/efs-artifacts/k106-hello-20261130/branch-d639cfa26-runs.tar.gz`, SHA-256
  `3fb52eea044515a4aa57ba6a3e8fab1577a7aa1e4a0217a2c9f58814663566d3`; `final-d1b57d6af-runs.tar.gz`,
  `52555e01fff2b6b10357245fa2270549d7b0d0243ccaedf310dd3a9adb7ddade`; `merged-e10feb40e-units.tar.gz`,
  `7c001ebca8596030447ae72e2f96016c84f84d783ab87dc186a2968d503aa05a` (before-runs on `d60ecf587` beside them,
  `SHA256SUMS`).

- Raw logs of the runs on the merged head: `merged-d0b45490d-runs.tar.gz` in the same directory, SHA-256
  `36a46117a0a4563f5df91cac9396aea2c0f209b3d5316f02552026ee4a77cf84`. A passing live run keeps its driver output only;
  daemon and mount logs are there for the 6 runs of the first rebuild set that were kept.

- Raw logs of the runs on `bba544b82`: `merged-8e31fc39d-runs.tar.gz`, SHA-256
  `aeaab3d0b141d8b5c191da59864a77f5027d21f173fc78e0f34b2e398c673763`.

## Proposed K106 text

> State VERIFY, blocks alpha yes. Wait (b): a connection hello that stays unanswered for its whole 5 s local bound now
> marks the member for every thread of the mount at once; the probe holds the mark while the member stays silent,
> including when its listen backlog is full. No later call pays a second 5 s (62 forced runs). With 13 mounts and a
> full backlog, 300 of 33,242 calls on devel took 2 or 4 s; 0 of 39,585 with the change
> ([page](../2026-11/k106-silent-hello-20261130.md)). Unchanged: the first call after the stop takes 6 to 7 s; a new
> mount made during a stop waits through it. Cost: a member that stalls more than 5 s while a connection to it is being
> made is marked on that one hello; at 5.5 s both trees leave a few stripes degraded, rebuilt within about 2 s. Owed: the candidate run; remove the per-PUT mark after the K171 cap removal lands.
