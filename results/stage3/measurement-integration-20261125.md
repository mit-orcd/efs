# Stage 3 measurement integration — November 25, 2026

Purpose: qualified local G/H/J accounting preparation, not performance acceptance. Selected original commits 14aa7be3d and e42c1e16b without their generated graph. Base devel c7d50db65; tested integration source 577909858d4129fcbaabf8d4eae3ea8a794413e0. Status-index and budget conflicts resolved by retaining both existing and incoming entries. No src/include product changes.

Independent macOS arm64 checks: python3 tests/test_stage3_measurement.py nine PASS native and nine PASS with EFS_TEST_CFLAGS="-O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer". Existing test_stage3_round_phases.py (four cases), test_stage3_tiny_ticket_rounds.py, test_make_test_recipe.py, test_tests_for.py and test_tmpdir_hygiene.py PASS; git diff --check PASS.

Reproduction: python3 scripts/evidence/stage3/measurement.py --out /Users/mike/Documents/Codex/efs-stage3-review-evidence-20261125/measurement-integration-577909858. Capture contains compiler, exact build argv, source hashes, binary hash and stream. Three synchronous in-memory Raft peers, one thread, five calls; no network/FUSE/durable workload or quota. G timings virtual, J queue boundaries fixture-only. Calls=5, accepted=4, unique commits=3, replica applies=9, accepted without observed commit=1; loss and negative controls PASS. No raw output committed. Source-dirty flag is honestly true due to pre-existing graph query cache change; reviewed implementation source matches selected commit. Later generated docs/graph are separate.

Binary SHA256: baad40f6b9759b7ca6de7aa6f4ac5938646e6dfa2ea3d86754a728c64ca310ca. Raw stream SHA256: 03572d3027e9d02f52f11d991521757a3bc7bf14e682f2267960f0429ab9e3bb.

Combined documentation generation and make docs-check PASS. Canonical graph rebuild PASS (24,156 nodes, 99,557 edges); all 13 graph tests PASS. Existing graph parser and unresolved-call limitations are not runtime proof.

Live per-file tags/writer-blocked rounds, production leader-window observations, frozen P1/private A-B, affected Stage 2, Linux and Stage 3 acceptance remain NOTRUN/OPEN. K170 remains excluded/HOLD with private corrective work active. Continuous soak stays stopped; no resource grant, push or evidence pruning.
