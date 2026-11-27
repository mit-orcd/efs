# K170 Linux qualification — November 25, 2026

Status: **SCOPED LINUX QUALIFICATION PASS — READY FOR DEVEL**. K170 allocation/refusal changes and the latch/reclaim fixture corrections are qualified by the checks below. This is not a clean full-suite PASS or closure of all Stage 3 items. The continuous VM soak remains stopped.

## Source and scope

Code-tested product source: `7aed3306397654febc6874afe23965b8c0b5e120`. Initial Linux candidate: `6c96f5458edc76b091ee23ce626094c4b10588c2`. Owner comparator: `da0e6577f23070013fe4261d9afc6f740c147a5a`. Devel base: `6ede10a1ea66833794d6e55bfcb917e4a2fb971d`.

The initial candidate's product `src/` and `include/` trees are identical to reviewed `2efeda7c48d81067184f261b49d55f73d79375e6`. Between that reviewed source and initial Linux candidate 6c96, changes correct test compilation and source reporting only. The later fd00/7aed product changes are described under acceptance refusal below. The K170 change propagates allocation-local drain-budget status through queued and inline PUT work, preserving real allocation failures. It retains the owner's whole-chunk copy sizing, parity reserve, watched-stripe events, and bounded retries. No public, wire, or storage status is added.

The [baseline counterexample](../../../scripts/evidence/k170/mixed_origin_baseline.py), [candidate scenarios](../../../tests/test_k170_drain_scratch.py), [real PUT-pool controls](../../../tests/test_put_pool_budget.py), and [mutation controls](../../../scripts/evidence/k170/drain_scratch_mutants.py) distinguish budget refusal from real allocation errors. Native models do not replace linked-runtime or mounted qualification.

## Execution and containment

Earlier parent-record snapshot: `/Users/mike/Documents/Codex/efs-k170-linux-20261125/run.json`. Its pending reclaim state predates the final qualified reruns; final outcomes and receipt locations are recorded below.

Initial qualification host: `fstor007`. Source root: `/tmp/efs-k170-q25-6c96f545`. Evidence: `~/efs-artifacts/k170-q25-6c96f545`. Archive SHA256: `75b5b8ea07cb8a0e6c2014b0c3482c514bec1731485531e3f511fb4eda83dc86`.

All transfers use the checked shared ORCD socket. The archive hash is verified before extraction; normal and fault builds use separate fresh directories and explicit source identity. A waiting queue on busy `node9900` was stopped without starting a build there.

Each stage checks fresh admission and runs in an owned systemd unit. Memory is limited to 8 GiB. The complete process tree inherits affinity to four CPUs; user CPU-quota delegation is unavailable on this host. Build/fixture stages allow 256 tasks; multi-daemon runtime and sanitizer stages allow 2,048. Stage deadlines, an aggregate 20 GiB scratch/evidence bound including retained prior attempts, and a 5 GiB free-space floor remain enforced. The guard retries only exact owned-path ENOENT races, at most three times, and requires a clean disk measurement. Permission errors and persistent errors still stop the owned unit.

Closure requires absent owned processes and mounts. Other work is never stopped. No push, disk expansion, snapshot, or soak restart is authorized by this run.

## Retained failures and corrections

1. The first fstor007 launcher refused before building because `cpu.max` was unavailable. Its owned closure was empty. The replacement checks four-CPU affinity inside the worker alongside actual memory and task limits.
2. Source `2efeda7c` passed normal/fault links, 19 K170 scenarios, 16 owner controls, the expected mixed-origin counterexample, 37 assertion-killing mutations, and affected native fixtures. GCC then rejected misleading indentation in generated [ENOMEM branch-fixture C](../../../scripts/evidence/enomem-branches/run.py) before execution. The narrow formatting correction and explicit verified-archive source option subsequently passed all 28 branch cases and [discriminator controls](../../../scripts/evidence/enomem-admission/test_discriminator.py) on `dd06f253`.
3. The first full gate exhausted its 256-task allowance: the parent observed 231 PID-limit denials and zero OOM events. This is a resource failure, not a product outcome. It closed without remaining mounts or processes. The bounded runtime allowance was corrected to 2,048 tasks; CPU, memory, and disk ceilings did not increase.
4. On `dd06f253`, both core ASan/UBSan checks and the K170 TSan check passed. The PUT-pool TSan build rejected GCC's unsupported-atomic-fence warning under `-Werror`. Source `6c96f545` permits only this GCC TSan warning while keeping it visible, preserving general `-Werror` and runtime sanitizer reports. TSan cannot prove atomic-fence semantics; native and ASan evidence remains necessary.
5. The `dd06f253` full gate was interrupted when disk accounting encountered a concurrently deleted export. The guard stopped the owned unit. Two dead, owned mounts were then ordinarily unmounted, and absence was verified in a separate cleanup receipt. This attempt is **INTERRUPTED, not PASS**. The current retry logic passed local controls for transient disappearance, persistent disappearance, and permission failure.

