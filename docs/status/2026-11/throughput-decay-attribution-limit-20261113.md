# Attribution limit and minimal next diagnostic (Nov 13)

## Status

Subsequent authorized work implemented and validated Stage A; see the [own-task probe and one bounded control result](throughput-decay-stage-a-20261113.md). The specification and retained-data analysis below describe the preceding checkpoint; Stage B remains NOTRUN.

**PASS: retained-counter analysis. Physical/kernel root cause remains INCONCLUSIVE.** No new host workload, setting change, trace or binary build was performed for this closure analysis. The committed [mixed-I/O reproduction](throughput-decay-causal-controls-20261113.md) remains the main result: ordinary owned-file I/O, without EFS, falls from about 774 to 240 durable WAL records/s after 40 s; WAL-only stays near 1,150/s. The prior quiet EFS runs reproduce 22→8 application ops/s on the same home XFS/NVMe. These units are distinct.

The current measurements establish a sufficient I/O mixture and growing durability waits. They do **not** identify a specific XFS defect, Linux writeback policy, NVMe firmware behavior or hardware condition. No product fix or tuning remedy is proposed. Repeating the same workload with the same aggregate counters cannot resolve that distinction.

## Additional retained-data result: global dirty-limit trigger unsupported

`summarize_vm.py` reads the retained 5 s `/proc/vmstat` snapshots, aligned to each workload's start. All quantities below are pages, not bytes:

| Existing run | Max observed `nr_dirty` | Max observed `nr_writeback` | Min recorded background dirty threshold | Max start dirty + net `nr_dirtied` delta |
| --- | ---: | ---: | ---: | ---: |
| WAL-only | 675 | 4 | 779,229 | 6,379 |
| Mixed, no EFS | 463 | 16 | 778,753 | 3,943 |
| EFS/XFS-counter reproduction | 522 | 43 | 769,275 | 8,191 |

