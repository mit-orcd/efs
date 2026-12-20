# Alpha 1.0 release gate: run book

Draft for fable's review (tech lead, Dec 20). Nothing in it runs before fable has reviewed it.

## 1. Head and freeze

- Release head: devel `418124748274`. Its `src/` is byte-identical to `d003d9533405`, where the three standing clusters passed. The differences are the Makefile (BLAKE3 ISA flags, `fault-gate-bins`), tests and docs, so the gate builds `418124748` itself.
- Freeze, from fable's ruling of Dec 20: no change to `src/`, `Makefile` or `tests/` lands on devel until the gate has a verdict. Docs waves may continue. If anything else lands, the head moves and the gate restarts on the new head.
- Every run prints `git rev-parse HEAD` from its own tree and checks it against `418124748274` before it starts (the gate script carries the commit).

## 2. Scope: the alpha set (48 groups)

The user's scope (Dec 19): the POSIX suites plus the tests that qualify a fix. Soaks, fuzzing and repetition batches are production grade and stay out.

- **TCP (45 groups, about 591 min serial):** Q3T, G, SANA, SANT, SIT, K106, K111, K379C, K383C, K392C, K252, K268, K272, K273, K280, K283, K283C, K284, K289, K291, K293, K293C, K296, K297, K298, K255, K236, K125, K330, Ha, Hb, Hc, He, Hd, IN, PN, RH, RN, ML, LF, SC, E3, Hi, Hg, OT.
- **RDMA (3 groups, about 644 min serial):** OR (86), Q3R (78), SIR (480). SIR is the long pole, about 8 h on its own.
- **Out:** SK and SR (4 h soaks), DC (fuzzing), Q6T/Q6R/Q9T/Q9R (6- and 9-member qualification), Hh (moved to 1.2). Their rows read SKIP, then NOTRUN in the combine; each row they hold is ruled in section 4.

## 3. Hosts and preconditions

The tracker alone decides hosts. Every chain starts with `.claude/coord-scripts/checkout.sh <session> <title> <purpose> <host> &&`. A refused hold stops the chain: take another free host of the same kind, and never wait.

| Lane | Host kind | Groups | Notes |
|---|---|---|---|
| G | node9900 (host of record) | G part 1, then G part 2 | nothing else runs on node9900 while G runs |
| G, no AVX-512 | one fcstor003, 004 or 006 | G part 1 once | shows the baseline BLAKE3 path |
| TCP-A | a 24-core fcstor (003, 004 or 006) | SIT, then Q3T | SIT needs 24 cores (an out-of-memory kill on 8-core intel1) |
| TCP-B | a 24-core fcstor | OT, Hg, SC, E3, K111, K106 solo runs | OT on 24 cores (cut at 4,800 s on 8-core intel1) |
| TCP-C | amd, xorinox or another free host | SANA, SANT and the short K and H groups | SANA measured once on its host; SANT on a host with libtsan |
| RDMA-1 | fstor007 or node9901 over mlx5 | SIR | starts first: the long pole |
| RDMA-2 | the other mlx5 host | OR, then Q3R | proof: every member and mount shows `transport rdma` |

Before each lane starts:

- **Tree:** a private tree per host, `/data1/efs/src/418124748274-<tag>` (fcstor: `~/efs/src/418124748274-<tag>`), from `git archive`. Never one tree shared by several hosts. Archive trees set `EFS_GIT_ID=418124748274` (K249 refuses without it).
- **libfuse:** `make libfuse LIBFUSE_VERSION=3.18.3`, the private build. Never the system libfuse.
- **Builds:** the plain build is `make -j16 LIBFUSE_VERSION=3.18.3`. The fault tree (`{FAULTS}`) is built separately with `make -j16 LIBFUSE_VERSION=3.18.3 fault-gate-bins`, alone; the target refuses other goals.
- **Disk:** free space must be at least the 20% reserve plus the largest group quota times the job count. Check and print it before G.
- **TMPDIR and mount dirs:** on local disk under `/data1/efs/runs/<run>` (fcstor: local `/data1/NN` or `/tmp/efs`), never NFS and never tmpfs.
- **Ports:** none of 17430-17435 or 27432/27433. ORCD hosts take no ports in 17000-17999.
- **Mounts:** only on fcstor003-006, fstor007, efs1-3, xefs1-6 and aefs1-6. fcstor007-015 run servers only. fcstor005 is out: it has nine dead FUSE mounts.
- **Stores:** on deploy only, the standing yeses allow wiping exactly these paths, nothing else. Check each path before removing it, and print each removal.
  - `/data1/NN/m1` on fcstor007-009 and `/data1/NN/m2` on fcstor011-013 (user, Dec 19: "Yes, those only").
  - `/data1/efs/runs/chain-mini/n1`, `/data1/efs/runs/chain-mini/n2` and `/data1/efs/runs/chain-mini/n3` on node9901 (user, Dec 20, relayed by fable: "yes, wipe those three on each deploy").
  - Not covered: anything else under `/data1/efs` on node9901 or node9900. The LIVE-DATA1 paths n1 to n4, `mnt`, `orcd-mini-mnt` and the releases stay untouched, as do source trees, logs and mounts.

