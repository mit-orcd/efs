# A14-LOCK — physical empty-create baseline

Dec 21, 2026 · tested EFS devel `65d80c3478ad853f107952f3781f1f61587225cd` · build `v1.0.0-alpha-59-g65d80c347` · [Alpha 1.4 investigation](../alpha-1.4-metadata-replication.md)

**PASS for this baseline.** All 144 mounted repetitions and 72 standalone rate controls completed. Over 1 to 64 workers, one-parent mounted throughput changed little relative to the worker count. No-fsync medians at those endpoints were 332–365 creates/s on TCP and 372–413 on RDMA, depending on placement. The one-parent cells recorded 8.00 idle-corrected committed log entries per create. At 64 workers without fsync, 64 parents gave 5.78–6.87× the one-parent rate. The results show that same-parent creates largely serialize under this workload. They do not identify which lock or wait causes it.

| Transport | Leaders | 1 parent, creates/s | 64 parents, creates/s | Rate ratio | Create p99, 1 → 64 parents |
|---|---|---:|---:|---:|---:|
| TCP | Split | 354 [353–359] | 2,165 [2,074–2,228] | 6.11× | 193.56 → 90.93 ms |
| TCP | Colocated | 365 [363–366] | 2,509 [2,496–2,519] | 6.87× | 182.05 → 81.34 ms |
| RDMA | Split | 398 [396–402] | 2,298 [2,226–2,487] | 5.78× | 167.01 → 84.66 ms |
| RDMA | Colocated | 413 [380–416] | 2,717 [2,579–2,812] | 6.58× | 159.53 → 76.43 ms |

The table uses 64 workers, no fsync, and medians with the min–max throughput across three repetitions. Latencies are medians of the three per-run p99s.

## Method and limits

- One FUSE mount on physical ORCD host fstor007, with members fcstor011, fcstor012 and fcstor013 on XFS slots `/data1/13`, `/data1/14`, `/data1/14`. Group 0 led on fcstor011. Group 2 led on fcstor012 in split placement and on fcstor011 in colocated placement. The mount seed was fcstor011. TCP used `10.1.223.65–67:28468`. RDMA used `172.16.223.65–67:28468`, `mlx5_2` on the members and `mlx5_0` on the client; the client log confirmed RDMA upgrade.
- Cross TCP/RDMA, split/colocated placement, 1/64 precreated parents, 1/8/64 workers, and with/without file fsync. Each mounted repetition creates 1,024 unique empty files. Worker `w` takes strided indices and assigns each file to its index modulo parent count. Time exclusive open/create, optional `fsync(fd)`, and close using the client monotonic clock. Verify exactly 1,024 files of zero length after timing. Alternate parent-count and sync order across three repetitions. Transport and placement order were fixed. Namespace occupancy and the pause before TCP colocated testing limit between-arm attribution.
- Read `efs-mgmt raft-status` on all members before idle, before load and after load. Accept mounted rows with stable expected leaders and terms across these samples. Take one authoritative leader index delta per group, subtract the idle committed-entry rate scaled to live duration, and divide by successful creates. These are Raft entries and can include batched operations. Status polling adds boundary uncertainty. Complete paired-window RPC counts were unavailable.
- For the rate-only control, use `efs-bench SEED --meta --dirs D --files 1024 --workers W --id ID --phases mkdir,create --keep`. Omit `--size`. Plain standalone creates omit the mounted pending-open semantics. Empty-file fsync and per-call percentiles are unsupported in this control. Group placement was set at each matrix start; standalone repetitions lack their own per-cell leader snapshots.

## Follow-ups

1. Account for the eight committed entries per create. Count by entry type on each group leader, match the entries to creates, and report idle or housekeeping entries and batches separately.
2. Identify what serializes one directory using [tool M5](../alpha-1.4-metadata-replication.md#measure-first-the-five-layers), the joined call and Raft trace. Compare one and many parents with matching placement. Separate parent wait/hold, proposal, durable quorum, apply and reply before attributing serialization to a lock.

The full report, four checked result archives and binary SHA-256 values are recorded in [tracker #685, reply #3873](http://127.0.0.1:8765/ui/board/685). Run `a14-lock-sol-roadmap-01a296fd` logs and exit codes remain under `/tmp/efs/logs/65d80c3478ad-sol-roadmap/a14-lock-sol-roadmap-01a296fd/` on the four hosts. Both mounts unmounted normally; all private member stops and final checks passed. Run directories and evidence were retained. No raw data is included here.

## Scripts (tracker 675)

Astra's scripts behind this page, committed as they were used; paths and run names inside belong to those runs. Not run again when they were committed.

- [`scripts/evidence/a14-create/a14-collect.sh`](../../../scripts/evidence/a14-create/a14-collect.sh)
- [`scripts/evidence/a14-create/a14-create-cell.py`](../../../scripts/evidence/a14-create/a14-create-cell.py)
- [`scripts/evidence/a14-create/a14-placement.sh`](../../../scripts/evidence/a14-create/a14-placement.sh)
- [`scripts/evidence/a14-create/a14-remote.sh`](../../../scripts/evidence/a14-create/a14-remote.sh)
- [`scripts/evidence/a14-create/a14-report-runtime.py`](../../../scripts/evidence/a14-create/a14-report-runtime.py)
- [`scripts/evidence/a14-create/a14-screen-job.sh`](../../../scripts/evidence/a14-create/a14-screen-job.sh)
