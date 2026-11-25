# Stage 3 local control integration, 2026-11-25

Reviewed source: 96ac31e46 on devel base 4940a4f2324fd915639053ecd118c4e6e00e2a0c.
Selected P3-C bce490c6b8, f3d040f47c, 051b6733e6 and P3-E 1de0d4d61a, 305c04198b; cherry-picked as b2d720cb9, e8e3723f6, 4b65dc23e, 436926565, 96ac31e46.
Excluded private product optimizations a6457a8af and 51743ecb676e24b89991bcdfeb17a80ca8eecc4f. This integration changes tests, evidence tools and documentation only.

Independent local macOS verification (system python3 and C compiler, no remote execution):

- python3 tests/test_put_ticket_compact.py: PASS.
- python3 tests/test_put_ticket_rpc.py: PASS.
- EFS_TEST_SANITIZE=1 python3 tests/test_put_ticket_compact.py: PASS.
- EFS_TEST_TSAN=1 python3 tests/test_put_ticket_compact.py: PASS.
- python3 scripts/evidence/p3c/mutations.py --out <fresh external directory>: baseline PASS; five compiled semantic mutants killed.
- python3 tests/test_stage3_getchunks_proofs.py: PASS.
- python3 scripts/evidence/p3-ef/run_local.py --out <fresh external directory>: baseline PASS; nine compiled common mutation controls PASS.
- python3 tests/test_make_test_recipe.py, tests/test_tests_for.py, tests/test_tmpdir_hygiene.py: PASS.
- python3 docs/gen-architecture-full.py; make docs-check: PASS.
- sh scripts/rebuild-code-graph.sh; python3 tests/test_code_graph.py: PASS, 13 graph tests.

Evidence directories: /Users/mike/Documents/Codex/efs-stage3-review-evidence-20261125/{p3c-mutations,proof-mutations}. No raw payloads committed.

Limits: private optimization performance qualification, remote workloads, RDMA, full Stage 2 affected gates and Stage 3 acceptance NOT RUN here. P3-C and P3-E acceptance remain OPEN. No K170 product or ENOMEM launcher backend included. The user-stopped continuous VM soak remains stopped; no push or activation.