6. The `6c96f545` full gate reached 14/868 cases with zero reported failures before a five-second `du` timeout interrupted it. Two owned mounts were ordinarily unmounted and absence verified. This attempt is **INTERRUPTED, not PASS**. A private native allocation scanner was subsequently qualified to exclude mounted views before filesystem operations and retain the original 15-second accounting deadline. Native controls match allocated `du` totals; subsequent live-mount and timing controls passed as described below. Generated case payloads from all three interrupted attempts were removed only after verified closure, with summaries, failure logs and bounded process-log tails retained under each evidence directory’s `closed-runtime-evidence`; `scratch-closure.json` records the scope.

The [fixture-correction evidence](k170-linux-fixture-correction-20261125.md) records the compiler failures and their limits. Original failed receipts remain separate from reruns.

## Mounted findings and qualification hold

The normal candidate mounted integrity run is **PASS** after correcting a private evidence-parser defect: log lines carry a UTC timestamp before `buf-budget`. The corrected parser strips only that exact prefix and requires hard=268435456, drain=67108864 and slab=33554432 on every budget record. Three TCP members, one mount, 32 writers × 8 × 2 MiB wrote 512 MiB, fsynced and closed, then verified exact writer/block patterns and EOF through a fresh client. Body pressure occurred 164 times; no error or owned process/mount remained. Evidence is `~/efs-artifacts/k170-q25-6c96f545/mounted-physical-v2`. This does not alone prove scratch exhaustion.

The controlled charged-drain release case is **FAIL**, not qualified. Existing `EFS_FAULT_DRAIN_FILE` held 2,520 slab objects. The parent removed its marker promptly, but actual release was logged only after a 30-second write deadline. One writer (inode 22190) returned EIO with zero accepted bytes; a separate admission timeout names inode 132782 and EAGAIN. These are distinct observed events; an errno conversion is **not established**. All writer recovery fsync/close receipts succeeded, and the outer unit closed without processes or mounts. The acceptance queue stopped. Evidence is `~/efs-artifacts/k170-q25-6c96f545/physical-gates/fault-release`; the local compact selection is `/Users/mike/Documents/Codex/efs-k170-linux-20261125/fault-release-compact.json`. The 32-writer workload can occupy all 32 FUSE workers, so a new request cannot reliably trigger timely release. The corrected 16-writer × 16-block arrangement preserves 512 MiB and requires observed release before the unchanged write deadline. It **PASSed** on unchanged `6c96f545`: release was observed about 0.36 seconds after writer launch, held=released=2,488, no expiry evidence, all bytes verified after remount, empty closure (`controlled-v2`). This corrects the release experiment; the historical 32-writer EIO remains **OPEN** for branch discrimination, not excused by the revised workload. No generated payload is committed.

The private disk guard now counts native allocated blocks with descriptor-relative Linux `openat2(NO_XDEV|NO_SYMLINKS)` before child metadata access. It matches native allocated-byte totals on all six owned source/evidence roots. A real live FUSE control with its mount entry deliberately hidden was still excluded by the kernel guard. Same-namespace mount polling passed; the earlier SSH observer was not in the mounted namespace. The aggregate 20 GiB bound, 5 GiB floor and 15-second measurement deadline remain unchanged. Original interrupted-run receipts remain separate.

The corrected 16-writer deadline case also **PASSed**: all 16 application writer receipts reported EAGAIN, with daemon expiry corroboration on the same inodes; acknowledged prefixes, fsync/close, fresh-remount contents and EOF verified after release. Held/released counts matched at 2,488, and outer closure was empty. The owner `da0e6577` and candidate fault-enabled build without an active hook both passed the matched 512 MiB integrity workload. These outcomes do not close the historical 32-writer EIO.

