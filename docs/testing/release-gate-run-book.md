# Alpha 1.0 release gate: run book

Fable reviewed this page at 01b5229ca (Dec 20) and accepted it with rulings; they are applied here in waves 1211 and 1212. The gate starts once item A (answered in 5c) and item B (K62) are done. Not reviewed by fable: candidate_plan.tsv line by line, and the group time estimates.

## 1. Head and freeze

- Release head: devel `418124748274`. Its `src/` is byte-identical to `d003d9533405`, the commit the three standing clusters passed on. The differences are the Makefile (BLAKE3 ISA flags, `fault-gate-bins`), tests and docs, so the gate builds `418124748` itself.
- Freeze, by fable's ruling of Dec 20: no change to `src/`, `Makefile` or `tests/` lands on devel until the gate has a verdict. Docs waves may continue. The one planned exception is K372's plan line (5d, item 1), a `scripts/` change on the user's merge yes. If anything lands on devel outside `docs/`, the head moves and this page names the new head.
- Builds (`src/`, `Makefile`, `tests/`) come from `418124748274`. The gate scripts (`scripts/`, including candidate_plan.tsv) come from devel `d6c2a095e`, the merge of claude/k372-plan-line at 64dde9b3e (user: "Yes, merge and start", Dec 20); `git diff 418124748 d6c2a095e -- src Makefile tests` is empty. Every lane uses one tree at `d6c2a095e` for both, and the gate's identity (tree names, EFS_GIT_ID, --sha) is `d6c2a095e`: its src/, Makefile and tests/ equal the release head's, so the build is the release head's build.
- Every run prints `git rev-parse HEAD` from its own tree and checks it against the release head before it starts (the gate script carries the commit).

## 2. Scope: the alpha set (52 groups)

The user's scope (Dec 19): the POSIX suites plus the tests that qualify a fix. Soaks, fuzzing and repetition batches are production grade and stay out.

- **TCP (45 groups, about 591 min serial):** Q3T, G, SANA, SANT, SIT, K106, K111, K379C, K383C, K392C, K252, K268, K272, K273, K280, K283, K283C, K284, K289, K291, K293, K293C, K296, K297, K298, K255, K236, K125, K330, Ha, Hb, Hc, He, Hd, IN, PN, RH, RN, ML, LF, SC, E3, Hi, Hg, OT.
- **TCP qualification at 6 and 9 members (2 groups, 107 min):** Q6T (52), Q9T (55).
- **RDMA (5 groups, about 750 min serial):** OR (86), Q3R (78), Q6R (55), Q9R (51), SIR (480). SIR is the long pole, about 8 h on its own.
- **Why Q6T, Q9T, Q6R and Q9R are in** (fable, Dec 20): D48 is the user's decision (3, 6 and 9 members); the Dec 19 cut was never confirmed by him; they are POSIX qualification; and K33, K42 and K44 depend on them. They run as lanes of their own in parallel, so wall time stays within SIR.
- **The in-set C groups run real tests, not placeholders** (checked Dec 20):
  - K379C: `test_r6_k379_space_returns.py`, 4 and 6 members, arms bad and control.
  - K383C: `test_r6_k383_mounted_restart.py`, 4 and 6 members.
  - K392C: `test_k392_mounted.py`.
  - K283C: `test_k280_same_size_truncate` cases with step-down and restart.
  - K293C: `test_symlink_unlink_after_rename.py --kinds dir` and `--cross`.
- **Out:** SK and SR (4 h soaks), DC (fuzzing), MT, Hh (moved to 1.2), and the placeholder groups K372C, K384C and K387C to K407C. Their rows read NOTRUN in the combine; the report names each one as "out of the alpha set, 1.2" (section 5d).

## 3. Hosts and preconditions

Host precondition, ptrace: `test_k236_cross_mount.py --concurrent-shared-writes` reads `/proc/<tid>/syscall`, which needs `/proc/sys/kernel/yama/ptrace_scope` at most 1 for a non-root user. node9900 has 2, so the case cannot pass there (EPERM, bin 2); it is run alone on a host with 0 or 1 (fcstor006 has 0) on the identity build, and ptrace_scope is printed beside its PASS (fable, Dec 20, wave 1222).

