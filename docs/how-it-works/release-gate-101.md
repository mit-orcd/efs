# The 1.0.1 release gate: scripts and parts

The gate for alpha 1.0.1 is the freeze's "The gate" section
(`docs/status/2026-12/alpha-1.0.1-freeze-20261223.md`). Each part has one script under
`scripts/evidence/gate101/`. This page names them. It does not change the gate's rules.

## How a part runs

Every part takes one commit (`COMMIT`, optional `--small` for its smallest case) and is
run from the Mac:

- `scripts/evidence/gate101/common.sh` is the shared runner. It sends the source with
  `.claude/coord-scripts/send-src.sh`, takes a host with `checkout.sh` as its first link,
  writes a run script with a timestamped run directory, and starts it in one screen
  (`gate101-<part>-<runid>`).
- Output goes to `~/orcd/scratch/efs/gate101/<C12>/<part>/<runid>/` on the host. The
  run prints `BUILD` lines (see below) and ends with one `RESULT` line in `result.txt`:
  `RESULT <part> <C12> passed|failed|NOTRUN <reason>`.
- Exit codes: 0 passed, 3 NOTRUN (the reason is in `notrun.txt`), anything else failed.
  A NOTRUN never counts as a pass.
- Holds are released from the Mac after the result is read (the tracker's
  `/api/release`). The runner does not release.
- Stores are never the `m1` or `m2` stores. A bare data slot (`/data1/NN`) takes
  `GATE_SLOT`, and each run owns a run directory under it.

Each part's file header gives its host and its minutes. Minutes come from the freeze page
and are estimates; a part with no measured time says so and uses 0.

## Build id: one head on every host

Every binary a part runs (`efsd`, `efs-fuse`, `efs-mgmt`) must carry the commit's build id
(`EFS_GIT_ID`). The run prints a `BUILD` line per binary, and a binary without the id
prints `BUILD-MISMATCH` and fails the part.

The id is what `--version` reports: `EFS_GIT_DESCRIBE`, which the part sets to the commit at build time, as it does
`EFS_GIT_ID` (the id members compare at HELLO). So an edited tree would still report a clean commit (without the two
set, an export reports `unknown` and a checkout `-dirty`). Each part therefore compares every file the build reads with
`git ls-tree` of the commit after building (a `TREE` line; `gate_tree_check` in `gate_hooks.sh`) and stops on a
difference.

Commit ids in `BINARY` and `BUILD` lines printed before `1a5f76cee3` prove nothing: they were found by `grep`, and the
build path holds the commit. The hook string (`faults=`) in those lines stands.

`scripts/evidence/gate101/compare-builds.sh COMMIT PART HOST...` reads those lines from
every host of a gate and stops when any host differs. It is run from the Mac after the
parts finish.

## The parts

