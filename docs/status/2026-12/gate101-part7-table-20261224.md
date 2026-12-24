# 1.0.1 gate part 7: commands, floors, hosts

Dec 24, 2026. **A proposal for fable and the tech lead; `p7.sh` is not changed yet and nothing was run.** Read on devel
`bd67aee4f6`. Second form, with their orders folded in. Every trial names its devel commit; a part changed after its
trial is tried again. The wording for the notes is [beside this page](gate101-notes-wording-20261224.md). This table becomes `scripts/evidence/gate101/part7-rows.tsv`; `p7.sh` will run exactly what a line says. Each floor will be written there as a pattern and a minimum count.

fable accepted the table and ruled its four open points; the rulings are in the lines below.

**Every line is judged by its pattern only, never by the exit code:** some cells exit 0 without FUSE or with wrong reads.
The same words stand at the top of `part7-rows.tsv`.

A line passes only when the cell's own count reaches the floor **and** nothing failed. The count of reach lines is exact
(more than the row asks is failed: a step ran again); a row whose state only some of its runs reach writes it as "lo-hi"
(`k518-frozen`, 3-5).
`k503-memory` asks 2+2: two peak lines from the head tree and two from 1.0, which `compare.sh` marks `head` and `base`. Exit 0 alone does not pass. A line
whose count is below the floor is NOTRUN with its reason, and part 7 does not pass while one stands. A cell that cannot
reach its state within the floor on these hosts is decided row by row, as it comes up; the notes then say "small test".

## The script (the tech lead's rulings, Dec 24)

`scripts/evidence/gate101/p7.sh LETTER COMMIT`, lines in `scripts/evidence/gate101/part7-rows.tsv`, verdicts by
`scripts/evidence/gate101/p7_judge.py` on each line's output, speed lines by
`scripts/evidence/gate101/p7_ab.py`. Where this section and the lines below differ, this section and the `.tsv` count.

