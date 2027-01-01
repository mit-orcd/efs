# 1.0.5.0 release run plan (draft; nothing started)

Jan 1, 2027. The release run for the **joined head** with D268 applied: the run of [D263](../../../docs/status/decisions/2026-12.md#d263-dec-30-2026-the-104-test-runs-drop-what-only-re-checks-repairs-of-earlier-releases)
as cut for 1.0.5.0 by [D268](../../../docs/status/decisions/2027-01.md#d268-jan-1-2027-the-1050-test-runs-drop-what-only-re-checks-repairs-of-earlier-releases),
built on the 1.0.4 run ([result](../../../docs/status/2026-12/release-run-104-20261230.md), [plan](../../../docs/status/2026-12/release-run-104-plan-20261230.md),
[level 2](../../../docs/status/2026-12/level2-104-20261230.md)). Nothing here runs anything; the scripts are not edited.

**Joined head: not yet formed.** Devel is `9436f82e01`, `astra/consolidate-105` is `052a293675` (D266), and
`astra/ior-write-path-20261231` is `04333e81ca` (D267). The joined commit, its protocol number (35 on the ior branch, 33
on devel and consolidate) and its test results are **to confirm on the joined head**. Nothing starts before the joined
head, the reviewer's read of its source, and the tech lead's word.

**Hosts.** Mounts only on fcstor003-006, fstor007, node9900 or node9901. RDMA only on an RDMA-capable host: fstor007 and
node9900 have mlx5_0 (hardware); amd is soft RoCE, functional only (memory note "RDMA-capable hosts"). The 1.0.4 run used
fcstor005 for the RDMA POSIX suites; that host is not named as RDMA-capable in that note, so the tracker decides. Keep off
fcstor005, fcstor007 and fcstor008 while a measurement series runs there. No tests on fcstor010. The tracker decides the
hosts free at start.

## The parts

| # | part | command | host class | expected duration, and its source | changed against the 1.0.4 run |
|---|---|---|---|---|---|
| 0 | static lines and docs | `make docs-check` (its steps: `tests/test_candidate_run.py --check-plan`, `docs/check-architecture.py`, `scripts/check_include_boundary.py`, `scripts/check_doc_links.py`) | Mac | not measured (1.0.4 plan) | unchanged. `docs-check` sees tracked files only: run it after the commit |
| 1 | unit lists (`make test-all` class, the level 2 "p1" part) | the command of level 2's p1 row, `scripts/evidence/level2-104/rows.sh`; build with `make libfuse LIBFUSE_VERSION=3.18.3` where the tree needs it | mount host with the build: fstor007 (1.0.4 ran here) | 27.0 min, 1.0.4 level 2 (`make test-all`, FAIL on K208 timing). Ceiling to set at start from that number | was "cited" in 1.0.4; now run once on the joined head (D268). Its 1.0.4 red, `test_k208_shrink_beside_fsync.py` (K690), is still a known red to read, not to count as pass |
| 2 | thread checker list, p3 | `scripts/evidence/gate101/p3.sh <SHA> <host>` | mount host: fcstor006 (1.0.4) | 31 min: 1,835 s, `release-run-104-20261230.md` table; plan 33 min | same script, new SHA. Slowest 1.0.4 entry `k474_model_unit` 411 s; new 1.0.5.0 entries may change that |
| 3 | address checker list, p2 | `scripts/evidence/gate101/p2.sh <SHA> <host>`, after p3 on that host | mount host: fcstor006 (1.0.4) | 17 min (13:41-14:31 table in 1.0.4 run; p2 started 14:13:43, ended 14:30:58) | same. 1.0.4 red `k106_accept_starved` (K538) is not counted as pass; read it again |
| 4 | the mounted path rows of each path 1.0.5.0 changed, TCP and RDMA where both forms exist | the row commands of level 2 (`scripts/evidence/level2-104/rows.sh`, `host.sh`, `gen.py`, `README.md`) for the changed paths only | fcstor003-006 (TCP); RDMA host as above | 1.0.4 level 2 rows: eleven rows of about 0.1 min each in 52 s (r01 to r11, fcstor003) and 0.1 min for the RDMA rows of fstor007-mgmt. **Which paths**: GAP, to be named from the joined diff (`git diff 9436f82e01 <joined>`), not from 1.0.4 | 1.0.4 rows existed for 1.0.4 repairs. D268 drops the cells that only re-check earlier repairs; only paths 1.0.5.0 changed are run |
| 5 | POSIX suites over TCP | level 2's `posix-tcp` row | node9900 (1.0.4: 1.9 min, 19:08:00-19:09:53) | 1.9 min, level 2 1.0.4 | **count**: level 2 1.0.4 names five suites (identity, posix-core, posix-extras, posix-2client, posix-durability); D268 says four. Which four: GAP, decide with the tech lead before start |
| 6 | POSIX suites over RDMA | level 2's `posix-rdma` row | RDMA host (1.0.4: fcstor005, 2.6 min, 19:08:51-19:11:26) | 2.6 min, level 2 1.0.4 | same suite count as part 5 |
| 7 | the 1.0.4-store refusal cell (D265) | `EFS_OLD_DIR=<built 1.0.4 tree> python3 scripts/evidence/k398/refuse_old_store.py` from the repository root | members only, no mount, no RDMA: any host the tracker frees (1.0.4's old-store cell was on fcstor005) | not measured | new; replaces the 1.0.4 old-store cell (p104up, `scripts/evidence/upgrade104/part.sh`, 10 min). Caveat: the script's header names only 1.0.0 and 1.0.1 old trees; check that it takes 1.0.4 before the run |
| 8 | K517 table unit over the replies | the unit named by K517 (`claude/k517-unit`, `4f8ec7cee`, red until the mapping exists); confirm the mapping is on the joined head | unit host: any host with the build | not measured | new in 1.0.5.0. K517's row says it stays out of `make test` until the mapping exists; check it is in the joined tree before run |
| 9 | the cells 1.0.5.0 rows name by themselves | GAP: list from the rows of the consolidation branch (D266) and the ior branch (D267) | per row | per row | not yet listed |

Not run in this plan: the full level 2 on the joined commit (D264 says it is owed before a release is cut; D268 replaces
the cut set with this run, so the level 2 owed by D264 is the one this plan cuts down, to confirm with the tech lead).
K693 has no cell: it is not in the release and blocks no alpha (its row). Performance: no part. D267's series is on
physical hosts and runs on its own.

## Minutes and order

- Parts 1, 2, 3 and 7 can run in parallel on different hosts. Parts 2 and 3 share fcstor006 and run one after the other
  there, as in 1.0.4. Part 1 at 27 min, parts 2 and 3 at 31 and 17 min (48 min together), and the POSIX suites at about
  5 min: the longest chain is about 48 min, plus the mounted rows (about 1 min) and the unit-list ceiling set at start.
  The 1.0.4 run took 49 min of wall time (13:41 to 14:31) for parts 2 and 3 and the cell.
- Parts 0 and 9 gate the start: do not start a part until the joined head is read and `make docs-check` passes on it.

## What changed against the 1.0.4 run

1. The 1.0.3 to 1.0.4 store cell (`upgrade104/part.sh`) is not run. The 1.0.5.0 cell is the refusal of a 1.0.4 store
   (D265). Reading, not decided: the 1.0.3 store cell only proved 1.0.4's store, and 1.0.5.0 refuses 1.0.4 stores.
2. The unit lists and the POSIX suites are run on the joined head, not cited from level 2 (D268).
3. The mounted rows are only for paths 1.0.5.0 changed; the 1.0.4 repairs' rows are dropped (D268, applying D263).
4. New: the K517 unit (part 8), and the refusal cell (part 7).
5. The hosts: the tracker decides (1.0.4: fcstor006 and fcstor005; fstor007 was level 2's p1 host).
6. No speed comparison in this run, as D260 for 1.0.4.

## Left open

- The joined head and its protocol number (35 or 33) are to be confirmed.
- The POSIX suite count (four or five) and which suites.
- The list of mounted paths changed in 1.0.5.0, and the cells named by the consolidation and ior rows.
- Whether `refuse_old_store.py` takes a 1.0.4 tree.