The tracker alone decides hosts. Every chain starts with `.claude/coord-scripts/checkout.sh <session> <title> <purpose> <host> &&`. A refused hold stops the chain; then take another free host of the same kind, and never wait.

| Lane | Host (tracker row) | Groups, in order | Notes |
|---|---|---|---|
| G | node9900 (192 CPUs; host of record) | G part 1, the three K106 solo runs, G part 2 | No RDMA lane uses node9900 as member or client while G runs. |
| no AVX-512 | fcstor004 (EPYC 7402P, no AVX-512) | G part 1 once, then SIT | SIT needs 24 cores: it was killed for lack of memory on 8-core intel1. |
| RDMA-1 | node9901 (mlx5_0) | SIR | Starts first: the long pole. |
| RDMA-2 | fstor007 (mlx5_0, 96 CPUs) | OR, Q3R, then the short TCP groups | The short groups: K111, K379C, K383C, K392C, K252, K268, K272, K273, K280, K283, K283C, K284, K289, K291, K293, K293C, K296, K297, K298, K255, K236, K125, K330, Ha, Hb, Hc, He, Hd, IN, PN, RH, RN, ML, LF, E3, Hi. |
| RDMA-3 | fcstor003 (mlx5_2) | Q6R, Q9R, then Q6T, Q9T | Q9 runs nine members on 24 cores. |
| TCP | fcstor006 (24 CPUs) | OT, Q3T, Hg, SC, SANA | OT needs 24 cores: it was cut at 4,800 s on 8-core intel1. |
| tsan | xefs2 or intel2 (libtsan) | SANT | |

- The RDMA lanes run loopback topologies: every member and mount sits on the lane's host and uses its mlx5 device (`--rdma-dev` and `--rdma-ip` from the tracker row). The combine needs `transport rdma` from every member and mount.
- No lane runs on xorinox: no long runs there, because it reboots by itself. amd gets a lane only after its free-space check passes (its /data1 was at 80%).
- If a host is held, take another of the same kind from the tracker.

Before each lane starts:

- **Tree:** a private tree per host, made with `git archive`: `/data1/efs/src/d6c2a095ec2a-<tag>`, or `~/efs/src/d6c2a095ec2a-<tag>` on fcstor. Never one tree shared by several hosts. Archive trees have no .git, so every build exports `EFS_GIT_ID=d6c2a095ec2a EFS_GIT_DESCRIBE=d6c2a095ec2a EFS_GIT_BRANCH=devel` (Makefile:10-22). Without EFS_GIT_DESCRIBE the binaries report "(no git metadata, branch unknown)" and candidate_run refuses the tree (scripts/qualify.py candidate_mismatch). K249 refuses a tree without EFS_GIT_ID. A tree built without them needs `make clean` first. Check that `./efsd --version` prints `efsd d6c2a095ec2a (branch devel, ...)` before any run (added Dec 20, wave 1217, after RDMA-1 stopped on it).
- **libfuse:** `make libfuse LIBFUSE_VERSION=3.18.3`, the private build. Never the system libfuse.
- **Builds:** the plain build is `make -j16 LIBFUSE_VERSION=3.18.3 all $(sed -n 's/^TEST_SPECIAL_BINS = //p' Makefile)`. Groups that run from {SRC} need the test helpers (tests/faults/efsd and the rest), which otherwise only make test builds; SC failed on their absence. The fault tree (`{FAULTS}`) is built separately with `make -j16 LIBFUSE_VERSION=3.18.3 fault-gate-bins`, alone: the target refuses other goals.
- **Disk:** free space must be at least the 20% reserve plus the largest group quota times the job count. Check and print it before G.
- **Run, store, TMPDIR and mount dirs** (corrected Dec 20, wave 1216; the first TCP attempt failed IN, E3 and SC on this):
  - tests/store_root.py accepts a store only under `/data1/efs/runs/<run>` or `/data1/NN`.
  - On fcstor, `--dir`, `EFS_STORE_ROOT` and `TMPDIR` go under a free local `/data1/NN` slot, with `EFS_MOUNT_ROOT=/tmp/efs/mounts/<run>`. Never `/tmp/efs/runs` there.
  - Keep TMPDIR short: efs-fuse binds `$TMPDIR/efs-control-<16 hex>.sock` (src/client/stop_control.h:93), a Unix socket path holds 107 bytes, and candidate_run nests `efs-x6-<label>-XXXXXX` (label up to 24 bytes) under `mount_path(TMPDIR)`. So `mount_path(TMPDIR)` is at most 34 bytes: node99xx `TMPDIR=/data1/efs/runs/<lane>t`; fcstor `EFS_MOUNT_ROOT=/tmp/efs/mounts/<lane>` and `TMPDIR=/data1/NN/<lane>t`. The smoke asserts it: `python3 -c "import sys; sys.path.insert(0,'tests'); import store_root,os; b=str(store_root.mount_path(os.environ['TMPDIR'])); print(len(b), b); assert len(b)<=34"`. SIR2 (node9901, Dec 20) failed every mount with 'cannot establish safe-stop control channel' on a 112-byte path (wave 1219).
  - Elsewhere, use `/data1/efs/runs/<run>`.
  - Never NFS, never tmpfs.