- **K503 rate and compaction:** five alternating rounds. Pass: the head's median rate is at least 0.95 of 1.0's, and its
  median compaction and export times at most 1.1 (fable's figures, confirmed by the tech lead). Per-round counts are
  printed; worse in all five rounds is reported to fable and the tech lead even when the line passes. The create rate is
  bounded by something both trees share, so a pass says nothing about the cost below that bound.
- **K465 load pairs:** function decides (12 mounts, 96 of 96 files, no failed call, no member marked down); `open()` p99 of
  both trees is printed and read, with no bound. The K465 row on a measured p99 cost: "Accepted by the coordinator and
  stated, cause not examined."
- **K488 (final, the tech lead's):** nine runs; 0 failed operations, and each run's longest `stat()` at most 10 s (the red
  was 14.4 and 14.9 s; one change of leader is about 6 s). The comparison beside 1.0 is dropped.
- **K520:** `stuck.py wait` three times, and `waiters.py --rounds 3` (42 rows; 15 and 16 waiters all granted).
- **K501 (tech lead and fable):** the row passes by its units, `test_k501_after_answer.py` and
  `test_k497_superseded_stale.py`. The mounted cell stays as a second line: wrong bytes, a failed `pwrite()` or a failed
  unmount fail the part; "state not reached" is printed as its own COUNT and is
  never a pass. The notes say "small test; the mounted test did not reach the state in 20 tries".
  `k501-mounted` stays **NOTRUN by name**: its state is never reached (below). The line is the two
  `pwrite()` form (10 tries): it checks that two mounts writing one part while a REPORT is held keep both bytes, read on
  a third mount. It cannot reach K501's own state: a mount runs one shared `write()` of a file at a time (`write.c`,
  `efs_delegation_write_begin`), so A's second `pwrite()` waits for the held first one.
  **`--alone` left the line** (Dec 24): it cannot tell a build with K501's repair from one without. As committed it
  stopped in its set-up (no background REPORT: under the dirty limit a chunk written in part is not uploaded,
  `src/client/write.c:13385`). Reworked (`f6e2b8765f` on `claude/k501-alone`, not landed: A under a 1 MiB
  `EFS_DCACHE_BYTES`, the second write from a thread) it held X's REPORT in 10 of 10 tries on devel and 10 of 10 on
  `55839f9492`, before the repair (the reworked test file copied into that tree), with 0 wrong bytes on both. In all 20
  neither B's `pwrite()` nor A's second one had returned while the hold was on, so the cell's own reach marker was never
  set: not reached, not a pass. Run on fcstor005, shared with another session:
  `make EFS_FAULTS=1 fault-gate-bins`, then `python3 tests/test_k501_mounted.py --tries 10 --alone`
  (`~/orcd/scratch/efs/k501alone/k501a-045844`). By source: every `write()` takes the file's publication slot before it
  stages bytes (`write_accept_begin()`, `src/client/write.c:1589`, on `55839f9492` too), and a REPORT in flight holds it
  (`pub_enter_locked()`, `:1470`), so Y waits for that slot. A background REPORT whose send gets no answer gives the slot
  up to a waiting caller (`report_yields()`, `:1455`); a hold that outlasts the send while Y still waits is untried (the
  first try of each build, with Y on the main thread, ended in `EIO` after 30 s). B's wait is not read from source.
  Devel's test keeps the earlier `--alone`.
- **K473:** three rounds of each role, judged by the script's `VERDICT` line.
- **Left to part 1:** K491, K494, K498, K502, K511, K514 and K474 (`test_k474_base_lost.py` is in `test-long`, mounted
  on node9901).
- **K473** (landed Dec 24): two lines in `p7d`, `killed_member.py LOAD nopause` and `LOAD leader`, three rounds each; pass is
  three `VERDICT ... PASS` lines. Neither has run here.
- **K531** has a row with no line: `check_rows.py` stops a release on it until it lands or is ruled out.
- **K489** has no row: it is OPEN, settled for 1.2, and does not land in 1.0.1.
- **K508:** `p7.sh e` runs `p7e.sh` from the Mac: it holds efs4 at the tracker, builds the commit there and runs both forms in a screen.

Commit ids in `BINARY` and `BUILD` lines printed before `1a5f76cee3` prove nothing (found by `grep`; the build path holds the commit); the hook string (`faults=`) in them stands.

## Trial, Dec 24 (not the gate)

`p7c` on fcstor004 and `p7d` on fcstor006, at `005a7eba69` (devel `83c15128f0` under it), then the changed lines at
`d94ab49123` (devel `9b61dff643`). Plain or fault builds as the `.tsv` says, TCP, private clusters.

| Line | Result |
|---|---|
| k488 | passed, 9 of 9 runs; longest `stat()` per run 0.02 to 0.06 s in seven, 5.58 and 5.57 s in two (bound 6 s) |
| k501 | **NOTRUN.** Two-pwrite arm: A's second `pwrite()` did not return while the first was held (10 of 10), so the state is not reached; 0 tries wrong. `--alone`: "no background REPORT of X was held". By the rule the notes say "small test" |
| k485-k482 | passed at `d94ab49123` (18 of 18); the first try passed the script's directory for `serve_cond.py` |
| k497-seed, k497-mkdir, k387, k398 | passed |
| k484 | **1 of 2 runs failed**: case `hold`, the mount failed without naming the member ("node 3") in its connection-limit line; it printed "node-full: node=3" and "Could not establish the mount session (network error)". Passed 6 of 6 at `d94ab49123`. Not explained |
| k475, k470, k520, k249 | passed |
| k252 | passed at `d94ab49123` (8 of 8); the first try lacked `tests/faults/fullwait-client` |

Not tried: `p7a` and `p7b` (fcstor005 and fstor007 refused a hold both times) and `p7e` (VM off). Run directories stay
under `~/orcd/scratch/efs/gate101/` and `/data1/10/gp7*` on the two hosts.

### Second trial: `p7c` whole at `cf44d95ff4` (devel `2a2392af0e` under it)

fcstor004. k488 passed (longest `stat()` 5.58, 5.60, 5.59 and 5.58 s in four runs, under 0.04 s in five); k501 NOTRUN, the
same way; k485-k482, k497-seed, k497-mkdir, k387 and k398 passed. **k484 failed again, so 2 of 3 runs**: case `hold`, the
mount exits 1 after 3.98 s with "Could not establish the mount session (network error)", the exit before the message that
names the node. Kept: `~/orcd/scratch/efs/gate101/cf44d95ff4fc/p7c/020314/k484.out`.

K520's red before its fix: `stuck.py wait` on `bd6d72a395` gives `"unlock": "done 11"` with the lock still held, so the
line's floor bites (`~/orcd/scratch/efs/gate101/k520-red-bd6d-fc04/out` on fcstor004).

Not run at the final head: `p7d` (fcstor006 refused a hold), and `p7a`, `p7b`, `p7e` not at all. A K520 run was started on
fcstor006 without a hold by mistake and stopped within a minute, while it was still building; its directories remain
(`~/orcd/scratch/efs/gate101/k520-red-bd6d`, `/data1/10/k520red-bd6d`).

### Later the same day (trials, not the gate)

| lines | commit, host | result |
|---|---|---|
| `p7d`: k475, k470, k520-waiters, k520, k473-nopause, k473-killed | `fa7ce4c725f4`, fcstor005 | passed |
| `p7d`: k249, k252 | `80b149106f40`, fcstor005 | passed (the run at `fa7ce4c725f4` failed to build the fault tree; `p7.sh` fixed) |
| `p7c`: k501-units, k501-mounted | `80b149106f40`, fcstor004 | units passed; mounted: state not reached, 0 wrong of 10, no failed unmount |
| `p7e`: k508 | `e9b534ad96e7`, efs4 | NOTRUN: the runner gave the cell a relative build path, no try ran |
| `p7e`: k508 | `0fe118dcaa7e`, efs4 | NOTRUN: stop form reached 0 of 10, delete form 2 of 10; 0 wrong of 20 |
| `p7e`: k508, blocks of 10 | `cdf95a5c45a1` (now `df5460f8a5`, the same change), efs4 | passed: stop form 10 tries, 3 reached; delete form 10 tries, 4 reached; 0 wrong |

`p7a` and `p7b` have not run: they need a host held alone and none was free.

## Must land first

The three files are on devel (`dbeb246cf7`, merged by `2856d48097`); `k473_load.c` is blob `08ccbe9574`.

Nothing is left to land.


K387's `gate.sh` and K484's test are already on devel, and since `b2532dce33` so is the k33_growth repair that K498
needs in part 1.

## Lines

Trees, as each script's header asks: **plain** = `make -j16 all efsd efs-fuse efs-mgmt tests/faults/efsd` (the product
client; the fault server is what most harnesses start); **fault** = the same with `EFS_FAULTS=1` (client hooks; only
K501, K500, K249, K252); **copy** = a copy of a tree that the line may change. `{D}` is the line's own store directory on
the data volume. Every command runs from its tree's root with `EFS_STORE_ROOT={D} TMPDIR={D}/t`, and on a fcstor host
`EFS_MOUNT_ROOT` set to the run's mount root. Minutes leave out the builds (about 2.5 min a tree).