A separate diagnostic-only source `6f2b73b6258cc44a8872e19ae0225340a61e949a` adds failure-branch/raw-return metadata to `write_buf_store` without payload logging or changing results. Twelve extracted-function parity controls and existing write-budget/admission controls passed locally, and its fault-enabled Linux build passed. A 32-writer deadline case verified acknowledged prefixes and EAGAIN for all 32 writers. Five bounded historical-timing release attempts produced EAGAIN but no EIO, so the historical EIO cause remains unproven. Receipts are under `~/efs-artifacts/k170-q25-6c96f545/diagnostic-6f2b73b6`. This branch is **not a merge candidate**; it must not be reported as a product fix.

## Qualification scope and limitations

The exact-source Linux fixture rerun is **PASS**: normal/fault links, 19 core scenarios, 16 owner controls, the expected mixed-origin counterexample, 37 assertion-killing mutations, affected native fixtures, 28 ENOMEM branch cases and discriminator controls, and both core ASan/UBSan and TSan fixtures. Final-source runtime and sanitizer results, including failures and qualified fixture corrections, are recorded below; prior-source mounted controls are recorded above. Mounted verification must include fsync, close, a fresh-client remount, and deterministic content checks. A data-integrity PASS alone does not prove drain-scratch exhaustion, the original natural ENOMEM cause, or fairness under unrelated PUT progress. Missing coverage remains explicit. No performance acceptance follows from these correctness gates.

## Acceptance refusal fix and append isolation

Linux investigation independently reproduced lost pre-body gate refusal with production-extracted functions on 6c96: zero accepted bytes and a previous accepted chunk both became EIO. This does not prove the historical mounted EIO cause. The [nonappend fix](k170-acceptance-refusal-20261125.md) preserves explicit EAGAIN and returns only the exact previously accepted prefix. Real storage errors remain errors. Full-size publication-unit cleanup is unchanged.

Intermediate `fd00ab623f65bcf4cb260204ecf3b5ebd0a96b8c` passed Linux normal/fault links and targeted native/ASan/TSan controls, with empty closure, but was rejected in review because its new append short result leaves an unused reservation tail. The injected partial-store EIO reproduces that reservation-tail contract failure on baseline 6c96 too. Scoped `7aed3306397654febc6874afe23965b8c0b5e120` retains exact baseline append behavior in 13 comparison scenarios; it does not fix or qualify append reservation retirement. That separate issue has owner chat `01a2153a-0e2c-7313-be3e-c7d6d2f4edaa`, with an intentionally failing executable retained in source. No acceptance ownership scope across reserve/publication was introduced.

Final candidate Linux root `/tmp/efs-k170-q25-7aed3306`, evidence `~/efs-artifacts/k170-q25-7aed3306`, source archive SHA256 `275ecf0be8446f0faeb2e30d5e80a740d4dcc04ec22cd1066e0c71d1255a58e1`. Normal/fault rebuild and targeted regressions PASSed. Full runtime and sanitizer outcomes and qualified test corrections are recorded below under the same guards.

## Final-source mounted results and measurement correction

On exact source 7aed3306, normal and fault-enabled integrity cases both PASSed
(512 MiB, 32×8×2 MiB), as did the strict 16×16 controlled release and deadline
cases. All verified exact acknowledged data after fresh-client remount and
closed without owned processes or mounts. Deadline elapsed 65.18s, all 16
writer receipts reported EAGAIN with same-inode expiry, and recovery/EOF checks
passed. Evidence: `~/efs-artifacts/k170-q25-7aed3306/independent`.

The initial final-source full run stopped at 36/869 cases, failures0/notrun0,
when three whole-tree measurements each encountered a different deleted export
entry in case782. This is **INTERRUPTED, not PASS**. Its remaining owned mount
was ordinarily unmounted, then absence verified. The first full ASan attempt
was likewise stopped during compilation by disappearing compiler temporaries;
no sanitizer-suite result was obtained. Both original receipts remain intact.
Generated case/mounted payload directories were removed only after verified
owned closure; `scratch-closure.json` records scope and retained compact tails.

