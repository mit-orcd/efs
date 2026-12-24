# The final 1.0.1 gate run: a plan (Dec 24, 2026)

For fable and the tech lead. A proposal: it changes no gate rule. Parts and scripts:
[release gate](../../how-it-works/release-gate-101.md), [freeze](alpha-1.0.1-freeze-20261223.md). `H` is the release head,
not yet chosen; devel was `9fb4f6b8eb` when this was brought up to date (Dec 24, about 12:15 EST). No schedule is given
until `H` is known. Parts 10b and 10c are out of the final run ([D210](../decisions.md)); the start check refuses 10c on
fstor007.

## What is open

| Open | What ends it |
|---|---|
| part 6b has no result at today's scripts: `e8898b7b5c/p6b/115007`, fcstor006, running | its `RESULT` line |
| 7c and part 5 at the head | both have a whole trial at `177b41f64a` (below); the final run repeats them at `H` |
| part 9 has no whole trial of a landed script (its 05:59 pass was built from the unmerged `ea3e51233f`) | its repair landed at `40bb0c416065`; one whole run by the plain `p9.sh` at the `claude/gate101-8b-servers` head (`af69dc5c2135`), after 6b |
| 7b, 7d, 7f: their trials do not stand at their own heads (`p7_judge.py` changed, table below) | a whole trial of each, ordered from the part-7 session |
| 1 (AVX-512 build, fstor007), 1b, 8b, 10a: whole trial owed (table below; 1c ran at `656a9a2849`) | 1b from the part-5 session; 8, 8b, 9 and 10a after 6b, on fcstor006; the AVX-512 row of part 1 runs on fstor007 (the part-5 session, devel `ef639163c7a2`) |
| the K475 print stall | the user's answer; a `src` change would move the head, and then 6a to 6e, 7c, 4 and 5 run once more |

## Newest whole trial per part

Times are Dec 24, EST. Run directories follow `~/orcd/scratch/efs/gate101/<commit>/` (commit as in the run's path, 12
characters; 7e is on efs4 under `/data1/efs/runs/`). `†`: the trial is named **from the tech lead's reading**; its
`RESULT` and count lines were read back from the run directory (7e on efs4, read-only). A trial is not the final run.