The freeze page's host plan runs parts 7 and 9 after the first parts are done, so the hosts below are free by then.

### p7a: fcstor005, alone on the host (it measures time), about 35 min

| Row | Command | Floor, and what passes | min |
|---|---|---|---|
| K503 rate | `python3 scripts/evidence/k454/create_rate.py TREE 10000`, trees of the head and of 1.0, built with `make all tests/faults/efsd`, (`d6c2a095ec2a`), five alternating rounds. **No script alternates the trees or compares the medians: that wrapper is to be written** | 10 RATE lines for each layout. Pass: head's median at least 0.95 of 1.0's, spreads printed. K503's page found the rate bounded by something both trees share, so a pass shows no loss of rate and nothing about a create's cost below that bound | 25 |
| K503 memory | `sh scripts/evidence/k503/compare.sh FIXDIR BASEDIR` (BASE `abca27290`, as measured; it builds both trees) | `SAME-BYTES` and the `k503` lines of both. It shows export memory and equal output, not rate or time | 3 |
| K503 compaction | `sh scripts/evidence/k503/merge_time.sh FIXDIR BASEDIR {D}/w` (FIX head, BASE 1.0) | 5 rounds, 2 shapes, both trees: 20 TIME lines. Pass: head's median times at most 1.1 of 1.0's, spreads printed. The memory line is the one K503 is about | 5 |

### p7b: an fcstor host alone (default fcstor006)

