# Stage 2 document items re-audited at devel `f6704c81d` (Task S5, Nov 24)

**Verdict: the re-audits are written and the user pages are corrected (S1, S2, S5, A8, A11, A12 PASS as documents on this head; A9 and A10 state what exists and are NOTRUN until the user answers questions 7 and 8; A3 and A4 wait for question 1). Nothing here ran on a frozen candidate, so none of the checklist marks changes.** Planning page: no K row, checklist mark or ledger row changes because of it; the coordinator owns those.

- **Purpose and gate:** run map question 10 ("who writes the S2, S5, A8, A11 and A12 re-audits") is answered: this task, now, on devel; after the freeze each item needs only the short recheck named below. Checklist items [S1, S2, S5, A8 to A12](../alpha-1.0-2plus1-checklist.md). Companion: [candidate run plan](candidate-run-plan-20261124.md).
- **Tested source:** devel `f6704c81d`, branch `claude/s5-stage2-docs-5c7848`, documents only (no product code). Host-side facts come from node9900 (RHEL 9, Python 3.9.25), one gzipped `git archive` of that commit under `/tmp/efs-s5-a`, `make -j8 all efsd EFS_GIT_ID=f6704c81d... EFS_GIT_DESCRIBE=f6704c81d-s5` rc 0 (`efs-mgmt f6704c81d-s5`), used for `--help` texts only.
- **Environment:** the Mac for the checks; node9900 (TCP, load average 8 to 17) for the help texts and the host gates below; no cluster was started.
- **Files changed:** `docs/using/alpha-1.0-surface.md`, `docs/using/alpha-1.0-posix.md`, `docs/using/alpha-1.0-guide.md`, `docs/operations/operations.md`, `docs/release-notes/alpha-1.0.md`, `docs/how-it-works/settings.md` (two stale rows), this page and the run plan. `docs/using/quickstart.md` needed no change (below).
- **Checks run:** `python3 tests/test_cli_docs.py` PASS (43 `efs-mgmt` commands, 11 `efsd` options, 9 `efs-fuse` options); `python3 scripts/env_inventory.py --check docs/how-it-works/settings.md` PASS (158 read, 15 compile-time modes, 61 removed); `python3 scripts/gen_settings.py --check` PASS; `make docs-check`, `sh scripts/rebuild-code-graph.sh` and `python3 tests/test_code_graph.py` rc 0 on the Mac. On node9900, in the archived tree with this branch's docs patched in: `make -j8 test` rc 0, `python3 tests/test_make_test_recipe.py` rc 0 (1,438 commands, 100 unit binaries and 639 Python tests run, 7 listed as not wired, budgeted gate 1,638 s of 1,750 s), `python3 scripts/gen_settings.py --check` rc 0, `python3 tests/test_cli_docs.py` rc 0, `python3 scripts/env_inventory.py --check docs/how-it-works/settings.md` rc 0. The trees were deleted afterwards.

## What depends on a user answer

| Question (run map) | Items | Both outcomes written where |
| --- | --- | --- |
| 1: reword A3 and A4 to D48 and the Nov 21 rule? | A3, A4, A11, S2, guide topology | guide "Supported topology", POSIX page results intro, release note L4, A11 below |
| 2, 3, 4: live harnesses at 6 and 9 members, RDMA for three harnesses, the E4 fixture | A11 | A11 below |
| 6: the seven *proposed* surface rows, `--writers` | S1, A8 | surface page "Proposed rows: recommendation for the user" |
| 7: leader placement policy | A9 | A9 below |
| 8: devops, portal, nuc launch default | A10 | A10 below |
| 10: who writes the re-audits | answered by this page | none |

## Product defects and stale statements found (not fixed; documents only)

