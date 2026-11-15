# Quiet nuc comparison: decline reproduced on home NVMe (Nov 13)

**Causal follow-up:** a standalone mixed file-I/O control now reproduces the cliff without EFS; journal-space sleeps and in-core log-buffer waits were not necessary in that control. See [independent controls and remaining instrumentation boundary](throughput-decay-causal-controls-20261113.md).

## Finding for tech lead review

**REPRODUCED, scoped to nuc's home NVMe filesystem:** an untraced fresh-store run falls from 22.5 to 7.7 acknowledged rewrite+fsync operations/s within 90 s despite no competing investigation. A separate fresh-store attribution run shows the same pattern. The decline is not solely an artifact of the historically busy nuc. It does not occur to the same degree on nuc's separate SATA filesystem or on [fstor007](throughput-decay-investigation-20261113.md).

**Attribution established:** much of the extra wait is in the metadata durability path: Raft-log and KV-WAL `fdatasync`, filesystem barriers, and the leader's local persistence/quorum-to-apply waits become slower. **Underlying cause INCONCLUSIVE:** why this particular filesystem/device's durability request completion time rises (device behavior, XFS journaling/writeback, or interaction with this workload/history). No product defect mechanism, fix, K-row closure, merge or push is claimed. No product code or durability/timeout configuration changed. This is the K133 throughput side finding, not a K133 space-fix qualification.

## Comparable workload and results

Every EFS run: 3 fresh members, 1 GiB quota/member, TCP loopback, two FUSE mounts, four writers on four own files (two per mount). Each repeatedly allocates its writer-specific 1 MiB payload, `pwrite`s 8×128 KiB chunks at offset zero, then `fsync`s. Buffered FUSE writes, normal direct fragment I/O, default GC/packing, no fault hook enabled. Product source is the same pinned `8b619076a3915529a91e7e89ab91a55fadd51440` for both hosts. These are actual elapsed-window rates, not fixed-denominator estimates.

| Host / store filesystem | 0–30 s | 30–60 s | 60–90 s | 90–120 s | 120–150 s | Last/first |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| fstor007 XFS, fresh run 1 | 372.2 | 363.8 | 365.1 | 364.0 | 368.3 | 0.990 |
| fstor007 XFS, fresh run 2 | 376.8 | 358.9 | 367.8 | 362.3 | 364.4 | 0.967 |
| nuc `/data1` XFS/SATA, fresh run 1 | 106.45 | 95.50 | 93.96 | 93.10 | 90.05 | 0.846 |
| nuc `/data1` XFS/SATA, fresh run 2 | 106.45 | 95.30 | 90.86 | 93.33 | 89.52 | 0.841 |
| nuc `/home` XFS/NVMe, **untraced** | **22.50** | **13.20** | **7.67** | **7.73** | **7.74** | **0.344** |
| nuc `/home` XFS/NVMe, **separate profiling/tracing** | 20.76 | 14.23 | 7.83 | 7.80 | 7.70 | 0.371 |

All four nuc runs: **PASS workload completion**, zero operation errors, all writers progressed, driver and wrapper rc 0, independent post-run process/mount checks passed. The wrappers (including 220 s host monitoring and cleanup) took **221, 220, 220 and 220 s**, respectively; each was externally bounded with `setsid timeout -k 5s 280s`, hence a 285 s maximum. Required binary build also had a 280+5 s bound and passed. No repeat-until-green: two planned SATA measurements, a storage-placement control prompted by finding the original report used `/home`, then a separate attribution after that control reproduced the decline.

Instrumentation is not free: the profiled first 30 s is about 7.7% lower than the untraced NVMe run, while the late plateau is similar. This difference combines instrumentation overhead and run variation; it is not an isolated overhead estimate. Three-second syscall samples at workload t≈20–23 and 100–103 affect only the attribution run. The untraced run independently establishes the decline.

## Quietness, environment and storage distinction