| Row | Command | Floor, and what passes | min |
|---|---|---|---|
| K465+K518 | `python3 scripts/evidence/k518/test_k518_frozen_cell.py` with `K106_THREADS=20`, five runs, plain tree, each followed by `scripts/evidence/k518/window_reach.py` on its call log | at least one counted call (below) that succeeded and no counted call that failed, in at least 3 runs. Pass also: no strict failure, longest call at most 26.0 s | 4 |
| K500 | `python3 scripts/evidence/k500/forced_print.py .` then fault build and `python3 scripts/evidence/k500/forced.py`, copy; twice | 2 of 2 print "REPORT sent from the held flush; … still held=True". Pass: all B bytes "present" after the REPORT and at the end, `A fsync errno=[0]`, no "LOST" | 5 |

### p7f: node9900, node9901 or fstor007 alone (RDMA and /data1)

`p7.sh f COMMIT [HOST]`; node9901 also has `mlx5_0`.
Transport: each run prints `TRANSPORT <run> logs=N rdma=M other=K` from the `transport` line every member and mount log
starts with; a log without `transport rdma: rdma on mlx5_0`, or any other `transport` line, prints `TRANSPORT-BAD` and
the line is red (the `run= transport=` line prints only the setting). No log at all is `TRANSPORT-BAD` too.
All members and mounts of this line run on one host. The log line says which transport a program chose, not that bytes
went over the adapter.
So each run also prints `RDMA-COUNTER <run> port_rcv_bytes=N seconds=S written=W idle_bytes=I results=yes|no quiet=yes|no`:
`mlx5_0`'s `port_rcv_data` (times 4) over the run and then over an idle time of the same length. N under three times the bytes the
run's writers wrote (301,989,888), or an unreadable counter, prints `RDMA-BAD`: red. I a tenth of N or more prints
`quiet=no` and `NOTRUN` with that reason: somebody else is on the port. The floor is ten runs with results and quiet. It
is the only counter that moves for RDMA within one host (`port_xmit_data` stays 0; measured by `local_bac30908`), and it
counts the whole port, hence the host alone. Both checks have a unit: `scripts/evidence/gate101/test_pair_load_checks.sh`.
The idle samples add as long again to the line (about 28 minutes).

| Row | Command | Floor, and what passes | min |
|---|---|---|---|
| K465 load pairs | `bash scripts/evidence/k465/pair_load.sh HEAD BASE 5` (BASE = 1.0) | 5 of 5 pairs with 12 mounts and 96 of 96 files read back. Pass: no failed call, no member down, 96 of 96; all ten `open()` p99 printed | 14 |

### p7c: fcstor004, about 30 min

| Row | Command | Floor, and what passes | min |
|---|---|---|---|
| K488 | `K106_META=1 K106_QUOTA=16G python3 tests/test_k106_halt_fsync_live.py`, plain | nine runs (fable: the red came 1 of 9): 9 of 9 "K106 halt fsync: N ops" lines with N > 0. Pass: 0 errors in all | 7 |
| K501 | units `python3 tests/test_k501_after_answer.py` and `python3 tests/test_k497_superseded_stale.py`, plain; then `python3 tests/test_k501_mounted.py --tries 10`, fault | Row: both units print their PASS line. Mounted line: wrong bytes, a failed `pwrite()` or unmount, or a hang fail the part; "state not reached" is counted, not a pass | 3 |
| K485, K482 | `gcc -O2 -pthread -o {D}/k473_load scripts/evidence/k473/k473_load.c && python3 scripts/evidence/k485/mounted_loops.py . gate {D}/k473_load scripts/evidence/k485`, plain | 4 own-cut, 6 two-mount and 18 "of 200 reads" lines, 4 `k473_load` lines, `LOOPS_DONE`. Pass: every PASS, "0 of 200 reads wrong" 18 times, `serve_cond rc=0`, loader `"zeros":0` in all three classes with `reads` above 0 (the script exits 0 with wrong reads) | 5 |
| K497 seed | `python3 -u scripts/evidence/k497/seed_cell.py`, plain | both ARM seed lines and 16 "file n step: ok" lines in them. Pass: "K497 seed cell PASS" | 4 |
| K497 mkdir | `python3 -u scripts/evidence/k497/mkdir_cell.py`, plain | 6 "mkdir n: ok" lines. Pass: "K497 mkdir cell PASS" | 3 |
| K387 | group K387C's command: `make -j16 all tests/faults/efsd && sh scripts/evidence/k387/gate.sh {D}/k387`, copy (it rebuilds in place) | "reached, twelve: N" with N > 0 and "reached, restart: n of 12" with n > 0. Pass: "K387 gate: PASS" | 6 |
| K484 | `python3 tests/test_k484_mount_full.py`, plain | 9 case lines since the K484 repair (devel c2c8de6c2598; 6 before). Pass: "0 of 9 cases failed" (without FUSE it exits 0) | 2 |
| K398 | group K398C: `python3 tests/test_k398_reformat.py`, plain | the line "K398: a re-formatted cluster shows nothing to a mount left up" is reached. Pass: "VERDICT K398C PASS" (NOTRUN exits 3) | 2 |

