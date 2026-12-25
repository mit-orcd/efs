# The final 1.0.1 gate run: a plan (Dec 24, 2026)

For fable and the tech lead. A proposal: it changes no gate rule. Parts and scripts:
[release gate](../../how-it-works/release-gate-101.md), [freeze](alpha-1.0.1-freeze-20261223.md). `H` is the release head,
not yet chosen; devel was `9fb4f6b8eb` when this was brought up to date (Dec 24, about 12:15 EST). No schedule is given
until `H` is known. Parts 10b and 10c are out of the final run ([D210](../decisions.md)); the start check refuses 10c on
fstor007.

## What is open

| Open | What ends it |
|---|---|
| part 6b: passed whole at `e8898b7b5c` (13:31, `p6b/115007`, 100 minutes; started with `GATE_HOST=fcstor006`) | done; its line repeats at `H` |
| 7c and part 5 at the head | both have a whole trial at `177b41f64a` (below); the final run repeats them at `H` |
| parts 8, 8b, 9: passed whole and plain at `82ff6a06fe` (13:55, 14:03, 13:37; table below) | done; they land with `claude/gate101-8b-servers` |
| part 7b: passed whole at `9a7c37b3e9` (13:50, `p7b/134558`, fcstor003 alone); 7d and 7f passed whole at `656a9a2849` | done |
| 10a: red at `3bb04d3209` (K558); **decided** ([D213](../decisions.md)): K558's retry is repaired in 1.0.1 (`claude/k558-busy-retry` `304eb06196`); no judge | the joint head; then the trials and the final run below |
| the K475 print stall: **decided** (D213), repair landed (devel `fc76d414e1`) | in the joint head |

## Newest whole trial per part

Times are Dec 24, EST. Run directories follow `~/orcd/scratch/efs/gate101/<commit>/` (commit as in the run's path, 12
characters; 7e is on efs4 under `/data1/efs/runs/`). `†`: the trial is named **from the tech lead's reading**; its
`RESULT` and count lines were read back from the run directory (7e on efs4, read-only). A trial is not the final run.