| Part | Script | What it runs | Host (ORCD) | Minutes |
|---|---|---|---|---|
| 1 | `scripts/evidence/gate101/p1.sh` | `make test-all`, group G | node9901 | 30 (estimate) |
| 1b | `scripts/evidence/gate101/p1b.sh` | G part 2: `scripts/run_fault_gate.py` (`docs/testing/test-plan.md` 248-252): a private fault tree and a plain one, the 54 fault-tree commands and the plain control `test_faults_env_ignored.py` (55 lines, each PASS, FAIL or NOTRUN; 1 on a red, 3 on a NOTRUN) | the mount host the tracker gives (activity cluster), TMPDIR on local disk | 30 min 39 s (1839 s; trial on node9900, commit a2d01b468198: 55 of 55 PASS, run_fault_gate.py rc 0) |
| 1c | `scripts/evidence/gate101/p1c.sh` | the plain commands node9901 cannot run: `test_k236_cross_mount.py` line, `test_readindex_pair.py`, `test_host_outbox.py`, `test_kv_key_prefix.py`, `test_raft_ack_window.py`, `test_stage_evict_lru.py`, `test_sanitizer_gate.py`, `test_k236_cross_mount.py --concurrent-shared-writes` (needs `ptrace_scope` 0), `test_k136_removed_parent.py` (three runs, one item), `test_efs_build.py` in a clone, `test_qualify_rdma_live.py`, `test_rdma_memcheck.py`, and over RDMA the nine rows part 1 runs under TCP (`test_declaration_gate`, `test_rdma_xprt`, `test_rdma_segmented` in seven modes): twenty-one items, passes only if all pass ("N of 21") | fstor007 | not yet measured |
| 2 | `scripts/evidence/gate101/p2.sh` | AddressSanitizer list (`tests/sanitizer_check.sh asan`) | fcstor004 | 10 (estimate) |
| 3 | `scripts/evidence/gate101/p3.sh` | ThreadSanitizer list (`tests/sanitizer_check.sh tsan`) | node9900 | 15 (estimate) |
| 4 | `scripts/evidence/gate101/p4.sh` | POSIX suites, three members, TCP (`qualify.py`, Q3T) | fcstor003 | 79 (estimate) |
| 5 | `scripts/evidence/gate101/p5.sh` | POSIX suites over RDMA (Q3R) | node9901 | 78 (estimate) |
| 6a | `scripts/evidence/gate101/p6a.sh` | SIT row `k22-leader-admission`, 3 repetitions | fcstor005 | about 2 (from the proof) |
| 6b | `scripts/evidence/gate101/p6b.sh` | SIT row `k22-snapshot-import-1gib` (four snapshots past a stopped member, with `EFS_RAFT_DBG`) | fcstor004 | 106 (measured on 73b3bbaf1ece, FAILED at teardown; see below) |
| 6c | `scripts/evidence/gate101/p6c.sh` | frozen member cell K106, 30 runs | fcstor003 | 18 (measured on 73b3bbaf1ece, passed) |
| 6d | `scripts/evidence/gate101/p6d.sh` | K109 stalled-member clean unmount, four forms | fcstor006 | 2 (measured on 73b3bbaf1ece, passed) |
| 6e | `scripts/evidence/gate101/p6e.sh` | killed member cell K111 (unchanged driver), 3 and 5 members: each arm runs until 60 rounds reach the state, at most 75 rounds; counted by `scripts/evidence/gate101/k111_arms.py` | fcstor004 | 5 per 60 rounds (measured on 73b3bbaf1ece before this rule: both verdicts PASS; the 5-member arm reached 56 of 60) |
| 7 | `scripts/evidence/gate101/p7.sh` | one cell per row of the 1.0.1 list | fcstor004 | see the table below |

Part 3 is judged per entry (`scripts/evidence/gate101/p3_judge.py`, rule of the freeze page, wave 1950): `tsan_tsd_destructor` with the toolchain NOTRUN is allowed and named in the RESULT line; any other failed, NOTRUN or missing entry fails the part. Part 2 allows nothing. Check: `scripts/evidence/gate101/test_p3_judge.py`.

The rows of part 7 are in `scripts/evidence/gate101/part7-rows.tsv` (one line per row: status, where, command, red before, minutes, reason).
| 8 | `scripts/evidence/gate101/p8.sh` | the C1b session's `compat101/gate.sh 8` run from the Mac; this wrapper writes its RESULT line | fcstor006 (its holds) | — |
| 8b | `scripts/evidence/gate101/p8b.sh` | the C1b session's `compat101/gate.sh 9`, 1.0's stores taken over; TCP; over RDMA only with Mike's word. Its RESULT line says p8b; its run directory is `p9`. Both wrappers run COMMIT's own `gate.sh` | fcstor008–010, fcstor006 | — |
| 9 | `scripts/evidence/gate101/p9.sh` with `scripts/evidence/k475/takeover.sh`; trial passed 9 of 9 on b2532dce338a | [K475](../status/k/K475.md)'s cell: a member whose drive hangs is named; distinct hosts, hardware RDMA, run directories of its own | four | — |