### p7d: fcstor006, about 30 min

| Row | Command | Floor, and what passes | min |
|---|---|---|---|
| K475 | `python3 tests/live/k475_silent_live.py`, plain (idle arm 600 s) | 12 arms printed. Pass: "K475 live: 12/12 arms passed" | 15 |
| K470 | `python3 scripts/evidence/k470/busy_patch.py`, then `make -j16 all tests/faults/efsd` and `python3 scripts/evidence/k470/mounted_busy.py`, copy | the two `open()` calls under BUSY answer and "lines: 1 plain, 1 create". Pass: "K470 mounted: PASS" | 3 |
| K520 | `python3 -u scripts/evidence/k520/stuck.py wait`, three runs, plain. `waiters.py` runs beside it, but cannot show the unlock: its holder is on mount `h`; the red was a holder on `w` with 16 waiting on `w`, which `stuck.py` does | 3 of 3 print an `unlock` line with 16 waiters up. Pass: `"unlock": "done 0"` three times and a waiter takes the lock. In the trial it is shown red once on the tree before K520 (`bd6d72a395`), so the floor is known to bite (fable) | 3 |
| K249 | `python3 tests/test_k249_close_slot_put.py`, fault | each of close and fsync: at least 2 of 3 iterations reached. Pass: "slot flush: PASS" | 2 |
| K252 | `python3 tests/test_k252_mounted.py`, fault | 8 case lines. Pass: "K252 mounted: PASS" | 3 |

### K508: efs4, its own line (p7e), from the Mac. Needs the VM efs4

`scripts/evidence/gate101/p7e.sh COMMIT` (also `p7.sh e`). efs4 not free or not up is a refused hold: nothing starts.
`p7e.sh` has no dry path (`GATE_DRY` is not read), and it does not go through `gate_main`.
The `k508` line of `part7-rows.tsv` runs `scripts/evidence/gate101/k508_blocks.py`: each form (`K508_ROOM=stop`, then `delete`) in blocks of 10
tries until its state was reached at least once, at most 60 tries a form. A wrong file fails at once; a form at the cap is
NOTRUN and goes to the tech lead. Tries, reached and wrong are printed per form. 4 GiB must be free on `/data1` and on
`/data2` before each block (the cell then fills the small disk under one member, by design). A block takes about 96 s
(measured, two blocks), so about 4 min when both forms reach at once and about 20 min at the cap, build included.

### K518's floor (tech lead and fable)

The first floor asked for the log line `opid-admission: BUSY`, which is printed only when `opid_begin()` gives up: it
asked for the defect. A wait of more than 1 s is no evidence either, since a frozen leader's election takes that long.
The floor is now a count from the cell's call log (`scripts/evidence/k518/window_reach.py`): a call that needs an
operation number while the mount is already 16 ahead of its oldest unanswered call, which stays unanswered for more
than 1 s more. Numbered kinds, one each: `create`, `truncate`, `utimensat`, `setxattr`, `chmod`, `chown`, `F_SETLK`,
`F_UNLCK`. A call that takes more than one is counted once, so the count can only be low.

Proof, on the logs kept from the 30 alternating rounds of the K518 gate (`fcstor006`, 20 threads, `~/orcd/scratch/efs/k518/logs`
and `/data1/11/k518/work`), the script's count on each round's `ops.jsonl`:

| build | rounds with failed calls | of them counted as reached |
|---|---|---|
| `d0c5778da3`, without the fix | 19 of 30 | 19 |
| `9ca1fc27a8`, with the fix | 0 of 30 | call logs not kept |
| `fbf431ec95`, the row as written, trial on `fcstor006` | 0 of 5 | 5 of 5: 8, 6, 15, 10 and 25 counted calls, none failed |