- **Ports:** never 17430-17435 or 27432/27433. ORCD hosts take no ports in 17000-17999.
- **Mounts:** only on fcstor003-006, fstor007, efs1-3, xefs1-6 and aefs1-6. fcstor007-015 run servers only. fcstor005 is out: it has nine dead FUSE mounts.
- **Stores:** on deploy only, the standing yeses allow wiping exactly these paths and nothing else. Check each path before removing it, and print each removal.
  - `/data1/NN/m1` on fcstor007-009 and `/data1/NN/m2` on fcstor011-013 (user, Dec 19: "Yes, those only").
  - `/data1/efs/runs/chain-mini/n1`, `/data1/efs/runs/chain-mini/n2` and `/data1/efs/runs/chain-mini/n3` on node9901 (user, Dec 20, relayed by fable: "yes, wipe those three on each deploy").
  - Not covered: anything else under `/data1/efs` on node9901 or node9900. The LIVE-DATA1 paths n1 to n4, `mnt`, `orcd-mini-mnt` and the releases stay untouched, as do source trees, logs and mounts.

## 4. The run

1. **G part 1, on node9900:** run `EFS_TEST_JOBS=8 EFS_TEST_TARGET=test-all bash scripts/make_test_summary.sh` on the plain build. Read exit 3 with the verdict rule. Exit 77 is NOTRUN; a plain `make test-all` would stop on it.
   - Expected red: `test_k211_turn_content` (K388, a stated limit). The report names it as an expected red with its row, never folded into a green total.
   - A red `test_bench_cli` there is a reading of K430, not a new finding.
   - `test_k106_accept_starved` must be green. Then run it three more times alone on node9900, on the same plain build. Any red blocks and goes to fable.
   - `test_k062_shrink_regrow` (K62) must PASS; a NOTRUN or SKIP does not close K62.
   - `test_k190_unmount_hold` (K234) must PASS with its trigger reached. A NOTRUN is rerun alone until the trigger is reached; then that PASS counts.
2. **G part 2, on node9900, after the K106 solo runs:** on the fault tree, run the derived list: the fault tests that state `EFS_FAULTS=1` and have a budgets.tsv line, minus NOT_WIRED, plus the hand-marked part-2 entries (K268, K296, K338 and the K274 pair; k384c stays out).
   - A part-1 NOTRUN is accepted only for a test that is PASS in part 2. Any other NOTRUN is rerun alone.
3. **G part 1 once more on fcstor004 (no AVX-512):** the same command.
4. **The other groups** (note: candidate_run also runs every group that shares a plan row with `--groups`, so some groups run in more than one lane; any FAIL in a combined attempt counts. Every lane's command names its `--skip` list: the groups another lane owns that share its plan rows (fable, Dec 20, wave 1229). Two attempts of one group on the same commit must agree; a PASS and a FAIL of the same group is a finding, never 'take the pass'. In this gate RDMA-2 also runs Q6R and Q9R (shared with OR and Q3R), left to run as a second host's reading because it still ends before SIR): `python3 scripts/candidate_run.py --src <tree> --faults <fault tree> --sha d6c2a095ec2a1e48b3d21adad6650cb052bd5742 --dir <new dir> --transport tcp|rdma --groups <the lane's groups> [--rdma-dev mlx5_N --rdma-ip <ip>] --make-test <G dir>`.
   - One `--dir` per attempt, outside Git. A second attempt is a new dir.