Before building: all-user tasks, mounts, listening ports, memory and filesystem inspection showed no EFS cluster or other investigation. A separate post-build 13-sample, approximately 60 s capture showed no competing workload; minimum global idle exceeded 99%. During every run, 45 all-user task/mount/port/resource samples at approximately 5 s cadence found only this fixture/monitor, our brief progress reads and ordinary host services. Neither low CPU alone nor an absent lock was treated as quietness proof. Raw CPU, disk, VM and memory counters remain; PSI and readable NVMe temperature sensors were unavailable. Thermal/device-health explanations are not excluded.

Nuc: Intel i5-1135G7, 4 cores/8 logical CPUs, about 31 GiB RAM; kernel `6.12.0-211.67.1.el10_2.x86_64`, gcc 14.3.1, Python/runtime details in retained files, libfuse 3.16.2. `/data1` is XFS on `/dev/sda`, model `MK0800GEYKE`, with `logbsize=256k`. `/home` is XFS on `/dev/mapper/rl-home` backed by Samsung SSD 970 EVO 1TB (`nvme0n1`), with `logbsize=32k`. The earlier K133 report named this home filesystem; the initial nuc SATA runs were therefore insufficient to test that configuration. The NVMe fixture uses the same filesystem as the original, under a new directory belonging to the `efs` account. No existing store was reused.

Peak interval iowait / device busy: SATA 49.38% / 99.66% and 46.98% / 99.68%; NVMe untraced 43.99% / 88.48%, attribution 44.80% / 88.26%. Minimum whole-host idle in the NVMe runs was 47.30% / 46.72%. These include the owned workload and do not indicate foreign interference. Device busy counters do not measure saturation capacity on a parallel device. Fstor007 differs in CPU, storage and compiler (gcc 11.5), so its absolute rate is not a single-variable comparison. The within-nuc placement control uses the same binaries/compiler and workload but changes filesystem/device together; it cannot separate those two effects.

## Observed wait mechanism versus unresolved origin

Completed syscalls across **only the three owned daemons**, sampled under `strace`:

| Call / target | Early n / mean / p95 (ms) | Late n / mean / p95 (ms) |
| --- | --- | --- |
| `fdatasync`, `mdraft/log/raft.log` | 1,766 / 4.44 / 10.97 | 718 / 11.55 / 26.00 |
| `fdatasync`, `mdraft/kv/wal` | 728 / 6.16 / 13.50 | 302 / 15.19 / 32.58 |
| `syncfs`, filesystem barrier | 153 / 9.08 / 22.85 | 24 / 28.57 / 47.83 |

Four early and three late calls cut at detach are excluded; there are zero unmatched resumed calls. Times overlap across threads and cannot be added as end-to-end latency. Tracer SIGINT rc -2 is the intentional detach; the controller exited 0 and never signalled a daemon. The exact executable, store arguments and UID were revalidated before each attachment. Pwrite/pread, sync calls were selected; not every data-write syscall was traced, so these samples are not a complete I/O accounting.

