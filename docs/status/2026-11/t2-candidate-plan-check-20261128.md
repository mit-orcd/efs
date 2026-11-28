# T2: candidate plan validation in the documentation gate

Tooling only, not a file system behaviour. `make docs-check` now runs
`python3 tests/test_candidate_run.py --check-plan`, which calls the existing
`plan_errors` validator, including the qualify gate catalogue. It reads source
and plan files and runs the read-only `qualify.py plan`; it starts no EFS member
or mount and changes no stored user data. Missing FIXED or VERIFY rows fail with
the row name. A failure means the candidate evidence plan is structurally
incomplete or inconsistent, not that a file system operation lost data.

Source: branch `agent/t2-candidate-plan-check`, based on devel
`56c751ff99f91c22cd50090c214b7b12043c5d7b`. Product code, bounds and timeouts are
unchanged. The tests add a docs-target wiring assertion and delete each of K088
(FIXED) and K105 (VERIFY) from a temporary plan to check the shared diagnostic.
No rule is copied. The check-only CLI does not run the driver tests or their
stub processes. Coordinator-owned register and plan edits are proposed below.

## Reproduction and results

On the Mac, removing K088's plan line temporarily made baseline `make docs-check`
exit 0 (5.583 s). With this change the same command exits 2 (1.261 s), naming
`K088: no plan line`; the original plan was restored in a `finally` block. The
new regression test fails with the baseline Makefile and passes on the branch.
Run `python3 tests/test_candidate_run.py Plan.test_docs_check_plan` to repeat the
negative checks without changing the repository's plan.

Full validation and source/build identity are recorded in the hand-back and
external evidence. The initial Mac candidate test run was blocked by the sandbox
(`ps`: Operation not permitted); that failure is retained. An early unsandboxed
run overlapped the manual baseline Makefile check and correctly failed the wiring
assertion against that temporary Makefile; it is retained, not counted as a branch
failure or a passing run. The final run uses stable restored branch files and passes all 53 tests (54.583 s).
The first graph rebuild refused publication because a test-file edit overlapped
extraction; its failure is retained. The final rebuild uses stable inputs.

## Proposed plan lines

These are proposals for the coordinator; `scripts/candidate_plan.tsv` is unchanged.
Columns are row, tier, groups, tests, gates, reps, transport, members, wall_min.

```tsv
K088	b	G	test_bench_published,test_k88_chunk_hints_live	-	-	tcp	3	30
K105	b	G	test_pack_candidate_alive,test_d4_progress	-	-	tcp	3	30
K092	c	-	-	-	-	tcp	0	0
```

K088: `test_k88_chunk_hints` is a helper launched by
`tests/test_k88_chunk_hints_live.py`; the recipe result names the Python test.
Removing only the helper from the plan fixes the dry-run's unfindable result
without dropping the live per-chunk hint check or `test_bench_published`.

K105: `tests/test_pack_candidate_alive.c` asserts EFS_OK for a live unchanged
candidate and a still-linked inode, and EFS_ERR_STALE after republication or
last-name unlink. `tests/test_d4_progress.py` asserts zero packer read errors
and checks the live workload's result. Both are existing recipe results. Together
they provide unit classification plus live error checks. They do **not** establish
that the original inferred race occurred or that `candidate-gone` was observed.
Keep K105 VERIFY and its owed evidence: a passing candidate line must not be used
to claim the rare skip branch was exercised. To close that gap, a deterministic
packer harness must pause between candidate lookup and fragment fetch, unlink or
republish, then assert skip/no read-error; its live-unchanged control must assert
a read-error on injected unreadable fragments. No such product hook is added here.

K092: retain tier c honestly until a direct assertion exists. The K38 workload
(`python3 tests/test_k38_shared_chunk_pressure.py`) checks exact file data and has
historical before/after timings, but does not assert the specific no-backoff path.
`test_get_pool_budget` checks deadline handling of `read_retry_pause`, and
`test_get_integrity` exercises production decode with missing replies, but its
pause stub returns success without counting calls. Neither proves K092. The
smallest new command is `python3 tests/test_k92_stale_map_retry.py`: reuse the
production decode harness, count fake fragment GETs and pause calls, inject
fewer than two good fragments with all failures NOT_FOUND, and assert the existing
DECODE result, zero pauses and no second same-map attempt. Include NET and BUSY
controls asserting the existing retry/backoff path; use counters, no real sleeps
or elapsed-time threshold. Once implemented, budgeted and in the recipe, propose:

```tsv
K092	b	G	test_k92_stale_map_retry	-	-	tcp	0	0
```

Do not install that future line now: the command does not exist and the shared
validator must reject it. This task specifies the smallest missing test as
requested; it does not implement product code or claim a measured latency bound.

No K state changes are proposed. No coordinator-owned K summary, checklist,
ledger, README or known-errors page is edited.