1. `src/mgmt/efs_mgmt.c:1274`: `efs-mgmt raft-resync` prints "(requested; the next conflicting AppendEntries asks for a snapshot)". The guide already says that sentence is stale: the implemented resync requests an image even when the logs agree. A text fix for the product.
2. `docs/status/decisions.md` D54 (Nov 13) says a dead append owner is fenced automatically; [K129](../k/K129.md) records the user's Nov 21 answer "A: operator only" and the code and runbook follow it. The register has no entry for Nov 21, so D54 still reads as current. Release note L30 and the guide follow K129. The coordinator owns `decisions.md`.
3. `~/git/cluster/portal/portal.py:528-533` and `:1185` still list six removed variables in the settings table it shows (`EFS_RDMA_BUFS`, `EFS_DIR_SPREAD_MIN`, `EFS_PUT_SYNC_MS`, `EFS_CLIENT_CONNS_PER_NODE`, `EFS_READ_MAP_TTL_MS`, `EFS_GC_BACKLOG_IDLE_MS`; it only reads them from a process, so it shows "Unset"). Read only; not edited.
4. `~/git/devops/nuc-efs/clusters/intel.env:23` still defaults `EFS_RAFT_APPLIED_INTERVAL_MS` to 1000 ms (built-in 100 ms): the A8 finding, still open (question 8).
5. The two `docs/how-it-works/settings.md` rows for `EFS_BUILD_EXPIRY` and the `expiry-*` commands (the run map's "documentation defects found") described a compile mode that no longer exists (no Makefile variable, no `#if` in `src/`); both are corrected on this branch and the checks above still pass.

## S1 — supported surface (`docs/using/alpha-1.0-surface.md`)

- **Changed since the last audit (Oct 25, `ec3e09306`):** `efs-mgmt` grew `settings` (S4, Oct 30), `kvdigest` (K136), `raft-append-holders` (K155, Nov 22), and the K163 and K168 behaviour of `raft-session fence`; `cli_help.h` has 43 commands now.
- **What is true now:** every command and option in the help is named in a user page (`test_cli_docs.py`). Seven rows are *proposed*: `--writers`, `sync-status`, `pack-compact`, `raft-resync`, `shrink-quota`, `raft-step-down`, `data-commit`. Edits: a `settings` row, `raft-append-holders` and the fence named in the debug-command row, the `--writers` contradiction removed (the page said "out, proposed" in one table and "in (A8)" in another; both now say proposed), and one recommendation per proposed row at the end of the page: in for `--writers`, `sync-status`, `pack-compact`, `raft-resync`; out for `shrink-quota`, `raft-step-down`, `data-commit`. A new item for the user, not among the seven: `raft-session fence` and `raft-append-holders` are *out* but the K129 runbook needs both.
- **Depends on:** question 6.
- **Recheck on the candidate:** `python3 tests/test_cli_docs.py`; then `./efs-mgmt --help`, `./efsd --help`, `./efs-fuse --help` of the candidate against the page (the counts above: 43, 11, 9).

## S2 — POSIX subset (`docs/using/alpha-1.0-posix.md`)

- **Changed since the last audit:** counted from the test registrations on this head (no suite run): core 218 cases (the registrations of `tests/posix/posix_suite.py`: 218 `@test`, 5 `@extra`), extras 5, two-client **72** (68 in the audit; four added), durability 27 (`tests/posix/posix_persist.py`), expiry is its own gate. Two dry-run rows were added to the results table (X6 Nov 21: core 218 of 218 at 3, 6 and 9 members, TCP; the Nov 22 dry run: extras 4 pass and 1 skip).
- **What is true now:** deviations P1 to P15 are unchanged. Five rows are added from the register: P16 (K165, open: a rename over a file that is truncated in a loop retries about six times), P17 (K167, open: a write to a file another client renames over can fail `EIO`, about 5 percent of opens in a 1,000-rename loop), P18 (K134, open, user decision: a writer beside a `utimensat` loop at 0.00 to 0.35 of its rate), P19 (K158, open, not reproduced), P20 (K150, open, user decision: receipt rows never collected before a fence). Decided limits the page now names beside the deviations: K151 (D56, packer lag), K129 (operator-only fence of a dead appender), K10 and K52 (fork read). The VERIFY rows K159, K161, K164, K166 and K156 are named as fixed and waiting for their run.
- **Depends on:** question 1 (the page's qualification paragraph states both outcomes); for P18 and P20 the user's decision on K134 and K150.
- **Recheck on the candidate:** `python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --candidate SHA --work DIR/w --out DIR/o --gates posix-core,posix-extras,posix-2client,posix-durability` (and `loopback-6`, `loopback-9`): the gate output must read 218, 5 (4 pass, 1 skip), 72 and 27 cases; a different count means the page is stale. There is no list mode in the suites, so the counts of this page come from the registrations, not from the run.

## S5 — guide, operations, quick start, release notes, limitations

- **Changed since the last audit:** the guide's topology bullet now states the question 1 outcomes; a new section "A dead client that held a file open for append (K129)" gives the three steps (confirm the owner is dead, `efs-mgmt raft-append-holders NODE:PORT INO`, `efs-mgmt raft-session NODE:PORT fence UUID`) and what the fence does with a member down (K163, K168; it was undocumented); the failure table has a row for it; `operations.md` points at the same steps; the release notes have a section "Decided since the October audit" with L30 (K129), L31 (K151, D56), L32 (K32, D50), L33 (K10 and K52) and a list of what waits for the user (K134, K150) and of the open defects (K165, K167, K158); L4 states that the sizes and host rule wait for question 1; L7 cites D55.
- **Limitations list sources:** the six DECIDED rows (K10, K23, K32, K52, K129, K151) and decisions D40 to D57 (D48 sizes, D50 K32, D52 and D53 K121 and K126 (closed by the fix, no limit left), D55 recovery feature deferred, D56 K151, D57 K165 rework). I read D40, D45 to D48 and D50 to D57 in `decisions.md`: D40 (K10, K23, rebuild on return) is already L10, L7, L6; D45 item 2 (S4 out) was reversed by D46 item 3 (S4 shipped); D46 item 6 (K54) is L29; D46 item 8 left the seven surface rows proposed; D47 and D51 are test-host rules; D48 is the sizes question; D49 (K110 fix) is a fix, not a limit. I did not read D41 to D44 in full (D41 is L19, D42 and D43 shape L26 and L20, D44 is a gate placement). D57 ends with: a client-visible error at a higher rate than on devel stops the work and goes back to the user. There is no D58.
- **Checked against today's commands:** every command in `quickstart.md` (`scripts/server.sh ADDR:PORT PATH [join]`, `scripts/server.sh stop`, `scripts/client.sh ADDR MOUNT`, `scripts/client.sh stop`, `efs-mgmt status` and its `Cluster state` and `Protection: full` lines) against `scripts/server.sh`, `scripts/client.sh` and `src/mgmt/efs_mgmt.c` and the `--help` texts of the built binaries: unchanged, no edit. `efs-mgmt` has no `help COMMAND` (`Unknown command: help`); the guide says `COMMAND --help`, which works.
- **Depends on:** question 1 (L4 and the guide bullet), and the user's decisions on K134 and K150 (the L-list says "limit" only after they decide).
- **Recheck on the candidate:** `python3 tests/test_cli_docs.py`; follow `quickstart.md` once on a built tree; run the K129 steps from the guide with `python3 tests/test_k129_dead_appender.py`, and `python3 tests/test_k54_member_down_fence.py` for the fence with a member down.

## A8 — justified configuration

- **Changed since the audit (Nov 10, [a8-tunables](a8-tunables-20261110.md)):** the product reads the same 9 deployment inputs, 7 numeric tunables and 3 tool inputs; the inventory lists 100 fault and test hooks where the run map had 89. The 11 new names, diffed against `add6c334a`, are `EFS_FAULT_FLOCK_ADMIT_BUSY_FILE`, `EFS_FAULT_FLOCK_UN_FAIL_FILE`, `EFS_FAULT_HOST_NOT_RUNNING_FILE`, `EFS_FAULT_LOCK_WAITERS_FILE`, `EFS_FAULT_MKDIR_HOLD_RESOLVE_FILE`, `EFS_FAULT_OPEN_RETRY_HOLD_FILE`, `EFS_FAULT_REMOVE_HOLD_PREPARED_FILE`, `EFS_FAULT_REMOVE_RECV_MS`, `EFS_FAULT_RENAME_HOLD_VICTIM_FILE`, `EFS_FAULT_RMDIR_HOLD_EMPTY_FILE` and `EFS_FAULT_UNLINK_REPLY_LOST_FILE`; a normal build reads none of them. The settings page's two stale rows are fixed (finding 5 above).
- **What is true now:** 8 justified operator configuration items: `EFS_CLIENT_META_MB`, `EFS_DCACHE_BYTES`, `EFS_DCACHE_DRAIN_BYTES`, `EFS_DCACHE_HARD_BYTES`, `EFS_DCACHE_READ_BYTES`, `EFS_QUERY_REFRESH_MS`, `EFS_RAFT_APPLIED_INTERVAL_MS` and `--writers`. The surface page and the settings page no longer disagree about `--writers`; the pending item is the user's answer.
- **Depends on:** question 6 (`--writers`); question 8 (the nuc launch default of `EFS_RAFT_APPLIED_INTERVAL_MS`, 1000 ms against 100 ms, in `~/git/devops`).
- **Recheck on the candidate:** `python3 scripts/env_inventory.py --check docs/how-it-works/settings.md && python3 scripts/gen_settings.py --check`, then `./efs-mgmt settings NODE:PORT` on a running node: the 7 numeric tunables and `--writers` must show their defaults.

## A9 — metadata leadership

- **Changed since:** `EFS_METADATA_BALANCE` is removed and refused at startup (`src/common/common.c`); `efs-mgmt status` shows where the leaders are. [L2](../../release-notes/alpha-1.0.md) already says leaders are not balanced (W66).
- **What exists:** `scripts/leader_placement.py` (`run --seed ADDR:PORT --duration S --stepdowns N --restarts N`, `report RUN.json`), which records which node leads each group and the share of time both sit on one node. It has no pass rule and is not a `qualify.py` gate. The only measurement is the Oct 25 loopback run (both leaders on one node 41.5 percent of the time at 3 members, 20.7 percent at 4 and 5); it was not repeated at 6 and 9 members.
- **What waits (question 7):** if "elections alone place leaders" is accepted, the item closes by publishing the measurement as a limit (L2 plus the numbers) and running `python3 scripts/leader_placement.py run --seed ADDR:PORT --duration 600` once at 3, 6 and 9 members for the page; if a placement policy must exist before alpha, W66 moves into alpha and the script becomes a gate with a criterion (H8: small, after the decision).
- **Recheck on the candidate:** the `leader_placement.py run` command above per cell, 10 minutes each.

## A10 — launch, portal and help match the removals

- **What exists:** `efsd --help` and `efs-fuse --help` on the built binaries list only the options in the surface page, and name no removed option. The launch files are outside this repository.
- **Read-only look at `~/git/devops` and `~/git/cluster` today:** `~/git/devops` is at `8bc872e` (Oct 24) with a clean tree; its `nuc-efs/start.sh` only mentions `EFS_MD_RAFT_N` in a comment, `README.md` records that D42 removed `EFS_COMMANDS` and `EFS_EXPIRY`, and `nuc-efs/test_start_mode.py` lists the removed names to check they are refused (read, not run). `~/git/cluster/portal/portal.py` still lists six removed variables in its settings table (finding 3) and does not know `efs-mgmt settings`. `nuc-efs/clusters/intel.env` still sets the 1000 ms interval (finding 4).
- **What waits (question 8):** whether A10 closes on the read-only check, or someone updates the portal's list and the nuc default; both are outside this repository and no file there was edited.
- **Recheck on the candidate:** `cd ~/git/devops && python3 nuc-efs/test_start_mode.py` (it copies `start.sh` to a temporary directory and runs it with a recording `ssh`, no connection; I read it and did not run it); `grep -n EFS_ ~/git/cluster/portal/portal.py` against the inventory's removed list (61 names).

## A11 — reduced matrix and rationale (3, 6 and 9 members on one host)

- **Changed since the Oct 24 page ([a11](../2026-10/a11-qualification-matrix-20261024.md), 3, 4 and 5 distinct hosts, 28 combinations):** the matrix `scripts/qualify_matrix.json` names no host; a topology is a property set (N members on one host, private ports, `--work DIR`); qualified sizes 3, 6 and 9, sampled 4 and 5; 26 items, 5 topologies (`python3 scripts/qualify.py plan --matrix scripts/qualify_matrix.json --check`: `26 items, 5 topologies OK`).
- **What is true now (the rationale):**
  - **Dimensions:** transport (`tcp` on any host, `rdma` on a host with an HCA, every size); members 3, 6, 9 qualified and 4, 5 sampled; fragment I/O `O_DIRECT` only; features one profile.
  - **Items to cells:** 20 of the 26 items run at 3, 6 and 9 members, TCP and RDMA (6 runs each); 3 run "once" (the live harnesses start their own cluster of fixed size: `append-failover`, `k14-torn-read`, `k13-tickets`, `ao-readdir`, `fragment-integrity`, `gc-reclamation`, `d5-expiry`, soak, A13); 3 combine both.
  - **Not covered at 6 and 9:** the matrix `skip` list drops eight gates there (the harnesses above): C4, the live half of B2 and D2, D5 and the soak half of E4 run once.
  - **Reduction:** 25 gates at `loopback-3` and `loopback-5`, 17 at `loopback-6` and `loopback-9`, 3 at `loopback-4`; the retired matrix needed distinct hosts that cannot run.
- **Depends on:** question 1 (the wording of A3 and A4: with the rule as written, `topology` is NOTRUN in every cell and A2 to A5 stay NOTRUN), question 2 (more member counts for the live harnesses, about H7), question 3 (RDMA for `k13-tickets`, `fragment-integrity`, `d5-expiry`, H4), question 4 (E4 fixture and soak length). If the answers are "once is enough, TCP only for those three, reduced fixture", the matrix is complete as it is; otherwise the harness changes H4 and H7 of the run map come first.
- **Recheck on the candidate:** `python3 scripts/qualify.py plan --matrix scripts/qualify_matrix.json --check` and `python3 scripts/qualify.py plan --matrix scripts/qualify_matrix.json` (25 gates at `loopback-3`, 3 at `loopback-4`, 25 at `loopback-5`, 17 at `loopback-6`, 17 at `loopback-9`).

## A12 — closure counts

- **Counts today** (`python3 scripts/env_inventory.py --check docs/how-it-works/settings.md`, `--kinds` for the split): **158 variables read** = 9 deployment inputs + 7 numeric tunables + 39 observability + 3 tool inputs (58 read by a normal build, unchanged from the run map) + **100 fault and test hooks** (89 at the run map, `add6c334a`; the 11 new names are listed under A8); **61 removed names** refused at startup; **15 compile-time modes** (one of them, `EFS_BUILD_EXPIRY`, was documented but does not exist and the page row now says so); 1 environ scanner. Behaviour-affecting inputs in a product build: 16 environment variables (9 + 7), 7 `efsd` options (`--join`, `--listen`, `--discovery-port`, `--discover-on`, `--quota`, `--meta-storage`, `--writers`) and 2 cluster policies (`commands-policy`, `expiry-policy`) = 25, as in the run map; one selects between product paths (`EFS_TRANSPORT`, justified).
- **What is true now:** no A/B selector remains; `python3 scripts/gen_settings.py --check` PASS. The closure page ([a12](../2026-10/a12-closure-20261025.md)) is history: its counts (139 readers, 33 refused names at Oct 28) describe an older source.
- **Depends on:** nothing; it follows A8 and the A10 answer.
- **Recheck on the candidate:** `python3 scripts/env_inventory.py --check docs/how-it-works/settings.md && python3 scripts/gen_settings.py --check`; the totals above must be 158, 61 and 15 or the new count must be explained.

## A3 and A4

Both stay class (d) and depend only on question 1. The guide and the POSIX page now state both outcomes. `qualify.py` reports the shape and returns NOTRUN for a single-host cluster until `g_topology` changes (H2, after the answer).

## What I did not verify

No POSIX suite or qualify gate ran, so the case counts are registration counts, not results; the 91 named tests of the run plan were not executed individually (only `make test` ran, which covers the fast ones). The host check built `efsd` and the tools only and read help texts; no cluster was started, so the K129 and K163 steps in the guide are taken from the failure route, the K rows, `src/common/session_revoke.c` (`sess_retry_until`) and the `--help` usage text, not from running them. The portal and the devops files were read, not run. `docs/check-architecture.py`, the code graph rebuild and its test are in the report of the task.

## Reproduction

1. `git archive f6704c81d | gzip` to node9900 (`orcd`), `make -j8 all efsd EFS_GIT_ID=<sha> EFS_GIT_DESCRIBE=<sha9>-s5`, then `./efs-mgmt --help`, `./efs-mgmt raft-session --help`, `./efs-mgmt raft-append-holders --help`, `./efsd --help`, `./efs-fuse --help`.
2. On the Mac: `python3 tests/test_cli_docs.py`, `python3 scripts/env_inventory.py --check docs/how-it-works/settings.md`, `python3 scripts/env_inventory.py --kinds docs/how-it-works/settings.md`, `python3 scripts/gen_settings.py --check`, `python3 scripts/qualify.py plan --matrix scripts/qualify_matrix.json --check`, `make docs-check`.
3. Case counts: parse `tests/posix/posix_suite.py`, `posix_2client.py`, `posix_persist.py` for `@test`, `@extra` and `@persist` decorators.
4. Clean up on node9900: `~/bin/edelete --force --delete /tmp/efs-s5-a`, the same for `/tmp/efs-s5-tmp`, then `rm -f /tmp/efs-s5-build.sh /tmp/efs-s5-build.log`.