Part 8 and part 8b belong to the C1b session; part 9 is K475's cell (until Dec 24 the scripts called 8b "part 9"). The part 8 wrapper calls the commit's `compat101/gate.sh 8` from the Mac; part 8 passed on 73b3bbaf1ece (small form, fcstor006, `RESULT p8 73b3bbaf1ece passed`). Part 8b waits for its hosts, and for RDMA for the user's word. The wrappers' exit 0 means started: the verdict is the RESULT line in `result.txt`.

## Last whole trial of each part (Dec 24, against devel f6af3d6335)

A part is proven only by a whole trial (no `--small`) that passed with the script as it is now. "Same" compares the
trial's commit with devel for the part's script and for `src` and `include`. All trials are older than the last change of
`common.sh` (`bc984ebf4f`: every function is sent to the host). Part 7's lines have their own table.

| Part | Script's last commit | Last whole trial | Script | `src` | Proven |
|---|---|---|---|---|---|
| 1 | `7e681ac507` | `0effc12e35` passed: 1,244 passed, 1 known red (K388), 22 NOTRUN, all covered | same | same | yes |
| 1b | `9f4ead0934` | `a2d01b4681` passed | changed: hook and tree checks added | same | no: the new checks have not run |
| 1c | `8c6a4f812d` | `a0512862ad` passed, 21 of 21, with the new harness | same | same | yes |
| 2 | `346aad6111` | `781232bcd4` passed, 183 of 183 | changed: a judge for a red list added | same | list yes; the judge ran only on made-up logs |
| 3 | `346aad6111` | `ed97284255` passed, 175 and 1 NOTRUN by the committed list | changed: one argument of the judge | same | yes but for that argument |
| 4 | `6024ec6464` | none; `5a0d77ece3` was refused at the preflight, see below | changed | same | no |
| 5 | `6024ec6464` | none; `5a0d77ece3` was refused at the preflight, see below | changed | same | no |
| 6a | `03f523a532` | none; `--small` only (`73b3bbaf1e`) | changed | changed | no |
| 6b | `03f523a532` | `73b3bbaf1e` failed at the unmount | changed | changed | no |
| 6c | `03f523a532` | `54558163aa` passed, 30 of 30 | same | same | yes |
| 6d | `03f523a532` | `f6af3d6335` passed, four forms | same | same | yes |
| 6e | `03f523a532` | `2683b7280f` (K543's change) passed: 60 of 60 and 60 of 63 rounds reached, 0 failures | same | changed: K543 | on devel itself not yet |
| 7e | `9f4ead0934` | `13efbc2316` passed | same | same | yes |
| 8 | `3493db9c56` | `2360246108` passed, 11 of 11 | same | same | yes |
| 8b | `3493db9c56` | `9802662a07` passed over TCP | same | same | TCP yes |
| 9 | `5dfd8b8b58` | `b2532dce33` passed, 9 of 9 | changed | changed | no: older source |
| 10a | `73b9e656da` | `74e7813844` failed, 39 of 41; the two passed when run alone | changed | same | no: no whole pass |

The harness `tests/k33_daemons.py` belongs to every part's script. It changed with `0effc12e35` (a test cluster keeps its
ports from the pick on; `node_id()` waits for its line). Only the trials of 1 and 1c above ran with it; the final run is the first
for every part not repeated. A red at a cluster start, a port or a node id with the new harness: look there first.

### Parts 4 and 5

