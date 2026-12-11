# Candidate run rehearsal on intel2 (Dec 11 2026)

**Purpose:** run each group that a plan line in `scripts/candidate_plan.tsv` names for a FIXED or VERIFY row that blocks
alpha once, on one host, before the candidate run, to find what the harness, the instructions and the host cannot do.
**This is not qualification: no row verdicts, no row changed state because of this page.** Linked work: alpha 1.0
candidate run (`docs/status/2026-11/candidate-run-plan-20261124.md`, instructions `candidate-run-instructions-20261130.md`).
Verdict for the rehearsal as a whole: **NOTRUN for every row** (rehearsal only).

## Identity and environment

- Source: devel `f8a3ca3f0` (product tree identical to the tested one; `src/`, `include/`, `deps/`, `Makefile` unchanged by
  the branch commits below). Tree built with `EFS_GIT_ID=EFS_GIT_DESCRIBE=f8a3ca3f0e15a763ed5dac5672b64f628dfa7374`,
  `EFS_GIT_BRANCH=candidate`; a second tree with `EFS_FAULTS=1` for the fault groups. Binaries under
  `/data1/efs/bin/f8a3ca3f0e15/`.
- Host: **intel2** (reached as `intel2_efs`, account `efs`), Rocky 10.3, 8 CPUs, 15 GB RAM, `/data1` xfs, gcc 14.4.1,
  Python 3.12 (no 3.9 on the host: 3.9 syntax of changed tests was checked on the Mac with `ast.parse(feature_version=(3,9))`).
  No ior, no OpenMPI, no RDMA. Transport TCP, one host, all members of a cluster on it.
- libfuse: private **3.18.3** (commit `3dbcfce64ba0dd529cec7b94305662e7901a991b`), the run's own copy
  `/data1/efs/bin/f8a3ca3f0e15/lib`, library sha256 `5822c4a248a08ea61edd33455a38271b5e0b87fe46e70cd21c7d2d1d83021885`;
  `efs-fuse` resolves `libfuse3.so.4` there (`ldd`). The shared `/data1/efs/libfuse/3.18.3` (sha256
  `0a8c59294e31d51d98022d53a6c05e8e96b938e33b39e19da4e8e2443a15be83`) was redeployed from the libfuse branch at
  `528ee7d3e` mid-run: "nothing to do", `io_uring=no`, unchanged; this run kept its own copy. System fuse3 3.16.2 not used.
- Layout (D114): stores and scratch `/data1/efs/runs/rh1211/`, mounts `/data1/efs/mounts/rh1211/`, binaries
  `/data1/efs/bin/f8a3ca3f0e15/`, logs `/data1/efs/logs/f8a3ca3f0e15/`. Interim deviation: the source tree sat under
  `/data1/efs/runs/rh1211/src/` (D114 was announced mid-run). A watcher on `/proc/mounts` saw **no EFS mount outside
  `/data1/efs/mounts`** in the Q, nine-gate and OT runs (`outside-mounts.txt` empty). The first Q/short-group attempts
  (`/data1/efs/runs/rehearsal-1211`, older `/tmp/rh1211`) predate D114 and are left for the next holder's clean-in.
- One group at a time (intel2 resets new ssh connections under load; one ssh master connection was reused).

## Results

Wall times from driver/qualify logs. "Ceiling" is the group's `timeout_s`.