| Part | Commit | Trial host | Host in the final run | Run directory | `RESULT` | Count line |
|---|---|---|---|---|---|---|
| 1 | `0effc12e35` | node9901 | fstor007 | `p1/052754` | passed 05:48; one FAIL, the known red [K388](../k/K388.md); 22 NOTRUN (below) | `TOTAL 1267 FAIL 1 NOTRUN 22` |
| 1, again | `05914b7589` | fcstor004 | fcstor004 | `p1/073323` | passed 07:57; one FAIL, the known red [K388](../k/K388.md); 14 NOTRUN (below) | `TOTAL 1267 FAIL 1 NOTRUN 14` |
| 1, with the K543 units | `656a9a2849` | fcstor004 | fcstor004 | `p1/122553` | passed 12:50; one FAIL, the known red [K388](../k/K388.md); 14 NOTRUN, by name the 14 below; both K543 units exit 0 (`p2 --small` of ours ran beside it 12:28-12:33) | `TOTAL 1271 FAIL 1 NOTRUN 14` |
| 1, AVX-512 | `ef639163c7` | fstor007 | fstor007 | `p1/130819` | passed 13:30; one FAIL, the known red [K388](../k/K388.md); 14 NOTRUN; `OVERBUDGET 13 HOSTLIMIT 2` (load 65 at start); both K543 units exit 0; `blake3_avx512` in `build.log` | `TOTAL 1271 FAIL 1 NOTRUN 14` |
| 1, before `H` (fable) | `8162a574b7` | fcstor004 | fcstor004 | `p1/151244` | passed 15:37; `1256 passed, 1 known red K388, 14 NOTRUN to be covered`; `OVERBUDGET 37 HOSTLIMIT 2`; load 1.70 at start | `TOTAL 1271 FAIL 1 NOTRUN 14` |
| 1b | `b79b111ba6` | fstor007 | fstor007 | `p1b/133302` | passed 14:05 (1959 s; no `Storage quota` refusal in its logs; `bash scripts/evidence/gate101/p1b.sh b79b111ba6a3`, default host; store `/data1/efs/runs/gp1b-b79b11-133302`) | `TOTAL 55 PASS=55 FAIL=0 NOTRUN=0` |
| 1c † | `656a9a2849` | fstor007 | fstor007 | `p1c/124816` | passed 12:50; about 2 minutes (also 05:50-05:52 at `a0512862ad`) | `p1c: 21 of 21 passed; failed 0; NOTRUN none` |
| 2 | `815a4bc7ca` | fcstor005 | fcstor005 | `p2/104518` | passed 11:01 | `VERDICT: PASS (183 run, 0 failed, 844s)` |
| 3 | `815a4bc7ca` | fcstor005 | fcstor005 | `p3/110247` | passed 11:32, allowed `tsan_tsd_destructor` NOTRUN | `p3: 175 passed, 1 NOTRUN by the committed list` (176 expected) |
| 4 | `8d2136228f` | node9900 | node9900 | `p4/131140` | passed 14:31 (80 min, alone; `bash scripts/evidence/gate101/p4.sh 8d2136228f2d node9900`; store `/data1/efs/runs/gp4-8d2136-131140`; socket 103 of 107; `/data1` 32% after); one SKIP inside a gate, `posix-extras` `mmap_write_read` (`ENODEV`, the documented limit) | `gates selected 28, passed 28, failed 0, NOTRUN 0` |
| 5 | `177b41f64a` | node9901 | node9901 | `p5/112558` | passed 12:45; the one SKIP is `posix-extras` `mmap_write_read` (the tech lead). Evidence: the run directory `177b41f64aed/p5/112558/` (`result.txt`, `log.txt`, `qualify.out`; `q3r/o/`: `run.json`, `gates/`, `summary-draft.md`, `SHA256SUMS`); its store `/data1/efs/runs/gp5-177b41-112558` is on Mike's deletion list | `gates selected 29, passed 29, failed 0, NOTRUN 0` |
| 6a | `177b41f64a` | node9900 | node9900 | `p6a/111440` | passed 11:16 | `k22-leader-admission: reps asked 3, passed 3` |
| 6b | `e8898b7b5c` | fcstor006 | fcstor006 | `p6b/115007` | passed 13:31 (100 min) | `k22-snapshot-import-1gib: reps asked 1, passed 1` |
| 6c | `177b41f64a` | node9900 | node9900 | `p6c/112444` | passed 11:43 | `K106: runs asked 30, ran 30, passed 30` |
| 6d | `177b41f64a` | node9900 | node9900 | `p6d/114528` | passed 11:47 (script of `b251880880`, the counting one) | k109 four forms: 4/4/4, 2/2/2, 2/2/2, 1/1/1 (asked, reached, passed) |
| 6e | `177b41f64a` | node9900 | node9900 | `p6e/111844` | passed 11:24 | `K111 arm 3: reached 60 of 60 run`, `arm 5: reached 60 of 64 run`, failures 0 |
| 7a † | `ec738a6110` | fcstor006 | fcstor006 | `p7a/105102` | passed 11:17 | lines `k503-rate` 2/2, `k503-compact` 4/4, `k503-memory` 1/1 |
| 7b | `9a7c37b3e9` | fcstor003 | fcstor003 | `p7b/134558` | passed 13:50 (about 5 min) | lines `k518-frozen` reached 5 (the row asks 3 to 5), passed 5; `k500` 2/2 |
| 7c | `177b41f64a` | fcstor003 | fcstor003 | `p7c/112604` | passed 11:49 (the lead's list had it running) | every line passed but `k501-mounted NOTRUN: reached 0 of 10` (the row passes by its units) |
| 7d | `656a9a2849` | fcstor005 | fcstor005 | `p7d/123804` | passed 13:10 | 8 lines, all passed (`k475` 12 of 12 reached, `k520-waiters` 42 of 42) |
| 7e † | `ec738a6110` | efs4 | efs4 | `gp7e-ec738a-105250` | passed 10:56 | `k508 passed: reached 2 of 2, passed 2 of 2`; `stop` reached in 4 of 10 tries, `delete` in 3 of 10, wrong 0 |
| 7f | `656a9a2849` | node9900 | node9900 | `p7f/123757` | passed 13:08 | line `k465-pairs` reached 10 of 10, passed 5 of 5 |
| 8 | `82ff6a06fe` | fcstor006 | fcstor006 | `p8/g101p8-82ff6a06-133814` | passed 13:55 | `COUNT p8: steps asked 11, passed 11`; the three 1.0 sums OK |
| 8b | `82ff6a06fe` | fcstor006 | fcstor006 | `p9/g101p9-82ff6a06-135606` | passed 14:03 | `COUNT p8b: steps asked 5, passed 5`; the three 1.0 sums OK |
| 9 | `82ff6a06fe` | fcstor006 | fcstor006 | `p9/k475-20261224-133142` | passed 13:37 | `K475 take-over: PASS (9 of 9 arms passed)`; mount and members defaulted |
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
| 1 | `f2fbaf0516` 12:25 | `ef639163c7` (fstor007), `656a9a2849` 12:25 | newer | no (`p1/130819`; fcstor004: `p1/122553`) | only on its own new run directory | yes, as every run does |
| 1b | `f2fbaf0516` 12:25 | `b79b111ba6` (14:05) | the trial is at `b79b111ba6`; see the list to `9ca8cdc68c` below (only `test_gate101_scripts.py`) | no (`p1b/133302`) | only on its own new run directory | yes, as every run does |
| 1c | `68decf2c21` 12:25 | `656a9a2849` 12:48 | newer | no (`p1c/124816`) | only on its own new run directory | yes, as every run does |
| 2, 3 | `68decf2c21` 12:25 | `815a4bc7ca` 10:45, 11:02 | 2: OLDER: `Makefile`, `common.sh`, `p2.sh`. 3: OLDER: `Makefile`, `common.sh`, `p3.sh`. Can alter: the build only: two more programs under each sanitizer; the mount-root line was already in both `run.sh` | no (`--small` at `656a9a2849` built both programs: `p2/122848` on fcstor004, `p3/122841` on node9900) | only on its own new run directory | yes, as every run does |
| 4 | `68decf2c21` 12:25 | `8d2136228f` 13:11 | none to `9ca8cdc68c` (list below) | no (`p4/131140`) | only on its own new run directory | yes, as every run does |
| 5 | `68decf2c21` 12:25 | `177b41f64a` 11:26 | OLDER: `Makefile`, `common.sh`, `p5.sh`. Can alter: none | no | only on its own new run directory | yes, as every run does |
| 6a, 6c, 6e | `68decf2c21` 12:25 | `177b41f64a` 11:14, 11:24, 11:18 | 6a: OLDER: `Makefile`, `common.sh`, `p6a.sh`. 6c, 6e: OLDER: `Makefile`, `common.sh`. Can alter: none | no | only on its own new run directory | yes, as every run does |
| 6b | `68decf2c21` 12:25 | `e8898b7b5c` 11:50 | `Makefile`, `common.sh`, `p6b.sh` changed up to devel `831fc6cb0a` (the 13 files of the part; no `src` or other test file it reads). None alters what runs: the `Makefile` line adds two units to `test-bins`, which 6b does not build; the other two move the start check to the cell's deeper TMPDIR (105 bytes at this store, under 107) | no (`p6b/115007`) | only on its own new run directory | yes, as every run does |
| 6d | `68decf2c21` 12:25 | `177b41f64a` 11:45 (launched with `p6d.sh` of `b251880880`) | OLDER: `Makefile`, `common.sh`, `p6d.sh`. Can alter: none | no | only on its own new run directory | yes, as every run does |
| 7a, 7c, 7e | `68decf2c21` 12:25 | `ec738a6110` 10:51, `177b41f64a` 11:26, `ec738a6110` 10:52 | 7a, 7e: OLDER: `Makefile`, `common.sh`, `p7e.sh`. 7c: OLDER: `Makefile`, `common.sh`. Can alter: none (`p7e.sh`: a release run's refusal only; 7a does not run it) | no | 7a, 7c: only on the run directory. 7e: `p7e.sh` copies the source to `/data1/efs/src/<commit>-k508plain` only if absent and builds in it | 7a, 7c: yes. 7e: yes, built fresh (290 compile lines) |
| 7b | `68decf2c21` 12:25 | `9a7c37b3e9` 13:45 | the trial is at devel's head `9a7c37b3e9` | no (`p7b/134558`) | 7b, 7d: only on the run directory. 7f: `pair_load.sh` extracts `t-<sha>` under a shared `pairload/` only if absent; `build_arm.sh` runs `make libfuse` and `make` in it | 7b, 7d: yes. 7f: libfuse installed and both trees compiled whole (344 and 310 lines); the 1.0 tree's extraction was skipped (earlier runs had made it) |
| 8 | `2360246108` 05:07 | `82ff6a06fe` (13:55) | the trial is at the `claude/gate101-8b-servers` head | no (`p8/g101p8-82ff6a06-133814`) | the 1.0 tree is a fixed, already built directory that `gate.sh` never builds | reused (binaries of Dec 23 16:15), as every run will |
| 8b | `2360246108` 05:07 | `82ff6a06fe` (14:03) | the trial is at the `claude/gate101-8b-servers` head | no (`p9/g101p9-82ff6a06-135606`) | as part 8 | reused, as every run will |
| 9 | `9f4ead0934` 04:23 | `82ff6a06fe` (13:37) | the trial is at the `claude/gate101-8b-servers` head | no (`p9/k475-20261224-133142`) | `takeover.sh` builds only if `$BIN/built` is missing (per host and commit) | built fresh: the four trees' `build.log` are of 05:53 to 05:55, after the 05:52 start |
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
The 1.0 side loads the same private `~/efs/libfuse/3.18.3` as the new side; no sum is checked for it (fable).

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

**Part 8's `SMALL`:** its runner (`compat101/gate.sh`) records no `SMALL` field in `run.sh` or the log, so "whole"
rests on the call without `--small` and `COUNT p8: steps asked 11, passed 11` (13:55, `p8/g101p8-82ff6a06-133814`).
Recording it is an after-the-cut item, with the typed line.

**8b** has no `SMALL` field either (same runner), so "whole" is the call without `--small` and 5 of 5 steps; its run
directory is `~/orcd/scratch/efs/gate101/82ff6a06fe64/p9/g101p9-82ff6a06-135606/` (the runner numbers 8b as step 9).

**Under the running 10a** (`3bb04d3209` to `9ca8cdc68c`) three files landed, none of which 10a runs:
`scripts/evidence/compat101/gate.sh`, `scripts/evidence/k475/takeover.sh`, `tests/test_gate101_scripts.py`.

**Devel `9a7c37b3e9` to `fc692757f9`:** `git diff --name-only` gives ten files: `docs/release-notes/alpha-1.0.1.md`,
`docs/status/2026-12/killed-creator-cell-20261224.md`, `docs/status/2026-12/lock-vanished-waiter-20261224.md`,
`docs/status/k/K557.md`, `docs/using/alpha-1.0-posix.md`, and `cell.py`, `killed_creator.py`, `lock_fence.py`,
`lock_vanished.py`, `stat_behind_parked.py` under `scripts/evidence/setattr-stale/`. No part executes or sources any of
them (`git grep setattr-stale` over `scripts`, `tests`, `src` and the `Makefile` finds nothing outside that directory).
Static unit tests that scan `scripts/` or the K pages do read them; those run in part 1, at the final head.

**The rest of Dec 24 (fable's ruling).** Until `H`, devel moves only by `docs/` and by scripts no part runs; each landing
names the scanning units run on its merge. `H` then differs from the trials' heads by a known list, and the final run's
part 1 is the first whole pass over it. Part 1 is not owed again for that list; one static pass stands for it.

**Static pass again at `9ca8cdc68c`** (fcstor005, 14:10 to 14:11): the same 12 files and `make docs-check`, all rc 0;
`test_gate101_scripts.py` ran its 17 checks.

**Static pass at `3bb04d3209`** (fcstor005, 10a's host, Python 3.9.25, 14:06 to 14:07, shared hold, no daemon, no mount):
rc 0 each for `tests/test_` `candidate_run`, `cli_docs`, `declaration_gate_handler`, `env_inventory`, `gate101_scripts`,
`k_register`, `live_protocol_version`, `live_ticketed_put`, `make_test_recipe`, `status_index_bounds`, `tests_for`,
`tmpdir_hygiene` (`.py`), and for `make docs-check`. **How the list was found:** every `tests/test_*.py` and
`tests/faults/test_*.py` (1015 files) was searched for `listdir`, `iterdir`, `scandir`, `glob`, `rglob`, `walk`,
`git ls-files`, `ls-tree`, `find` and the names of the doc checkers, keeping those that also name `scripts` or `docs`, plus
the units that run an enumerating script under `scripts/`; the hits were read and those that only list their own
temporary or mount directories dropped. Not run: `test_code_graph.py` (developer-only, needs graphify, not in
`make test`) and `test_env_removed.py` (starts `efsd` and `efs-fuse`). The `Makefile` has no static group by name.

**What `H` = `9ca8cdc68c` differs by from each part's trial head** (`git diff --name-only <trial> 9ca8cdc68c`, reduced to
the files the part runs or sources, plus any `src/` or `include/` file, and for the unit parts any `tests/` file). U is
`tests/test_gate101_scripts.py`, R is `tests/test_make_test_recipe.py`.

| Part | Trial head | Changed files the part runs | Other changed files |
|---|---|---|---|
| 1 (fcstor004) | `656a9a2849` | U | 16 |
| 1 (AVX-512) | `ef639163c7` | U | 15 |
| 1b | `b79b111ba6` | U | 15 |
| 1c | `656a9a2849` | U | 16 |
| 2 | `815a4bc7ca` | `Makefile`, `common.sh`, `p2.sh`, U, R | 31 |
| 3 | `815a4bc7ca` | `Makefile`, `common.sh`, `p3.sh`, U, R | 31 |
| 4 | `8d2136228f` | none | 16 |
| 5 | `177b41f64a` | `Makefile`, `common.sh`, `p5.sh` | 23 |
| 6a | `177b41f64a` | `Makefile`, `common.sh`, `p6a.sh` | 23 |
| 6b | `e8898b7b5c` | `Makefile`, `common.sh`, `p6b.sh` | 22 |
| 6c | `177b41f64a` | `Makefile`, `common.sh` | 24 |
| 6d | `177b41f64a` | `Makefile`, `common.sh`, `p6d.sh` | 23 |
| 6e | `177b41f64a` | `Makefile`, `common.sh` | 24 |
| 7a, 7e | `ec738a6110` | `Makefile`, `common.sh`, `p7e.sh` | 28 |
| 7b | `9a7c37b3e9` | none | 14 |
| 7c | `177b41f64a` | `Makefile`, `common.sh` | 24 |
| 7d, 7f | `656a9a2849` | none | 17 |
| 8, 8b, 9 | `82ff6a06fe` | none | 13 |
| 10a | `3bb04d3209` | none | 3 |

The list was expected to be empty and is not for the older trials. What the changes are: the `Makefile`'s `test-bins`
line (two K543 units; from `5ae80a0403` also their build rules and `test_k106_poke_wait.py` in the unit list);
`common.sh`'s start check and release-run refusals; in the `pN.sh` files the deepest-TMPDIR line, a release-run refusal
and the D117 mount line (parts 2 and 3; already in their trials' `run.sh`); U and R are unit files of parts 1 to 3, run
on Linux at `9ca8cdc68c` by the static pass. Part 4's row is `p4/131140`, which replaces the pass at `5ae80a0403` (older `src/kv/` code). `src/` and `include/`
are unchanged from `177b41f64a` to `9ca8cdc68c`.

### Why the rows with changed files are not owed (fable read their diffs)

1. The pre-start rows (the `Makefile`'s `test-bins` line; `common.sh`'s `GATE_OVERRIDDEN` refusal and `GATE_DEEPEST` start
   check; `p5.sh`/`p6a.sh`'s `GATE_DEEPEST` line; `p7e.sh`'s release-run refusal) extend the 6b reading: before the start,
   can only refuse.
2. Two are not of that shape and stand for another reason. `p2.sh` and `p3.sh` gained the D117 line: it changes where the
   run mounts. It stands because the trials' own `run.sh` carry that line, lines 143-145 of both
   `~/orcd/scratch/efs/gate101/815a4bc7ca25/p2/104518/run.sh` and `.../815a4bc7ca25/p3/110247/run.sh`:
   ```
       case $STORE in
           /data1/[0-9][0-9]/*)
               export EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID;
               mkdir -p $EFS_MOUNT_ROOT
   ```
   `p6d.sh` gained `gate_count_k109` and its call, a judge that runs after the cell and can fail the part. It stands
   because 6d's trial was launched with that script and printed its four lines
   (`177b41f64aed/p6d/114528/log.txt`):
   ```
   COUNT k109 [--runs 3 --refused 1]: asked 4, reached 4, passed 4
   COUNT k109 [--park --runs 1]: asked 2, reached 2, passed 2
   COUNT k109 [--sigstop --runs 1]: asked 2, reached 2, passed 2
   COUNT k109 [--silent2]: asked 1, reached 1, passed 1
   ```
   `p6a.sh` and `p6d.sh` carry the D117 line without effect on node9900 (`STORE` is not under `/data1/NN`).

### Who books and starts each part at `H`

Each part books its own host (`common.sh:163`), and a release run refuses a caller-set `GATE_CHECKOUT`. The tracker
grants a second checkout by the holding session: it answers 200 and keeps the one hold, with the newer activity and
purpose. So the sessions that start the parts pre-hold the hosts an hour before `H`, and **nobody else starts a
part**. The sessions below are the ones whose trials the tracker shows: proposed, the tech lead confirms.
`277c4315` is this page's session, `bac30908` parts 5 and 4's, `2134454c` part 7's.

| Part | Starting session | Host(s) | Activity | Hold | hold is shared during |
|---|---|---|---|---| --- |
| 1 (AVX-512), 1b, 1c | `local_bac30908` | fstor007 | cluster | shared | 1 (AVX-512), 1b, 1c |
| 1 again | `local_277c4315` | fcstor004 | cluster | shared | 1 again |
| 2, 3, 10a | `local_277c4315` | fcstor005 | cluster | shared | 2, 3, 10a |
| 4 | `local_2134454c` | node9900 | performance | **alone** | none |
| 5 | `local_bac30908` | node9901 | performance | **alone** | none |
| 6a, 6c, 6d, 6e | `local_277c4315` | node9900 | cluster | shared | 6a, 6c, 6d, 6e |
| 6b | `local_277c4315` | fcstor006 | cluster | shared | 6b |
| 7a | `local_2134454c` | fcstor006 | performance | **alone** | none |
| 7b | `local_2134454c` | fcstor003 | performance | **alone** | none |
| 7c | `local_2134454c` | fcstor003 | cluster | shared | 7c |
| 7d | `local_2134454c` | fcstor005 | cluster | shared | 7d |
| 7e | `local_2134454c` | efs4 | cluster | shared | 7e |
| 7f | `local_2134454c` | node9900 | performance | **alone** | none |
| 8, 8b | `local_277c4315` | fcstor006; servers fcstor008, 009, 011 | cluster | shared | 8, 8b |
| 9 | `local_277c4315` | fcstor006; members fcstor008, 009, 011 | cluster | shared | 9 |

**Order and pre-holds (fable's ruling).** A hold has no end time, and a second checkout by the same session **rewrites the
hold's activity** (alone becomes shared and back; tried by the tech lead on fcstor009). So:

1. Each host's chain runs its **alone** parts first; no part's command line changes. fcstor006: 7a, then 6b, 9, 8, 8b (6b
   starts 26 minutes later; the chain stays 163 minutes). node9900: 4, 7f, then 6a, 6c, 6d, 6e. fcstor003: 7b, then 7c.
   The order within a chain is not something a trial proved: each part was tried by itself.
2. The sessions that start the parts pre-hold the hosts an hour before `H`, with the first part's activity; the part's own
   checkout (`common.sh:163`) meets its own hold. On node9900 and fcstor006 the alone parts are one session's and the rest
   another's, so the second books when the first releases.
3. Lanes stay off the gate hosts from an hour before `H` until the tech lead says the run has ended (each lane told by
   name). The tech lead reads the held list before each part's start; a foreign hold means the launcher waits. A lane
   appearing on fcstor006 during 6b: the K22 reading rule applies to a red, nothing else is excused.
4. After the cut: a tracker hold that only widens, or a gate flag. A suggestion for the tracker's owner, not ours to
   change.

**Tried (14:19, fcstor005, this page's session, same activity as its hold):** `checkout.sh` exited 0 with the tracker's
200 reply and did **not** print `checkout: already held by this session`; that line is for a 409, which did not happen.
No part's log can show either, because `common.sh:163` sends the reply to `/dev/null`. 7b today went own checkout first:
its session (`local_2134454c`) reports its own `checkout.sh` granted on fcstor003 (18:45 tracker time, performance,
alone) and `p7.sh b` then starting with no refusal. After the cut: the part's log records the checkout's reply.

> **WARNING: only `common.sh` reads `GATE_DRY`.** `p8.sh`, `p8b.sh` and `p9.sh` ignore it and **would really start**.
> Nobody passes `GATE_DRY` to those three.

**A rule of the run: local devel stays exactly at `H` from the naming of `H` until the last part has started.** A release
run first runs `check_rows.py --release H` over all rows of `part7-rows.tsv`, whichever the part; every row names
`devel`, so if devel moves past `H` every row stops and no part starts (read from the script, not run). Both of the
answers still open with the user are acted on before `H`.

**`H` = the commit that contains this line's page** (devel's head after the page's last merge), not a sha written here:
the page's last commit before the run is itself part of `H`.

## Part 10a is RED (Dec 24): `K387C`, not void

`RESULT p10a 3bb04d32091a failed TRIAL, rows not checked (rc 1, 14:38)`, fcstor005, `SMALL=0`,
`COUNT p10: 41 items, PASS 40, FAIL 1, NOTRUN 0`. The one item: `K387C` rc 1,
`K387 gate: FAIL restart: a writer call failed`. One call: mount 7, writer 3, `fsync()` `EIO` after 3.05 s (`ops-7.json`).
The connection limit was reached (12 of 12 mounts); the twelve-mount half passed. Mount log `w7-gate-1.log` (times UTC):
```
19:09:22.104Z report-resolve id=eb1da0bf/1/18f44638f6d9495c:516 ino=147457 recs=8 rc=-13 sent=1: outcome not known; same-identity lookup for 30000 ms
19:09:22.105Z report-resolve ... ino=147457 outcome=partial rc=-14 first_rc=-13 from=1 queries=1 resends=0 none=0/0 ms=0 over=no stuck=147457:7 ... why=masked-base
19:09:22.897Z report-sync-fail ino=147457 stage=report total_ms=1196 wait_ms=0 flush_ms=0 resolved_stale=0 rc=-13
19:09:22.897Z efs-fuse fsync: resource busy (efs_rc=-13) ino=147457 off=0 len=0
```
**The host was shared:** at the cell's start (14:07:33 local) three `efsd` of another session's ThreadSanitizer run were up
on fcstor005; at its end, none. Not established: the cause, or whether load played a part. **Nothing rerun; read first**
(read by the K527 session). Kept: `/data1/12/gp10a-3bb04d-140442/c/tcp/k387`, log `c/tcp/logs/K387C.log`.

**The read:** the `REPORT` was refused STALE, not busy; the replay was tried twice and each try ended on one BUSY from the
delegation query (`inode_rpc.c:5659-5660`); the mask is the cell's own `O_TRUNC` round; `resource busy` in the quoted log
is not the cause.

**fable's ruling after the read** ("a 1.0 limit" is withdrawn since: whether 1.0 reaches it is not determined), row
[K558](../k/K558.md): `fsync()` `EIO` within seconds when leadership moves
while the mount replays a record refused STALE after the file's own `O_TRUNC`; the replay's delegation query
(`inode_rpc.c:5659-5660`) returns one BUSY at once. The rerun to learn is dropped. **Decided since (the user, D213): both repairs go into 1.0.1**, the print stall (landed, `fc76d414e1`) and K558's retry
(`claude/k558-busy-retry`, being built). So **10a runs with no judge**: `claude/gate101-p10a-judge` is not landed, and a
red `K387C` ends the part. 10a's whole run at `b2e704eded` (`p10a/161949`, fcstor005 held alone, no foreign `efsd` at
start) is a data point on K558's rate, not a trial for `H`.

### Every earlier restart-arm run with the K387 fix that the pages and kept logs show

12 mounts, limit 128, member 3 restarted under load. "Failed" is failed writer calls.

| When (Dec) | Host, shared? | Source | Runs | Writer calls per run | Failed | Record |
|---|---|---|---|---|---|---|
| 23 | node9901, shared | landing head `434bd8121c` | 3 | 86,440; 90,630; 79,290 (sum 256,360) | 0, 0, 0 | [landing page](k387-landing-gate-20261223.md) |
| 23 | fstor007 | joined final `7bc9137aae` | 3 | not stated | 0, 0, 0 | landing page, two-copy rounds |
| 23 | fstor007 | trial `25ae5e1746` (without K502's half) | 3 | not stated | 0, 0, 0 | same |
| 23 | fstor007 | `248eede334`, as `gate.sh` | 1 | 86,265 | 0 | landing page |
| 23 | node9900, alone | final source `56113a5b2c` | 3 | 94,295; 73,955; 98,300 | 0, 0, 0 | landing page, restart cell on the final source |
| 23 | node9900, alone | trial `25ae5e1746` | 3 | 89,230; 91,480; 95,230 | 0, 0, 0 | same |
| 24 02:35 | fcstor005, 3 foreign `efsd` at start | `74e7813844` (10a trial) | 1 | 45,420 | 0 | `/data1/07/gp10a-74e781-022958/c/tcp/logs/K387C.log` |
| 24 05:54 | fcstor005, 9 foreign `efsd` start and end | `f6af3d6335` (10a trial) | 1 | 39,495 | 0 | `/data1/12/gp10a-f6af3d-054832/c/tcp/logs/K387C.log` |
| 24 14:10 | fcstor005, 3 foreign `efsd` at start | `3bb04d3209` (10a) | 1 | 41,640 | **1** | `/data1/12/gp10a-3bb04d-140442/c/tcp/logs/K387C.log` |

So 19 runs without a failed call before this one, and one failed call in the 20th; the sources differ, so this is not one
rate. Base (without the fix) failed 188 to 271 calls a run. Looked for `gp10a`/`gp10c` logs on fcstor004, fcstor005 and
fstor007 only; other kept runs may exist. **`src/` between the last green (`f6af3d6335`) and this red is not the same:**
`src/client/efs_fuse/main.c` (the K484 session retry and others), `src/kv/kv_compact.c`, `kv_lsm.c`, `kv_lsm_internal.h`,
`kv_seg.c` (K543).

The two earlier 10a trials on fcstor005 ran beside 3 and 9 foreign `efsd` and their `K387C` passed, so foreign daemons do
not distinguish the red run.

**The count with read-back** (another session, fcstor003 alone, a stamped copy of the cell; its figures as the tech lead
gave them): after 9 runs, 0 `fsync()` `EIO` in 314,241 writer calls. Two other shapes were seen, both now read: the `open(O_CREAT|O_TRUNC)` `EIO` after 15.45 s is **K510**
(`SETATTR`'s fixed 8 s; logged as `reply-eio call=ll_setattr_run ms=8001`); the 2 `read()` `EIO`
`decode error (efs_rc=-9)` in 62,848 read-backs (both right on a retry 5 s later, no wrong byte) are a reachability
error with all three fragments stored, seen only under the connection cap so far; its row K559 is owed.

### Running the restart arm alone

`gate.sh` has no option for it. The cell runs alone without changing a committed script, from the root of a throwaway copy
of the tree, with `gate.sh`'s own cap edit and build (not run here):
```
sed -i 's/define EFS_SERVER_MAX_CONNS 4096/define EFS_SERVER_MAX_CONNS 128/' src/server/server_internal.h
make -j16 efsd efs-fuse efs-mgmt tests/faults/efsd
D=<new directory on the data volume>; mkdir -p $D/stores
EFS_STORE_ROOT=$D/stores TMPDIR=$D/stores K387_MOUNTS=12 python3 scripts/evidence/k387/limit_restart_cell.py gate 1 $D/rt
```
The cell's exit status does not judge failed calls: read `"writer_failed_calls": 0` in its `RL CELL` line, and
`node-full: node=` in `w*-gate-1.log` for the reach. For 20 runs: one build, a new `D` each time (the count reads every
`ops-*.json` under its output directory).

**Parts 3 (and 2) may print `allowed: … known red K538` for `k106_accept_starved`; a `k106` red that `named()` does not
name ends the part.** Both parts use the same judge (`p3_judge.py`; `p2.sh` calls it with `asan`). The one measured chance
is for one such shape, a failed call back before 30 s (K541, not accepted): 1 in 34 read-bearing ThreadSanitizer runs on
Dec 24. Any other shape `named()` does not know ends the part too; no figure for those (read from the script, not run).

**Part 1's `OVERBUDGET` is the host's:** 37 entries in `p1/151244`, 35 in `p1/122553` (`656a9a2849`), both on fcstor004,
the same 35 in both with close times; the two more are just over (`test_k122_same_chunk.py 4k-disjoint` 20.5 of 20 s,
`test_k225_patched_image.py` 8.6 of 8.25 s; no seconds are listed for them in the earlier run). fstor007's `p1/130819`
had 13. `OVERBUDGET` does not change the verdict.

## The static pass, redefined (fable): the recipe's lines that run no built binary and start no daemon or mount

The list is [gate101-static-lines-20261224.txt](gate101-static-lines-20261224.txt), one command a line: the recipe's
**151** such lines (151 of 151) plus `make docs-check`, 152 in the file. **At `8162a574b7d3`: found 151, run 151, all rc 0** (fcstor005, unbuilt clone,
Dec 24 from 15:20), and `make docs-check` rc 0 (15:13 to 15:18). A docs landing from now names this list's result. Run each
line from the tree's root.

How the 151 were found, by what each line executes, not by its name: all 799 script lines of the `make test` recipe (with
its `test-*` prerequisites and `$(MAKE)` sub-targets) ran on an unbuilt tree with a compiler wrapper that records every
run of a program it linked, and every shared library it built. 599 ran something they built; 44 failed for want of a built
binary, `libefs.a`, a store directory or (two) a compile of their own; 5 reported NOTRUN; 151 passed having run nothing
built. The recipe's other 135 lines are binaries and compiles. Not seen by this: a compiler called by an absolute path.
An earlier list of this pass (162, `make docs-check` included) was drawn from the scripts' text and held 10 lines that run a binary they compile.
`tests/test_make_test_recipe.py` is a `test-long` line, not in this list.

## How each part runs in the final run

Commands are under `scripts/evidence/gate101/`, each with `GATE_RELEASE=H` and the session's own id; on fcstor hosts
also `GATE_SLOT=NN` (a data slot the run may use, never `m1` or `m2`). Hold: `alone` is the tracker's `performance`,
`shared` is `cluster`; one part at a time on a host. The socket column is for the host in the command (note F).

| Part | Line at `H` | Host | Hold | Ports | Socket path, bytes (margin to 107) |
|---|---|---|---|---|---|
| 1 | `p1.sh H fstor007` | fstor007 | shared, TCP | the tests' own | 80 (27) |
| 1, again | `GATE_SLOT=09 p1.sh H fcstor004` | fcstor004 | shared, TCP | the tests' own | 74 (33) |
| 1b | `p1b.sh H` | fstor007 | shared, TCP | the tests' own | 80 (27) |
| 1c | `p1c.sh H` | fstor007 | shared, both | the tests' own | 72 (35) |
| 2 | `GATE_SLOT=07 p2.sh H fcstor005` | fcstor005 | shared, TCP | the tests' own | 77 (30) |
| 3 | `GATE_SLOT=07 p3.sh H fcstor005` | fcstor005 | shared, TCP | the tests' own | 77 (30) |
| 4 | `p4.sh H node9900` | node9900 | **alone**, TCP | 18900, 18940 up, soak 19820 up | 103 (4) |
| 5 | `p5.sh H` | node9901 | **alone**, RDMA (three steps TCP) | as part 4 | 103 (4) |
| 6a | `p6a.sh H node9900` | node9900 | shared, TCP | the SIT harness's | 107 (0) |
| 6b | `GATE_HOST=fcstor006 GATE_SLOT=09 p6b.sh H` | fcstor006 | shared, TCP | the test's own | 105 (2) |
| 6c | `p6c.sh H node9900` | node9900 | shared, TCP | the test's own | 86 (21) |
| 6d | `GATE_HOST=node9900 p6d.sh H` | node9900 | shared, TCP | 19760-19799 | 90 (17) |
| 6e | `GATE_HOST=node9900 p6e.sh H` | node9900 | shared, TCP | 19600-19800; not beside 10a | 72 (35) |
| 7a | `GATE_SLOT=10 p7.sh a H fcstor006` | fcstor006 | **alone**, TCP | the cells' own | 77 (30) |
| 7b | `GATE_SLOT=10 p7.sh b H fcstor003` | fcstor003 | **alone**, TCP | the cells' own | 78 (29) |
| 7c | `GATE_SLOT=10 p7.sh c H fcstor003` | fcstor003 | shared, TCP | the cells' own | 77 (30) |
| 7d | `GATE_SLOT=10 p7.sh d H fcstor005` | fcstor005 | shared, TCP | the cells' own | 77 (30) |
| 7e | `p7.sh e H` | efs4 | shared, TCP | the cell's own | 75 (32) |
| 7f | `p7.sh f H` | node9900 | **alone**, RDMA | the cell's own | 81 (26) |
| 8 | `p8.sh H` | fcstor006 | shared, TCP | 23601-23603 | not computed |
| 8b | `p8b.sh H` | fcstor006 | shared, TCP | 23601-23603 | not computed |
| 9 | `p9.sh H` | fcstor006 | shared, RDMA | 18620-18629 | not computed |
| 10a | `GATE_SLOT=12 p10a.sh H fcstor005` | fcstor005 | shared, TCP | 19600, 19650; not beside 6e | 75 (32) |

**Part 4's host: node9900**: its whole trial `p4/131140` passed there (14:31, alone, socket margin 4).

**The AVX-512 host.** node9901 returns for the final run only once Mike has answered the deletion list (15 directories
asked). If not, the final run's part 5 needs its host decided again (branch B below: a part 5 trial on node9900 alone; no other part needs node9901).

Before any part starts: every branch or sha a row of `part7-rows.tsv` names is in `H`. After the last part:
`scripts/evidence/gate101/compare-builds.sh` over every part's host, then release the holds.

### Known firsts

1. The final run's part 1 on fcstor004 runs the 12-line-longer unit in `tests/test_gate101_scripts.py` for the first
   time on that host. It is green on the Mac and has no host dependence; fable accepts it as a known first, with no second
   fcstor004 trial. Part 1 on fstor007 at devel's head runs it.
2. (No longer a first: part 9's plain run on its default mount passed at 13:37.)
3. At `H` the start check measures the cells' deeper TMPDIR for 6b (105 of 107 bytes), 5 (103) and 6a (107, margin 0)
   for the first time by the script itself: it came with `9fb4f6b8eb` (12:00), and those trials started earlier (6b 11:50,
   5 11:25, 6a 11:14; their commits have no `GATE_DEEPEST`). The figures are
   printed by the script's own check, called alone; the strings come from `common.sh`'s own lines 142-148 and each part's
   `GATE_DEEPEST` line. The call (`bash` on it, from the repository root; nothing is created):
   ```
   G=scripts/evidence/gate101; . $G/common.sh; C12=$(git rev-parse --short=12 devel)
   for a in "p6a node9900" "p6b fcstor006" "p5 node9901"; do set -- $a; part=$1
     store_tpl=$(curl -s "$GATE_TRACKER/api/host" | /usr/bin/python3 -c "import json,sys;print([h for h in json.load(sys.stdin) if h['name']=='$2'][0]['store_root'])")
     GATE_SLOT=09
     eval "$(sed -n '142,148p' $G/common.sh | sed 's/^ *local runid; //;s/^ *local run=/run=/')"
     eval "$(grep '^GATE_DEEPEST=' $G/$part.sh)"
     echo "$part $2:"; gate_sun_check "$STORE$GATE_DEEPEST"
   done
   ```
   It printed (devel `9a7c37b3e9`; the run id is the clock at the call):
   ```
   p6a node9900:
   sun_path check ok: control socket path 107 bytes (limit 107), TMPDIR /data1/efs/runs/gp6a-9a7c37-134200/tmp/efs-x6-k22-leader-admission-XXXXXX
   p6b fcstor006:
   sun_path check ok: control socket path 105 bytes (limit 107), TMPDIR /data1/09/gp6b-9a7c37-134200/tmp/efs-x6-k22-snapshot-import-1gib-XXXXXX
   p5 node9901:
   sun_path check ok: control socket path 103 bytes (limit 107), TMPDIR /data1/efs/runs/gp5-9a7c37-134200/q3r/w/live/o/k269-getattr-reuse/run
   ```
   6a's 107 of 107 is exact: the check refuses above 107. Every component has a fixed length: the store root,
   `gp6a-`, six of the commit, six digits of time (`common.sh:142-143`), `/tmp/efs-x6-k22-leader-admission-` with
   `mktemp`'s six characters (`x6/run_cmds.sh:22`), and `/efs-control-` with 16 hex digits and `.sock`
   (`client/stop_control.h:107`, `%016llx`). That path has fitted once: the trial `p6a/111440` (passed) mounted its
   client there, under `TMPDIR` `.../gp6a-177b41-111440/tmp/efs-x6-k22-leader-admission-xCjnyu` (73 bytes, 107 with the
   socket); `efs-fuse` does not start when it cannot bind that socket.
   Part 4's `p4/131140` (103, started 13:11 from a tree with the
   line) took that form, inferred from its commit: the check's printout stays on the launcher. 10c's line came with the
   same commit; 10c has no row on this page.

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

## The shortened run (fable): trials at the joint head, then one round that is the final run

**The joint head** is K558's repair (`claude/k558-busy-retry` `304eb06196`) on devel, plus K560's
(`claude/stale-pull-repair`) if it is ready; the same set of runs covers both. `H` is named as that head.

**Before the final run**, at the joint head, in trial form (no `GATE_RELEASE`):

| Order | What | Line | Host | Min |
|---|---|---|---|---|
| 1, before the merge | Linux gate `make test-all` (part 1's script); run by this page's session | `GATE_SLOT=12 p1.sh <head> fcstor005` | fcstor005, after `p10a/161949` ends | 24 |
| 2, side by side | 10a whole, no judge | `GATE_SLOT=12 p10a.sh <head> fcstor005` | fcstor005 | 34 |
| 2, side by side | part 4 | `p4.sh <head> node9900` | node9900, **alone** | 80 |
| 2, side by side | parts 2 and 3 | `GATE_SLOT=09 p2.sh <head> fcstor004`, then `p3.sh` the same | fcstor004 (proposed: `p2` has run there, `p3` has not; a shared sanitizer hold of another lane is on it) | 46 |

`make test-all` is proposed on fcstor005 and not on fcstor003, which another session's count holds alone.

**The final run is one round at `H` in the release form from the start**; there is no trial round. Every part that builds
the candidate runs: the chains below, each part's line from the next table with `GATE_RELEASE=H`. A red costs one more run
of **that host's chain**, not of the whole run. The dry release-form start of one part that uses `common.sh`, once `H`
exists, stays.

| Host, in this order | Part (minutes) | Hold | Starting session | Chain |
|---|---|---|---|---|
| fcstor006 | 7a (26) | **alone** | `local_2134454c` | |
| | 6b (107), 9 (6), 8 (17), 8b (7) | shared | `local_277c4315` | **163** |
| node9900 | 4 (80), 7f (31) | **alone** | `local_2134454c` | |
| | 6a (2), 6c (19), 6d (2), 6e (6) | shared | `local_277c4315` | **140** |
| fcstor005 | 2 (16), 3 (30), 10a (34) | shared | `local_277c4315` | |
| | 7d (32) | shared | `local_2134454c` | **112** |
| node9901 | 5 (80) | **alone** | `local_bac30908` | **80** |
| fstor007 | 1 AVX-512 (20), 1c (2), 1b (34) | shared | `local_bac30908` | **56** |
| fcstor003 | 7b (5) | **alone** | `local_2134454c` | |
| | 7c (23) | shared | `local_2134454c` | **28** |
| fcstor004 | 1 again (24) | shared | `local_277c4315` | **24** |
| efs4 | 7e (4) | shared | `local_2134454c` | **4** |

Order: each host's alone parts first; the chains run side by side. 8 and 8b also hold fcstor008, 009, 011 as servers,
9 as members. 10a not beside 6e (ports 19600, 19650). **Part 5 stays on node9901 only if `df` there shows at least 650G
free just before its start**, written into the start line; otherwise it runs on node9900 after 7f and before 6a, and its
80 minutes move there.

**Total from a ready joint head, by the measured times: 24 (`make test-all`) + 80 (the trials, part 4 the longest) + 163
(the round, fcstor006's chain) = 267 minutes, 4 h 27 min; if part 5 moves to node9900, 324 minutes, 5 h 24 min.** Mac
items, hand steps and time between parts on top. The round alone is 607 host-minutes. The sessions are those of the
booking table above (proposed there).

## Final-run lines and hosts (fable's ruling: the trial's command, verbatim)

**The rule.** The final run runs, per part, the command of that part's newest whole trial, variables included. No variable
or argument at `H` differs from the line below, and no line that no trial ran. The one addition is `GATE_RELEASE=H` (and
the session's own id), which no trial had. **Guards:** whoever starts a part at `H` **pastes its line from this page**;
when its `RESULT` is read, the run's `log.txt` first line and `run.sh` are compared with the line, and a difference voids
the part. A run directory records host, store slot and `run.sh`'s variables, **not the typed line**, so `GATE_HOST` and a
host argument show only as the host; part 9 writes no `run.sh`. The lines of past trials are derived that way. The final
run's reds are searched for the prefix `Storage quota` (two wordings exist).

Ruled (fable): the guard's comparison is host, slot, every `run.sh` variable and the commit; the lines stay
marked as derived. After the cut: the gate records the typed line, variables included, in `run.sh`, part 9 too.

| Part | Line at `H` | Host | Trial it repeats | Socket (margin) | Room | Hold | Min | Owed |
|---|---|---|---|---|---|---|---|---|
| 1 (AVX-512) | `p1.sh H fstor007` | fstor007 | `p1/130819` | 80 (27) | 23% | shared | 20 | no |
| 1, again | `GATE_SLOT=09 p1.sh H fcstor004` | fcstor004 | `p1/122553` | 74 (33) | 13% at most | shared | 24 | no |
| 1b | `p1b.sh H` | fstor007 | `p1b/133302` | 80 (27) | 23% | shared | 34 | no |
| 1c | `p1c.sh H` | fstor007 | `p1c/124816` | 72 (35) | 23% | shared | 2 | no |
| 2 | `GATE_SLOT=07 p2.sh H fcstor005` | fcstor005 | `p2/104518` | 77 (30) | 5% at most | shared | 16 | no |
| 3 | `GATE_SLOT=07 p3.sh H fcstor005` | fcstor005 | `p3/110247` | 77 (30) | 5% at most | shared | 30 | no |
| 4 | `p4.sh H node9900` | node9900 | `p4/131140` | 103 (4) | 32% | alone | 80 | no |
| 5 | `p5.sh H` | node9901 | `p5/112558` | 103 (4) | **80%** | alone | 80 | no, if the drive has room before `H` (else branch B) |
| 6a | `p6a.sh H node9900` | node9900 | `p6a/111440` | 107 (0) | 32% | shared | 2 | no |
| 6b | `GATE_HOST=fcstor006 GATE_SLOT=09 p6b.sh H` | fcstor006 | `p6b/115007` | 105 (2) | 2% | shared | 107 | no |
| 6c | `p6c.sh H node9900` | node9900 | `p6c/112444` | 86 (21) | 32% | shared | 19 | no |
| 6d | `GATE_HOST=node9900 p6d.sh H` | node9900 | `p6d/114528` | 90 (17) | 32% | shared | 2 | no |
| 6e | `GATE_HOST=node9900 p6e.sh H` | node9900 | `p6e/111844` | 72 (35) | 32% | shared | 6 | no |
| 7a | `GATE_SLOT=10 p7.sh a H fcstor006` | fcstor006 | `p7a/105102` | 77 (30) | 3% at most | alone | 26 | no |
| 7b | `GATE_SLOT=10 p7.sh b H fcstor003` | fcstor003 | `p7b/134558` | 78 (29) | 1% | alone | 5 | no |
| 7c | `GATE_SLOT=10 p7.sh c H fcstor003` | fcstor003 | `p7c/112604` | 77 (30) | 1% | shared | 23 | no |
| 7d | `GATE_SLOT=10 p7.sh d H fcstor005` | fcstor005 | `p7d/123804` | 77 (30) | 2% | shared | 32 | no |
| 7e | `p7.sh e H` | efs4 | `gp7e-ec738a-105250` | 75 (32) | 37% (13 of 20 GB free, 13:27) | shared | 4 | no |
| 7f | `p7.sh f H` | node9900 | `p7f/123757` | 81 (26) | 32% | alone | 31 | no |
| 8 | `p8.sh H` | fcstor006 | `p8/g101p8-82ff6a06-133814` | not computed; names unchanged | 6% at most | shared | 17 | no |
| 8b | `p8b.sh H` | fcstor006 | `p9/g101p9-82ff6a06-135606` | not computed; names unchanged | 6% at most | shared | 7 | no |
| 9 | `p9.sh H` | fcstor006 | `p9/k475-20261224-133142` | not computed; names unchanged | 6% at most | shared | 6 | no |
| 10a | `GATE_SLOT=12 p10a.sh H fcstor005` | fcstor005 | `p10a/054832` | 75 (32) | 5% at most | shared | 34 | no |

`H` in a line is the release commit. Socket bytes on node hosts are the fcstor figure plus 6 (note F). Room: `df` of
Dec 24 (slots 07 and 10 read 13:23: 5% at most). RDMA devices: fstor007 and node9900 `mlx5_0`, the fcstor hosts `mlx5_2`,
all InfiniBand.

| Host | Parts in this order (minutes) | Total |
|---|---|---|
| node9900 | 4 (80), 7f (31), 6a (2), 6c (19), 6d (2), 6e (6) | 140 |
| node9901 | 5 (80) | 80 |
| fstor007 | 1 (AVX-512) (20), 1c (2), 1b (34) | 56 |
| fcstor003 | 7b (5), 7c (23) | 28 |
| fcstor004 | 1, again (24) | 24 |
| fcstor005 | 2 (16), 3 (30), 7d (32), 10a (34) | 112 |
| fcstor006 | 7a (26), 6b (107), 9 (6), 8 (17), 8b (7) | 163 |
| efs4 | 7e (4) | 4 |

**Branch A** (node9901 has room before `H`): the longest chain is **fcstor006, 163 minutes**; node9900 is 139.
**Branch B** (it does not): part 5 needs a trial on node9900 alone, its line is then `p5.sh H node9900`, and node9900 is
**219 minutes**, the longest by far. Owing 6a, 6d or 6e on an fcstor host would take off only 2, 2 or 6 minutes (6d the
cheapest to owe: not time-judged). The large items there are part 4 (80), part 5 (80) and 7f (31); part 4 on fcstor003
(its script's default) would bring node9900 to 140 and fcstor003 to 107, at the price of a whole part 4 trial there.
Mac items come on top.

**The release form does not lengthen a path.** `GATE_RELEASE` changes the checks and the result tag only: the run
directory is `run="g$part-${C12:0:6}-$runid"` (`common.sh:143`), `STORE` comes from it and each `GATE_DEEPEST` is fixed, so
6a's 107 bytes, 6b's 105 and the 103 of parts 4 and 5 hold at `H` provided the run id has the trials' shape, six digits
(the time of day); a run id of another shape is the one thing that could move them.

**Length: about 2 h 45 min from `H` in branch A** (Mac items on top); branch B is an hour more, or first an 80-minute part
5 trial on node9900.

Argument parsing, by reading: every line above parses. p1 to p5, p1b, p1c, p10a take `COMMIT [HOST]`; `p7.sh` takes
`LETTER COMMIT [HOST]`; `p6b.sh`, `p6d.sh`, `p6e.sh` take the commit only (a host argument stops them; `GATE_HOST` sets
the host); `p8.sh`, `p8b.sh`, `p9.sh` read the commit only and silently ignore a host.

## A red

- **Part 10a, the one named shape that may repeat (fable, Dec 24).** The part repeats once only when all of this holds in
  its own lines: the single false check is `report_within_latency_bound`, integrity PASS, no failed call, and a
  `txn-recover ... COMMIT` ends the wait. Any other red of 10a ends the run at once. No judge. Seen twice: Nov 30 (run 10
  of 40, 5.60 s, [page](../2026-11/k125-group-rate-20261130.md)) and Dec 24 at `d21129394c29` (item K125, 5,635 ms, bound
  3 s; member 1 killed with a decided, unresolved transaction, resolved at age 6.1 s; 0 `raft-snap` lines on all three
  members; 40 of 41 items passed). It is [K148](../k/K148.md)'s stated exception.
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

## The trials at `d051859e2379` (Dec 24)

All whole, all passed, no red excused by a judge: 10a (41 of 41), 3 (`tsan_tsd_destructor` NOTRUN, allowed), 7c (K501's
mounted cell did not reach its state: NOTRUN, the row passes by its units), 7f, and part 5 on node9901 (29 of 29, 0 NOTRUN).
**Part 5 stays on node9901**: it used 26 GiB at its peak and needs about 622 GiB free at the start (the drive must stay
below 80% used); the lowest free space was 652 GiB. The final round takes about 163 minutes.

Part 5 is the one part known to cut a Raft log at the shipped window of 512 MiB: twice on each of its three members (group 0), 35,
40 and 35 ms and 216, 164 and 298 ms. No cut was found in the kept stores of parts 2, 7c and 10a at `d21129394c29`.

Note I is closed: only part 1 runs `test_k498_init_once`, and both of its rows have the directory and the store on one file
system.

## Trials with the power-loss repair ([K562](../k/K562.md), [D217](../decisions.md))

`src`, `include`, `tests` and `Makefile` of the head that lands equal `a91858deaf7f`; `d21129394c29` has the same source. The parts the
repair can reach, each whole, RESULT lines read by the tech lead:

| part | head | result |
|---|---|---|
| 2 | `d21129394c29` | passed, 185 of 185 |
| 7c | `d21129394c29` | passed |
| 10a | `d21129394c29` | red, 40 of 41: K125's report took 5,635 ms, [K148](../k/K148.md)'s stated exception; no log cut on any member |
| 10a | `a91858deaf7f` | passed, 41 of 41 |
| 5 | `a91858deaf7f` | passed, two log cuts on each member ([the figures](snap-cut-before-wal-barrier-20261224.md)) |

`make test-all` at `a91858deaf7f`: 1,259 passed, [K388](../k/K388.md) red as known, 14 NOTRUN. The other parts' trials are those at the
heads above; the repair's one new call is on the log cut, which only part 5 is known to reach.

## After the green run: the tag and main (PROPOSED; Mike decides, nothing here is ordered)

`H` is the gated commit, `T` the tagged one. The notes at `H` still say DRAFT and carry **[NOT RUN]** marks that only this run can clear.

1. One docs-only commit `T` on `H`: every [NOT RUN] mark is cleared from the run's own RESULT lines, with their run ids. A
   part that used 10a's one repeat, or an ALLOWED line, is written as that. The notes say "gated at `H`, tagged at `T`, `T`
   differs from `H` in documents only" and how to check it.
2. Checks: `git diff --name-only H..T` lists only files under `docs/`; `make docs-check` and `scripts/check_k_register.py`
   pass at `T`.
3. Annotated tag `v1.0.1-alpha` on `T`. A build embeds its commit and `git describe` (`Makefile`, `EFS_GIT_ID`), so a
   build from the tag reports `T`, the gate's binaries reported `H`; the notes say so.
4. Mike pushes `devel` up to `T`, and the tag.
5. `main`: after `git merge-base --is-ancestor origin/main T`, Mike pushes `T` by its sha to `refs/heads/main`; no local
   `main`; then `git ls-remote` shows `main` and the tag's commit equal. Later work goes to `devel` only.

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
- **H.** The client crash [K561](../k/K561.md) was found by the read-back copy of the K387 cell on the day of the plan, before the final run.
- **I.** Part 1 needs `TMPDIR` on the store's file system: `test_k498_init_once.py` renames across the two (`EXDEV` otherwise). The part's
  script puts both under one `/data1` directory on every host.
- **J.** 10a's trial at f316eb243f2d (fcstor005, `p10a/174913`) is in two halves, split at `SC.out`: `Errno 122`, the ORCD scratch refused
  new files from about 18:05. First half, 17:49 to 18:18: all 31 groups PASS (rows: PASS 18, NOTRUN 18, FAIL 0, as in the whole pass at
  b2e704eded70); it holds the K387 restart cell (K387C PASS). Second half, 18:20 to 18:24, the 10 single commands with the
  same script, trees and command lines, output on `/data1`: PASS 10, FAIL 0, NOTRUN 0. Both halves: efsd ff8bde45caf18ba7, efs-fuse
  49d964feca375841, efs-mgmt 9604ed7e12a88d63; both trees match the commit. No RESULT line exists for it. fable accepts it
  for the landing; at H the part runs whole. H waits until the scratch accepts files, `send-src` of H and the dry start have worked.
- **K.** Part 4's trial at f316eb243f2d (node9900 alone, `p4/171330`, 79 min): "qualify: PASS", `COUNT scripts/qualify.py: gates selected
  28, passed 28, failed 0, NOTRUN 0`, build ids and tree match the commit. The part itself wrote no RESULT line: its copy of the results to
  the ORCD scratch ended with "Disk quota exceeded", and its count reads that copy. The count above is the part's own
  function (`gate_count_qualify` from its `run.sh`), run on the originals in `/data1/efs/runs/gp4-f316eb-171330/q3t/o`, whose `SHA256SUMS` hold.

## The K510 / K395 judge (accepted by the user, [D216](../decisions.md))

`scripts/evidence/gate101/k510_judge.py` (its cases: `scripts/evidence/gate101/test_k510_judge.py`) names one allowed
red in `K387C`, for part 10a and part 7c's K387 line, only in the shape of K510 or of K395; the rule is in the script's
header. It names at most 4 failed calls in a run, both names together. For an `EBUSY` call the whole call of 7.9 to 8.2 s stands in for the step, with the mount's checkout-deadline line.
**That line is rate-limited** (a mount's first 10 timeouts, then every 100th): an `EBUSY` without it is red for that
reason alone. It does not check that a K395 call's bytes were
stored; without that the red has no name.
Member 3 is fixed in the judge because the cell restarts member 3; another member would give a red, the safe side.