5. **SANT (tsan lane):** keep the mount log and the store of any red `k106_accept_starved` run. Read the store back through a fresh mount against the test's acknowledged-bytes record. No repetition batch.
6. **Combine:** `python3 scripts/candidate_run.py --combine <every dir>`.
   - `--ignore DIR:GROUP` only for an inconclusive group whose cut log has been read. A FAIL is never ignored.
   - The only named SKIP in the POSIX suites is posix-extras `mmap_write_read` (ENODEV, L11).
7. **Triage of every red:** bin 1 (test fault), bin 2 (host fault, shown green on the same commit elsewhere) or bin 3 (product defect: K row, release-note line, fix in 1.2). Search the register first.
   - A finding from a fault build names its hook and the line where the hook fires (trial log 16).
8. **Standing clusters (3a TCP, 3b RDMA):** after G, and after the lanes have released fstor007, node9900 and node9901, redeploy medium2 (TCP) and medium1 or mini-chain (RDMA) at the release head. Run `--gates identity,posix-core,posix-extras,posix-2client,posix-durability`. Rows that close on step 8 (fable, Dec 20, wave 1234): K18 closes on medium1's RDMA POSIX pass (fcstor007-009 with client fstor007) as the distinct-host RDMA reading, with Hi and OR from the gate.
   - Keep one log per step and run; the driver's log collision is trial log 15.
9. **Report to fable:**
   - the combined table;
   - each red with its bin;
   - the expected red (K388);
   - every NOTRUN with its reason, the out-of-set rows each named "out of the alpha set, 1.2";
   - K18 closed by hand on Hi PASS and OR PASS, both named with their run dirs;
   - the run dirs kept on each host.

   Then fable's review, the user's yes, and the release step in the tech lead's session.

## 5. The 28 rows that blocked alpha and were VERIFY

### 5a. Out of the gate (fable, Dec 20)

- **Soaks (wave 1208):** K183, K198 and K29 have blocks alpha no. They are verified in 1.2 and carry 1.0 release-note lines. K29 keeps its OT and OR results in the gate.
- **K414 (wave 1211):** VERIFIED on its row evidence. Nothing is owed and the fix is merged (b2aec3e56).

### 5b. Closed by the gate on their groups (15)

| Row | Group(s) |
|---|---|
| K18 | No plan check (tier c). It closes by hand in the report on Hi PASS and OR PASS, both named with their run dirs. |
| K21 | Hc; OR (repetition k21-seven-clients) |
| K33 | Q3T, Q6T, Q9T, Q3R, Q6R, Q9R, Hd (gate a13-node-addition) |
| K38 | G, SC, Hi |
| K44 | Q3T, Q6T, Q9T, Q3R, Q6R, Q9R, Hd (gate a13-node-addition) |
| K106 | G on node9900 plus three solo runs. The flock cell is 1.2, with a release-note line only (fable, Dec 20). |
| K256 | G (`test_raft`); RDMA figures with no other runs on the hosts |
| K335 | G (`test_k335_decided_lock.py`) |
| K338 | G (`test_k190_cut`), plus the K338 entry of G part 2 |
| K344 | G; OT (repetition sigkill-8k); IN |
| K383 | K383C |
| K384 | G (`test_k171_report_wait`) |
| K392 | K392C |
| K416 | `test_fault_linked` (plan), plus the test-fault-units line of G part 2 |
| K418 | G (`test_kv_manifest_open`) |

### 5c. Rows with an owed cell (9): facts and fable's rulings (wave 1211)

For each row: (a) is the fix on devel; (b) does a test in G, test-long or the POSIX suites go red without the fix today; (c) what the owed cell would add. "In G" means the test has a budgets.tsv line, so make test or test-long runs it.

