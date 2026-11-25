# Stage 2 answers applied (Task S7, Nov 24)

**Verdict: PASS.** On node9900 the driver test passes (rc 0, four mutants killed) and a `loopback-3` TCP run of `identity`, `topology` and `leader-placement` gave `topology` PASS with `fixture.shape` = 3 members, 1 host, private ports (equal to the declared shape). Related: [run map](stage2-run-map-20261122.md), [H1/H3/H5 page](stage2-harness-h1-h3-h5-20261123.md), [rehearsal](stage2-rehearsal-20261124.md) (`topology` NOTRUN in every cell before this change).

- **Purpose:** apply the user's Nov 24 answers to the run map's ten questions (H2, H8, matrix and run-map text, the surface). No product code changed.
- **Tested source:** branch `claude/s7-stage2-answers-4e69ce`; the head is in the report. Changed: `scripts/qualify.py`, `scripts/qualify_matrix.json`, `tests/test_qualify_driver.py`, and the pages listed below.

## What changed

| Id | Change | Where |
| --- | --- | --- |
| H2 (Q1) | `g_topology` records `fixture.shape` = members, hosts, private ports, next to the shape the matrix declares. It PASSes when they are equal; it is NOTRUN, with the reason, when they differ or the description declares none; FAIL cases are the old ones (fewer than 3 nodes, members differ from the description, a member down). Every loopback topology declares `shape` (`members` = its size, 1 host, private ports); `matrix_errors` refuses a topology whose shape disagrees with its size | `scripts/qualify.py`, `scripts/qualify_matrix.json` |
| H8 (Q7) | New gate `leader-placement` (item A9): runs `scripts/leader_placement.py run` for `fixture.placement_s` (default 600 s) with no step-downs or restarts, keeps `placement.json` in the gate directory and records `fixture.placement.all_leaders_on_one_node_pct`. PASS with the figure; NOTRUN, never FAIL, when it could not measure. In the gates of `loopback-3`, `-5`, `-6` and `-9` | same |
| Q2, Q3, Q4, Q5 | Matrix notes: harnesses run once at their own size, `k13-tickets`, `fragment-integrity`, `d5-expiry` TCP only, full 4 h endurance soak once on the final candidate, the scoped-rerun rule. Run map: the ten questions each carry the answer, H2 and H8 done, H4 and H7 not built, freeze step 9 and the wall-time paragraph say what was decided | matrix, [run map](stage2-run-map-20261122.md) |
| Q6 | Surface page: `--writers`, `sync-status`, `pack-compact`, `raft-resync`, `raft-session fence`, `raft-append-holders` are *in*; `shrink-quota`, `raft-step-down`, `data-commit` are *out*; the "Proposed rows" section is a short record. `operations.md` no longer presents `shrink-quota` (the quota changes by restarting with `--quota`) or `raft-step-down` as supported; the guide, `power-user.md` and the settings inventory row follow | `docs/using/`, `docs/operations/operations.md`, `docs/how-it-works/settings.md` |
| Q7, Q1 | Release notes: limit L34 (elections alone place leaders; 41.5 % at 3 members, 20.7 % at 4 and 5); L4 states the qualified sizes | `docs/release-notes/alpha-1.0.md` |

## Proposed checklist wording (the coordinator edits the checklist)

- **A3:** `- [ ] **A3 — Supported node range.** Qualify 3, 6 and 9 members, each on one host with private ports (D48, user Nov 24); the `topology` gate reports the shape and passes on the shape the matrix declares. Publish the supported range (3 to 16) with the qualified sizes as a limit.`
- **A4:** `- [ ] **A4 — Host rule.** Distinct physical hosts are not required for alpha acceptance (user Nov 21 and Nov 24); the shape of every run (members, hosts, private ports) is recorded in `result.json`, and the published limit says several members on one host are not independent failure domains (L4).`
- **A9:** append to the item: `Elections alone place leaders (user Nov 24); the placement is a published limit (L34, 41.5 % both leaders on one node at 3 members, 20.7 % at 4 and 5), and `qualify.py` records the measured share for each run (gate `leader-placement`, report only, never fails).`

## Verification

| Check | Result |
| --- | --- |
| `python3 -m py_compile scripts/qualify.py tests/test_qualify_driver.py` (Mac, Python 3) | rc 0 |
| `python3 scripts/qualify.py plan --matrix scripts/qualify_matrix.json --check` | OK: 26 items, 5 topologies |
| `python3 tests/test_cli_docs.py`, `env_inventory.py --check`, `gen_settings.py --check` | PASS |
| `sh scripts/rebuild-code-graph.sh`; `python3 tests/test_code_graph.py` | PASS |
| `make docs-check` | PASS |
| `python3 tests/test_qualify_driver.py`, `py_compile`, plan check on node9900 (Python 3.9.25), tree = head `790b9a218` | rc 0, rc 0, OK |
| Mutants on node9900: shape never compared, shape not recorded, placement returns FAIL, undeclared shape not NOTRUN | all four killed (rc 1) |
| `loopback-3` run below | rc 0: `identity` PASS, `topology` PASS, `leader-placement` PASS |

## The run

node9900 (RHEL 9, Python 3.9.25), 3 members over TCP loopback, ports 21140 and 21100, no other `qualify`, `make_test_summary` or `ior` job on the host; `uptime` load 0.14 before. Build: gzipped `git archive` of head `88b0b7887`, `make -j16 efsd efs-fuse efs-mgmt EFS_GIT_ID=<head> EFS_GIT_DESCRIBE=88b0b7887-cand` rc 0 (the two later commits change only the test). Command: `python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --candidate 88b0b7887 --gates identity,topology,leader-placement --fixture placement_s=120 --port-base 21140 --private-port-base 21100`. Result: `topology` PASS "3 members up on 1 host(s), private ports True: the declared shape"; `leader-placement` PASS, all leaders on one node 100.0 % of a 120 s window. That figure is a short, quiet window with no step-downs or restarts; it is not comparable with the 41.5 % of the longer measured run behind L34 and does not replace it. Raw: node9900 `~/efs-artifacts/s7-20261124/` (`SHA256SUMS` sha256 `bcc30db7a0381bc6fde45c320827d38682a8c8762ed3238f1288d677c0922c99`); trees deleted.

## Not checked

Not run: the full matrix, RDMA, 6 and 9 members, the 600 s default `placement_s`, a mismatching shape on a real cluster (unit-tested only). The Mac cannot run the driver test; the host did. Q8 and Q10 were recorded as "recommended option adopted" without their wording, which I do not have. The answers are recorded as [D60](../decisions.md#d60--stage-2-run-rules-run-map-questions-1-to-5-and-7-to-10-user-nov-24) and [D61](../decisions.md#d61--alpha-10-surface-the-proposed-operator-commands-user-nov-24).

## Reproduction

On node9900, from a gzipped `git archive` of the branch head built as in [the H1/H3/H5 page](stage2-harness-h1-h3-h5-20261123.md): `python3 tests/test_qualify_driver.py`; `python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --candidate C --work W --out O --gates identity,topology,leader-placement --fixture placement_s=120 --port-base 21140 --private-port-base 21100` (expect `topology` PASS with `fixture.shape` `{members 3, hosts 1, private_ports true}`). Delete the trees with `~/bin/edelete --force --delete`.