## 4. The run

1. **G part 1, on node9900:** `EFS_TEST_JOBS=8 EFS_TEST_TARGET=test-all bash scripts/make_test_summary.sh` on the plain build. Read exit 3 with the verdict rule. Exit 77 is NOTRUN; a plain `make test-all` would stop on it.
   - Expected red: `test_k211_turn_content` (K388, a stated limit).
   - A red `test_bench_cli` there is a reading of K430, not a new finding.
   - `test_k106_accept_starved` must be green. Run it three more times alone on the same plain build. Any red blocks and goes to fable.
2. **G part 2, on node9900:** on the fault tree, the derived list: fault tests stating `EFS_FAULTS=1` that have a budgets.tsv line, minus NOT_WIRED, plus the hand-marked part-2 entries (K268, K296, K338 and the K274 pair; k384c stays out).
   - A part-1 NOTRUN is accepted only for a test that is PASS in part 2. Any other NOTRUN is rerun alone.
3. **G part 1 once more on an fcstor without AVX-512:** the same command.
4. **The other groups:** `python3 scripts/candidate_run.py --src <tree> --faults <fault tree> --sha 418124748274 --dir <new dir> --transport tcp|rdma --groups <the lane's groups> [--rdma-dev mlx5_N --rdma-ip <ip>] --make-test <G dir>`.
   - One `--dir` per attempt, outside Git. A second attempt is a new dir.
5. **SANT (tsan lane):** keep the mount log and the store of any red `k106_accept_starved` run. Read the store back through a fresh mount against the test's acknowledged-bytes record. No repetition batch.
6. **Combine:** `python3 scripts/candidate_run.py --combine <every dir>`.
   - `--ignore DIR:GROUP` only for an inconclusive group whose cut log has been read; a FAIL is never ignored.
   - The only named SKIP in the POSIX suites is posix-extras `mmap_write_read` (ENODEV, L11).
7. **Triage of every red:** bin 1 (test fault), bin 2 (host fault, shown green on the same commit elsewhere) or bin 3 (product defect: K row, release-note line, fix in 1.2). Search the register first.
   - A finding from a fault build names its hook and the line where the hook fires (trial log 16).
8. **Standing clusters (3a TCP, 3b RDMA):** redeploy medium2 (TCP) and medium1 or mini-chain (RDMA) at `418124748274` and run `--gates identity,posix-core,posix-extras,posix-2client,posix-durability`.
   - Keep one log per step and run; the driver's collision is trial log 15.
9. **Report to fable:**
   - the combined table;
   - each red with its bin;
   - every NOTRUN with its reason;
   - the run dirs kept on each host.

   Then fable's review, the user's yes, and the release step in the tech lead's session.

## 5. The 28 rows that block alpha and are VERIFY

### 5a. Ruled out of the gate (fable, Dec 20; wave 1208)

K183, K198 and K29 now have blocks alpha no; they are verified in 1.2 and carry 1.0 release-note lines. K29 keeps its OT and OR results in the gate.

### 5b. Closed by the gate on their groups (16)