| Row | (a) Fix on devel | (b) Gate test red without the fix | (c) What the owed cell adds | Ruling |
|---|---|---|---|---|
| K31 | yes, 24e58fb1d (RDMA session after fork/setsid) | `test_rdma_fork_poller.py` (in G) is a source-order check only. The runtime red-before came from an uncommitted probe (base 6a8a95bab, fcstor005 RDMA, wave 1162). | A gated RDMA mount cell with a forked efs-fuse: stat(), mkdir() and a 1 MB write() with read-back. | **No longer blocks.** Item A answered: Q3R, Q6R and Q9R mount through `scripts/client.sh {seed} {mount}` (qualify.py:63, 419). client.sh daemonizes efs-fuse unless `-f` is passed (client.sh:448-456), which is the defect's path, so these lanes guard it at runtime. OR's harness passes `-f` (k33_daemons.py Mount) and does not fork. The cell moves to 1.2. |
| K42 | yes, wave 73; reason assert in wave 1167 | yes: `test_k42_reap_owed.py` (in G) is FAIL on parent 7cd0a2637 and PASS 3 of 3 on devel (wave 1136) | A shard held BUSY through the 20 s budget, with exit code and reason checked | **No longer blocks.** The cell moves to 1.2 as test work. |
| K55 | yes | No red-before can exist: with the guard off, the slow mode passed 3 of 3 over RDMA (wave 1153) | The slow mode over RDMA. It ran by hand: PASS, wave 1162. | **No longer blocks.** 1.2 as a regression guard; the guard is not shown to be needed. No release-note line. |
| K62 | yes, c0266ad36 (adopt clean fstat EOF before direct reads; pinned in wave 1136; 02f861e4a is a docs commit) | yes: `test_k062_shrink_regrow.py` (test-long) is red 3 of 3 on ff91e2b9d, the fix's first parent (4079 nonzero bytes after the regrow), green 3 of 3 on devel 8134d930c; `test_map_fresh_open` red (SIGABRT) then PASS (wave 1136) | The live matrix is already 1.2 (wave 1158) | **Blocks until closed at the gate** by `test_k062_shrink_regrow` PASS in G part 1 on node9900; a NOTRUN or SKIP there does not close it (fable, Dec 20). No VM run. |
| K136 | yes, wave 106 | yes: `test_k136_replica_digest.py` (test-long) differs on pre-fix devel in 4 of 5 runs | A remainder, not a cell: retired-lane markers are never collected | **No longer blocks.** The metadata leak is fixed in 1.2, with a release-note line. |
| K205 | yes, server forwards (waves 160-218) | yes for the server paths: `test_k205_prepare_stopped.py` and `test_k205_utimens_stopped.py` are in G | write() with one of three members stopped: its errno and count | **No longer blocks.** 1.2, with a release-note line: write() may return EIO or a short count after about 30 s. |
| K234 | yes, wave 237 | `test_k190_unmount_hold.py` (in G) was red 3 of 3 on the old unmount; it reaches its trigger about 1 run in 3; a missed trigger is NOTRUN (4fd27e21d) | throttle.sh's slow and loss cases moved into test-long | **Blocks until closed at the gate** by that test with its trigger reached (step 1). The throttle.sh cases are 1.2. |
| K329 | no: cause not known | no: `test_k329_stat.py` is not wired | stat() EIO under load on a healthy cluster | **No longer blocks.** 1.2, with a release-note line: stat() may return EIO or EBUSY after tens of seconds. |
| K372 | yes: wave 1161, 170d6430c (b012ad139), TSan stub 0f84b3e7d. The Owed line naming 5199a07a5 was stale. | yes: the seal mutation is red; `test_k372_session_end` and `test_k372_silent_owner` are behavioural reds; make -i vs devel was clean on xefs3 | A tsan run of the merged fix | **Blocks until** the tsan run on 418124748 over the K372 units (local_38070bfa) and fable's second reading. |

### 5d. Plan mismatches and their rulings (fable, Dec 20)

1. **K372:** the plan answers K372 only through `K372C`, a Dec 14 placeholder that runs `echo 'K372 open() error with the file created: not fixed'; exit 1`. Ruling: K372's plan line names its G units (`test_k372_*`, `test_meta_apply`), and K372C is removed. This is a `scripts/` change on its own branch, merged on the user's yes.
2. **K33, K42 and K44:** Q6T, Q9T, Q6R and Q9R are in (section 2). This also settles the twelve Q6/Q9 rows: K2, K4, K11, K16, K20, K34, K147, K157, K169, K173, K178 and K197.
3. **Rows that read NOTRUN because their groups are out of the set:**
   - SK and SR: K15, K43, K298.
   - MT: K374, K376, K377, K382.
   - Placeholders K387C to K407C: K387, K388, K389, K393, K395, K397, K398, K399, K403, K407.

   NOTRUN is accepted for these. The report names each one as "out of the alpha set, 1.2".
