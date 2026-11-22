# Client body budget under a cgroup cap — 2026-11-22

Status: scoped Linux regression and live qualification PASS; leak check NOT QUALIFIED. Separate from the still-OPEN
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
32MiB to check small-budget slab arithmetic. These Linux gates and the original large-file/four-case qualification passed
on candidate `b2a6111ee67ea4a9001a7c0ce3738e778a51a2b5`.


## Linux qualification

Candidate source archive SHA256:
`efbc07afd5fa23efd22479ba5df0ebd201a48795aa59125526a1fbd51d006c1c`.
Build identity `b2a6111ee-isolated`; private libfuse 3.16.2, x86_64 EPYC
7402P, XFS on fcstor013, TCP loopback, direct fragment I/O. This is a
single-host control, not distributed or RDMA qualification.

The same ceiling regression rejected the baseline's 402653184-byte budget.
Candidate 250MiB and 64MiB services passed with combined budgets of
131072000 and 33554432 bytes respectively. Linux parser and existing allocator
regressions also passed. These tests establish accounting, not total RSS.

In a fresh private fixture the unchanged 300MiB truncate case passed in 1.9s.
The four subsequent cases passed with runner wall times 0.4884, 1.2006,
0.6983 and 0.4373s, in the order concurrent creates, many files, mtime,
name variants. All 72 background transactions passed. Sampled client memory
was 161796096 bytes; recorded max/oom events were zero. Client exit was 0,
resource guards stayed clear, and owned mounts were absent after cleanup.
Raw admissions, memory samples, results and logs remain in the remote
`candidate-history/` directory alongside the original `baseline-history/`
failure. Stores remain retained while the broader investigation is OPEN.

ASan/UBSan passed the existing allocator regression with leak detection
explicitly disabled. The separate leak-enabled attempt terminated with a
LeakSanitizer fatal diagnostic; its stderr is retained as
`budget-lsan-fatal.txt` in the local artifact directory. It is not a leak PASS.
Full test-all and distributed soak qualification are NOTRUN on this candidate.

Separately, adding 16ms before each real daemon fsync/fdatasync passed all
four cases without background load. With eight background workers it produced
the 15s concurrent-create timeout; the resource guard then stopped the run
(`store bound/inspection`). The directory case was interrupted, and the last
two were NOTRUN. This synthetic latency model is not proof of the original
VM failure. Its logs and failed stores remain unchanged under
`baseline-sync16ms-loaded/`; cleanup recorded no remaining owned mounts.

This evidence-only follow-up also adds the missing Make dependency from
`src/client/bufpool.o` to its new helper header, preventing stale incremental
objects. It does not change the tested product implementation.