| group | host | wall | result | what was missing or broken |
| --- | --- | ---: | --- | --- |
| K283 | intel2 | 74 s | PASS | none |
| K293 | intel2 | 8 s | PASS | none |
| K255 | intel2 | 19 s | PASS | none |
| K298 | intel2 | 120 s | PASS | none |
| K297 | intel2 | 4.7 s | PASS | none |
| K236 | intel2 | 186 s | PASS | its `make` in the source tree rebuilt `efsd` without a build identity (fixed, below) |
| Hd | intel2 | 65 s | PASS | none |
| Hc | intel2 | 294 s | FAIL | host too small: 7 mounts x 8 jobs on 8 CPUs; all 7 clients rc 1, cases hit their 30 s / 75 s limits. K21-stop part PASS. Needs more than 8 CPUs |
| SC | intel2 | 200 s (cut) | FAIL | each pass takes 75-85 s here against 20 s budgeted; 2 of 10 passes done at the ceiling. Needs a faster host or an owner decision on the ceiling (not changed) |
| Hh | intel2 | 0.1 s | NOTRUN | no ior at `~/efs-tools/ior-4.0.0-ompi/bin/ior`, no OpenMPI; Hh also needs 36 cores |
| Hi | intel2 | 0.1 s | NOTRUN | no ior (as Hh) |
| G | intel2 | 1810 s (cut) | FAIL | host too small for G's budget: 822 of 1091 commands done at the 1800 s ceiling with 8 jobs on 8 CPUs; 10 failures, each **passes alone** (table below) |
| Q3T | intel2 | 3127 s | PASS (18 gates) | 9 gates mounting under their own work directory were skipped on the first run; rerun below |
| Q6T | intel2 | ~3160 s | PASS (17 gates) | same 9 gates skipped |
| Q9T | intel2 | 3523 s | PASS (17 gates) | same 9 gates skipped (the runner's own wall of 5513 s includes about 33 min of my gap between groups) |
| nine skipped gates (loopback-3) | intel2 | 1612 s | 8 PASS, `soak` FAIL | append-failover, k269-getattr-reuse, k14-torn-read, k13-tickets, fragment-integrity, gc-reclamation, ao-readdir, d5-expiry pass; `soak` refused its work path (fixed, below) |
| soak (short) | intel2 | 565 s | PASS | `--hours 0.1` only (the 4 h soak belongs to the candidate run); mounts at `/data1/efs/mounts/rh1211/soak/w/.m/cluster/{mnt-0,mnt-1,mnt-final-0,mnt-final-1}` |
| OT | intel2 | 4810 s (cut at 4800) | FAIL / mostly NOTRUN | see OT below |
| OR, Q3R, Q6R, Q9R | - | - | not rehearsed, host | RDMA: no free mlx5 host |
| SK, SR | - | - | not run | 4 h soaks, excluded by the task |

### G failures (each rerun alone afterwards, same tree)

| # | command | failure in the full G run | alone |
| ---: | --- | --- | --- |
| 24 | `tests/faults/harness.py --self-test` | `assert_safe_work` refused TMPDIR under `/data1/efs/mounts` (mount rule vs harness; moot with TMPDIR in `runs/`) | pass, 0 s |
| 218 | `test_k33_setup.py` | stub spawn returned no pid (fixed) | pass, 0 s |
| 297 | `test_qualify_driver.py` | usage error with TMPDIR under mounts; with TMPDIR in a run directory it hung (fixed) | pass, 6 s |
| 375 | `test_k262_rw_span.py` | SIGABRT in its C helper | pass, 4 s |
| 391 | `test_k102_removed_inode_flush.py` | assertion, report-sync-fail ACKs within retry budget | pass, 5 s |
| 897 | `test_k236_cross_mount.py --stat-beside-creates` | stat 7.8 s, bound 5 s | pass, 10 s |
| 910 | `test_k190_wave.py skew` | drain 20.1 s | pass, 7 s |
| 926 | `test_k122_same_chunk.py 4k-disjoint` | longest call 5.71 s, bound 1 s | pass, 15 s |
| 947 | `test_k131_rename_open.py` | timed out after 240 s | pass, 117 s |
| 1015 | `test_k192_mknod_burst.py` | burst did not end in 25 s | pass, 16 s |

The timing failures are what 8 jobs on 8 CPUs produce; no bound was raised. `test_k262_rw_span` aborted once under load and
passed alone; it was not repeated.

### OT on intel2

OT ran its cells serially in `own_runs.sh` order plus a second lane for `tcp-h04`, and **used its whole 4800 s ceiling; it
was not stuck**. `tcp-h01-live` took 13:57-15:04 (w52-20k 1665 s and 1218 s, stepdown-8k 444+426 s, lostreply-2k
152+148 s = 4053 s), then `k110-settled-tcp` rep 1 (481 s, rc 1) and rep 2 (cut at 15:17). The `tcp-h04` lane (46 repetitions,
2678 s, all rc 0) finished. `tcp-h02/h03/h05/h06/h08/h14b` and `clean-stop` never started. **Host-capacity note:** w52-20k
at 1665 s on 8 CPUs with two lanes is why the ceiling is out of reach on this host; the Nov 26 dry run on node9900 took
4307 s for the group.

**K110 sigkill-8k fails here, 6 of 6 times** (rep 1 inside OT, then five reruns alone on the same tree, walls 444-533 s):
integrity PASS (8000/8000 acknowledged, 0 missing, 0 duplicates, 0 holes) but `final_fsync_zero` false and both
post-recovery `fsync()` calls returned EIO (errno 5) in 13-68 ms. rep 4 also exceeded the 5 s report-latency bound
(6504 ms; rep 1 had 5793 ms). Facts from the kept logs (`/data1/efs/logs/f8a3ca3f0e15/k110x5/`):

- No `write()` and no mid-run `fsync()` returned an error in any rep. The first error is the writers' final fsync, 8-11 s
  after the last kill, on a fresh descriptor (each writer closes before the settle gate and reopens for the final fsync;
  the post-recovery fsyncs open their own descriptor). Six `efs-fuse fsync: I/O error (efs_rc=-1) ino=4097` lines per rep:
  four writers plus two post-recovery calls. So it is not an fd-latched error.
- The error is recomputed by every fsync from per-chunk fragment state. Cause lines: `fsync ino=4097 chunk=N ...
  fragments=LDL: 1 of 3 durable; need 2 (a member of another incarnation lost a fragment) (rc=-1)`, then `fsync: restarted
  members: 817 fragments proven by their barrier history, 505 lost` (rep 1; lost 508/504/764/624 and proven 745/820/609/778
  in reps 2-5). During the kills the client logged `put_fragments ... degraded acknowledgement ... why=no-spare` for each
  down member.
- No request id or attempt number is attached to the error; nothing earlier set an error state on the file.

This is a candidate regression on a VERIFIED row and is for the owner; this page claims nothing beyond the facts. Whether it
reproduces on a larger host is not established by this rehearsal.

## Fixes made (harness only; `src/` untouched)

Landed on devel by the tech lead: `d560ffdc7` (qualify a13 accepts a layout in a run directory), `1089d3148` (k18 ior_hard:
no ior gives NOTRUN, exit 3, before any store), `6ef315731` (candidate_run gives every group the candidate build identity),
`c23228cef` (qualify loopback/A13/C5 mounts under `/data1/efs/mounts/<run>`), `a476fc147` (test_k33_setup stub pid),
`9e02fb9d5` (k33_daemons janitor race).

Handed over on branch `claude/confident-lumiere-616103`:

- `6b90467a6` tests: harness mounts under `/data1/efs/mounts/<run>` (`tests/store_root.mount_path`; k33_daemons, live
  append_failover, gc_reclamation, k13_ticket_cluster, posix_expiry, qualify, k14 script).
- `4786da1e8` k05 fence gate script: same rule.
- `5f27097c9` two units pass with TMPDIR inside a run directory (a refusal case used a TMPDIR path and started a real cluster).
- `12f775dda` soak: work and out may be in a run directory (`live_path` instead of the `/data1/efs` substring; test with red-before).

After `6b90467a6` and `4786da1e8` the nine gates that mounted under their own work directory (append-failover,
k269-getattr-reuse, k14-torn-read, k13-tickets, fragment-integrity, gc-reclamation, ao-readdir, d5-expiry, soak) ran on
intel2 with no mount outside `/data1/efs/mounts` (fragment-integrity mounts nothing); soak passed with `12f775dda`.

## Fix list (not done here)

1. Operator instructions and driver do not name the `<host>_efs` aliases, the D114 paths or the exact libfuse (3.18.3,
   commit `3dbcfce6...`); `candidate_run.py` should record the libfuse per group and refuse a mismatch.
2. Hc needs more than 8 CPUs; SC needs a faster host or the owner's decision on the 200 s ceiling; Hh and Hi need ior,
   OpenMPI and (Hh) 36 cores; G needs a bigger host or fewer jobs (not run on 8 CPUs); OT's 4800 s ceiling is out of
   reach on 8 CPUs.
3. Q cells on a host without RDMA cannot run Q3R/Q6R/Q9R/OR; no free mlx5 host.
4. The instruction/driver order let K236's `make` in the shared tree strip the build identity so every later group failed
   the identity check (fixed in `6ef315731`).
5. `qualify.py` loopback put its mounts under `--work` (fixed: `c23228cef`); other tests may assume TMPDIR outside
   `/data1/efs` or inside it; only the ones listed above were checked.
6. `run_cmds.sh` deletes each repetition's run directory, so the logs of a failing OT repetition are lost; K110 needed a
   rerun with logs kept to say anything about it.
7. Leftover from a cut OT repetition: a stale mount at `/data1/efs/mounts/rh1211/t-ot/` (daemons gone) was unmounted by
   path before the K110 reruns.
8. The 10 G failures above: all timing or load; none reproduces alone.

## Reproduction

Build: `git archive` of the branch head into `/data1/efs/src/<commit12>`, `make` with the identity variables above (and
`EFS_FAULTS=1` for the fault tree), libfuse from `make libfuse LIBFUSE_VERSION=3.18.3` (or `scripts/deploy-libfuse.sh`).
Groups: `python3 scripts/candidate_run.py --groups <G> --skip <all other groups> --src --faults --sha --dir --transport tcp`;
Q cells: `python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3|6|9 --candidate <sha>
--work <runs dir> --out <runs dir> [--skip|--gates ...]`; short soak: `python3 scripts/soak.py --work W --out O --hours 0.1
--profile endurance --source <sha> --port-base 19820`; K110: `python3 tests/live/append_failover.py --root T/run --port 19500
--rel <src> --records 8000 --writers 4 --failover kill --interval 4 --first-event 3 --down 5 --settle-before-fsync
--post-fsync` with `EFS_TRANSPORT=tcp`. Raw logs stay on intel2 under `/data1/efs/logs/f8a3ca3f0e15/`; they are not
committed and can be deleted once this page is merged.