In 17 of the 19 a counted call is itself among the failed; in rounds 11 and 17 (one failed call each) it is not. Without
the two lock kinds 17 of 19 rounds are counted: rounds 11 and 17 are missed.

### Trials of the 1.0 lines (Dec 24, `fcstor006` held alone; trials, not the gate)

The 1.0 tree sent as a commit without parents builds; its tree is that of `v1.0.0-alpha` and its three binaries pass the
hook check. `k503-compact` passed 4 of 4 (`c7333666cd`). `k503-rate` needs about 23 minutes (below),
so its limit went from 20 to 30; then passed (`fbf431ec95`): create rate 1.006 of 1.0 in both layouts.
`k465-pairs` has not run: it needs `fstor007`, `node9900` or `node9901` held alone.

The row on today's build (`d62e0822e3`, `fcstor006` held alone, 20 threads, trial; `ops.jsonl` of the five runs kept in
`/data1/10/gp7b-d62e08-054903/k518-frozen/`): `LINE k518-frozen passed: reached 5 of 3, passed 5 of 3`.

| run | counted | ok | failed |
|---|---|---|---|
| 1 | 11 | 11 | 0 |
| 2 | 19 | 19 | 0 |
| 3 | 11 | 11 | 0 |
| 4 | 29 | 29 | 0 |
| 5 | 4 | 4 | 0 |

Fewer than 3 runs that reach it is NOTRUN, never a pass; a failed counted call, a strict failure or a traceback is red.
Rounds 11 and 17 of the old build, where no counted call failed, both print `strict failure` (`F_SETLK` errno 11;
`chmod()` errno 16) and a traceback, so the line is red on them by that rule.

### `k503-rate`: the time limit (20 minutes, now 30)

The 20 minutes was a guess made before the line had ever run. The finished line took about 23 minutes (05:59 to 06:22,
`d62e0822e3`, `fcstor006`): 20 measurements of about 70 s each, of which the creates (`seconds=`, 10,000 files) are
62.4 to 64.7 s, 1270.5 s in all, and cluster start, mount and stop the remaining 6 s or so. So the creates are the
greater part: 154 to 160 `creat()` a second, the same on 1.0 in every round:

| round | 1.0 plain | head plain | 1.0 hashed | head hashed |
|---|---|---|---|---|
| 1 | 155 | 156 | 159 | 159 |
| 2 | 156 | 156 | 159 | 160 |
| 3 | 155 | 156 | 159 | 160 |
| 4 | 154 | 157 | 159 | 160 |
| 5 | 155 | 156 | 159 | 160 |

`LINE k503-rate passed: reached 2 of 2, passed 2 of 2` (ratio of medians 1.006 in both layouts).

### The `p7c` lines at devel `05914b7589` (`fcstor004`, shared, trial)

`k488` 9 of 9, `k485-k482` 18 of 18, `k398` 1 of 1 and `k484` passed (run `05914b758928/p7c/063013`). The `k484` pass says
nothing about its defect: the repair is not on devel, and its red comes and goes (case "hold", red in two of three earlier
trials). After K484 lands, the row runs three times in the trial, all green.

### `p7f`: the check proven, and the trial (`node9900` held alone, `9a18a35566`)

All members and mounts on one host. Logs under `~/orcd/scratch/efs/gate101/9a18a35566f8/p7f/` on ORCD.

- **The row turns red over TCP** (`tcpproof/pair.log`, one pair with `PAIR_TRANSPORT=tcp`): `port_rcv_bytes` 16,183,324
  and 15,778,424, `TRANSPORT ... rdma=0` with 18 and 17 other lines, `TRANSPORT-BAD` and `RDMA-BAD` on both runs;
  `p7_judge.py` on that output: failed.
- **Trial** (`074016/`): `RESULT p7f ... passed TRIAL`, `LINE k465-pairs passed: reached 10 of 10, passed 5 of 5`. Every
  run `TRANSPORT logs=17 rdma=17 other=0` and `port_rcv_bytes` 435,813,160 to 450,172,796. p99 `open()` median 0.048 s
  (head), 0.068 s (1.0). `failed=0`, 96 of 96 read back, `marks_N=0 marks_D=0` in all ten.