| Row | Group(s) |
|---|---|
| K18 | none in the plan (tier c); Hi runs the short ior-hard case. The plan has no check for it, see 5d |
| K21 | Hc, OR (repetition k21-seven-clients) |
| K33 | Q3T, Q3R, Hd (gate a13-node-addition); its Q6/Q9 checks read NOTRUN, see 5d |
| K38 | G, SC, Hi |
| K44 | Q3T, Q3R, Hd (gate a13-node-addition); its Q6/Q9 checks read NOTRUN, see 5d |
| K106 | G on node9900 plus three solo runs. The flock cell is 1.2, release-note line only (fable, Dec 20). |
| K256 | G (`test_raft`); RDMA figures without other runs on the hosts |
| K335 | G (`test_k335_decided_lock.py`) |
| K338 | G (`test_k190_cut`), plus the K338 entry of G part 2 |
| K344 | G, OT (repetition sigkill-8k), IN |
| K383 | K383C |
| K384 | G (`test_k171_report_wait`) |
| K392 | K392C |
| K414 | none in the plan (tier c); its fix is merged (b2aec3e56), so nothing is left to run |
| K416 | `test_fault_linked` (plan), plus the test-fault-units line of G part 2 |
| K418 | G (`test_kv_manifest_open`) |

### 5c. Rows with an owed cell (9)

For each row: (a) whether the fix is on devel; (b) whether a test in G, test-long or the POSIX suites goes red without the fix today; (c) what the owed cell would add. "In G" means the test has a budgets.tsv line, so make test or test-long runs it.

| Row | (a) Fix on devel | (b) Gate test red without the fix | (c) What the owed cell adds |
|---|---|---|---|
| K31 | yes, 24e58fb1d (RDMA session after fork/setsid) | Not shown. `test_rdma_fork_poller.py` is in G, but it is a source-order check: it would go red only if the order in the source were reverted, not on the runtime fault. The red-before (stat(), mkdir() and write 60 s timeouts on base 6a8a95bab, fcstor005 RDMA, wave 1162) came from an uncommitted probe, `tests/k31_base_probe.py`. | A gated RDMA mount cell: stat(), mkdir() and a 1 MB write() with exact read-back on a forked efs-fuse. The defect returns EIO from mkdir() (an error, not a false success). OR is the gated RDMA group, but which of its steps forks efs-fuse is not checked. |
| K42 | yes, wave 73; the reason assert merged in wave 1167 | yes: `test_k42_reap_owed.py` (in G) is FAIL on parent 7cd0a2637 (reason append-reap-owed, revoke rc -13 after 20.1 s) and PASS on devel 3 of 3 (wave 1136) | A shard held BUSY through the 20 s budget on a healthy quorum, with exit code and reason checked (session_revoke.c:115-118, 154, 168-169): the operator tool's refusal path under a busy shard. |
| K55 | yes | No red-before exists: with the guard switched off the slow mode still passed 3 of 3 over RDMA (wave 1153). `test_b6_unavailable` slow mode is in the gate, TCP only. | The slow mode over RDMA. It already ran by hand: PASS on devel a6a5ea08d, fcstor005 RDMA, 220 s (wave 1162). As a gated cell it would be a regression guard only. |
| K62 | yes, 02f861e4a | Partly: `test_k062_shrink_regrow.py` is in test-long (merged wave 1167, 10 s budget); whether it is red on the fix's parent is not on the row. `test_map_fresh_open` is in G. | The live matrix `tests/live/bb_overlay_authority.py` already moved to 1.2 (wave 1158). What stays for 1.0 is the wiring that wave 1167 merged; owed is a red on the parent for test_k062_shrink_regrow. |
| K205 | yes, server forwards (waves 160-218); client path on devel | yes for the server paths: `test_k205_prepare_stopped.py` and `test_k205_utimens_stopped.py` are in G (forced run: fsync() EIO at 30 s before, 0 after 6.6-6.9 s). `test_k205_item_fsync.py` is a guard run by hand, not wired. | One of three members stopped, a blocking write(), its errno and count: the write() path (EAGAIN becomes EIO at efs_fuse/write.c:557-565). One devel batch of eight on intel2 once failed "a writer did not finish", cause unknown, with no wrong bytes. |
| K234 | yes, wave 237 (the unmount waits until nothing is dirty or in flight) | Partly: `test_k190_unmount_hold.py` is in G and was red 3 of 3 on the old unmount. It reaches its trigger about 1 in 3; since 4fd27e21d a missed trigger is NOTRUN. Red on parent and green on devel 3 of 3 with the trigger reached is not on record. | The slow and loss cases from `scripts/evidence/k234/throttle.sh` (by hand: devel short 4 of 8, fix 0 of 8) moved into test-long. The defect kind: an unmount reports drained while accepted bytes are not stored (data loss). |
| K136 | yes, wave 106 (group-local guards; replica divergence) | yes: `test_k136_replica_digest.py` (test-long, 240 s) differs on pre-fix devel in 4 of 5 runs at 4 at once; the fix passes. `test_k136_removed_parent.py` reports NOTRUN when its hold is missed (4fd27e21d); its red on parent 3 of 3 is not on record. | The Owed line is a remainder, not a cell: retired-lane markers are never collected (64 rows and one inode number per removed HASHED directory), and a rename that replaces a HASHED directory does not retire its lanes. That is a metadata leak; no wrong data has been shown. |
| K329 | no: cause not known (four latency causes; the overshoot past 30 s moved to K417) | no: `test_k329_stat.py` is not wired (no budgets.tsv line); its --silent arm judged nothing from a3c2cb1f5 until claude/exempt-fixes (wave 1145) | stat() of an existing file returning EIO after tens of seconds on a loaded healthy cluster. An availability and errno case (3 errors in 20 on amd under load, 0 in 21 on idle fcstor005). |
| K372 | yes, merged Dec 18, wave 1161: 170d6430c (claude/k372-fix b012ad139), TSan stub 0f84b3e7d. The Owed line naming 5199a07a5 is stale. | yes: the seal mutation is red, and test_k372_session_end and test_k372_silent_owner are behavioural reds. All eight K372 units are in G. make -i, head vs devel, on xefs3 had no head-only ignored line. | No tsan run of the merged fix is on record. It is running now: the tester in local_38070bfa runs tsan on devel 418124748 over the K372 units (redirected from 5199a07a5). Then fable's second reading. |

