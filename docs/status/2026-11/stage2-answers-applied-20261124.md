# Stage 2 answers applied (Task S7, Nov 24)

**Verdict: PASS.** On node9900 the driver test passes (rc 0, nine mutants killed) and a `loopback-3` TCP run of `identity`, `topology` and `leader-placement` gave `topology` PASS with `fixture.shape` = 3 members, 1 host, private ports (equal to the declared shape; the host and ports part is by construction). Related: [run map](stage2-run-map-20261122.md), [H1/H3/H5 page](stage2-harness-h1-h3-h5-20261123.md), [rehearsal](stage2-rehearsal-20261124.md) (`topology` NOTRUN in every cell before this change).

- **Purpose:** apply the user's Nov 24 answers to the run map's ten questions (H2, H8, matrix and run-map text, the surface). No product code changed.
- **Tested source:** branch `claude/s7-stage2-answers-4e69ce`; the head is in the report. Changed: `scripts/qualify.py`, `scripts/qualify_matrix.json`, `tests/test_qualify_driver.py`, and the pages listed below.

## What changed

| Id | Change | Where |
| --- | --- | --- |
| H2 (Q1) | `g_topology` records `fixture.shape` = members, hosts, private ports, next to the declared one. **Measured:** `efs-mgmt status` reports exactly the described members, all up. **By construction, not inspected:** one host and private ports come from the driver-owned description and from the controller that owns the cluster (`owned`); no port is probed. The declared shape is taken **only from the matrix topology** (a hand-written `--cluster` description's own `shape` is dropped). PASS when equal, strictly (ints, a bool, exactly the keys `members`, `hosts`, `private_ports`); NOTRUN with the reason when they differ, the declared shape is malformed or none is declared. FAIL cases are the old ones. Every loopback topology declares `shape`; `matrix_errors` refuses a malformed one or one that disagrees with its size | `scripts/qualify.py`, `scripts/qualify_matrix.json` |
| H8 (Q7) | Gate `leader-placement`, matrix item A9: runs `scripts/leader_placement.py run` for `fixture.placement_s` (default 600 s), no step-downs or restarts, keeps `placement.json`, records `fixture.placement`. PASS with the figure only when a metadata group was seen, **every** sample reached a quorum of the members, the member count in the report equals the description's, and some sample had every group led (`fixture.placement.every_group_led_pct`) (the script now prints `Samples that reached a quorum of the N members: M of K.`, and `summarize` no longer counts "no group seen" as "every group led"); otherwise, and for a bad `placement_s` or a description with neither seed nor nodes, NOTRUN with the reason, never FAIL. In `loopback-3`, `-5`, `-6` and `-9` (not `loopback-4`, the D43 expiry dry run) | same, `scripts/leader_placement.py` |
| Q2, Q3, Q4, Q5 | Matrix notes: harnesses run once at their own size, `k13-tickets`, `fragment-integrity`, `d5-expiry` TCP only, full 4 h endurance soak once on the final candidate, the scoped-rerun rule. Run map: the ten questions each carry the answer, H2 and H8 done, H4 and H7 not built, freeze step 9 and the wall-time paragraph say what was decided | matrix, [run map](stage2-run-map-20261122.md) |
| Q6 | Surface page: `--writers`, `sync-status`, `pack-compact`, `raft-resync`, `raft-session fence`, `raft-append-holders` are *in*; `shrink-quota`, `raft-step-down`, `data-commit` are *out*; the "Proposed rows" section is a short record. `operations.md` no longer presents `shrink-quota` (the quota changes by restarting with `--quota`) or `raft-step-down` as supported; the guide, `power-user.md` and the settings inventory row follow | `docs/using/`, `docs/operations/operations.md`, `docs/how-it-works/settings.md` |
| Q7, Q1 | Release notes: limit L34 (elections alone place leaders; 41.5 % at 3 members, 20.7 % at 4 and 5); L4 states the qualified sizes | `docs/release-notes/alpha-1.0.md` |

## Proposed checklist wording (the coordinator edits the checklist)

- **A3:** `- [ ] **A3 — Supported node range.** Qualify 3, 6 and 9 members, each on one host with private ports (D48, D60); the `topology` gate reports the shape and passes on the shape the matrix declares. Publish the supported range (3 to 16) with the qualified sizes as a limit.`
- **A4:** `- [ ] **A4 — Host rule.** Distinct physical hosts are not required for alpha acceptance (user Nov 21, D60); every run that reaches the shape check records its shape (members, hosts, private ports) in `result.json`, and the published limit says several members on one host are not independent failure domains (L4).`
- **A9:** append to the item: `Elections alone place leaders (D60); the placement is a published limit (L34: 41.5 % both leaders on one node at 3 members, 20.7 % at 4 and 5), and qualify.py records the measured share for each run of the 3, 5, 6 and 9 member topologies (gate leader-placement, report only).`

## Verification

| Check | Result |
| --- | --- |
| `python3 -m py_compile scripts/qualify.py tests/test_qualify_driver.py` (Mac, Python 3) | rc 0 |
| `sh scripts/rebuild-code-graph.sh`; `python3 tests/test_code_graph.py` | PASS |
| node9900 (Python 3.9.25), tree = head `404159511` plus the three fixes below: `py_compile` of `qualify.py`, `leader_placement.py` and both tests; `tests/test_leader_placement.py`; `tests/test_qualify_driver.py` | rc 0 for all |
| Nine mutants of `scripts/qualify.py` on node9900 (`mutants.log`): shape never compared, shape not recorded, placement returns FAIL, loopback shape copy removed, description's own shape kept, bool or int type checks dropped, quorum check dropped, private ports taken as true | all killed (driver test rc 1) |
| Delta review fixes (placement checks the member count and the every-group-led share; the construction claim is printed only for an owned cluster): `py_compile`, `test_leader_placement.py`, `test_qualify_driver.py` on node9900, three more mutants (`r3/mutants.log`) | rc 0; all three killed. The live run was not repeated (node9900 was busy with timed runs); the earlier run's result predates these edits |
| `loopback-3` run below | rc 0: `identity`, `topology`, `leader-placement` PASS |
| `make docs-check`, `plan --check` (27 items), `test_cli_docs.py`, settings checks, graph test | PASS |

The tree on the host carried the committed head plus three fixes that are in the final head (the test expectation `declares no shape`, the `%%` in the test fixture, and `matrix_shape is not None` in `main`, a `scripts/qualify.py` change); they are in the final head.

## The run

node9900 (RHEL 9, Python 3.9.25), 3 members over TCP loopback, ports 21140 and 21100. Other sessions' load: `uptime` load average 3.48 before and 11.44 after (not a timing run). Build: gzipped `git archive` of head `404159511`, `make -j16 efsd efs-fuse efs-mgmt EFS_GIT_ID=<head> EFS_GIT_DESCRIBE=404159511-cand` rc 0. Command: `python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --candidate 404159511 --gates identity,topology,leader-placement --fixture placement_s=120 --port-base 21140 --private-port-base 21100`. Result: `topology` PASS \"status reports exactly the 3 described members, all up (measured); 1 host(s) and private ports True are by construction of the driver-owned description: the declared shape\", `fixture.shape` = 3 members, 1 host, private ports true. `leader-placement` PASS: all leaders on one node 0.0 % of a 120 s window, every group led, 240 of 240 samples reached a quorum (group 0 led by node 1, group 2 by node 3, no change). The first run of the earlier head gave 100.0 % in the same window shape: a two-minute window with no events is election luck and is not comparable with the 41.5 % of the longer measurement behind L34. Raw: node9900 `~/efs-artifacts/s7-20261124/r2/` (`SHA256SUMS` sha256 `668d0623445aac22290842e152665e39169aa12d11fe91497e9ef15aea595983`; the earlier run is in the parent directory); trees deleted.

## Not checked

Not run: the full matrix, RDMA, 6 and 9 members, the 600 s default `placement_s`, a mismatching shape on a real cluster (unit-tested only), a `placement` run with a member down. `private_ports` is not probed on a live cluster (T1). The answers are recorded as [D60](../decisions.md#d60--stage-2-run-rules-run-map-questions-1-to-5-and-7-to-10-user-nov-24) and [D61](../decisions.md#d61--alpha-10-surface-the-proposed-operator-commands-user-nov-24).

## Reproduction

On node9900, from a gzipped `git archive` of the branch head built as in [the H1/H3/H5 page](stage2-harness-h1-h3-h5-20261123.md): `python3 tests/test_qualify_driver.py`; `python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --candidate C --work W --out O --gates identity,topology,leader-placement --fixture placement_s=120 --port-base 21140 --private-port-base 21100` (expect `topology` PASS with `fixture.shape` `{members 3, hosts 1, private_ports true}`). Delete the trees with `~/bin/edelete --force --delete`.