**Red proof of the two checks as they are now** (`9d7a345220`, `node9900` held alone, one pair with
`PAIR_TRANSPORT=tcp`, log `~/orcd/scratch/efs/gate101/9d7a345220a2/p7f/tcpproof/pair.log`): `port_rcv_bytes` 15,593,448 and
15,505,764 against 100,663,296 written, idle 592,264 and 785,080 (`quiet=yes`), `RDMA-BAD` and `TRANSPORT-BAD` on both
runs, `p7_judge.py`: failed. The trial at `9a18a35566` above had the earlier floor and no idle sample: a rehearsal.

## Rows where units and cluster tests are enough (tech lead): no part 7 line

Part 1 runs each on the release head. Parts 2 and 3 run their whole lists, so every entry that reads a touched file runs.

| Row | Part 1 runs | Own entry in parts 2 and 3 |
|---|---|---|
| K491 | `test_k491_discard_gap.py`, `test_k403_discard_unit.py` | none |
| K494 | `test_k494_empty_roots.py` | none; no entry reads `member_store.c` or `storage_roots.c` |
| K498 | `test_k498_init_once.py`, `test_k498_unformed_inbox.py`, and `test-slow`'s k33_growth, seed_loss, interrupt, autoid | none |
| K502 | `test_node_waiter_cut.py` | `waiter_cut_*`, with `full_flush` |
| K511 | `test_k485_unreported_base.py`, `test_k38_stale_span_replay.py` | none |
| K514 | `test_k500_stuck_whole.py`, `test_k122_report_loop.py` | `test_k122_report_loop.py` |

## The "promised, run by no part" lines, one answer each

Three withdrawals are agreed by the tech lead and fable; K488's time is not withdrawn.

| Line | Answer |
|---|---|
| K108, K113 | part 6b (`test_k22_snapshot_import.py`) |
| K108's other owed items | withdrawn **from this gate** only (tech lead and fable). The row is VERIFIED from 1.0 and 1.0.1 changes nothing in it; the items (production-scale recheck, kill before the snapshot record, audit) stay owed for beta |
| K249, K252 with the fault build | p7d |
| K387, group K387C (a real command) | p7c |
| K398, group K398C (a real command) | p7c |
| K399, group K399C (**a placeholder that exits 1**) | withdrawn (tech lead and fable): it runs nothing; `test_follower_bound.py` in part 1 is the test. The K399 row's Owed line loses the group's name |
| K399, the mounted face | withdrawn from 1.0.1 (tech lead and fable): no hook cuts a member off from its followers; it stays owed on the row for 1.2 |
| K465 with K518 | p7b (K518), p7f (K465 load pairs) |
| K470 | p7d |
| K531 (not landed) | a line when it lands; none until then |
| K473 | p7d |
| K475, take-over | part 9, when its script lands after its trial |
| K475, live cell | p7d |
| K482, K485 | p7c |
| K484 | p7c |
| K488, the frozen-member cell | p7c |
| K488, time of one `stat()` | not withdrawn (fable): only the comparison beside 1.0 goes. p7c's K488 line bounds the longest `stat()` of each of nine runs at 10 s |
| K497, K501 | p7c |
| K500 | p7b |
| K503, rate, compaction, memory | p7a; snapshot test in parts 1 and 6b |
| K508 | p7e: `p7e.sh`, on efs4 |
| K520 | p7d |

Parts 8 and 8b (the stale `gate.sh`, the status lines, the old server's address) are with `local_a5dcbd9c`; part 9's
script with `local_78b6f7e6`; the upgrade over RDMA is the tech lead's question to Mike.

### Not in the table

- K473 has landed and has two lines. K531 and K527 wait on Mike. K489 went to 1.2 and its row is gone. `check_rows.py` stops on an OPEN line, so
  none of these has one.

## Changes outside part 7

`collect_results.py` groups `p7a` to `p7f` under p7 already, but it does not notice a letter that never ran: p7 would
read passed with only `p7a`. It needs `p7a` to `p7f` expected. `common.sh` needs no change for `p7a` to `p7d`. Both belong to
`local_36d91ad6`.

## Not checked

- No command was run. Minutes are from rows and pages, or guessed; the floors are from reading the scripts.
- That 1.0's tree runs `create_rate.py` and compiles `merge_time.c`. If not, the base is devel before K503, and the
  line says so.