### 5d. Mismatches between the plan and the alpha set (for fable to rule before the gate)

Found by checking `scripts/candidate_plan.tsv` against the 48 groups. The combine reads a check that has only SKIP as NOTRUN, so each item below makes a row NOTRUN unless it is ruled:

1. **K372:** the plan answers it only by `K372C`, a placeholder from Dec 14 (`echo 'K372 open() error with the file created: not fixed'; exit 1`). The fix has been on devel since wave 1161, so the row would read FAIL if K372C runs, or NOTRUN if it is left out.
   - Proposal: K372's plan line names its G units (test_k372_*, test_meta_apply), and K372C is removed.
   - This is a `scripts/` plan edit, outside the src/Makefile/tests freeze. It needs your yes and the user's merge yes.
2. **K33, K42 and K44 (block alpha):** their gates also name Q6T, Q9T, Q6R and Q9R (the 6- and 9-member runs of D48). Those groups are out of the alpha set by the Dec 19 draft, which the user has not confirmed.
   - Either the 6- and 9-member groups are in (about 213 min more), or these three rows close on their Q3 and Hd checks with `--ignore`, which can't apply to a check that has no attempt. That needs a plan change or your ruling.
3. **Non-blocking rows with out-of-set groups:**
   - Q6/Q9: K2, K4, K11, K16, K20, K34, K147, K157, K169, K173, K178, K197.
   - SK and SR: K15, K43, K298.
   - MT: K374, K376, K377, K382.
   - K387C to K407C placeholders: K387, K388, K389, K393, K395, K397, K398, K399, K403, K407.

   These read NOTRUN. That is expected for 1.2 rows, but each must be named in the report, not left as an unexplained NOTRUN.
4. **K18 and K414 (tier c):** no plan check, so the gate cannot close them; they close on their row evidence.
   - K18: the gate and RDMA runs of its Owed line.
   - K414: nothing owed.

## 6. Kept paths and removal

Every lane lists its kept run dirs, trees and logs in its hand-back. Nothing is removed during the gate; removal follows the user's yes on the removal sheet.
