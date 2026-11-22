# Client body budget under a cgroup cap — 2026-11-22

Status: candidate, Linux qualification NOTRUN. Separate from the still-OPEN
four distributed-soak timeouts. Baseline source:
`5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15`.

On the owned fcstor013 loopback TCP fixture, the original
`truncate_big_ftruncate_honest` case (300MiB, unchanged180s deadline) failed
ENOTCONN after0.2s. The client service recorded `Result=oom-kill`, status9,
`MemoryMax=262144000`. Four mounts/eight original background workers,
512MiB daemon caps and2GiB/member quotas were unchanged; host swap is absent.
The prerequisite failed, so the subsequent four-case comparison was NOTRUN.
Normal cleanup removed owned mounts; failed stores remain for this OPEN
investigation. No active VM soak was changed.

Evidence: `/home/erbmi1/efs-artifacts/four-timeouts-20261122/baseline-history/`
on fcstor013 and compact copies under
`/Users/mike/Documents/Codex/artifacts/four-timeouts-20261122/`.
The reproducer is the original suite's
`python3 tests/posix/posix_suite.py PRIVATE_MOUNT --suite all --filter truncate_big_ftruncate_honest --jobs 1 --results OUT.tsv`,
after20s of `scripts/soak/workload.py` on two pairs of private mounts. Use the
owned-service/lease controls recorded in the four-timeout handoff; never an
existing campaign mount. Node, client and workload service ownership and
results are in the retained history controller and admission receipts.

The default body ceiling is384MiB before non-pool memory, exceeding this
250MiB cgroup. The candidate reads the visible cgroup-v2 memory.max hierarchy
once at pool startup, bounds the combined budget to half its finite minimum,
and preserves write/drain/read proportions at allocation granularity. Smaller
existing configured budgets remain smaller. Half reserves room for other
allocations; it is not a proof of a whole-process RSS bound. Ancestor limits
matter even when the leaf says max. No new user switch or durability change.
Unlimited/non-v2 environments keep their current behavior. Runtime cgroup
migration/limit changes are not handled by this startup policy.

Small derived budgets also require checking the slab size before subtracting
it; otherwise unsigned subtraction could admit a32MiB slab beyond a smaller
write/drain allowance. Actual effective settings replace pre-cap values in
settings reporting.

Local PASS: `make tests/test_buf_memory_limit tests/test_bufpool` and both
executables. Tests cover parent/leaf limits, malformed values, path containment,
unlimited behavior and proportional capacity; existing allocator checks cover
reserve/failure/concurrency/metadata/read headroom. Linux regression:
`make tests/test_bufpool_cgroup`; in an owned service with `MemoryMax=250M`,
run `tests/test_bufpool_cgroup 131072000`. It must reject the pre-fix384MiB
ceiling before allocating payload, then pass capped demand allocation/free and
subsequent write reservation on the candidate. Also run with64MiB and expected
32MiB to check small-budget slab arithmetic. These Linux gates and the original
large-file/four-case qualification are still NOTRUN at this commit.