The [measurement helper](../../../scripts/evidence/k170-linux/disk_measure.py)
now rechecks only initial metadata ENOENT for an already-listed child. Both
lookups use the same held native parent and kernel NO_XDEV/NO_SYMLINKS guard;
parent link count must remain nonzero. Reappearance is measured; a second
ENOENT records confirmed absence. Roots, ancestors, directory reopening,
permission/I/O errors and unsupported syscalls still invalidate the total.
No directory/path-stat fallback, workload freeze, deadline increase or guard
threshold change was introduced. The max-three whole-scan retries and 15s
measurement deadline remain. This is a non-atomic reachable-inode inventory,
not an instantaneous filesystem quota; independent native free space remains
mandatory, including for deleted-but-open files.

Scanner SHA256: `0b2b63b316af38c087731c17b4c5d80608d0d628b70f83d4fea21f76f35d90a1`.
All31 local and real-openat2 Linux controls passed. The Linux test initially
expected a directory's *post-deletion* zero blocks although it was charged at
4096 allocated bytes before deletion; that test was corrected to the recorded
pre-deletion charge. No scanner total was relaxed for that expectation.
Native totals matched `du -s -B1` across ten backing roots at 7,698,202,624 bytes
in 2.154 seconds. An actual live FUSE mount with its mount-table entry hidden
was excluded by the kernel and the same-namespace poll observed mounting.
Evidence: `scanner-validation/{native-all-roots,kernel-live-mount}.json` under
the same final-source evidence root; its owned payload was removed after
verified closure. Reproduction helpers and their prerequisites are committed
in [scripts/evidence/k170-linux](../../../scripts/evidence/k170-linux/README.md).
The full runtime retry in `retry2` completed all 869 cases with zero correctness
failures in 1,862 seconds. Its original verdict remains **INCOMPLETE**, with
three host-limited NOTRUN cases (cluster scripts absent, Valgrind headers absent,
and live RDMA hardware unavailable) and two time-budget overruns. Owned closure
was empty and no disk guard failed. This is not an unqualified full-suite PASS.

`test_member_limit.py` took 16.5s against its 15s budget in the full run, then
passed an isolated repetition in 11.64s. `test_session_latch_tsan.py` took 58.7s
against its 5s budget, and an isolated correctness PASS still took 137.72s.
A test-only coordination candidate `bbba2da49e39fe2cf6899b51977ec2607ac5dab1`
replaces setup spin waits with bounded condition waits without changing six
checkers, three fencers, production race operations, rounds, pauses, positive
TSan checks, negative controls, or the five-second budget. It was initially **unqualified**; subsequent Linux results and the required yielding correction are recorded below. Full ASan/UBSan and TSan lanes completed separately in `qualification-extra`.

## Full sanitizer follow-up

The exact-source full ASan/UBSan lane PASSed all86 selected checks, zero failures
(732.76s including its fresh build; 538s test phase), with empty owned closure
and no guard failures. The full TSan lane completed with a reclaim fixture
failure: `tests/test_reclaim.c:249` asserts the recovered torn segment still
exists at exactly header+one-record size. Its log reports the torn tail cut at
one record, but the combined stat/size assertion then fails. There is no TSan
race report for this case. Normal retirement can remove that pathname; this
is a candidate fixture mechanism, not a confirmed diagnosis of the original
run. This original failure remains retained; qualified deterministic controls and Linux reruns are recorded below.
Compact failure receipt: `qualification-extra/reclaim-failure-compact.json`.

## Latch timing correction

Gate-only candidate bbba2da49 passed native, positive TSan and negative-control
correctness on Linux but took7.382s, exceeding the unchanged5s budget. This
failed timing result remains preserved in `latch-coordination`. Follow-up
0ef875ede3235c735b70e50a301015d3850ff038 yields after each256 fully checked
operations without locking/ordering production operations or reducing any
thread count, round count, pause, result check, or negative control. Yield
execution is reported and required. Three isolated four-CPU Linux runs
PASSed in2.360,3.503,2.842s, each retaining200 native rounds,60 positive TSan
rounds and detection of the plain-store negative control. Owned closure was
empty with no guard failures (`latch-yield`). This qualifies the test correction;
it does not rewrite the original full runtime INCOMPLETE verdict.