4. **K18 and K414:** K414 is VERIFIED now (5a); K18 closes by hand in the report (5b).

## 6. Kept paths and removal

Every lane lists its kept run dirs, trees and logs in its hand-back. Nothing is removed during the gate; removal waits for the user's yes on the removal sheet.

## Live runs (Dec 20, gate d6c2a095ec2a), for pick-up after a disconnect

No lane stops a long run in progress on its own reading (fable, Dec 20, wave 1225): it reports the exact log line to the tech lead and keeps the run going. Stop at once only for a run writing where it must not (a live path, another agent's store, a full disk) or a second copy of a running step. Proof is judged when a command ends: during the run in the members' and mount's own logs in the store dir (`<store>/<case>-*/n*.log`, `mnt-*.log`), after it in the per-label log's MEMBER-TRANSPORT lines. After a drop: do not restart anything; read the rc files, check by pid and log, and report.

| Lane | Host | Screen | Script, log, rc | Run dir |
|---|---|---|---|---|
| RDMA-1 SIR | node9901 | gate-rdma1-sir4 (started 18:43:27Z) | /data1/efs/runs/gate-d6c2a095ec2a-sir-ctl/sir4.sh, sir4.log, sir4.log.rc | /data1/efs/runs/gate-d6c2a095ec2a-sir4 (TMPDIR /data1/efs/runs/sir4t, store /data1/efs/runs/gate-d6c2a095ec2a-store) |
| fcstor004 SIT | fcstor004 | gate-f004-sit4 (SIT started 18:18Z) | /tmp/efs/runs/gate-d6c2a095ec2a-f004/sit4.sh, sit4.log, sit4.log.rc | /data1/01/gate-d6c2a095ec2a-sit (EFS_MOUNT_ROOT /tmp/efs/mounts/sit, TMPDIR /data1/01/sitt) |
| RDMA-3 | fcstor003 | gate-rdma3-seq2 | /tmp/efs/runs/gate-d6c2a095ec2a-rdma3/seq.sh, seq.log, seq.log.rc, seq.progress | /data1/14/gate-d6c2a095ec2a-rdma3 and -q69t |
| TCP tcp2 | fcstor006 | gate-tcp-tcp2 | /tmp/efs/runs/gate-d6c2a095ec2a-tcp2/tcp2.sh, tcp2.log, tcp2.log.rc | /data1/13/gate-d6c2a095ec2a-tcp2 (EFS_MOUNT_ROOT /tmp/efs/mounts/tcp2, TMPDIR /data1/13/tcp2t); k236 case log k236-csw.log there |
| G | node9900 | gateG-fold (candidate_run --groups G --make-test, identity build 19:09Z; then make test-fault-units, K106 solos x3, G part 2) | /data1/efs/runs/gate-d6c2a095ec2a-g/logs/ | /data1/efs/runs/gate-d6c2a095ec2a-gdir (trees /data1/efs/src/d6c2a095ec2a-g and -g-faults) |
| RDMA-2 | fstor007 | gate-rdma2-run (started 18:49:29Z) | /data1/efs/runs/r2-logs/lane2.sh, lane2.log, lane2.log.rc | /data1/efs/runs/gate-d6c2a095ec2a-rdma2 (OR,Q3R; store -rdma2-store; TMPDIR /data1/efs/runs/r2t), then /data1/efs/runs/gate-d6c2a095ec2a-short (36 short TCP groups) |
| SANT (done, PASS 136/136) | xefs2 | ended | /data1/efs/runs/gate-d6c2a095ec2a-sant/logs/SANT.log | /data1/efs/runs/gate-d6c2a095ec2a-sant |

## Before a merge question: new Python tests

The test hosts run Python 3.9. Run each new or changed Python test itself with a 3.9 interpreter (on the Mac `/usr/bin/python3`). `py_compile` is not enough: `str | None` in a signature compiles and fails only when the module runs. `from __future__ import annotations` makes such signatures safe.
