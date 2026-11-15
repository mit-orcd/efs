# Stage A own-task attribution, Nov 13

**PASS: bounded collector capability and one discriminating mixed control. Root cause INCONCLUSIVE.** Investigation only; product base remains `8b619076a3915529a91e7e89ab91a55fadd51440`. No EFS binary/product change, tuning, broad trace or Stage B collector. This implements the Stage A portion of the [earlier attribution specification](throughput-decay-attribution-limit-20261113.md); its Stage B remains NOTRUN. No K/release gate is closed.

## Comparison and result

The [quiet nuc/fstor007 comparison](throughput-decay-nuc-comparison-20261113.md) retains two 150 s EFS runs per host. fstor007 remains about 359–377 application ops/s across all 30 s windows. nuc SATA declines from about 106 to 90; nuc home XFS/NVMe reproduces about 22 to 8. Those EFS rates differ in units and workload from the standalone WAL-control rates below. Hardware/build differences prevent interpreting this as a matched-device performance ranking.

The [independent mixed control](throughput-decay-causal-controls-20261113.md) reproduces the cliff without EFS. New traced WAL records/s, in five 30 s windows: **793.48, 419.52, 244.29, 241.66, 239.95**. Retained untraced baseline: **774.37, 432.41, 241.79, 240.86, 239.97**. Differences are +2.5%, −3.0%, +1.0%, +0.3%, −0.01%; the transition timing varies within the 40–60 s bin. The traced 20–30 s bin is 774.88 and 100–110 s is 241.69. This preserves the cliff and late level; a single pair of runs does not establish zero collector perturbation.

Complete owned WAL off-CPU intervals, pooled over six threads, in 20–23 s and 100–103 s captures:

| Schedule-out stack contains | Early count / mean ms | Late count / mean ms |
| --- | ---: | ---: |
| `blkdev_issue_flush` under `xfs_file_fsync` | 2,876 / 1.85 | 986 / 5.89 |
| `__flush_workqueue` under `xlog_cil_push_now` | 1,018 / 4.63 | 343 / 12.90 |
| `folio_wait_writeback` under `xfs_file_fsync` | 2,303 / 1.87 | 729 / 6.24 |
| `xlog_wait_on_iclog` under `xfs_log_force_seq` | 575 / 5.86 | 182 / 16.65 |

These are **off-CPU durations including scheduling delay**, not individual syscall or device-service latency. Boundary pairs are excluded (early 12 unmatched switch-ins/7 unclosed outs; late 12/10); no cross-window pairing. Multiple waits can occur per fdatasync. `xlog_wait_on_iclog` here does not contradict the earlier zero `no_iclog` counter: the stack identifies log-force completion waits, while that counter cannot exclude every log wait.

The late growth appears across file writeback, XFS CIL/log completion and explicit flush-completion waits. WAL futex off-CPU sums remain small (35.1/33.5 ms pooled), versus thousands of ms in each durability class. No owned-task `balance_dirty_pages` samples appeared; this does not exclude kernel-worker writeback, WBT or other tasks' dirty control. Shared journal and device completions remain outside the task attribution boundary. These observations do not uniquely separate an XFS interaction from queue/driver/device completion behavior; no firmware, hardware or particular XFS defect is established. Stage B authorization was not broadened.

## Scope, probe and environment

Quiet nuc, Nov 13 23:37–23:40 EST (Nov 14 04:37–04:40 UTC), i5-1135G7/31 GiB, kernel `6.12.0-211.67.1.el10_2`, Python 3.12.15. `/home` XFS/dm-2 on Samsung 970 EVO NVMe, firmware 2B2QEXE7; read-only metadata only. Six private buffered 1 KiB pwrite+fdatasync WAL writers, 1 MiB reservations, 64 MiB/file cap; three O_DIRECT aligned 69,632-byte create/delete workers, 32 live plus one in-flight file each, ≤200 files/s each; three syncfs workers ≤20/s each. Fresh owned regular files, no EFS. No raw-device access.