- `qualify.py` refuses every gate at its preflight without `tests/faults/efsd`; the scripts did not build it, and
  `--small` (the identity gate alone) never asks. Built since `347f49a2fb`. The suites run on the plain tree; only
  ao-readdir and soak start the fault server (by qualify's preflight line; no log says which step started which binary). One `BINARY` line each shows id and hooks.
- Never both on one host: each takes the matrix's fixed ports, from 18940 (members), 18900 (private clusters) and
  19820 (soak). Other sessions keep off these on their hosts.
- The soak step is the matrix's 15-minute rehearsal (`soak_hours` 0.25), not the 4-hour soak. It keeps its members and
  mounts under `--out`, so `--out` is on the host's own store (it was on NFS) and the evidence is copied back after.
- Part 5 fails unless every member and mount log it keeps shows `transport rdma: rdma on <dev>` and no other transport
  (`gate_rdma`, line `TRANSPORT`; test: `scripts/evidence/gate101/test_gate_rdma.sh`). node9901's device is `mlx5_0` (tracker). Three steps run on TCP and are allowed by name. That is a gap
  of their harnesses, not a property of what they test, and no other step may join them without a line here:
  - `k13-tickets`: `tests/live/k13_ticket_cluster.py` sets `EFS_TRANSPORT=tcp` for its own three members;
  - `fragment-integrity`: `tests/live/fragment_integrity.py` has no RDMA mode; RDMA reads go through the same checked GET in `e1-manifest`;
  - `d5-expiry`: `tests/posix/posix_expiry.py` sets `EFS_TRANSPORT=tcp` for its own four members.
- Part 5's members and mounts share one host. The HCA then counts their traffic in `port_rcv_data` only, so
  `k31-rdma-mount` says `port_xmit_data check NOTRUN` and measures a further 64 MiB, written with fsync on mount A and
  read on mount B: FAIL when `port_rcv_data` grows by less than half of it for either. Before each window the cell
  samples the port for 0.25 s, scales that to the transfer's time and is NOTRUN over a tenth of 64 MiB, so the form is
  valid only on a host held alone. The counter is port-wide: other traffic of ours or of others adds.
- Proof at `d20cf342dd90` on node9901, host alone: RDMA mounts 112 to 113 MB on write and 72 MB on read, 3 of 3 gate
  runs PASS; TCP mounts with RDMA members 7.3 to 7.5 MB and 1.2 MB, 3 of 3 FAIL (the transfer alone: the cell's mount
  check refuses such mounts first; log `~/orcd/scratch/efs/gate101/d20cf342dd90/g/082407/counter-proof.log`). The gate
  step takes 1.2 to 1.3 s; eight copies at once 1.75 s each (limit 5 s).
- The form of K31 with members on other hosts, which checks `port_xmit_data`, runs in no part of this gate.
- Part 7f samples the idle port after each run for as long as the run. Without the samples the whole part took 16 min
  (`9a18a35566`, `c75241020b1a`); they add at most the ten runs' own time again, so about 32 min at most against the
  row's 60. No whole run with the samples has been timed.
- `k269-getattr-reuse` puts a control socket under the run directory and `sun_path` holds 107 bytes: on node9901 part 5's
  run directory name may be 21 characters at most (it is 17, so 4 bytes of margin). `p5.sh` refuses a longer path.
- Part 5's `--small` run, before this check, did not show its transport.
- Each needs its host alone: beside any other `efsd` or `make` of this user the soak step is NOTRUN, and the part fails.
  So not fstor007 while the shared test cluster is on it.

## Part 6b: result on 73b3bbaf1ece (FAILED at teardown)

Run `~/orcd/scratch/efs/gate101/73b3bbaf1ece/p6b/181532` on fcstor004; store `/data1/10/gp6b-73b3bb-181532` (kept; nothing deleted). Elapsed 6380 s. Result line: `RESULT p6b 73b3bbaf1ece failed (rc 1, 20:02)`.

Results per check, as the test printed them:

- warm node 3 RSS 37548 KiB, bound 636932 KiB
- node 3 SIGSTOPped; every leader snapshotted past node 3 four times, 6193 s
- node 3 INSTALLED a snapshot 93 s after resume
- caught up 173 s after resume; node 3 RSS peak 387732 KiB
- drain: node 3 applied every commit 0 s after the load stopped
- 894 files read back byte-exact through node 3
- `PASS`

The rc 1 is the teardown only: `UNMOUNT FAILED` on the test's FUSE mount, with `fusermount3 -u` failing while a process was in the mount (`du -s --apparent-size` on the store directory). That process was a probe started from a shell on the Mac around 19:12 (it had timed out on the Mac side), and it was gone by 20:04, when the mount was no longer in `/proc/mounts`. The kept log names it as the only user of the mount: `users: pid 2109568: du -s --apparent-size /data1/10/gp6b-73b3bb-181532`. The run is counted as failed, not as passed.

Snapshot size reached: the test records snapshot indexes, not bytes. Last indexes at 6193 s: group 0 at 19666197 and group 2 at 19831787, against node 3's frozen match at 145683 and 147297. The leader logs were 7.1 to 7.3 GB, with `EFS_RAFT_DBG=1` set by the test (two text lines per applied create).

For the gate reader: about 1 h 50 min. Start it first, beside the other parts. Nobody walks the run directory while it runs. Its time is with `EFS_RAFT_DBG`, not the product's speed. The store path above may be deleted once the 6b result is recorded elsewhere; nothing is deleted now.

p6b prints no `SIZE` line: `scripts/evidence/gate101/p6b.sh` looks for `samples.log` with `find -maxdepth 2` from the store, while `tests/test_k22_snapshot_import.py` writes it deeper, in its cluster directory under `TMPDIR`, and removes that directory when it passes (seen in the passing trial on devel `5a0d77ece3`, Dec 24).

## Smallest-case proofs

Each script was proven on devel `09a1a81c8` with its smallest case (not the whole part):
p1 the recipe unit, p2 and p3 one sanitizer entry (k171_progress, PASS), p4 and p5 the
identity gate (p5 over RDMA), p6a one SIT repetition (rc 0 three times), p7 the K289 cell,
p8 the build step. Part 6c, 6d and 6e were not proven as separate parts.

## Part 7 rows

Part 7 runs one command per row of the 1.0.1 list. The table of commands and their red-before
evidence is in the handover; a row with no command is NOTRUN with the reason "no cell".

## Part 6e: the reached count

The K111 driver (`scripts/evidence/k111/second_kill.py`) is not changed. A round counts as reached when a put is in flight at the kill (`first_put_seen`), the member is killed and the write returns ok. Each arm runs the driver until 60 rounds have reached the state, with at most 75 rounds in all; when a call ends short, the next call asks the driver for the rounds still missing, with the same settings. Every round, reached or not, counts for failures: a `VERDICT K111 FAIL`, a non-zero exit, or a missing verdict fails the part. A count still short at the cap is NOTRUN. The RESULT line reports `reached N of M run` per arm. Short rounds stay in the output with their reason.

Measured on devel `73b3bbaf1ece` before this rule: both verdicts PASS (60 rounds each, 120 rows, no EIO left at fsync, no readback mismatch). Reached: 3 members 60 of 60; 5 members 56 of 60. Under the earlier rule that was NOTRUN. The arithmetic of the new rule was checked on dry outputs (target 3, cap 4, one round short, a second call asking for the missing round, a failing round in a short call, and a cap reached short exits NOTRUN); no full run has been made on the new commit. The release head runs the part.

## Before any part starts: the part 7 rows

With `GATE_RELEASE` set to the release head, `scripts/evidence/gate101/common.sh` runs `scripts/evidence/gate101/check_rows.py` before a part starts. It reads `part7-rows.tsv` and stops, naming each row, when a row is PLACEHOLDER or OPEN (in its status or its text), when a row has no cell (status `none`), when a row names no branch, sha or devel, or when a branch or sha it names is not an ancestor of the release head (`git merge-base --is-ancestor`). A row that runs on devel names devel. `check_rows.py --self-check` runs one good row and one bad row.

## Guide notes for the gate reader

- `tests/test_k106_halt_fsync_live.py` is in no Makefile list. Only the gate runs it (part 6c and part 7's K488).
- Part 6e: the count that qualifies is the rounds with a put in flight at the stop (`first_put_seen`). The counter also requires the kill (`t_kill_M`) and a write that returned ok; a round missing either is not counted as reached.
- Part 6b: nothing of ours may be in the mount before the unmount. A second red there (a process of ours still in the mount at teardown) is a finding, not a retry.
- The result of the compat cell on saved data (C1b, parts 8 and 8b) goes to Mike as a question before it is recorded as a gate result.

## The RESULT line: TRIAL or release

Without `GATE_RELEASE`, every part's RESULT line ends with `TRIAL, rows not checked`, so a gate reader cannot count it as a release result. With `GATE_RELEASE` set, the part's COMMIT must be the same commit as `GATE_RELEASE`, or the part does not start (`no part started`); the part 7 row check then runs, and a row not ready stops the part before it starts. `GATE_DRY=<file>` writes the run script to that file and starts nothing; it still sends the source to the shared repository first (the send step runs before the dry stop).

## NOTRUN allowed in the 1.0.1 gate (committed before the final run)

At most two lines may stay NOTRUN; any other NOTRUN fails the part. A NOTRUN is never a pass.

| command | part | what is missing | last green |
|---|---|---|---|
| `tests/test_cluster_stop.py` | 1 | the cluster scripts (`EFS_CLUSTER_SCRIPTS`, `~/git/cluster`) on every allowed host; it uses stand-ins only and is run on the coordinator's Mac, again on the release head | Mac, devel `1856fe2cf2`, cluster scripts `5d96864`, Dec 24, both Pythons |
| `tsan_tsd_destructor` (TSan entry) | 3 | gcc 11.5 does not show the case ([K343](../status/k/K343.md)); no host allowed until Jan 10 has a toolchain that does | amd, devel `49b127718951` (K343 settled Dec 11, 2026; its amd row: gcc 15.2.0, libtsan2 16); the commit of the amd run itself is not written on the K343 page |

The gate report writes `TSan 175 passed, 1 NOTRUN by the committed list`, never `176 of 176`. Part 3's acceptance of that one entry is in `p3.sh` (another session's change).

`rdma_memcheck` is not on this list: it runs as an item of part 1c under the private valgrind 3.28.0 in `$HOME/.local/valgrind-3.28.0` (PATH and CPATH for that command only). A missing directory fails the item.

`test_fault_gate_list.py` and `test_qualify_rdma_live.py` are not NOTRUN. Both print PASS. Two of their words were read as NOTRUN marks by `scripts/make_test_summary.sh`, and both were reworded (the qualify PASS line, and the U1 excluded reason in `tests/test_make_test_recipe.py`); the runner test has a red and a green case for the rule. `test_qualify_rdma_live.py` runs without
hardware on every host (a stand-in runner checks which transport the driver picks); it has no hardware arm. The driver itself runs over RDMA in part 5.

## Known red allowed in part 1

Two known reds are allowed, by name, and are not among the two NOTRUN lines. Neither is ever counted among the passes: part 1's RESULT and COUNT read "N passed, 1 known red K388, 1 known red K535, M NOTRUN to be covered". A green run of either is a pass. Both lines run and are named: do not take one out to make the part green.

| command | part | row | assertion lines (no other text in its log) | 1.0's gate |
|---|---|---|---|---|
| `python3 tests/test_k211_turn_content.py` | 1 | [K388](../status/k/K388.md) | `AssertionError: ('past', 'bad file', [...])` where each entry is "N bytes of B for M, 0 unknown" with N below M, or "A's bytes at N differ" | red in 1.0's gate too (fable's ruling of Dec 19, wave 1184) |
| `python3 tests/test_k432_k425_mounted.py race 20` | 1 | [K535](../status/k/K535.md) | one `FAIL round N: want one mounted and one refused: alive [], dead rc [0, 1]` (one rc 0, one rc 1), the line `refusal X (rc 1): <time stamp> efs-fuse: cannot establish safe-stop control channel` of the start with rc 1, then the traceback of the restart at `assert up(p, mnt)` in `cell_race` | in 1.0 too, a limit in the notes, repair after the cut |

Any other failure of either test fails the part (`scripts/evidence/gate101/p1_judge.py`).