| Part | Commit | Trial host | Host in the final run | Run directory | `RESULT` | Count line |
|---|---|---|---|---|---|---|
| 1 | `0effc12e35` | node9901 | fstor007 | `p1/052754` | passed 05:48; one FAIL, the known red [K388](../k/K388.md); 22 NOTRUN (below) | `TOTAL 1267 FAIL 1 NOTRUN 22` |
| 1, again | `05914b7589` | fcstor004 | fcstor004 | `p1/073323` | passed 07:57; one FAIL, the known red [K388](../k/K388.md); 14 NOTRUN (below) | `TOTAL 1267 FAIL 1 NOTRUN 14` |
| 1, with the K543 units | `656a9a2849` | fcstor004 | fcstor004 | `p1/122553` | passed 12:50; one FAIL, the known red [K388](../k/K388.md); 14 NOTRUN, by name the 14 below; both K543 units exit 0 (`p2 --small` of ours ran beside it 12:28-12:33) | `TOTAL 1271 FAIL 1 NOTRUN 14` |
| 1b | `f6af3d6335` | fcstor003 | fcstor003 | `p1b/055148` | passed 06:26 | `TOTAL 55 PASS=55 FAIL=0 NOTRUN=0` |
| 1c † | `656a9a2849` | fstor007 | fstor007 | `p1c/124816` | passed 12:50; about 2 minutes (also 05:50-05:52 at `a0512862ad`) | `p1c: 21 of 21 passed; failed 0; NOTRUN none` |
| 2 | `815a4bc7ca` | fcstor005 | fcstor005 | `p2/104518` | passed 11:01 | `VERDICT: PASS (183 run, 0 failed, 844s)` |
| 3 | `815a4bc7ca` | fcstor005 | fcstor005 | `p3/110247` | passed 11:32, allowed `tsan_tsd_destructor` NOTRUN | `p3: 175 passed, 1 NOTRUN by the committed list` (176 expected) |
| 4 † | `5ae80a0403` | node9901 | node9900 | `p4/100153` | passed 11:20 | `gates selected 28, passed 28, failed 0, NOTRUN 0` |
| 5 | `177b41f64a` | node9901 | node9901 | `p5/112558` | passed 12:45; the one SKIP is `posix-extras` `mmap_write_read` (the tech lead). Evidence: the run directory `177b41f64aed/p5/112558/` (`result.txt`, `log.txt`, `qualify.out`; `q3r/o/`: `run.json`, `gates/`, `summary-draft.md`, `SHA256SUMS`); its store `/data1/efs/runs/gp5-177b41-112558` is on Mike's deletion list | `gates selected 29, passed 29, failed 0, NOTRUN 0` |
| 6a | `177b41f64a` | node9900 | node9900 | `p6a/111440` | passed 11:16 | `k22-leader-admission: reps asked 3, passed 3` |
| 6b | `5a0d77ece3` | fcstor004 | fcstor006 | `p6b/054328` | passed 07:31 (107 min) | `k22-snapshot-import-1gib: reps asked 1, passed 1` |
| 6c | `177b41f64a` | node9900 | node9900 | `p6c/112444` | passed 11:43 | `K106: runs asked 30, ran 30, passed 30` |
| 6d | `177b41f64a` | node9900 | fcstor006 | `p6d/114528` | passed 11:47 (script of `b251880880`, the counting one) | k109 four forms: 4/4/4, 2/2/2, 2/2/2, 1/1/1 (asked, reached, passed) |
| 6e | `177b41f64a` | node9900 | fcstor004 | `p6e/111844` | passed 11:24 | `K111 arm 3: reached 60 of 60 run`, `arm 5: reached 60 of 64 run`, failures 0 |
| 7a † | `ec738a6110` | fcstor006 | fcstor006 | `p7a/105102` | passed 11:17 | lines `k503-rate` 2/2, `k503-compact` 4/4, `k503-memory` 1/1 |
| 7b † | `ec4dee9750` | fcstor006 | fcstor006 | `p7b/081554` | passed 08:20 | lines `k518-frozen` reached 4 (the row asks 3 to 5), passed 4; `k500` 2/2 |
| 7c | `177b41f64a` | fcstor003 | fcstor003 | `p7c/112604` | passed 11:49 (the lead's list had it running) | every line passed but `k501-mounted NOTRUN: reached 0 of 10` (the row passes by its units) |
| 7d † | `5ae80a0403` | fcstor006 | fcstor005 | `p7d/084936` | passed 09:21 | 8 lines, all passed (`k475` 12 of 12 reached, `k520-waiters` 12/12) |
| 7e † | `ec738a6110` | efs4 | efs4 | `gp7e-ec738a-105250` | passed 10:56 | `k508 passed: reached 2 of 2, passed 2 of 2`; `stop` reached in 4 of 10 tries, `delete` in 3 of 10, wrong 0 |
| 7f † | `ae9e6d993b` | node9900 | node9900 | `p7f/104232` | passed 11:13 | line `k465-pairs` reached 10 of 10, passed 5 of 5 |
| 8 | `2360246108` | fcstor004 | fcstor006 | `p8/g101p8-23602461-050933` | passed 05:27 | `p8: steps asked 11, passed 11` |
| 8b | `9802662a07` | fcstor004 | fcstor006 | `p9/g101p9-9802662a-043531` | passed 04:42 | `p8b: steps asked 5, passed 5` |
| 9 | `f6af3d6335` | fcstor005 | fcstor006 | `p9/k475-20261224-055209` | passed 05:59 | `K475 take-over: PASS (9 of 9 arms passed)` |
| 10a | `f6af3d6335` | fcstor005 | fcstor005 | `p10a/054832` | passed 06:22 | `p10: 41 items, PASS 41, FAIL 0, NOTRUN 0` |

**Which parts are owed because of their host** is in "Final-run hosts" below; "Host in the final run" follows it.

### Part 1's NOTRUN

The FAIL in both runs is [K388](../k/K388.md) (`tests/test_k211_turn_content.py`). The 14 NOTRUN of
`05914b7589/p1/073323` (fcstor004) are all among the 22 of `0effc12e35/p1/052754` (node9901). The other 8 of the 22 ran
on fcstor004: `test_readindex_pair`, `test_host_outbox`, `test_kv_key_prefix`, `test_raft_ack_window`,
`test_stage_evict_lru` (LeakSanitizer refused on node9901), `test_sanitizer_gate` (no sanitized build), and the two
`test_k236_cross_mount` forms (ptrace).

So **14 are left uncovered by part 1's two runs**. Other parts ran 13 of them, at their own heads:

| NOTRUN in both part 1 runs | Reason | Ran and passed in |
|---|---|---|
| `test_declaration_gate`, `test_rdma_xprt`, `test_rdma_segmented` (7 forms): 9 commands | no RDMA device | 1c, `a0512862ad/p1c/055024` (`verbs-0` to `verbs-8`) |
| `test_efs_build.py` | the tree has no `.git` | 1c, the same run (`efsbuild`) |
| `test_rdma_memcheck.py` | `valgrind/memcheck.h` not installed | 1c, the same run (`rdmamemcheck`) |
| `test_k249_close_slot_put.py`, `test_k252_mounted.py` | need the fault build | 1b, `f6af3d6335/p1b/055148` |
| `test_cluster_stop.py` | the cluster scripts (`EFS_CLUSTER_SCRIPTS`) are not on the host | **no part**: a Mac-run item of the final run |

`test_cluster_stop.py` is run on the Mac at H by the tech lead and its output line quoted: its subject is the
operator's scripts, which live on the Mac and not on a host, so the Mac is where it is real (this is no exception to "a
Mac result needs its Linux repeat"). At `5bd0fb3580c2` the tech lead's run printed `cluster scripts: detached discovery,
drain refusal retains servers, remount preflight PASS`, rc 0. The runs of 1b and 1c that cover part 1's other NOTRUN
repeat in the final run at H, so the cover is at one head.

**`p1/122553` (`656a9a2849`, fcstor004).** That the one FAIL is K388's and that the 14 NOTRUN are by name the 14
above is this session's reading of `src/summary.txt`; the tech lead read `RESULT`, `SMALL=0`, `TOTAL` and the two K543
timing lines. It serves the row "1, again" only, **not the AVX-512 row**: `CFLAGS` has `-march=native`, so node9901
builds and runs the AVX-512 BLAKE3 code that fcstor004 does not have, and since node9901's trial (`0effc12e35`) the head
changed `src/client/efs_fuse/main.c`, `src/kv/` and tests, among them the two K543 units. The AVX-512 row is owed at this
head; it runs on fstor007 (`avx512f`).

Over-budget commands: `OVERBUDGET 35 HOSTLIMIT 2`, equal to `05914b7589` on the same host, and the same 35 by name, so
the `p2 --small` beside it added none. node9901's run had 9 and 2 (another host). No rule about other work on part 1's
host follows from this.

After the cut: `p1c.sh` books its hold for 120 minutes and takes about 2.

### The two K543 units

Parts 2 and 3 run neither `tests/test_k543_lastkey_fault` nor `tests/test_k543_overlap_line`:
`tests/sanitizer_check.sh`'s list names neither, so the 183 runs under AddressSanitizer and the 176 entries under
ThreadSanitizer of the trials above hold no run of them. Its build is `make test-bins`, so from the head that carries
this page's `Makefile` line the two are **built** under both sanitizers (`--small` runs at `656a9a2849` built both: `p2/122848`, `p3/122841`, passed). Only part 1 (`make test-all`) runs
them, and its whole passes above are older than both units. The two `--small` runs show only that the two programs
compile under each sanitizer: parts 2 and 3 build them and do not run them (only part 1 does), so the final run's parts 2
and 3 take no first run of them.

### Each part's files against its newest whole trial

Devel `7e878a66e0f6` has the same files as the compared head below, `docs/` apart, but two: `scripts/evidence/k475/takeover.sh`
(part 9's build-id repair) and `tests/test_gate101_scripts.py` (12 lines more, a unit part 1 runs under `make test-all`;
`p1/122553` ran without them).

Head compared: `656a9a2849` (devel `2435737a5f` with `claude/test-bins-k543`). "Files" are the part script, what it
sources and runs (`common.sh`, `gate_hooks.sh`, judges, cell scripts, their imports, `qualify.py` with its matrix) and
the `Makefile`, followed by a script kept outside the repository; a file named only by a built string can be missed.
"Changed" is the tree difference between the trial's commit and the head, not a comparison of times. The script that
launches a part comes from the launcher's checkout, not from the tested commit: where that matters, the run's `run.sh`
was read. In every row, `common.sh` changed only what is checked before a start (the socket path of a deeper `TMPDIR`,
a release run's refusal of caller settings) or a function only part 5 calls, and part 5's trial already called it.
The part scripts' own changes named in a row (`p4.sh` to `p6a.sh`) add the socket-path check before a start. Where a
`Makefile` change is not explained in a row, it adds commands to `make test`, `make test-slow` or `make test-bins`,
which that part does not run.

A final run on fresh trees takes every skip-if-present block for the first time unless a trial did, so a trial counts
only if it is newer than every file the part runs **and** ran those blocks. "Own run directory" means a condition on
state inside the new directory each run makes (tree copies, built binaries, cluster identity, mount root), which no
earlier run can satisfy. libfuse 3.18.3 is a precondition, not a block: the `Makefile` stops without it, and only 7f
builds it.

| Part | Newest commit touching its files | Newest whole trial (start, Dec 24) | Files changed since; then what can alter the run | Whole trial | Skip-if-present blocks | Did the kept trial run them |
|---|---|---|---|---|---|---|
| 1 | `f2fbaf0516` 12:25 | `656a9a2849` 12:25 | newer | **owed, on fstor007** (the AVX-512 build); the fcstor004 row: no (`p1/122553`) | only on its own new run directory | yes, as every run does |
| 1b | `f2fbaf0516` 12:25 | `f6af3d6335` 05:51 | OLDER: `Makefile`, `common.sh`, `k33_daemons.py`, `test_fault_linked.py`, `test_make_test_recipe.py`, `test_startup_signal.py`. Can alter: `tests/k33_daemons.py` (how a cluster takes its ports), `test_startup_signal.py` | **owed** | only on its own new run directory | yes, as every run does |
| 1c | `68decf2c21` 12:25 | `656a9a2849` 12:48 | newer | no (`p1c/124816`) | only on its own new run directory | yes, as every run does |
| 2, 3 | `68decf2c21` 12:25 | `815a4bc7ca` 10:45, 11:02 | 2: OLDER: `Makefile`, `common.sh`, `p2.sh`. 3: OLDER: `Makefile`, `common.sh`, `p3.sh`. Can alter: the build only: two more programs under each sanitizer; the mount-root line was already in both `run.sh` | no (`--small` at `656a9a2849` built both programs: `p2/122848` on fcstor004, `p3/122841` on node9900) | only on its own new run directory | yes, as every run does |
| 4 | `68decf2c21` 12:25 | `5ae80a0403` 10:01 | OLDER: `Makefile`, `common.sh`, `p4.sh`. Can alter: none | not for files; one is ordered on fcstor003 | only on its own new run directory | yes, as every run does |
| 5 | `68decf2c21` 12:25 | `177b41f64a` 11:26 | OLDER: `Makefile`, `common.sh`, `p5.sh`. Can alter: none | no | only on its own new run directory | yes, as every run does |
| 6a, 6c, 6e | `68decf2c21` 12:25 | `177b41f64a` 11:14, 11:24, 11:18 | 6a: OLDER: `Makefile`, `common.sh`, `p6a.sh`. 6c, 6e: OLDER: `Makefile`, `common.sh`. Can alter: none | no | only on its own new run directory | yes, as every run does |
| 6b | `68decf2c21` 12:25 | `5a0d77ece3` 05:43; `e8898b7b5c` 11:50 running | OLDER: `Makefile`, `common.sh`, `p6b.sh`, `k33_daemons.py`. Can alter: against `5a0d77ece3`: mounts move to `/tmp/efs/mounts` on a numbered slot, `k33_daemons.py`; against `e8898b7b5c`: none (`Makefile` adds two programs 6b does not build; `common.sh` and `p6b.sh` add the start check of the deeper socket path) | no if `e8898b7b5c` passes | only on its own new run directory | yes, as every run does |
| 6d | `68decf2c21` 12:25 | `177b41f64a` 11:45 (launched with `p6d.sh` of `b251880880`) | OLDER: `Makefile`, `common.sh`, `p6d.sh`. Can alter: none | no | only on its own new run directory | yes, as every run does |
| 7a, 7c, 7e | `68decf2c21` 12:25 | `ec738a6110` 10:51, `177b41f64a` 11:26, `ec738a6110` 10:52 | 7a, 7e: OLDER: `Makefile`, `common.sh`, `p7e.sh`. 7c: OLDER: `Makefile`, `common.sh`. Can alter: none (`p7e.sh`: a release run's refusal only; 7a does not run it) | no | 7a, 7c: only on the run directory. 7e: `p7e.sh` copies the source to `/data1/efs/src/<commit>-k508plain` only if absent and builds in it | 7a, 7c: yes. 7e: yes, built fresh (290 compile lines) |
| 7b, 7d, 7f | `68decf2c21` 12:25 | `ec4dee9750` 08:15, `5ae80a0403` 08:49, `ae9e6d993b` 10:42 | OLDER: `Makefile`, `common.sh`, `p7_judge.py`, `p7e.sh`, `part7-rows.tsv`. Can alter: `p7_judge.py`: more matches than `reach_n` now fail a line; 7b's row asks 3 to 5 | **owed** | 7b, 7d: only on the run directory. 7f: `pair_load.sh` extracts `t-<sha>` under a shared `pairload/` only if absent; `build_arm.sh` runs `make libfuse` and `make` in it | 7b, 7d: yes. 7f: libfuse installed and both trees compiled whole (344 and 310 lines); the 1.0 tree's extraction was skipped (earlier runs had made it) |
| 8 | `2360246108` 05:07 | `2360246108` 05:09 | newer | no | the 1.0 tree is a fixed, already built directory that `gate.sh` never builds | reused (binaries of Dec 23 16:15), as every run will |
| 8b | `2360246108` 05:07 | `9802662a07` 04:35 | OLDER: `compat101/cell.py`. Can alter: `compat101/cell.py` (which server the status check wants DOWN) | **owed** | as part 8 | reused, as every run will |
| 9 | `9f4ead0934` 04:23 | `f6af3d6335` 05:52 | newer by files, but the build check cannot pass on a fresh build (`takeover.sh` exports the 40-character id and greps the 12-character one) | **owed**: no whole trial of a landed script, the 05:59 pass ran an unmerged fix (`ea3e51233f`); the repair landed at `40bb0c416065` and runs once more by the plain command at the `claude/gate101-8b-servers` head | `takeover.sh` builds only if `$BIN/built` is missing (per host and commit) | built fresh: the four trees' `build.log` are of 05:53 to 05:55, after the 05:52 start |
| 10a | `68decf2c21` 12:25 | `f6af3d6335` 05:48 | OLDER: `Makefile`, `common.sh`, `qualify.py`, `k33_daemons.py`, `test_k398_reformat.py`, `test_k484_mount_full.py`. Can alter: `k33_daemons.py`, `test_k398_reformat.py`, `test_k484_mount_full.py`, `qualify.py` | **owed** | only on its own new run directory | yes, as every run does |

These trials exercise each part's scripts and tests as they now are, so that the final run is no part's first run of its
script; they do not need the release head for that. After any later change the table is applied once more by the same
method (tree difference over what each part runs): a part whose scripts and tests did not move keeps its script-trial; a
change under `src/` voids only the parts named for the product's sake. For the stall repair, if the user says yes (it
changes `src/server/raft_host.c` and `tests/test_k475_silent.py`, no gate file), voided for the product's sake: 2 and 3,
6a to 6e, 7c, 4, 5, and the readers of the "voter node" line (part 9's take-over, `k475_silent_live`).

### The 1.0 trees the final run takes from the hosts

Both lie on ORCD's shared scratch, under `/home/erbmi1/orcd/scratch/efs/`; do not remove or edit them.

| Parts | Directory | What the part checks at its start |
|---|---|---|
| 8, 8b | `d6c2a095ec2a-a5dcbd9c` (built Dec 23; the name carries another session's tag) | the source tree, file by file, against `v1.0.0-alpha`'s, from the merge of `claude/gate101-8b-servers` (a difference fails the part before its build). Binaries: `efsd` and `efs-fuse` are there, print the id `d6c2a095ec2a` and hold no fault hooks; their sha256 is compared with the values committed in `gate.sh` (below) |
| 7f | `pairload/t-047beaae139948ba72bb2c132e571ab438aa4e3d` | **not the tree**: `p7.sh` checks on the Mac that the 1.0 commit's tree is `v1.0.0-alpha`'s, but `pair_load.sh` extracts only if the directory is absent and never compares what is there |

**The final run depends on both directories: do not remove, rename or copy over them.**

**The kept 1.0 binaries of 8 and 8b** (`-march=znver2`, linked Dec 23 16:15; build host name not recorded). sha256:

```
1f5d86486f2320767ec73b8d916ebbc9c9e02f731165b7c57061e74417faaf2c  efsd
457cc753ff41db46e01247e215b7c012aa60046573db0e7091c3f5472063d758  efs-fuse
8a8b814e4951f62e778008a1deff73033a8e08e5d8f58ee674cc9766ebd73fa3  efs-mgmt
```

The tree's objects are mixed: `libefs.a` and 104 of 143 `.o` files were rebuilt Dec 24 01:24 with `-march=znver4`, so a
`make` in it or in a copy of it links code the fcstor hosts cannot run. **No `make` in it** (its owner is told).

The fcstor gate hosts are Zen 2 without `avx512f`; fstor007 is Zen 4.

**Checked by the script**, from `claude/gate101-8b-servers` (`82ff6a06fe`): `gate.sh` compares the three sums above,
committed in it, with the files before any step and fails the part on a difference (no hand step). The sums were read from
the files on fcstor006 on Dec 24, and the committed line was run there: three `OK`, and a changed sum `FAILED`.

**A step of the final run at `H`, before 7f starts** (7f's script does not change now), from the repository on the Mac,
with its output quoted on this page. The expected output is exactly one difference, `src/client/inode_rpc.c` (the line
`pair_load.sh` patches in both arms); anything else stops 7f:

```sh
git -c core.quotepath=false ls-tree -r v1.0.0-alpha -- Makefile include src deps tests scripts |
  .claude/coord-scripts/orcd node9900 "$(cat scripts/evidence/gate101/gate_hooks.sh); gate_tree_check /home/erbmi1/orcd/scratch/efs/pairload/t-047beaae139948ba72bb2c132e571ab438aa4e3d"
```

Read so on Dec 24: that one difference (7f); the 8/8b tree matched in all 3769 files. After the cut: `pair_load.sh`
compares its tree itself.

## How each part runs in the final run

Commands are under `scripts/evidence/gate101/`, each with `GATE_RELEASE=H` and the session's own id; on fcstor hosts
also `GATE_SLOT=NN` (a data slot the run may use, never `m1` or `m2`). Hold: `alone` is the tracker's `performance`,
`shared` is `cluster`; one part at a time on a host. The socket column is for the host in the command (note F).

| Part | Command | Hosts it may use | Hold | Ports | Socket path, bytes (margin to 107) |
|---|---|---|---|---|---|
| 1 | `p1.sh H fstor007` | the AVX-512 build: fstor007 | shared, TCP | the tests' own | 80 (27), note F |
| 1, again | `p1.sh H fcstor004` | no AVX-512: fcstor004 or 006 | shared, TCP | the tests' own | 74 (33), note F |
| 1b | `p1b.sh H fcstor003` | a mount host; default fstor007 | shared, TCP | the tests' own | 80 (27), note F |
| 1c | `p1c.sh H` | fstor007 (ptrace, RDMA) | shared, both | the tests' own | 72 (35) |
| 2 | `p2.sh H fcstor005` | ASan: not node9900 or 9901 | shared, TCP | the tests' own | 77 (30), note F |
| 3 | `p3.sh H fcstor005` | x86 ORCD; default node9900 | shared, TCP | the tests' own | 83 (24), note F |
| 4 | `p4.sh H node9900` | node9900 (below); a mount host with no other efsd or make of ours | **alone**, TCP | 18900, 18940 up, soak 19820 up | 103 (4) |
| 5 | `p5.sh H` | RDMA hardware and as part 4; default node9901; fcstor has `mlx5_2`, untried | **alone**, RDMA (three steps TCP) | as part 4 | 103 (4) |
| 6a | `p6a.sh H node9900` | an fcstor host only (note F); default fcstor005 | shared, TCP | the SIT harness's | 107 (0), note F |
| 6b | `p6b.sh H` once its default is fcstor006 | an fcstor host only (note F); default fcstor004 | shared, TCP | the test's own | 105 (2) |
| 6c | `p6c.sh H node9900` | a mount host; default fcstor003 | shared, TCP | the test's own | 86 (21) |
| 6d | `p6d.sh H` | a mount host; default fcstor006 | shared, TCP | 19760-19799 | 84 (23) |
| 6e | `p6e.sh H` | a mount host; default fcstor004 | shared, TCP | 19600-19800; not beside 10a | 66 (41) |
| 7a | `p7.sh a H fcstor006` | a mount host; default fcstor005 | **alone**, TCP | the cells' own | 77 (30) |
| 7b | `p7.sh b H fcstor006` | an fcstor host; default fcstor006 | **alone**, TCP | the cells' own | 78 (29) |
| 7c | `p7.sh c H fcstor003` | a mount host; default fcstor004 | shared, TCP | the cells' own | 77 (30) |
| 7d | `p7.sh d H fcstor005` | a mount host; default fcstor006 | shared, TCP | the cells' own | 77 (30) |
| 7e | `p7.sh e H` | the VM efs4 only | shared, TCP | the cell's own | 75 (32) |
| 7f | `p7.sh f H` | node9900, node9901, fstor007 (RDMA and /data1) | **alone**, RDMA | the cell's own | 81 (26) |
| 8 | `p8.sh H` | mount fcstor006 by default + fcstor008, 009, 011 | shared, TCP | 23601-23603 | not computed |
| 8b | `p8b.sh H` | as 8; RDMA only on the user's word | shared, TCP | 23601-23603 | not computed |
| 9 | `p9.sh H` | mount fcstor006 by default, three server hosts by default | shared, RDMA | 18620-18629 | not computed |
| 10a | `p10a.sh H fcstor005` | a mount host; default fcstor006 | shared, TCP | 19600, 19650; not beside 6e | 75 (32) |

**Part 4's host: node9900**, if its running whole trial `p4/131140` passes (alone, socket margin 4); else as ruled then.

**The AVX-512 host.** node9901 returns for the final run only once Mike has answered the deletion list (15 directories
asked). If not, the final run's part 5 needs its host decided again (part 4 is on node9900; no other part needs node9901).

Before any part starts: every branch or sha a row of `part7-rows.tsv` names is in `H`. After the last part:
`scripts/evidence/gate101/compare-builds.sh` over every part's host, then release the holds.

### Known firsts

1. The final run's part 1 on fcstor004 runs the 12-line-longer unit in `tests/test_gate101_scripts.py` for the first
   time on that host. It is green on the Mac and has no host dependence; fable accepts it as a known first, with no second
   fcstor004 trial. Part 1 on fstor007 at devel's head runs it.
2. Part 9's plain run, on its default mount fcstor006, is the first on that mount host (its earlier whole pass had the
   mount on fcstor005). That is what the owed trial is for.

### Disk room: a hand step before `H`

`efsd` refuses a store when the free space of its filesystem is at or under one fifth of it (at least 1 GiB), and budgets
7/8 of what is above that (`include/efs/storage_capacity.h`, the line `Storage quota ... exceeds safe maximum`). So before
the final run, read `df -B1G` of `/data1` on every gate host, and of each fcstor slot a part uses, and write the lines
here. Each must be below 80% used, with room above that line for the part's stores (8/7 of their size). No gate script
changes for this now.

Read Dec 24 at 13:05 to 13:14 (GiB: size, used, free):

| Host | Filesystem | Size | Used | Free | Used % | Used by |
|---|---|---|---|---|---|---|
| fstor007 | `/data1` | 171691 | 38252 | 133439 | 23% | part 1 (AVX-512), 1c, 7f |
| node9900 | `/data1` | 2980 | 947 | 2034 | 32% | 1b, 3, 7f |
| fcstor003 | `/data1/09` | 7154 | 40 | 7115 | 1% | 4, 7c, 7d |
| fcstor003 | `/data1/12` | 7154 | 39 | 7115 | 1% | 4, 7c, 7d |
| fcstor003 | `/data1/13` | 7154 | 488 | 6667 | 7% | 4, 7c, 7d |
| fcstor004 | `/data1/09` | 7154 | 27 | 7128 | 1% | part 1, 6a, 6c, 7a |
| fcstor004 | `/data1/12` | 7154 | 873 | 6282 | 13% | part 1, 6a, 6c, 7a |
| fcstor004 | `/data1/13` | 7154 | 264 | 6891 | 4% | part 1, 6a, 6c, 7a |
| fcstor005 | `/data1/09` | 7154 | 10 | 7145 | 1% | takeover mount, 10a trial |
| fcstor005 | `/data1/12` | 7154 | 31 | 7124 | 1% | takeover mount, 10a trial |
| fcstor005 | `/data1/13` | 7154 | 54 | 7101 | 1% | takeover mount, 10a trial |
| fcstor006 | `/data1/09` | 7154 | 99 | 7056 | 2% | 9, 8, 8b mount; 6b, 10a |
| fcstor006 | `/data1/12` | 7154 | 81 | 7074 | 2% | 9, 8, 8b mount; 6b, 10a |
| fcstor006 | `/data1/13` | 7154 | 254 | 6901 | 4% | 9, 8, 8b mount; 6b, 10a |
| fcstor008 | `/data1/09` | 7154 | 24 | 7131 | 1% | 8, 8b, 9 server |
| fcstor008 | `/data1/12` | 7154 | 27 | 7128 | 1% | 8, 8b, 9 server |
| fcstor008 | `/data1/13` | 7154 | 237 | 6918 | 4% | 8, 8b, 9 server |
| fcstor009 | `/data1/09` | 7154 | 14 | 7141 | 1% | 8, 8b, 9 server |
| fcstor009 | `/data1/12` | 7154 | 370 | 6785 | 6% | 8, 8b, 9 server |
| fcstor009 | `/data1/13` | 7154 | 232 | 6923 | 4% | 8, 8b, 9 server |
| fcstor011 | `/data1/09` | 7154 | 8 | 7147 | 1% | 8, 8b, 9 server |
| fcstor011 | `/data1/12` | 7154 | 33 | 7122 | 1% | 8, 8b, 9 server |
| fcstor011 | `/data1/13` | 7154 | 9 | 7146 | 1% | 8, 8b, 9 server |

node9901's `/data1` (not in the table): 3.0T, 2.4T used, 603G free, 80%, at the refusal line (the tech lead; a 1.1 run
there got 76 refusals), so part 1 is held there.

After the cut: a start check of this in `gate_hooks.sh`.

## Final-run hosts, redrawn by the host rule (fable rules on the owed list)

The rule: fcstor003-006 (mount) are one class and fcstor008, 009, 011 (servers) another; node9900 and node9901 are one;
fstor007 is one. A trial on one member of a class serves another member if the socket-path margin, the room and the hold
mode hold there; across classes a part is owed on its final class. Parts judged by time or a ratio run on the trial's own
host. Each part is planned on the host of its newest whole trial by the plain invocation. Nothing here orders a run.

Socket path: bytes (margin to 107), from the table under "How each part runs"; a node host's `/data1/efs/runs` store is 6
bytes longer than an fcstor slot's (note F). Room: `df` of Dec 24 above. RDMA devices read Dec 24: fstor007 `mlx5_0`
(InfiniBand, MT4129), node9900 `mlx5_0` (InfiniBand, MT4123), the fcstor hosts `mlx5_2` (InfiniBand, MT4123).

| Part | Newest whole trial | Final host | Class or same-host reason | Socket | Room used | Hold | Min | Owed by host |
|---|---|---|---|---|---|---|---|---|
| 1 (AVX-512) | node9901 `0effc12e35`; `ef639163c7` running on fstor007 | fstor007 | strict class; node9901 is part 5 alone and waits for the deletion list | 80 (27) | 23% | shared | 20 | **yes**: the fstor007 run |
| 1, again | fcstor004 `656a9a2849` | fcstor004 | same host | 74 (33) | 13% at most | shared | 24 | no |
| 1b | fcstor003 `f6af3d6335` (a `656a9a2849` run on node9901 failed 13:18) | fcstor003 | same host | 74 (33) | 7% at most | shared | 34 | no |
| 1c | fstor007 `656a9a2849` | fstor007 | same host; RDMA `mlx5_0` | 72 (35) | 23% | shared | 2 | no |
| 2 | fcstor005 `815a4bc7ca` | fcstor005 | same host | 77 (30) | 1% | shared | 16 | no |
| 3 | fcstor005 `815a4bc7ca` | fcstor005 | same host | 77 (30) | 1% | shared | 30 | no |
| 4 | node9901 `5ae80a0403`; `8d2136228f` running on node9900 | node9900 | judged by budgets: same host as its trial (the running one); part 5 holds node9901 alone | 103 (4) | 32% | alone | 79 | **yes until `p4/131140` passes**; then no |
| 5 | node9901 `177b41f64a` | node9901 | same host (budgets); RDMA `mlx5_0` | 103 (4) | **80%: fails until the deletions** | alone | 80 | no by host; blocked by room |
| 6a | node9900 `177b41f64a` | node9900 | judged by catch-up: same host | 107 (0) | 32% | shared | 2 | no (against note F, which names fcstor only) |
| 6b | fcstor004 `5a0d77ece3`; `e8898b7b5c` running on fcstor006 | fcstor006 | judged by catch-up: same host (the tech lead) | 105 (2) | 2% | shared | 107 | **yes**: the default is fcstor004, and `GATE_HOST` is a variable |
| 6c | node9900 `177b41f64a` | node9900 | same host | 86 (21) | 32% | shared | 19 | no |
| 6d | node9900 `177b41f64a` (by `GATE_HOST`); plain: fcstor006, Dec 23 `73b3bbaf1e` | fcstor006 | the plain invocation's host; other class | 84 (23) | 2% | shared | 2 | **yes** |
| 6e | node9900 `177b41f64a` (by `GATE_HOST`); plain: fcstor004 `2a75e1085a` 06:11 | fcstor004 | newest plain trial's host | 66 (41) | 13% at most | shared | 6 | no by host |
| 7a | fcstor006 `ec738a6110` | fcstor006 | judged by ratios: same host | 77 (30) | 4% at most | alone | 26 | no |
| 7b | fcstor006 `ec4dee9750` | fcstor006 | same host | 78 (29) | 4% at most | alone | 4 | no |
| 7c | fcstor003 `177b41f64a` | fcstor003 | same host | 77 (30) | 7% at most | shared | 23 | no |
| 7d | fcstor005 `656a9a2849` | fcstor005 | same host | 77 (30) | 1% | shared | 32 | no |
| 7e | efs4 `ec738a6110` | efs4 | the VM only | 75 (32) | not read | shared | 4 | no |
| 7f | node9900 `656a9a2849` | node9900 | same host; RDMA `mlx5_0` | 81 (26) | 32% | alone | 31 | no |
| 8 | fcstor004 `2360246108` (servers fcstor003, 012, fstor007) | fcstor006 + 008, 009, 011 | plain default; its trial's servers are not the server class | not computed (passed whole; names unchanged) | 6% at most | shared | 18 | **yes**: the run after 6b |
| 8b | fcstor004 `9802662a07` (servers fcstor003, 005, 012) | fcstor006 + 008, 009, 011 | as 8 | not computed (passed whole; names unchanged) | 6% at most | shared | 7 | **yes**: the run after 6b |
| 9 | fcstor005 `9b303916ce` (hand-given mount and members) | fcstor006 + 008, 009, 011 | plain default; RDMA `mlx5_2` | not computed (passed whole; names unchanged) | 6% at most | shared | 5 | **yes**: the run after 6b |
| 10a | fcstor005 `f6af3d6335` | fcstor005 | same host | 75 (32) | 1% | shared | 34 | no |

One part at a time on a host:

| Host | Parts in this order (minutes) | Total |
|---|---|---|
| node9901 | 5 (80) | 80 |
| node9900 | 4 (79), 6a (2), 6c (19), 7f (31) | 131 |
| fstor007 | 1 (AVX-512) (20), 1c (2) | 22 |
| fcstor003 | 1b (34), 7c (23) | 57 |
| fcstor004 | 1, again (24), 6e (6) | 30 |
| fcstor005 | 2 (16), 3 (30), 7d (32), 10a (34) | 112 |
| fcstor006 | 6b (107, alone), 9 (5), 8 (18), 8b (7), then 7a (26), 7b (4), 6d (2) | 169 |
| efs4 | 7e (4) | 4 |

**The longest chain is fcstor006** (fable: it stays). Order (the tech lead): 6b first and alone, then 9, 8, 8b as in
today's trials, none beside 6b while it is judged by time: about 139 minutes (2 h 20 min) from `H`. **7a, 7b and 6d are
planned on fcstor006 too** (their trials' host, and 6d's default): with them the chain is about 169 minutes (2 h 50 min).
Mac items come on top. The next longest are node9900 (131) and fcstor005 (112).

`p6b.sh`, `p6d.sh` and `p6e.sh` take no host argument (the host is fixed in `gate_main`; only `GATE_HOST` overrides), so
6b on fcstor006 by a plain command needs the default in `p6b.sh` changed, with its trial before `H`. With part 4 on
node9900, fcstor003 is not needed for part 4, and 7b stays on fcstor006.

### Trial commands against the final-run rows

The typed command line is in no run directory. Each command below is **derived** from the run's `log.txt` first line
(commit, host, store slot) and `run.sh`, against the script's default host; a variable is named where the host or list
cannot be had without it. A host given to a script that takes one may equally have been `GATE_HOST`. `C` is the trial's
commit. Rows also take `GATE_RELEASE=H`, and `GATE_SLOT=NN` on fcstor hosts.

| Part | Newest whole trial's command | Final-run row | Equal? |
|---|---|---|---|
| 1 | `p1.sh C` (node9901, the default then) | `p1.sh H fstor007` | differs: host (strict class) |
| 1, again | `GATE_SLOT=09 p1.sh C fcstor004` | `p1.sh H fcstor004` | equal |
| 1b | `GATE_SLOT=12 p1b.sh C fcstor003` | `p1b.sh H fcstor003` | equal |
| 1c | `p1c.sh C` | `p1c.sh H` | equal |
| 2 | `GATE_SLOT=07 p2.sh C fcstor005` | `p2.sh H fcstor005` | equal |
| 3 | `GATE_SLOT=07 p3.sh C fcstor005` | `p3.sh H fcstor005` | equal |
| 4 | `p4.sh C node9901`; running: `p4.sh C node9900` | `p4.sh H node9900` | equal to the running one only |
| 5 | `p5.sh C` | `p5.sh H` | equal |
| 6a | `p6a.sh C node9900` | `p6a.sh H node9900` | equal |
| 6b | `GATE_HOST=fcstor006 GATE_SLOT=09 p6b.sh C` (running); `GATE_SLOT=09 p6b.sh C` (fcstor004, passed) | `p6b.sh H` once its default is fcstor006 | **differs: `GATE_HOST`** (proposed to fable: the trial's command verbatim) |
| 6c | `p6c.sh C node9900` | `p6c.sh H node9900` | equal |
| 6d | `GATE_HOST=node9900 p6d.sh C` | `p6d.sh H` | **differs: `GATE_HOST`; the row runs on fcstor006** |
| 6e | `GATE_HOST=node9900 p6e.sh C` | `p6e.sh H` | **differs: `GATE_HOST`; the row runs on fcstor004** |
| 7a | `GATE_SLOT=10 p7.sh a C fcstor006` | `p7.sh a H fcstor006` | equal |
| 7b | `GATE_SLOT=10 p7.sh b C` (fcstor006, the default) | `p7.sh b H fcstor006` | equal |
| 7c | `GATE_SLOT=10 p7.sh c C fcstor003` | `p7.sh c H fcstor003` | equal |
| 7d | `GATE_SLOT=10 p7.sh d C fcstor005` | `p7.sh d H fcstor005` | equal |
| 7e | `p7.sh e C` | `p7.sh e H` | equal |
| 7f | `p7.sh f C` | `p7.sh f H` | equal |
| 8 | `CELL_MOUNT=fcstor004 CELL_HOSTS=fcstor003,fcstor012,fcstor007 p8.sh C` | `p8.sh H` | differs: `CELL_MOUNT`, `CELL_HOSTS`; the run after 6b is the row's command |
| 8b | `CELL_MOUNT=fcstor004 CELL_HOSTS=fcstor003,fcstor005,fcstor012 p8b.sh C` | `p8b.sh H` | differs: as 8 |
| 9 | `TAKEOVER_MOUNT=fcstor005 TAKEOVER_MEMBERS="fcstor008 fcstor009 fcstor011" p9.sh C` | `p9.sh H` | differs: both; the run after 6b is the row's command |
| 10a | `GATE_SLOT=12 p10a.sh C fcstor005` | `p10a.sh H fcstor005` | equal |

Argument parsing, by reading: every final-run row parses. p1 to p5, p1b, p1c and p10a take `COMMIT [HOST]`; `p7.sh`
takes `LETTER COMMIT [HOST]` (`e` passes to `p7e.sh`); `p6b.sh`, `p6d.sh`, `p6e.sh` take the commit only and **stop** on a
host (`unknown argument`); `p8.sh`, `p8b.sh`, `p9.sh` read the commit only and **silently ignore** a host.

## A red

- **The reason is written down before the rerun starts. A second red of the same shape ends the run for that head.**
- Same head: the whole part again (a part has no partial rerun that counts). 4, 5, 7a, 7b and 7f need the host alone
  again. In 6b a second teardown red is a finding, not a retry.
- A red that needs a source change moves the head, and every part repeats.
- A red of 6a or 6b by time-to-caught-up in the K22 cells (`k22-leader-admission`, `k22-snapshot-import-1gib`) is read
  against the signed difference (leader commit minus the member's applied index) from the member logs before it is
  called a product red: the test's check is `abs(applied - commit) < 2000` with the commit read first, at about 9,000
  commits a second, so it can fail a member that is AHEAD of the earlier-read commit. The one-sided check is a test fix
  for after the cut. Source: `docs/status/2026-12/k515-resend-pause-20261223.md` on `claude/k515-resend-pause`.
- [K398](../k/K398.md): a red of the `fusermount3 -u` assertion of a fenced mount (`tests/test_k398_reformat.py`, seen
  once in `4c681f3d47`'s part 1) in the final run is a red, and is judged from its log. The harness's kill of mount "a" is
  expected by the cell; no part prints a count of kills; a kill of any other mount would not be seen by this gate. A
  printed count (or `Mount.close()` failing on a kill, branch `claude/k398-mount-close`) is on the after-the-cut list
  (the tech lead).

Parts 8, 8b and 9 take `fcstor008`, `009` and `011` by default from the merge of `claude/gate101-8b-servers`; part
9's `log.txt` first line says the mount and member hosts and whether each was given or defaulted. A unit in
`tests/test_gate101_scripts.py` refuses `fcstor010` in every `.py`, `.sh` and `.cmds` under `scripts/` and `tests/`, the
`Makefile` and `qualify_matrix.json` (comments apart). It does not scan what no part runs: the campaign folders `dw`,
`orcd`, `task-ey`, `task-gd`, `u3`, `k753` and `gate-budget` under `scripts/evidence/`, the by-hand cluster, measure,
stress and perf scripts under `tests/`, and itself. Part 9's other hand-given settings (`TAKEOVER_SLOT` among them) still
do not show in its run directory (after the cut).

## Notes

- **A.** `k106_accept_starved` (parts 2 and 3): a red counts as known only when the judge names its K538 end; any other
  end is a red, and the 40 runs before the parts are struck (tech lead, Dec 24). Judge proof at devel `05914b7589`, the
  current entry 60 times under each sanitizer (one build, then `EFS_SAN_ONLY=k106_accept_starved
  EFS_SAN_BUILD=<that build> bash tests/sanitizer_check.sh asan|tsan` per run, `p3_judge.judge()` on each red output): ASan (fcstor003) 55 passed, 5 K538; TSan (fstor007) 54 passed, 5 K538,
  1 other shape (note D). All 10 K538 reds were accepted and named, the other one refused. No K541 end came, so it left
  the judge (`d63219071e`): a K541 end in the final run is a red. One real output of each outcome, kept on ORCD:
  K538 accepted `~/orcd/scratch/efs/k106judge/070912-asan/red53.out` and `~/orcd/scratch/efs/k106judge/070912-tsan/red17.out`; refused `~/orcd/scratch/efs/k106judge/070912-tsan/red55.out`.
- **D.** The one other red (TSan run 55, `prlimit` scenario, "member 3 raising its flag did not happen in 10 s"). Member
  3 (`/data1/efs/runs/kj070912/c-08y7lgy6/n3.log` on fstor007) raised the flag from the real `EMFILE` at 13:05:08.680,
  90 ms after the leadership was put back on it, handed both groups over by .718 and cleared the flag at .720 on a
  successful `accept()`. The test's wait asks whether there are more "set" than "cleared" lines **now**, every 0.1 s, so
  it missed those 40 ms and ran out 50 s later (10 s, times 5 under a sanitizer): the server did its part, and a longer
  wait would not help. `live_conns` was 27 through `toggle`, 26 at the set and 24 at the clear, so connections of
  `toggle` were probably still closing when `prlimit` set the file limit, which let `accept()` succeed again at once
  (inference). Whether host load matters is not shown: no member log of a passing run was kept. 1 of the 55 TSan runs
  that reached `prlimit`, 0 of 55 under ASan. The repair is in `b8a6b004fa`: only `prlimit` also takes a "set" line
  written since before the limit was lowered; a scenario with a flag file waits as before; no time limit changed
  (`tests/test_k106_poke_wait.py` fails on the old wait and on the first repair). Not repaired: once under TSan the flag
  fell 20 ms after it rose, by a successful `accept()`, before any hand-over (`did not happen in 20 s`, kept store
  `/data1/efs/runs/kf082225/c-x8o1_ht7` on fstor007).
- **E.** The first repair (`2b11aa0a18`, an extra log read before every starved dial) failed far more often under TSan,
  mechanism unknown. Four test files on one TSan build on fstor007, 8 rounds in rotating order (`~/orcd/scratch/efs/k106fix/082225/four2.sh`,
  results in `four2.log`): old test 7 passed, 1 K538; old test plus only that read 3 passed, 4 K538, 1 early `EIO`;
  the first repair 2 passed, 6 K538; `b8a6b004fa`'s test file (run as `6cbcf0fcc2`) 8 passed, and 8 of 8 under ASan.
  The old test is red with K538 at times, so these 8 do not show a lower rate than its own.
  The early `EIO` (11.7 s, `put_fragments ... attempt 4 failed ... giving up`, kept store `c-4rpoloag`) is
  [K541](../k/K541.md)'s end (a), which note A's judge no longer accepts.
- **F.** The control socket is `$TMPDIR/efs-control-<16 hex>.sock` of the mount and must fit 107 bytes. The column is
  the longest one a part's cells make on the host in the command, computed from the part scripts and `qualify.py`
  (longest live gate: `k269-getattr-reuse`, `TMPDIR` `<store>/q3t/w/live/o/k269-getattr-reuse/run`; the k269 paths of
  `5a0d77ece3/p4/054640` and `p5/055621` are exactly these). A `/data1/efs/runs` store (node9900, node9901, fstor007,
  efs4) is 6 bytes longer than a `/data1/NN` one. 6a is 107 there and 6b 111, so both run on fcstor hosts (tech lead,
  Dec 24); 6b failed that way on node9900 (`177b41f64aed/p6b/114314`). The start check refuses 10c on fstor007 (112,
  computed; 10c is out of the run, D210, and never ran). Rows 1 to 3 and 7 are "plus harness directories not traced"
  (margin 23 bytes or more). 8, 8b and 9: passed whole on their hosts, names unchanged, `common.sh`'s `gate_main` not on
  their path.
- **G.** 6b's load. The whole pass `5a0d77ece3/p6b/054328` (fcstor004, 05:44-07:31) ran with `sar -q` 1-minute load
  mostly 9 to 18, peaks 29 and 52; `73b3bbaf1e/p6b/181532` (fcstor004, the day before) mostly 11 to 14, peak 26. In the
  trial at `e8898b7b5c49` (fcstor006, 11:50) the load was 90 before the cell started, 585 at 12:00 and 12 to 23 from
  12:04 with the cell doing the same work, while another session's hold there ended at 12:03. Several hundred is
  therefore not a property of 6b; where it came from is not shown.