Probe source `ba12050d1`; workload/controller source `fb670de4f`; offline summarizer `9e95c514c`. The two-second sleep-only probe passed first: 2,955 usable kernel callchains, 2,942 complete owned switch pairs, zero lost events. The controller checks probe-source hashes before the performance job. No unchanged retry was performed.

Collector uses direct `perf_event_open` for exact verified TIDs, `cpu=-1`, no inheritance: task-bound software context-switch samples with kernel callchains and per-task switch records, plus task-bound `writeback:balance_dirty_pages`. It does not enable the raw scheduler tracepoint, whose payload could name another task. UID, PID, executable, source hash, command nonce, thread starttimes and the exact 13-thread set are verified before enable and repeatedly throughout. CPU-wide records, unknown event IDs/types, foreign TIDs and mismatched writeback payload ownership are rejected. No global/UID/device trace, user stack, BPF or policy change.

There are 13 bounded rings of 64 pages, about 3.3 MiB total including metadata; output cap 128 MiB/window. Captures lasted 3.00082/3.00038 s, produced 4,659,544/2,408,392 framed bytes and 49,148/25,547 records. All **26 FD loss counters per window were read after disable: zero lost**; no lost/throttle records. Full task-bound coverage does not imply cross-context completion coverage.

The single workload completed 150 s, zero worker errors/caps, 64,951 fragments (4,522,668,032 generated bytes), 8,573 barriers. The monitored wrapper spanned about 180.5 s; including two preflights and the 5 s quiet interval, about 186 s, below 300 s. Outer process-group timeout was 280 s plus 5 s kill grace. All-user process, mount, port, resource and filesystem snapshots ran every 5 s; no competing investigation was observed. Normal host services remained. PSI paths were unavailable; absence of PSI data is not zero pressure.

## Reproduction, checks and retention

Scripts are in `scripts/evidence/throughput-decay/`. On an authorized quiet nuc, copy the committed scripts to a fresh evidence directory; run `timeout -k 3s 30s python3 scripts/stage_a_probe.py --output probe`. Only a qualified probe with matching script hashes permits `python3 scripts/stage_a_run.py --probe probe/result.json --output run --owned-root /home/efs/UNIQUE-OWNED-ROOT`. Run it alongside `host_capture.py --count 37`, inside `setsid timeout -k 5s 280s`; inspect quiet all-user preflight before launching. Never reuse a gate owned by another task. The driver bounds the workload at 150 s, drains by 180 s, emits errors/caps, and removes its cooperative gate on clean completion. Do not repeat an unsupported or materially perturbed run unchanged.

Offline audit: `python3 scripts/evidence/throughput-decay/test_stage_a_scope.py` (six adversarial tests PASS), Python syntax checks PASS. Summarize each window using `stage_a_summarize.py CAPTURE --kallsyms KALLSYMS`; kernel symbols are read-only metadata, not foreign stack collection. Raw records remain immutable and are re-audited for task scope by the summarizer.

Raw originals, source hashes, per-FD reads, manifests, host logs and recordings: nuc `/data1/efs/evidence/throughput-decay-stage-a-20261113-2338/`. Local copy: `/Users/mike/Documents/Codex/2026-11-13/efs-throughput-decay/work/raw/nuc-stage-a/`; sealed transfer `nuc-stage-a-final.tar` SHA-256 `4a4117e19468d09cdcf62e97e578b92551c0a05e51044a0b53ac88c1bac54290`. `SHA256SUMS` covers retained remote files. Original early/late transfers and probe outputs are preserved separately. macOS tar metadata sidecars are inert, retained provenance; they were not executed.

After the monitored wrapper exited, verified no owned collector/workload tasks, cooperative gate or owned mounts remained. Listed generated files, then removed only `/home/efs/efs-throughput-decay-stage-a-20261113-2338`; `PRUNED.txt` records this. No build/store tree was created. Protected status index/K rows and product code remain unchanged. Further live tracing requires the separate ownership-safe cross-context capability described in the earlier specification; this result supports no product fix.