Dirty-page volume is far below the recorded global thresholds, including around the 40–60 s cliff. The last column is an auxiliary accounting quantity (`start.nr_dirty + delta.nr_dirtied`), **not a peak upper bound**: kernel [redirty accounting](https://raw.githubusercontent.com/torvalds/linux/v6.12/mm/page-writeback.c) can adjust `NR_DIRTIED` downward. Counters are non-atomic and not a continuous trace or a per-device/cgroup limit. The data provide no support for explaining this cliff as the global page-cache dirty-volume threshold being reached.

This does not exclude age-triggered writeback, filesystem metadata writeback, per-backing-device/cgroup control, WBT or device behavior. Dirty-volume thresholds, dirty-data age eligibility and periodic writeback are separate controls in the [kernel VM documentation](https://docs.kernel.org/6.12/admin-guide/sysctl/vm.html). The captured 30 s dirty-expire setting is therefore a timing hypothesis, not proof; it was not changed.

## Why the remaining distinction is not identifiable here

The positive mixed control recorded zero `sleep_logspace` and zero `no_iclog` increments. Journal-space sleeps and in-core-log-buffer waits are not necessary for that independent reproduction. This does not exclude XFS log forcing or writeback interaction. EFS reclaim retirement remains a possible contributor to EFS's own I/O mixture: its idle-segment retirement can occur below the record-count threshold; it was not ruled out by the earlier file-count argument.

`fdatasync` and `syncfs` durations cover multiple layers. Block statistics are also aggregate request-lifetime measurements, not a split between pre-dispatch queueing and post-dispatch completion. In the mixed run, mean write-request size changes from about **40.4 to 55.7 sectors/request** between the early and late windows. Comparing unconditional mean latencies therefore also compares a changing request mix. The [kernel field definitions](https://docs.kernel.org/admin-guide/iostats.html) do not provide the missing per-request timestamps, flags, owner attribution or device-health history.

The retained capability probe is specific: an owned `true` task can collect `xfs:xfs_log_force` (probe rc 0). Kernel tracing is **not universally unavailable**. However, completion and shared-journal work can occur in flusher/interrupt contexts, outside the originating task. Device-wide tracing would risk collecting foreign/system-service activity and is outside the authorized scope. Unprivileged BPF is disabled (`2`), and SMART/admin device nodes are inaccessible to the investigation account. Neither successful own-task tracing nor an otherwise quiet host establishes ownership of every shared-filesystem journal or device-flush request.

Thus the present boundary is missing **ownership-safe cross-context request attribution and health/completion data**, not missing another throughput sample. No global tracing, raw-device write, remount, policy change, cache drop, restart, firmware change or foreign process action is justified by these results.

## Minimal next diagnostic — specification only, NOTRUN

The next operator-reviewed diagnostic should reuse the **150 s standalone mixed control**, rather than EFS or a new workload, on fresh owned regular files. Keep its six durable WAL writers, three bounded direct-I/O churn workers and three filesystem barriers unchanged. Preserve the 280+5 s whole-job bound, quiet all-user preflight/continuous interference capture and the existing gate/cleanup rules. No configuration tuning or raw-device writes.

**Stage A: smallest own-task diagnostic, specification only.** First validate supported per-task event formats and kernel callchains on a short-lived owned task. If ownership/output scope can be guaranteed, one 150 s mixed-control job may collect owned-task writeback/balance-dirty-pages pause events and bounded early/late off-CPU wait stacks/durations. These could distinguish an identified upper-stack wait without tracing the whole device. Record only the control's verified task/thread lineage; no global mode or foreign callchains. A successful prior XFS-event probe does not establish that every required stack/event works. This collector is not implemented or validated here; do not start the performance job if the guard cannot be met.

Check collector buffers/dropped events and compare the observed rate pattern with the retained untraced control. Material perturbation or incomplete coverage means inconclusive, not an unchanged repeat-until-green.

**Stage B: only if Stage A cannot distinguish the remaining path.** The missing cross-context request collector has the following reviewable requirements:

| Required observation | Required scope / decision |
| --- | --- |
| Request origin, operation, bytes and PREFLUSH/FUA flags | Record only requests demonstrably originating from the owned control's tasks/files; an entire device or UID is not an ownership proof. Use opaque request IDs; no data payloads. |
| Submission, block dispatch and completion timestamps | Correlate the same owned request across worker/interrupt contexts. Count attribution gaps; do not silently attach an unrelated completion. |
| Owned-task XFS log-force/writeback/WBT wait intervals | Explain pre-dispatch growth if present; do not trace all tasks to fill a gap. |
| Read-only SMART/health snapshots before and after | Operator-provided access; temperature/throttle/error changes are supporting evidence, not an assumed diagnosis. No admin feature writes. |

Compare early and late intervals within **matching request classes, size/flags and outstanding-request ranges**:

- Increasing submission-to-dispatch time with stable matched dispatch-to-completion time supports upper-stack queueing/writeback/throttling; named owned-task wait intervals would narrow which path.
- Increasing matched dispatch-to-completion time supports a lower dispatch/driver/device completion contribution. It still does not by itself prove NAND or firmware is the cause; driver/interrupt timing and health matter.
- Changed mix or incomplete ownership/coverage means **INCONCLUSIVE**. Shared journal/merged flush work must not be assigned to the test merely because it uses the same filesystem.

If the collector cannot demonstrate ownership without foreign tracing, **do not run it or broaden the filter**. The dependency is an operator-provided appropriately isolated environment or separately reviewed tracing authorization/capability. The present authorization does not permit remounting/tuning the shared filesystem or capturing foreign events. This specification is not an assertion that such a collector is implemented or approved; it is the smallest measurement needed to distinguish the remaining hypotheses.

## Reproducibility and handoff

Branch `investigate/throughput-decay-20261113`; product base remains `8b619076a3915529a91e7e89ab91a55fadd51440`. This analysis reuses WAL-only and EFS/XFS captures built/run from `3429a74867fb6c428242eb45a6e81729dbcf7abd`, and mixed control `4088ae3b0713485fa1d9580d9442e31f52c98bba`. Binary/driver/capture identities and zero-error, sub-300 s, cleanup evidence remain in the linked causal report and its sealed raw bundles. No earlier outcome was replaced or waived.

Reproduce the new table with `python3 scripts/evidence/throughput-decay/summarize_vm.py MEASURE.jsonl HOST.jsonl`. Syntax/help checks and execution on all three actual retained datasets passed. New summary JSON and hashes remain outside Git under `/Users/mike/Documents/Codex/2026-11-13/efs-throughput-decay/work/raw/attribution-limit-summaries/`. No host payload or build tree was recreated; previously verified pruning remains intact. Product regression/readback gates remain NOTRUN, and K rows plus `docs/status/README.md` are unchanged by explicit instruction.

The investigation is ready for tech lead review at this attribution boundary. Treat the independent reproducer and durability-path finding as measured; treat the individual filesystem/writeback/device origin as unresolved pending the scoped diagnostic above.