Retained `/proc/diskstats` narrows this below the EFS waiters as well. In the separate attribution run, device-wide `nvme0n1` flush-request time/count rises **1.90→5.34 ms/request** (10,120 early requests versus 11,207 late requests); write-request time/count rises **1.88→4.64 ms/request**. Actual sample boundaries are workload t=6.14–16.14 and 111.14–141.14 s, neither overlapping a syscall trace. Write sectors/second decrease rather than increase. These are block-layer request means, which can include queue/driver delay, not pure NAND service time or application fsync latency. Fields 16/17 count completed device flush requests and their time; see the [kernel counter definitions](https://docs.kernel.org/admin-guide/iostats.html). This corroborates an I/O-stack latency change without establishing its hardware/filesystem origin. `summarize_block.py` reproduces these deltas from retained captures.

Existing leader phase histograms corroborate this without inferring all delay from a single syscall sample. For the first 10,000 proposals versus the next 10,000, mean local `persist` rises **6.72→14.28 ms** and quorum-to-apply **22.74→47.42 ms**. In contrast, apply time is **0.052→0.124 ms**, initial host mutex acquisition **0.0097→0.0122 ms**, append/submit **0.0187→0.0424 ms**. Counters are differenced by count/sum; histogram quantiles are bucket bounds, not exact quantiles. These phases overlap and are not additive. Source `src/server/write_prof.h:6-14,83-84` defines those limits.

Graph navigation (`server/store`, `server/reclaim`, `kv/kv_lsm`, `kv/wal`, `raft/raft_log`) preceded source verification. Verified call sites on the pinned product source:

- `src/server/raft_host.c:5586-5589`: the leader's measured persistence phase surrounds `efs_raft_disk_sync_release_wait`.
- `src/raft/raft_log.c:184-214`, especially **199**: the shared Raft-log durable frontier is advanced only after `fdatasync(d->fd)` succeeds.
- `src/kv/kv_wal.c:220-248`, especially **240**: KV-WAL sync waits for `fdatasync(w->fd)` before advancing its synced frontier.
- `src/server/store.c:1754-1785`, especially **1771**: the PUT durability barrier runs `syncfs` and records its duration.

Retained-trace/source counterexamples further narrow the remaining hypotheses. Both NVMe runs end with no `.sst` files, and all three members report `l0=0`, `l1=0`, with only about 3.1 MiB of memtable state; there is no observed LSM compaction in these reproductions. Default telemetry is not absent: untraced n3 logs contain 15,012 `apply-sleep` records and 15,982 repeated overflow-status lines, with final cumulative overflow **52**, sink errors **0**. `raft_host.c:5230-5235` emits the sleep diagnostic after a wait over 20 ms; `common/telemetry.c:142-148` repeats a nonzero cumulative overflow status on subsequent rendered items. This is not evidence of 15,982 lost events. Some events are lost, and logging shares the home filesystem, so telemetry/flush feedback remains an untested contributor. A separate log-placement or independent raw-flush control would be a new experiment, not an already-proven cure. No logger setting was changed.

**Inference supported by these measurements:** storage durability wait, rather than CPU apply work or a newly expensive host mutex, accounts for a substantial part of the decline. **Not proven:** which device/filesystem mechanism makes it worse over time, which metadata or fragment I/O triggers that behavior, or whether changing any particular product mechanism would safely cure it. No packing is observed (logged segment counts remain zero). N1's post-shutdown NVMe `data` is about 4.3 MB and `mdraft` 39.0 MB, versus the faster SATA runs' `mdraft` 124.5–128.7 MB and fstor007's 419–425 MB. Total retained-history size alone is therefore not a sufficient cross-filesystem explanation; per-filesystem history costs and GC/writeback interaction remain possible. In-window storage-class accounting and device health are **NOTRUN**. Independent file-I/O controls were completed in the linked causal follow-up.

## Source, binary and method identity

Branch: `investigate/throughput-decay-20261113`, isolated checkout `/Users/mike/Documents/Codex/2026-11-13/efs-throughput-decay/work/efs`. Nuc product binaries compiled from archive commit `f30f196f2d5056b470cba1bc0e880677362824ad`; its product source is identical to base `8b619076a3915529a91e7e89ab91a55fadd51440`. Attribution diagnostics are commit `c6b0c4aba8ad2f859f4fe3215c57c2325e5dcf19`: one workload-start timestamp event, block-device-selectable summary and owned-daemon trace controller. Existing binaries were retained unchanged; the exact diagnostic-only diff is saved. No product instrumentation diff exists.

SHA256: fault daemon `943e6de8fc7ca625e560b184759e4bc3a80d995b30e0f5d8c97e33eacf9e12c5`; FUSE `3f362e71e44076aa941208a81727709134d83fd277fd1cf8cbcf6f80687e6a78`; management `0fa48b5bb79019a21ff8162b8378069f76f84a784ac9eddfabc3f4d8721d84a9`; system libfuse `c720bf2ba83bb9349845d4dcaeaabcc3e740930ee2f7387f0e38cdebd786d81c`. Build: `timeout -k 5s 280s make -j2 efsd efs-fuse efs-mgmt tests/faults/efsd`, default `-O3 -march=native`. Initial `maik` evidence-directory creation failed without changing permissions; the existing `efs` account owns `/data1/efs/evidence` and was used for all builds/runs. Those failed setup outputs are preserved.

Exact wrappers are retained under `provenance/nuc-run{1,2}.sh`, `nuc-nvme1.sh`, `nuc-nvme-profile.sh`. Recreate source with `git archive f30f196f2d5056b470cba1bc0e880677362824ad`; build as above, then use absent owned fixture roots and confirmed quiet window. Baseline command is `python3 scripts/evidence/throughput-decay/measure.py --source-commit f30f196f2d5056b470cba1bc0e880677362824ad --owned-root NEW_ROOT --quiet-window CONFIRMED_REFERENCE --seconds 150`. Wrap the complete job in the 280+5 s bound, run the committed host capture continuously, verify cleanup independently. Attribution adds `--profile` and the committed `trace_windows.py` controller only after an untraced reproduction; preserve the driver version/diff separately from binary source. Do not reuse these historical fixture paths.

Summaries reproduce with `summarize.py MEASURE --host HOST --disk sda` (SATA) or `--disk nvme0n1`; `summarize_trace.py TRACE` recreates syscall tables. Syntax/help checks and analysis on the actual captures passed. Product regression suites and a data-integrity/readback gate are **NOTRUN**; workload completion is not an integrity qualification.

## Retention, cleanup and remaining decisions

Nuc evidence: `/data1/efs/evidence/throughput-decay-20261113-2240/`. Local raw copies outside Git: `/Users/mike/Documents/Codex/2026-11-13/efs-throughput-decay/work/raw/`. Retained logs include all-user captures, unsuccessful setup attempts, build log, binary hashes, original raw failures/captures, exact wrappers, diagnostic diff, phase logs, syscall traces and manifests. This reproduction uses committed scripts and does not require a private historical capture.

Capture archive SHA256: SATA 1 `7a1f9dd9757b4b262663fce4248a4c1cfd0cec6b2dd053016f5996e29730b8c8`; SATA 2 `631e4d7ed2e99d61511fae0fcee271ae2fe7d0030479e8d26d8c244a4190a358`; untraced NVMe `34434be55fdaec41303370ed8ec711afec630d42222a91c5503555e17443d1ea`; attribution `5e136de4a558e87597e4497438a525d1f01205deb4591eaa2da3fc6d3a61d72a`. Source archive `2286ede06e09f057b00cb7bf57790a26e07893050de252be5ec67fab2ff75fb3`. Additional hashes are in `provenance/provenance.json` and `SHA256SUMS`. Final pruned local evidence archive SHA256: `21742c90bff5dcf8c2a2571800cbea2dafbb0eb8446670cfb6f832b5976b232a`. After pruning, remote `SHA256SUMS` SHA256 is `c7872f73bd22052791c63318adaaf9f019b977ad2cae653f094dcfee3949a977`; every retained listed file passed `sha256sum -c`.

The driver acquired/released only `/tmp/efs-nuc-throughput-decay-gate.lock`. Post-run all-user process/mount/port captures, then a further `/proc` process/mount and gate-absence check, passed before pruning. Home-fixture log copies were verified byte-identical. `PRUNED.txt` records removal of only the owned stopped SATA stores, home NVMe fixtures and private source/build tree. Raw logs/traces and hashes remain; no foreign cluster, process, mount, store, dependency or shared checkout was changed.

Tech lead review options: accept the real, filesystem-dependent symptom and durability-path attribution; then review the independent mixed-file controls and choose ownership-safe block/XFS/device-health attribution to distinguish the remaining origin. A quiet repeat of the original older source could distinguish historical code changes if needed. Do not weaken durability, change timeouts or build a product fix from these measurements alone. K rows and `docs/status/README.md` remain unchanged by explicit instruction.
