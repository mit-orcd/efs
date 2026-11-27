# Launcher integration review — 2026-11-27

Candidate based on parent devel `7c65080d075a2daf176fd0f1aac212f9fb6be803`,
selectively importing launcher tooling from `7b298ef7091e57ae74405b0337f9999aac18f8cb`.
Product sources, includes, dependency sources and existing integrated contracts
remain byte-identical to parent. No K170 import or newer append change is reverted.
Existing parent discriminator and its compiler/source-identity test adaptations
are retained. New launcher modules and historical evidence are imported;
testing/status documentation distinguishes historical failures from later passes.

[Root VM qualification](symlink-cleanup-vm-20261127.md) PASS belongs to
`dcf251e058014c50035fc4c1e22f52dddbcdc46c`, not current devel product bytes.
It covers 256 operations, a 300 MiB write/truncate, 995 completed admissions
without ENOMEM, normal unmount, global retirement and real sealed-store cleanup.
The readiness timeout and preceding ENOMEM/symlink failures remain recorded.
The isolated VM and original soak are stopped. No remote activation is authorized.

Review found two blockers in the historical VM scanner: non-leader tasks and
closed-descriptor file mappings were omitted. The candidate now enumerates every
PID/task, binds task-set/start-time/PID-namespace/mount-namespace identities,
collects each task's descriptor/cwd/root/executable and map_files references,
checks complete stable maps coverage, and projects aliases from all task views.
Missing, unreadable, replaced or changing coverage refuses the proof. Final
checks bind the task and mapping sets again. A non-leader FD cannot inherit the
collector's numeric-FD exemption.

These findings limit the earlier VM PASS: it tested the old implementation,
not comprehensive task/mapping closure. Strengthened scanner real Linux/root
qualification is NOTRUN. No VM, broker, cleanup or remote execution occurred
during integration review. Default admission remains non-executing.

Current-parent local compatibility checks PASS normally and optimized, including
new task/mapping/refusal and observer exemption controls. Initial unittest
collection failed because it forwarded discovery arguments into the parent's
source-id parser; the new Make target executes each script separately and keeps
the parent test's compiler/source-ID behavior unchanged.
Independent final parent review: **PASS for selective tooling integration**;
real Linux/root qualification of the strengthened scanner remains **NOTRUN**.
Raw local logs are in the sibling work directory, outside Git. Reproduce with
`make test-enomem-diagnostic-local` (Python 3 and native C compiler), then
`make docs-check`, canonical graph rebuild and `python3 tests/test_code_graph.py`.


Re-review caught a draft procfs-layout error: Linux exposes `map_files` only in
the thread-group directory. Corrected to bind every task's maps to the PID-level
maps/map_files view, refusing unequal maps or missing coverage. Fixtures now
omit task-level map_files, matching the kernel interface; private-task maps
mismatch and changes after an earlier task scan have refusal controls. This
correction has local tests only and does not change the Linux NOTRUN verdict.
Kernel source: https://raw.githubusercontent.com/torvalds/linux/master/fs/proc/base.c
(`tgid_base_stuff` versus `tid_base_stuff`).


Final parent review checked candidate `b3553caf347e70625821fbc50859caac8daf6854`.
The reviewer independently reproduced the two missing-reference findings on
`7b298ef70` and the procfs-layout refusal on `601ab5ba3`; corrected implementation
`ab25ce6e5` passed 108 unit tests in each normal/optimized Python mode, plus the
standalone native diagnostic controls and documentation checks. Later candidate
changes are README clarification and generated navigation only. All graph input
hashes match the final tree; final canonical graph tests PASS (13, 104.557s).
Graph coverage gaps remain: partial protocol parsing, symbol-less files and
3,488 unresolved calls; 4/26 paraphrases reach their owner within ten nodes.

The parent verified that `src`, `include`, `deps`, the five reused contracts,
and existing discriminator/source-identity tests are byte-identical to devel
`7c65080d0`. No product changes from the older private branch are imported.
Historical source/failure ancestry is preserved at
`archive/enomem-launcher-vm-20261127`, targeting
`7b298ef7091e57ae74405b0337f9999aac18f8cb`. Independent review logs remain under
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/launcher-review`.
The soak remains stopped. This integration neither activates the launcher nor
claims a fresh Linux/root pass or resolution of the original soak's ENOMEM cause.

Follow-up: [strengthened scanner root qualification](scanner-root-vm-20261127.md)
PASS on merged devel plus fixes at `ba8c1ce2b`. The NOTRUN statements above
record the integration-review state; the follow-up preserves all newly exposed
failures and the exact passing source. The soak remains stopped.