The full TSan lane completed72 cases:71PASS,1FAIL (reclaim), with empty owned
closure and no guard failures. Its original FAIL remains. Test-only reclaim
proposal ed236f5144b3f61422386f759d054b1f5a9435a5 passed actual Linux
held/unheld torn-tail controls natively and under ASan, plus the full native
fixture. Full ASan then failed a distinct `t_segment_replay` stale-write
assertion at line850; torn-tail inspection passed. That proposal remained unqualified until the second correction below.

## Qualified reclaim correction and merge decision

Final test source ca4ea96c3be1c5e5cdf4f6b1ac84142f553a3ba6 includes ed236f5.
The torn-tail test holds deletion before boot, checks exact repaired size and
fencing, then releases and verifies drain. The segment replay test holds its
temporary fence while deliberately forging ACTIVE authority; it restores absent
authority before retirement, then checks both post-retirement PUT refusal and
file absence. Production recovery/retirement code is unchanged.

On the same Linux host, four-CPU affinity and8GiB limit, both actual-product
positive/expected-negative controls PASSed in native, ASan/UBSan and TSan
builds. The negative controls deterministically reproduce the old assertions
through real retirement: torn pathname ENOENT with records/segments0, retired1;
segment PUT succeeds with forged ACTIVE after temporary-fence retirement,
records/segments0, retired1. They do not prove the unrecorded errno/return value
of the historical failures. Full reclaim then PASSed natively13.04s,
ASan/UBSan16.30s and TSan24.02s; all33 scenarios executed. Owned closure was
empty, no guard failures. Evidence: `reclaim-replay`, alongside earlier
`reclaim-coordination` failure receipts.

Reproduce on Linux with the repository's native build and each corresponding
sanitized `test-bins` build (GCC11.5, normal O3/g, TSan `-fsanitize=thread`,
ASan `-fsanitize=address,undefined -fno-omit-frame-pointer -march=x86-64-v3 -mtune=generic`):

```sh
make -j4 tests/test_reclaim
python3 scripts/evidence/k170-reclaim-torn.py --binary tests/test_reclaim --case torn
python3 scripts/evidence/k170-reclaim-torn.py --binary tests/test_reclaim --case segment
./tests/test_reclaim
python3 tests/test_session_latch_tsan.py
```

Run with native TMPDIR, four CPU affinity,8GiB memory,2048-task ceiling,
600s outer deadline, unchanged disk guard. Each expected-negative invocation
is bounded30s and its process group closed before removing its payload.
The complete reclaim command was bounded120s. Keep ASan/UBSan errors fatal;
TSan used `halt_on_error=1 die_after_fork=0 detect_deadlocks=0 exitcode=66`.
The three latch repetitions retained the5s acceptance budget.

The scoped merge combines unchanged product7aed3306 with qualified test-only
latch0ef875ed and reclaimca4ea96c, plus evidence/measurement helpers. It does
not claim a fresh full-suite rerun after the fixture-only changes. Original
full-runtime INCOMPLETE, full-TSan FAIL and intermediate-ASan FAIL remain
immutable. Their identified fixture failures now have deterministic controls
and passing complete affected-fixture reruns. Three host-limited tests, the
full-run member-limit timing sensitivity, historical32-writer EIO cause, natural
ENOMEM attribution, append reservation-tail correctness and general Stage3
performance/release acceptance remain OPEN. No diagnostic-only6f2b73b6 code
is included. No soak restart or24h success is claimed.

Reclaim binary SHA256 identities (product7aed, testca4ea):

- native: `bdf9f2f684ad5ce857b8f114d38e9b5e9043793d7392fa5e09919d3392e2d74a`.
- asan: `715995d3dd0c236449cb7e643148569aa4e182b079c2d2b26af54dfe3181aec2`.
- tsan: `6a3274819f4552ac51861bf1e0f2a000c287703c9e386727702ef269e0a0ea80`.

Scripts in that directory (listed by the coordinator at the wave 129 merge so the link check knows them): [linux_scanner_check.py](../../../scripts/evidence/k170-linux/linux_scanner_check.py), [mounted.py](../../../scripts/evidence/k170-linux/mounted.py), [mounted_fault.py](../../../scripts/evidence/k170-linux/mounted_fault.py), [test_disk_measure.py](../../../scripts/evidence/k170-linux/test_disk_measure.py), [test_mounted_fault.py](../../../scripts/evidence/k170-linux/test_mounted_fault.py).
