# Stage 2 run map (Task S1, Nov 22)

**Nov 24: the user answered all ten questions** ([D60](../decisions.md#d60--stage-2-run-rules-run-map-questions-1-to-5-and-7-to-10-user-nov-24), [D61](../decisions.md#d61--alpha-10-surface-the-proposed-operator-commands-user-nov-24)) ("Adopt all nine (Recommended)" for 1 to 5 and 7 to 10, "As the audit says (Recommended)" for 6). Each answer is one line under [Questions for the user](#questions-for-the-user); the harness rows H2 and H8 are built and H4 and H7 are not needed ([applied](stage2-answers-applied-20261124.md)).

**Verdict: NOTRUN for Stage 2 itself (no candidate is frozen, so nothing owed here ran as acceptance); the dry run ran three gates (identity PASS, topology NOTRUN by rule, posix-extras PASS) and was then stopped.** Planning page: no K row, checklist mark or ledger row changes because of it.

**Result:** the 38 Stage 2 items (A1 to A13, S1 to S5, B1 to B6, C1 to C5, D1 to D5, E1 to E4; E5 moved to P1) sort into **24 (a) runnable now (22 when this page was written; A1 and D5 moved after [S2](stage2-harness-h1-h3-h5-20261123.md)), 4 (b) after a small harness change, 0 (c) no gate, 10 (d) not a run**; one more row outside the checklist, the D48 ior scaling acceptance (T4), is class (c). Ten questions for the user are at the end. With everything runnable, one clean pass is about **11 hours of wall time on two hosts** (estimate, see below).

- **Purpose and gate:** make Stage 2 startable the day Stage 1 closes: a run or a named decision for every item of [checklist sections A, S, B, C, D, E](../archive/alpha-1.0-checklist-history.md#a-stage-2-freeze-a-reproducible-candidate-and-support-matrix) on 3, 6 and 9 members ([D48](../decisions.md#d48--alpha-10-cluster-sizes-3-6-and-9-ior-throughput-must-rise-with-the-member-count-user-nov-10), the user's Nov 21 rule: no particular host, only RDMA matters). Related: [candidate run plan](candidate-run-plan-20261121.md) (VERIFY rows, 16 runs), [Stage 2 gates](../2026-10/stage2-gates-20261024.md).
- **Tested source:** devel `add6c334a`, no product code change (the branch commit adds this page and regenerates `architecture-full.md`, `architecture.html`, `diagnostics.md` and `graphify-out`). Built on node9900 from `git archive` with `EFS_GIT_ID=add6c334ae82a6fe61024de8bb95501078a8d799`, `EFS_GIT_DESCRIBE=add6c334a-s1`, `EFS_GIT_BRANCH=claude/s1-stage2-audit-db726a`, gcc 11.5.0. Provenance caveat: the binaries are the product of `make -j8 all efsd` runs (rc 2, the test link failure of finding 1; the first run started while `tar` was still extracting, so its compile errors were discarded and the tree was reused without a clean); a following `make efsd efs-fuse efs-mgmt` only printed "up to date". The identity gate read the expected commit from all of them, but the binaries were not rebuilt from a clean tree.
- **Environment of the dry run:** node9900 (192 CPUs, RHEL 9, Python 3.9), TCP loopback, three members, direct fragment I/O, ports 21040 and 21000, work tree under `/tmp/efs-s1-w-A` (deleted). Load average was 17 to 33 (V2 was running `loopback-6` and `loopback-9` beside it, other sessions too); `uptime` is in `A.uptime`.
- **What this page read, not ran:** the checklist, `scripts/qualify.py plan`, `scripts/qualify_matrix.json`, `docs/how-it-works/settings.md`, the surface page, and V2's timing and verdicts for `loopback-3` and `loopback-6` on its own candidate `65cc5b54f` (`~/efs-artifacts/v2-tcp-dry-20261122/`, read only, not reviewed here).

## Counts

| Class | Meaning | Items | Count |
| --- | --- | --- | ---: |
| (a) | runnable now as written, exact command in the table | A1, A6, A7, A13, S3, S4, B1, B2, B3, B4, B5, B6, C1, C2, C3, C5, D1, D2, D3, D4, D5, E1, E2, E3 | 24 |
| (b) | runnable after a small harness change | A2, A5, C4, E4 | 4 |
| (c) | no gate exists | none of the 38; outside the checklist: D48 T4 (ior scaling) | 0 (+1) |
| (d) | not a run: a document or a decision | A3, A4, A8, A9, A10, A11, A12, S1, S2, S5 | 10 |

Class (a) means a command exists and has been seen to start on the new matrix (by V2 or here); it does not mean the gate passes. In V2's `loopback-3` run, 21 of 26 gates passed, `identity` and `topology` were NOTRUN, `soak`, `ao-readdir` and `d5-expiry` failed; in `loopback-6`, `d4-progress` failed. Those verdicts are V2's to analyse.

## Reading the table

- `QUAL(N)` is `python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-N --candidate C --work DIR/w --out DIR/o`, with `--gates g1,g2` to select gates and `--rdma-dev mlx5_0` on an RDMA host (today fstor007). `C` is the frozen commit; the trees must be built as in the [freeze procedure](#freeze-procedure).
- **Cells.** "3/6/9 T+R" means 3, 6 and 9 members over TCP and over RDMA: six runs. "once" means the harness starts its own private cluster of a fixed size, so `loopback-6` and `loopback-9` skip it (`skip` list in the matrix); it runs in `loopback-3`, over RDMA where the harness has an RDMA mode. Question 2 asks whether "once" is enough.
- **Static** items need no cluster and no transport.
- **Fixture overrides.** `--fixture KEY=VALUE` (a driver fixture key; the value is read as JSON, else as a string, so `soak_profile=endurance` works) replaces the topology's own fixture value (`scripts/qualify.py:3479`).
- **Time** is the matrix's estimate unless marked; "V2" is V2's measured wall time for a whole topology.

## Item table

| Item | Text (one line) | Mark | Needs | Gate or script | Class | Command, or what is missing | Time |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A1 | One candidate commit; identify all daemon, client and harness revisions | [ ] | 3/6/9 T+R | `identity` | (a) | `QUAL(N) --gates identity`. H1 done on branch `claude/s2-stage2-harness-228835`: the gate fails when the binaries' build id does not carry `--candidate`, and records sha256 of `efsd`, `efs-fuse`, `efs-mgmt` and `tests/faults/efsd` when it is built (required when `ao-readdir` or `soak` is selected) per host; a missing hash, a malformed or absent `--candidate`, a `-dirty` build or a hash that changes during the run is never a PASS | under 1 min each |
| A2 | Record enabled features, transport and storage settings | [ ] | 3/6/9 T+R | `identity`, `topology` | (b) | `QUAL(N) --gates identity,topology`. `topology` records them but returns NOTRUN on one host (H2, after question 1) | under 1 min |
| A3 | Supported node range; qualify 3, 4 and a larger topology | [ ] | 3/6/9 T+R | `topology` | (d) | Text says 3, 4, 5; D48 says 3, 6, 9 and the matrix samples 4 and 5 (`loopback-4`, `loopback-5`). Needs the reworded item and a published limit (question 1) | under 1 min |
| A4 | Distinct physical hosts for distributed acceptance | [ ] | 3/6/9 T+R | `topology` | (d) | Contradicts the Nov 21 rule; the gate returns NOTRUN for any single-host cluster. Reword A4 (question 1) | n/a |
| A5 | Record quota, disks, RDMA devices, mounts, clients, deadlines, fixtures | [ ] | 3/6/9 T+R | `topology`, `identity`, `a5` block of the matrix | (b) | Every run writes `result.json` and the summary. H3 done: every gate's `result.json` has `host_env` (work dir filesystem type, mount options, free and total bytes, and the RDMA device's presence, GUID and firmware when `--rdma-dev` is given); partial: disks and HCAs of remote hosts stay "not recorded" and no RDMA run has happened, so A5 stays (b) | recorded by every run |
| A6 | Inventory every environment variable, option, field and compile mode | [ ] | static | `scripts/env_inventory.py --check`, `scripts/gen_settings.py --check` | (a) | `python3 scripts/env_inventory.py --check docs/how-it-works/settings.md && python3 scripts/gen_settings.py --check` (both pass at `add6c334a`) | seconds |
| A7 | Decide and remove A/B alternatives | [ ] | static | same, plus `tests/test_env_removed.py` | (a) | same commands; `make test`. Residual switches in [the inventory](#what-is-still-switchable-in-a-production-build) (question 6) | seconds |
| A8 | Keep only justified configuration | [ ] | static | settings page, [A8 audit](a8-tunables-20261110.md) | (d) | Numeric part done; open: the deployment-input review, the `--writers` contradiction (surface page "out, proposed" against settings page "Justified") and the nuc launch default for `EFS_RAFT_APPLIED_INTERVAL_MS` (questions 6, 8) | n/a |
| A9 | Metadata leadership: remove `EFS_METADATA_BALANCE`, publish placement | [ ] | 3/6/9 T+R | `scripts/leader_placement.py` | (d) | Variable removed. The measurement exists only as a script (600 s per run, step-downs, restarts) and has no acceptance criterion: 41.5 % of the run with both leaders on one node at 3 members (loopback, Oct 25). Decision (question 7); then wire it into `qualify.py` as a plugin (small) | 10 min per cell |
| A10 | Launch, portal and help match the removals | [ ] | static | `~/git/devops` `test_start_mode.py` (outside this repo) | (d) | The changes are outside the repository (never edited here); Nov 9 read-only check found devops clean, portal and gateway unchecked (question 8) | n/a |
| A11 | Publish the reduced matrix and rationale; qualify the selected paths | [ ] | 3/6/9 T+R | the matrix page, all runs below | (d) | Page [a11](../2026-10/a11-qualification-matrix-20261024.md) is written for 3, 4, 5 distinct hosts and 28 combinations; republish for 3, 6, 9 and the counts of this page. Qualification is the union of the runs below | n/a |
| A12 | Closure: every selector removed or justified, with gate results | [ ] | static | `env_inventory.py --check` | (d) | Closure page [a12](../2026-10/a12-closure-20261025.md) is dated Oct 25; redo its counts on the candidate (this page: 58 variables read, 16 behaviour-affecting) | n/a |
| A13 | Simple startup and online growth 3 to 4 to 5, interrupted join, single-loss | [ ] | once, T+R | `a13-node-addition` | (a) | `QUAL(3) --gates a13-node-addition` (RDMA: add `--rdma-dev`). It grows its own 5-member cluster, so `loopback-6`/`-9` repeat the same run; growth beyond 5 is not exercised. V2: PASS | 5 to 10 min |
| S1 | Mark every user-facing surface in or out | [ ] | static | [surface page](../../using/alpha-1.0-surface.md), `tests/test_cli_docs.py` | (d) | Seven rows still *proposed* (question 6). `python3 tests/test_cli_docs.py` checks names only | n/a |
| S2 | Publish the POSIX subset and every known gap | [ ] | static | [POSIX page](../../using/alpha-1.0-posix.md), the POSIX suites | (d) | Re-audit against the candidate (last audit `ec3e09306`, Oct 25): case counts (218 core, 5 extras, 68 two-client, 27 durability) and deviations P1 to P15 | half a day of reading |
| S3 | Operator workflows documented and tested | [ ] | 3 members | `tests/test_operator_workflows.py`, `test_cli_surface.py`, `test_k33_growth.py` | (a) | `make test-long` (needs the `EFS_FAULTS` daemons) or each script alone. `shrink-quota` has no operator-workflow test (only live gates use it) | about 2 min |
| S4 | Effective settings listing | [x] | static | `tests/test_settings_listing.py` | (a) | `make test`; done Oct 30, regression only | seconds |
| S5 | User documentation, matrix, limitations | [ ] | static | alpha guide, release notes | (d) | Re-audit of guide, `operations.md`, `quickstart.md` on the candidate; needs the A11 page and the limitations list | half a day |
| B1 | Chunks and packed segments use D1/D2/P on distinct nodes (persisted inventories) | [ ] | 3/6/9 T+R | `b-checks` (`scripts/b_checks.py`) | (a) | `QUAL(N) --gates b-checks`; V2 PASS at 3 and 6 | about 10 min (pack wait 300 s) |
| B2 | Boundary sizes, reconstruct from any pair, refuse corrupt fragments | [ ] | 3/6/9 T+R | `b-checks`; `fragment-integrity` (`tests/live/fragment_integrity.py`) | (a) | `QUAL(N) --gates b-checks`; `QUAL(3) --gates fragment-integrity`. The latter has no RDMA mode and runs only at its own 3 members (question 3) | 10 min; 10 s to 1 h |
| B3 | Placement uses all nodes at 3, rotates at 4, spreads at more | [ ] | 3/6/9 T+R | `b-checks` | (a) | as B1. Rotation at 4 is a unit test in `make test-all`; no live 4-member cell is in the 3/6/9 set | within B1 |
| B4 | Packing placement audited separately | [ ] | 3/6/9 T+R | `b-checks` | (a) | as B1 | within B1 |
| B5 | Logical quota against physical use, overhead, ENOSPC | [ ] | 3/6/9 T+R | `b-checks`, `tests/test_b_geometry.py` | (a) | as B1; `make test-all` for the full member and growth cases | within B1 |
| B6 | One member unavailable: reads reconstruct, writes never falsely succeed | [ ] | 3/6/9 T+R | `b6-member-down` | (a) | `QUAL(N) --gates b6-member-down`; V2 PASS at 3 and 6 | about 20 min (estimate) |
| C1 | Core, extras and two-client POSIX suites pass | [ ] | 3/6/9 T+R | `posix-core`, `posix-extras`, `posix-2client` | (a) | `QUAL(N) --gates posix-core,posix-extras,posix-2client`; posix-extras PASS here in 60 s; V2 PASS | about 3 to 30 min |
| C2 | Create, write, fsync, reopen, truncate, rename, links, session fencing | [ ] | 3/6/9 T+R | `posix-core`, `posix-durability` | (a) | `QUAL(N) --gates posix-core,posix-durability` (`--allow remount` is in the topology) | within C1 plus 2 min |
| C3 | Concurrent readers and writers, hot directories | [ ] | 3/6/9 T+R | `posix-2client`, `posix-core`, `append-failover` | (a) | `QUAL(N) --gates posix-2client,posix-core`; `QUAL(3) --gates append-failover` (RDMA: `--rdma-dev`) | 17 to 19 min for append-failover |
| C4 | Publication receipts, retries, lost replies | [ ] | once, T (+R for some) | `append-failover`, `k14-torn-read`, `k13-tickets`, `ao-readdir` | (b) | `QUAL(3) --gates append-failover,k14-torn-read,k13-tickets,ao-readdir`. Missing: `ao-readdir` and the full K14 phases need `tests/faults/efsd`, which no gate builds (V2: `ao-readdir` FileNotFoundError); since H1 the run refuses at once with one message when it is missing (build it per freeze step 4); `k13-tickets` has no RDMA mode (H4) | up to 3 h (deadlines) |
| C5 | Apply, protocol and session correctness gates (W127 to W134, W72, D25) | [ ] | 3/6/9 T+R | `c5-protocol-live`, `make test-all` | (a) | `QUAL(N) --gates c5-protocol-live`; `make test-all` once on the candidate tree. V2 PASS (wire 33 of 33 at 3, 66 of 66 at 6) | 2 min; test-all about 30 min |
| D1 | Packed mappings, inventory savings, exact reads after cold restart | [ ] | 3/6/9 T+R | `d1-packing` | (a) | `QUAL(N) --gates d1-packing`; V2 PASS | about 10 min plus restart |
| D2 | Overwrite, truncate, unlink, compaction, exactly-once reclaim | [ ] | once + 3/6/9 | `d1-packing`, `gc-reclamation` | (a) | `QUAL(N) --gates d1-packing`; `QUAL(3) --gates gc-reclamation` (RDMA capable, own four-member cluster); V2 PASS at 3 | up to 2 h |
| D3 | `.efs` commands and queries under ordinary I/O | [ ] | 3/6/9 T+R | `posix-extras`, `d3-efs-load` | (a) | `QUAL(N) --gates posix-extras,d3-efs-load`; V2 PASS | about 13 min |
| D4 | Bounded progress with packing, indexing, KV maintenance | [ ] | 3/6/9 T+R | `d4-progress` (`scripts/d4_progress.py`) | (a) | `QUAL(N) --gates d4-progress`. V2: PASS at 3, FAIL at 6 ("backlogs not drained within 900 s"); a FAIL is not a missing gate | about 1 h (estimate) |
| D5 | Expiry qualified with the policy off and on | [ ] | once, T | `d5-expiry` | (a) | H5 done: the matrix says "once" (the gate runs in `loopback-3` and is skipped at 6 and 9; its harness runs its own four-member cluster). V2 FAILed it at 3 (a `posix_suite.py` step; cause not examined here, possibly the missing `EFS_FAULTS` tree). No RDMA mode | about 10 min |
| E1 | Exact manifest of acknowledged files verified after the mixed workload | [ ] | 3/6/9 T+R | `e1-manifest` | (a) | `QUAL(N) --gates e1-manifest` (`--allow restart`); V2 PASS | about 5 min plus restart |
| E2 | Clean client stop and unmount, orderly daemon stop, restart, remount, reverify | [ ] | 3/6/9 T+R | `e2-client-stop`, `posix-durability`, `e1-manifest` | (a) | `QUAL(N) --gates e2-client-stop,posix-durability,e1-manifest`; V2 PASS | about 2 min |
| E3 | Orderly leader turnover, reconnect, catch-up of returning members | [ ] | 3/6/9 T+R | `e3-turnover`, `tests/test_e3_catchup.py` | (a) | `QUAL(N) --gates e3-turnover`; `python3 tests/test_e3_catchup.py 3` and `5` | about 5 min each |
| E4 | Small-file and large-file fixtures with declared counts; cold reads, queries, reclaim; endurance | [ ] | 3/6/9 T+R | `e4-scale`, `soak` | (b) | `QUAL(N) --gates e4-scale` runs a reduced fixture (2000 small and 2 x 32 MiB per member; 54 min whole `loopback-3` in V2); the checklist defaults (5000 and 2 x 256 MiB) have never run: add `--fixture e4_small_per_member=5000 --fixture e4_large_mib=256` (question 4). `soak` needs `tests/faults/efsd` (V2: failed late; since H1 the run refuses early with one message); the 4 h run needs `--fixture soak_hours=4 --fixture soak_profile=endurance` | e4 unmeasured at defaults; soak 4.5 h |
| T4 | (not a checklist item) D48: ior throughput rises with the member count in every category | n/a | 3/6/9 T+R | none | (c) | `ior` is not installed on node9900 or fstor007; no script (H6) | 3 sizes x 2 transports x 3 runs |

## Coverage at 6 and 9 members, and over RDMA

`loopback-6` and `loopback-9` run 17 gates each (the matrix `skip` list drops eight). Left uncovered at 6 and 9 members, by design, because those harnesses start private clusters of their own: **C4** (`append-failover`, `k14-torn-read`, `k13-tickets`, and `ao-readdir`), the live half of **B2** (`fragment-integrity`), the live half of **D2** (`gc-reclamation`), **D5** (`d5-expiry`), and the soak half of **E4**. A13 runs its own five-member cluster in every topology, so at 6 and 9 it adds nothing. The same holds for the `append-failover` half of **C3**. Question 2 asks whether that is enough; if not, each of the eight harnesses needs a member-count option (H7).

RDMA: every "T+R" row needs an HCA, so the RDMA column runs on fstor007 only (`--rdma-dev mlx5_0`); node9900 has `mlx5_0` in `ibv_devices` but is treated as TCP only. `append-failover`, `k14-torn-read`, `gc-reclamation` and `ao-readdir` take `--rdma-dev`; `k13-tickets`, `fragment-integrity` and `d5-expiry` do not (their private clusters are TCP).

## Harness changes and missing pieces, smallest first

Sizes are my estimate from reading the code, not measured. H1, H2, H3 and H5 edit `scripts/qualify.py` or the matrix, which V1 to V3 own today (the V1 branch `claude/v1-owed-harnesses-89cee3` touches neither file; V2 and V3 have no commits yet), so the coordinator sequences them after those sessions.

| Id | What | Items | Size |
| --- | --- | --- | --- |
| H5 | **Done in S2.** Matrix: D5 lists 3/6/9 but the gate is skipped at 6 and 9; set the item to "once" (or drop the skip) | D5 | one line of JSON |
| H3 | **Done in S2.** Record filesystem, free space, mount options and HCA per run in `result.json` | A5 | small, under 40 lines in `scripts/qualify.py` |
| H2 | **Done Nov 24.** `g_topology` records the member and host shape in `result.json` and PASSes on the shape its matrix topology declares; NOTRUN, with the reason, for a cluster that does not match or declares none | A2 to A5 | small |
| H1 | **Done in S2.** Candidate identity in `qualify.py`: compare the key with `--candidate`, record sha256 of `efsd`, `efs-fuse`, `efs-mgmt` and of the `EFS_FAULTS` tree's `tests/faults/efsd`; fail early with one message when `tests/faults/efsd` is missing (today `soak` and `ao-readdir` fail late) | A1, C4, E4 | small to medium |
| H4 | **Not built (question 3: TCP only).** RDMA mode for `k13-tickets`, `fragment-integrity`, `d5-expiry` | B2, C4, D5 | none |
| H8 | **Done Nov 24.** `qualify.py` gate `leader-placement` runs `scripts/leader_placement.py` (report only: records the measured share, never FAILs; a run that could not measure is NOTRUN) | A9 | small |
| H7 | **Not built (question 2: once, at the harness's own fixed size).** A member-count option for `append_failover.py` (748 lines), `k14_atomic_cluster.sh`, `k13_ticket_cluster.py`, `fragment_integrity.py`, `gc_reclamation.py` (3,326 lines), `qualify_ao_readdir.py`, `posix_expiry.py`, `soak.py` (814 lines); `ticket_put.Cluster` already takes `members`, but the harnesses name nodes by number | C4, B2, D2, D5, E4 at 6 and 9 |none |
| H6 | `ior` installed or built on node9900 and fstor007, a script for 3/6/9 members x TCP/RDMA, median of at least three runs (D48 T4) | outside the checklist | large; the run plan calls it H-h |
| – | Documents: S2, S5, A8, A11, A12 re-audit on the candidate; A10 outside the repo | S2, S5, A8, A10 to A12 | about 1.5 days of reading and writing, no code |

Largest missing pieces: (1) H6 (ior scaling, a Stage 1 acceptance that Stage 2 inherits); (2) H7 (live harnesses at 6 and 9 members, conditional); (3) the documentation re-audit (S2, S5, A8, A11, A12) with the A10 devops and portal changes.

## What is still switchable in a production build

Method: `python3 scripts/gen_settings.py --check` (PASS), `python3 scripts/env_inventory.py --check docs/how-it-works/settings.md` (rc 0; it fails any fault hook read outside `#if EFS_FAULTS`), `env_inventory.py --kinds` for file and line (current tree), `src/server/efsd.c` and `src/mgmt/efs_mgmt.c` for options. Of 147 inventoried names, 89 are fault or test hooks (not read by a normal build) and 58 are read by a normal build: 9 deployment inputs, 7 numeric tunables, 39 observability, 3 tool inputs of `efs-mgmt`. The 39 observability names are classed "change no behavior" by the A8 audit; I did not re-verify that. They are: `EFS_BATCH_OBS` common/batch_obs.c:48, `EFS_BENCH_PERF_ACK` bench/perf_control.h:11, `EFS_BENCH_PERF_CONTROL` bench/perf_control.h:11, `EFS_BENCH_PHASE_MARKERS` bench/bench_local.c:551, `EFS_BUF_BUDGET_TRACE` client/bufpool.c:198, `EFS_DCACHE_TRACE` client/write.c:4711, `EFS_DEEP_PATH_PROF` client/efs_fuse/lookup.c:267, `EFS_FLOCK_DBG` client/efs_fuse/plock_init.c:248, `EFS_GC_DBG` server/raft_host.c:9614, `EFS_IO_STATS` common/metrics.c:195, `EFS_LOG_TS` common/log_ts.c:148, `EFS_METRICS` common/metrics.c:194, `EFS_METRICS_PATH` common/metrics.c:194, `EFS_MGMT_CHUNKS` mgmt/efs_mgmt.c:3704, `EFS_OPID_STATS` client/inode_rpc.c:357, `EFS_OPID_TRACE` client/efs_fuse/open.c:431, `EFS_OPID_TRACE_VERBOSE` client/inode_rpc.c:410, `EFS_PACK_DBG` server/packer.c:1404, `EFS_PERF_PATH` bench/bench_local.c:1060, `EFS_PUT_PHASE_PATH` client/efs_fuse/main.c:985, `EFS_PUT_TICKET_DBG` client/put_ticket_owner.c:42, `EFS_QUERY_STAGE_TRACE` common/query_stage_trace.h:16, `EFS_QUERY_WORK_SOCKET` common/query_stage_trace.h:48, `EFS_RAFT_AE_DBG` raft/raft.c:1762, `EFS_RAFT_DBG` raft/raft.c:830, `EFS_RAFT_OBS` kv/kv_compact.c:978, `EFS_RDMA_TRACE` common/common.c:198, `EFS_READ_FRAG_PROF` client/read.c:111, `EFS_READ_PROF` server/raft_host.c:5337, `EFS_RECEIPT_TRACE` server/raft_host.c:26989, `EFS_REPLY_BUFFER_TRACE` client/reply_buffers.h:59, `EFS_REPORT_DBG` client/write.c:1785, `EFS_RPC_PROF` client/efs_fuse/append.c:55, `EFS_STAGE_DBG` client/stage_evict.c:545, `EFS_STRACE_EXPR` common/recorder_start.h:68, `EFS_STRACE_PATH` client/efs_fuse/main.c:857, `EFS_TRACE_READDIR` common/protocol.c:933, `EFS_TXN_TRACE_STALE` meta/txn.c:419, `EFS_WRITE_PROF` server/raft_host.c:727.

Behaviour-affecting inputs in a production build: **25** (16 environment variables, 7 `efsd` options, 2 cluster policies). Five of them select between code paths; one is a removal or justification decision; none is a removal task on its own.

| # | Input | File:line | Alternative | Disposition |
| --- | --- | --- | --- | --- |
| 1 | `EFS_TRANSPORT` `auto`, `tcp`, `rdma` | `src/common/rdma.c:108` | TCP or RDMA data path | justified support dimension, qualified as the value it resolves to; not a removal |
| 2 | `efsd --writers N` | `src/server/efsd.c:1064` | `0` runs durable I/O inline, 8 by default, 0 to `EFS_MAX_WRITERS` | **decision**: the leak gate uses 0, daemon tests use 2; the surface page says "out, proposed", the settings page says "Justified" (question 6) |
| 3 | `efsd --discovery-port N` | `src/server/efsd.c:1040` | `0` turns discovery off | deployment input; every loopback test passes 0; not a removal |
| 4 | `efs-mgmt commands-policy` | `src/mgmt/efs_mgmt.c:3800` | `.efs` commands on (mask 3) or off | justified cluster policy (D42); `d3-efs-load` qualifies it on, `tests/live/efs_query_disabled.py` exists for off |
| 5 | `efs-mgmt expiry-policy` | `src/mgmt/efs_mgmt.c:3798` | expiry off (default) or on | justified cluster policy (D43); `d5-expiry` qualifies both |
| 6 to 8 | `EFS_RDMA_DEV` `common/rdma.c:501`, `EFS_RDMA_GID_INDEX` `:330`, `EFS_RDMA_PORT` `:251` | file:line as listed | device, GID, port | hardware inputs, justified |
| 9 | `EFS_NUMA_NODE` | `src/client/efs_fuse/main.c:392` | client pinned to the HCA's NUMA node, or not | host-topology input |
| 10 to 13 | `EFS_QUERY_DISK_MAX_MIB` `meta/query_disk.c:138`, `EFS_QUERY_DISK_RESERVE_MIB` `:131`, `EFS_QUERY_DISK_TOTAL_MIB` `:145`, `EFS_QUERY_EXPORT_MAX_MS` `server/raft_host.c:12938` | as listed | cache capacity and export lifetime | deployment inputs, documented in `power-user.md` |
| 14 to 18 | `EFS_CLIENT_META_MB` `common/stage_limit.h:10`, `EFS_DCACHE_BYTES` `client/write.c:8948`, `EFS_DCACHE_DRAIN_BYTES` `client/bufpool.c:189`, `EFS_DCACHE_HARD_BYTES` `:187`, `EFS_DCACHE_READ_BYTES` `:196` | as listed | client memory budgets | numeric tunables, justified (A8), bounded |
| 19, 20 | `EFS_QUERY_REFRESH_MS` `server/raft_host.c:13214`, `EFS_RAFT_APPLIED_INTERVAL_MS` `:13928` | as listed | cadence | numeric tunables, justified (A8) |
| 21 to 25 | `efsd --join`, `--listen`, `--discover-on`, `--meta-storage`, `--quota` | `src/server/efsd.c:1036` to `1056` | placement and sizing | deployment inputs |

Not behaviour, or not a selector: `--perf`, `--strace` (`efsd.c:1075`, `1077`); the three `EFS_MGMT_*` tool inputs (`efs_mgmt.c:2192`, `2323`, `2861`); `efs-mgmt shrink-quota` (`efs_mgmt.c:3773`, lowers the running quota, lost at restart; the surface page marks it out, proposed); `efs-mgmt raft-dir` (`efs_mgmt.c:1498`, begin, migrate or finish a directory layout migration of one inode; a debug command the surface page marks out, not an A/B selector, but under the no-compatibility rule a removal candidate for the coordinator to rule on, not an A6 to A12 task); `efs-fuse -o` (`main.c:894`, libfuse options passed unchanged, no EFS-specific mount option exists); `efs-fuse --stop ... --force-discard` (`main.c:647`, an explicit-loss operator command); multi-root `STORAGE` (roots are fixed when a store is created, an unequal set is refused); and the compile modes (`EFS_PUT_PHASE_DIAGNOSTICS` builds a separate variant; `EFS_FAULTS` is a test build). The product build has no compile-time switch that selects a product path.

Documentation defects found: `docs/how-it-works/settings.md` line 352 still says expiry is compiled in only with `EFS_BUILD_EXPIRY` (the Makefile has no such variable since D43) and line 390 still marks the `expiry-*` commands "development build only" and "compiled out of the product". The surface page and settings page disagree on `--writers` (row 2). Not edited here.

## Freeze procedure

For the coordinator, one sitting. The same commit serves the Stage 1 VERIFY runs and Stage 2 (A1: one candidate). Decided Nov 24 (question 5): after a post-freeze fix, scoped reruns (the failed gate, gates linked to the changed files, `loopback-3`), then one full run on the final candidate. Everything below reuses existing tools; the two things missing are H1 (identity checks) and a script to write step 8.

1. **Preconditions on the K register.** `grep -h -m1 '^- State:' docs/status/k/K*.md | sed 's/(.*//' | sort | uniq -c`. Today: 72 FIXED, 43 VERIFY, 21 VERIFIED, 9 OPEN, 1 FIX CANDIDATE, 4 DECIDED, 4 CLOSED. Freeze only when OPEN and FIX CANDIDATE are 0 (checklist order of work: Stage 2 does not start while a row is open). FIXED rows are re-checked by `make test-all` on the candidate (F1); VERIFY rows by the 16 runs of the run plan. Every DECIDED row has its limitation published.
2. **Choose the commit.** The head of devel at a moment when no merge is in flight (`git merge-base --is-ancestor C devel` and `git log devel -1` both before and after), the coordinator's wave gate (`make test-all`, `EFS_TEST_JOBS=8`) green on that exact head, and `make -j16 all` and `make -j16 efsd` rc 0 on node9900 and fstor007 (devel `add6c334a` fails `make all`, finding 1). Record `C=$(git rev-parse devel)`, the full 40 digits.
3. **Pin it.** Create a local branch `candidate/<9 digits>` at `C`; nothing is pushed or merged from it. Fixes after the freeze are cut from this branch, not from devel.
4. **Build from the archive, never from a working tree.** On each host: `COPYFILE_DISABLE=1 git archive --format=tar C | orcd HOST "tar -x -C TREE"`, then `make -j16 efsd efs-fuse efs-mgmt EFS_GIT_ID=C EFS_GIT_DESCRIBE=<9 digits>-cand EFS_GIT_BRANCH=candidate/<9 digits>`; without those variables the identity gate is NOTRUN ("binaries carry no git identity"), as V2 found. A second tree for the fault builds: `make EFS_FAULTS=1 efsd efs-fuse efs-mgmt` so that `tests/faults/efsd` exists (`soak`, `ao-readdir`, K14 phases and `make test-long` need it). Wait for `tar` to finish before `make` (a half-extracted tree fails with missing headers).
5. **Identify the binaries.** For each of `efsd`, `efs-fuse`, `efs-mgmt` and `tests/faults/efsd` on each host: `./PROG --version` (commit, branch) and `sha256sum`. The build uses `-march=native`, so bytes differ between hosts of different CPUs: compare the commit id across hosts, record the sha256 per host. Also record gcc version, libfuse prefix, kernel, `ibv_devinfo` on the RDMA host. `scripts/qualify.py` fails the `identity` gate for a build without a commit token in its describe string, such as an exact-tag build (`v1.0`): set `EFS_GIT_DESCRIBE` to carry the commit, as this step does. It records the `--version` of the daemons, the mounts and the tree programs in `identity-start.json`, and the end identity must match (`identity_change_reason`).
6. **Check the driver and the plan on that tree.** `python3 scripts/qualify.py plan --matrix scripts/qualify_matrix.json --check`, `python3 tests/test_qualify_driver.py` (Linux), `python3 scripts/env_inventory.py --check docs/how-it-works/settings.md`, `python3 scripts/gen_settings.py --check`.
7. **Harness revisions.** Scripts, tests and the matrix are the ones in `C` (A1: test fixes belong in the candidate). A fix to any of them after the freeze is a new candidate (see step 9); its docs-only commits are not, because the binaries are built from `C` and the evidence cites `C`.
8. **Write the record**, one page `docs/status/2026-11/candidate-<9 digits>.md`: the commit and branch, the K register counts, per host the build command, binary versions and sha256, compiler, libfuse, the host load and the allowed hosts, the matrix file sha256, and the command of every run. This is the evidence summary AGENTS.md asks for; the checklist's A1 row then cites it.
9. **When a fix lands after the freeze.** Any change to `src/` or `include/` makes a new candidate `C2` (step 2 to 8 again) and ends the validity of runs on `C` for the paths it touches. Strict rule (recommended by the checklist's "all items PASS on the frozen candidate"): rerun everything on `C2`, about 11 h on two hosts, about 7 h without the 4 h soak. Decided Nov 24 ([D60](../decisions.md#d60--stage-2-run-rules-run-map-questions-1-to-5-and-7-to-10-user-nov-24) question 5; the strict rule is not used): scoped reruns, that is the failed gate, every gate the code graph links to the changed files (`graphify explain <file>`, `tested_by` edges are catalogue routes, not coverage) and `loopback-3` end to end, with the other evidence marked "on `C`"; then one full run on the final candidate. A new bug found in Stage 2 is a new K row and blocks again.

## Stage 2 wall time on two hosts

Estimates built from V2's measured whole-topology times on node9900 (`loopback-3` 3,229 s, `loopback-6` 3,270 s, both with the reduced fixture, one failed gate each; `loopback-9` was still running when read) and the matrix's estimates. node9900 does the TCP cells, fstor007 the RDMA cells, in parallel; each host:

| Part | Time (estimate) |
| --- | ---: |
| `loopback-3` (measured 54 min; includes `append-failover`, `k14`, `k13`, `fragment-integrity`, `gc-reclamation`) | 0.9 h |
| `loopback-6` (measured 55 min) | 0.9 h |
| `loopback-9` (not measured; assume 1.3 h from the size trend) | 1.3 h |
| E4 at the checklist defaults instead of the reduced fixture, three sizes (unmeasured; about 4 times the data of the reduced fixture) | up to 3 h |
| Soak, 4 h endurance plus setup (one per transport, as `loopback-3 --fixture soak_hours=4`) | 4.5 h |
| `ao-readdir`, `d5-expiry`, `gc-reclamation` when they run | included above |
| Static checks A6 to A12, S3, S4, `make test-all` once | 0.7 h |
| **One clean pass, per host, in parallel** | **about 11 h** |

Add: the document re-audit (S2, S5, A8, A11, A12; about 1.5 days of one person, in parallel with the runs), 6 or 7 hours per strict rerun, and the host load that V2 and other sessions put on node9900. Decided Nov 24 (question 4): the full endurance soak (4 h, the checklist fixture) runs once, on the final candidate; every other run uses the reduced matrix fixture and the 15 minute rehearsal soak, which is about 4 h per host. These numbers are not a forecast of PASS: V2 saw four gates FAIL.

## Questions for the user

1. May A3 and A4 be reworded to D48 and your Nov 21 rule (qualified sizes 3, 6 and 9 members on one host with private ports, 4 and 5 sampled), so the `topology` gate reports the shape and can PASS, or keep A4 as written (then A2 to A5 stay NOTRUN in every cell)?
   **Answered Nov 24: adopt. Qualified sizes 3, 6 and 9 members on one host with private ports; the `topology` gate reports the shape and passes on a shape the matrix declares (A3 and A4 reworded, see the applied page).**
2. Is one run of each live harness at its own fixed size (3 or 4 members) enough for `append-failover`, `k14-torn-read`, `k13-tickets`, `ao-readdir`, `fragment-integrity`, `gc-reclamation`, `d5-expiry` and the soak, or must each also run at 6 and 9 members (medium to large harness work, H7)?
   **Answered Nov 24: adopt. Each live harness runs once at its own fixed size; none also runs at 6 and 9 (H7 not built).**
3. Must `k13-tickets`, `fragment-integrity` and `d5-expiry` also run over RDMA (three small harness changes, H4), or are they TCP-only because they test ticket, store and policy logic below the transport?
   **Answered Nov 24: adopt. `k13-tickets`, `fragment-integrity` and `d5-expiry` are TCP only (H4 not built).**
4. Which E4 fixture is acceptance: the reduced matrix fixture (2000 small and 2 x 32 MiB per member, 15 minute soak rehearsal) or the checklist defaults (5000 small and 2 x 256 MiB per member, 4 hour endurance soak)?
   **Answered Nov 24: adopt. The full endurance soak (4 h, checklist fixture) runs once, on the final candidate; other runs use the reduced matrix fixture.**
5. After a fix lands post-freeze, rerun everything on the new candidate (strict) or only the failed gate, the gates linked to the changed files and `loopback-3` (scoped)?
   **Answered Nov 24: adopt. Scoped reruns after a post-freeze fix, then one full run on the final candidate.**
6. Which of the seven *proposed* surface rows are in alpha 1.0 (`--writers`, `sync-status`, `pack-compact`, `raft-resync`, `shrink-quota`, `raft-step-down`, `data-commit`), and is `efsd --writers 0` (inline I/O, used only by the leak gate) kept as justified operator configuration or removed?
   **Answered Nov 24: as the audit says. In: `efsd --writers N`, `sync-status`, `pack-compact`, `raft-resync`, `raft-session fence`, `raft-append-holders`. Out: `shrink-quota`, `raft-step-down`, `data-commit`.**
7. Is "elections alone place metadata leaders" the accepted automatic policy for alpha (loopback measurement: both leaders on one node 41.5 % of the run at 3 members, 20.7 % at 4 and 5), published as a limit, or must a placement policy exist before alpha (W66 redistribution is post-alpha by the stage rule)?
   **Answered Nov 24: adopt. Elections alone place metadata leaders; published as a limit (L34) with the measured figures.**
8. May A10 close on the Nov 9 read-only check of `~/git/devops` (clean), or must someone check the portal and gateway settings, and who changes the nuc launch default of `EFS_RAFT_APPLIED_INTERVAL_MS` (1000 ms against the built-in 100 ms)?
   **Answered Nov 24 ([D60](../decisions.md#d60--stage-2-run-rules-run-map-questions-1-to-5-and-7-to-10-user-nov-24)): A10 closes on the Nov 9 read-only check of `~/git/devops`; the nuc launch default of `EFS_RAFT_APPLIED_INTERVAL_MS` is in the user's repository and no session changes it.**
9. Is the D48 ior scaling acceptance (T4, harness H6) part of Stage 2 or stays in Stage 1 batch N where D48 put it?
   **Answered Nov 24 ([D60](../decisions.md#d60--stage-2-run-rules-run-map-questions-1-to-5-and-7-to-10-user-nov-24)): the D48 ior scaling acceptance (T4, H6) runs with Stage 2.**
10. Who writes the S2, S5, A8, A11 and A12 re-audits on the candidate: a session started for it after the freeze, or before, on the last devel head?
   **Answered Nov 24 ([D60](../decisions.md#d60--stage-2-run-rules-run-map-questions-1-to-5-and-7-to-10-user-nov-24)): the re-audits were written before the freeze on devel `f6704c81d` (session S5, [page](stage2-documents-20261124.md)); each names its recheck on the candidate.**

## Findings outside the map

1. **`make all` fails on devel `add6c334a`**: the recipe at `Makefile:1143` links `tests/test_put_window_interface` from the test and `src/client/put_window.c` only, and `put_window.c:78` calls `efs_buf_pressure_progress`, defined in `src/client/bufpool.c:126`; the test does not define it (only `tests/test_u1_owned_write.py` stubs it in its own harness). Confirmed from the source here, though the failing log comes from the tree described under Tested source. `make test` and `make test-all` depend on `all`, so they cannot run at this head: the class (a) rows that cite them (A7, A13, S3, S4, B5, C5) need that fixed first (the `qualify.py` gates do not). Not on Y2's list of ten broken gate tests. A freeze needs `make all` rc 0 (step 2). Log: `make-all-failed.log`.
2. A `git archive` build without `EFS_GIT_ID` makes every `identity` gate NOTRUN (V2's runs); the freeze procedure sets it.
3. devel `add6c334a` fails `make docs-check` until `architecture-full.md`, `architecture.html` and `diagnostics.md` are regenerated (a source rename `fuse_write_admit` to `fuse_write_admit_run`, and this page); this branch's commit regenerates them.
4. `soak` and `ao-readdir` failed late and obscurely without `tests/faults/efsd`; H1 (S2) makes the driver refuse early with one message.
5. V2's `loopback-6` `d4-progress` FAIL and `loopback-3` `d5-expiry` FAIL are not analysed here.

## Dry run

Command (node9900, tree built as above, `TMPDIR=/tmp/efs-s1-tmp`, `EFS_FUSE_PREFIX=/data1/efs/deps/libfuse`):

```bash
python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 \
  --candidate add6c334ae82a6fe61024de8bb95501078a8d799 --work /tmp/efs-s1-w-A --out OUT \
  --gates identity,topology,posix-extras,posix-2client,posix-durability,e1-manifest,e2-client-stop,c5-protocol-live \
  --port-base 21040 --private-port-base 21000
```

| Gate | Result | Note |
| --- | --- | --- |
| `identity` | PASS (0.6 s) | build identity read from three daemons, two mounts and the tree programs, all `add6c334ae82…` |
| `topology` | NOTRUN (0.5 s) | "3 members on 1 host(s): not distinct failure domains (A4)", as V2 and X6 saw |
| `posix-extras` | PASS (60 s) | 4 cases pass, 1 SKIP |
| `posix-2client` onward | not run | I stopped the run during `posix-2client` (see below) |

I planned four runs covering the gates of class (a) that fit in 10 minutes (`posix-2client`, `posix-durability`, `e1-manifest`, `e2-client-stop`, `c5-protocol-live`, `e3-turnover`, `a13-node-addition`, `d3-efs-load`, `d1-packing`, `b-checks`). Reading V2's artifacts then showed it had already run all of them on this matrix, `loopback-3` and `loopback-6`, with PASS, so I stopped rather than repeat its work and load the host beside its `loopback-9`. Stopping meant quitting the screen that wrapped the driver, which killed the driver; I killed the leftover `efs-fuse` and test processes by exact pid and deleted the work tree and the source tree. Nothing of mine is left on node9900. The aborted run's partial output directory was removed; the log is kept.

Logs: `~/efs-artifacts/s1-stage2-20261122/` on node9900 (user erbmi1, shared home, outside Git): `A.log`, `A.uptime`, `make-all-failed.log`, `make-product-binaries.log`, `README.txt`, `SHA256SUMS` (its own sha256 is `0cac3174cf51375cf5c8026e4f3171bd01f88f987292cbeb608d7df0bad1c47f`).

## Limitations and remaining gates

Nothing here ran on a frozen candidate. Every PASS in the table comes from V2's or this page's dry runs on one host and TCP; none was RDMA. Class (a) means "starts", not "passes". The per-gate times are the matrix's estimates except V2's two whole-topology figures. The switchable-behaviour count rests on the inventory tool and my reading of the option parsers; I did not run `efsd --help` or grep for readers outside the tool's helper detection. Not verified at all: `make test`, `python3 tests/test_make_test_recipe.py` (no Linux build was clean; see finding 1), anything over RDMA, the observability "no behavior" classification, and the sanitizer lanes (no product code changed). The wall-time estimate is arithmetic on those figures. Stage 2 remains gated on Stage 1 (the K register) and on the ten questions.

## Reproduction

1. Build as in [step 4](#freeze-procedure), on node9900, from `git archive add6c334ae82a6fe61024de8bb95501078a8d799`.
2. Plan and counts: `python3 scripts/qualify.py plan --matrix scripts/qualify_matrix.json` (26 items, 5 topologies OK) and `python3 scripts/qualify.py plan --matrix scripts/qualify_matrix.json --check`.
3. Settings: `python3 scripts/gen_settings.py --check`, `python3 scripts/env_inventory.py --check docs/how-it-works/settings.md`, `python3 scripts/env_inventory.py --kinds docs/how-it-works/settings.md`.
4. K register: the one-liner in step 1 of the freeze procedure.
5. Dry run: the command above in a screen with `SCREENDIR=$HOME/.screen`; stop leftovers by exact pid; delete the work tree with `~/bin/edelete --force --delete`.
