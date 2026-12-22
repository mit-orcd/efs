# K357 · Metadata-device placement for empty create plus fsync

[Row K357](../k/K357.md) · [D167 metadata investigation](../alpha-1.4-metadata-replication.md) · [A14-LOCK baseline](a14-lock-physical-empty-create-baseline.md) · Dec 21, 2026 · tracker #686

On the three physical ORCD members, moving the metadata subtree to its own NVMe improved the 64-worker RDMA create rate by a median paired 2.6% (range +2.4% to +4.6%). The other worker/transport cells changed sign across pairs. Overall the tested placement change had a small effect in this workload. It does not establish which part of metadata commit dominated.

| Transport | Workers | Stock creates/s, median [range] | Alternate creates/s, median [range] | Alternate vs. stock paired deltas, in order |
|---|---:|---:|---:|---:|
| TCP | 8 | 1,605.6 [1,553.1–1,676.5] | 1,576.0 [1,543.4–1,697.0] | −3.9%, +9.3%, −6.0% |
| TCP | 64 | 2,348.7 [2,269.1–2,355.6] | 2,304.4 [2,274.6–2,344.8] | −3.2%, +1.6%, −0.5% |
| RDMA | 8 | 1,794.4 [1,728.1–1,845.7] | 1,779.5 [1,771.0–1,890.5] | +5.4%, +2.5%, −3.6% |
| RDMA | 64 | 2,416.6 [2,401.7–2,425.5] | 2,489.2 [2,459.6–2,528.4] | +4.6%, +2.4%, +2.6% |

TCP pair 2, the only alternate-first pair, was the only TCP pair with positive deltas at both loads. This suggests possible order sensitivity. RDMA was a separate phase. Commit indexes advanced about 8.1 entries per completed create sequence, using unadjusted leader counter deltas. A file fsync p50 near 0.02 ms describes an empty file with no payload writes to flush after create. This latency does not show whether fsync performed any metadata or protocol work, and cannot time durable create commit.

## Method

All four hosts used the exact A14-LOCK build, devel `65d80c3478ad853f107952f3781f1f61587225cd`. fstor007 mounted through fcstor011. Members fcstor011/012/013 hosted fixed leaders on fcstor011 (group 0) and fcstor012 (group 2). Stock uses the first data root: XFS `/data1/13` on fcstor011 and `/data1/14` on fcstor012/013, all nvme13n1. Alternate keeps all data roots fixed and uses `--meta-storage` on a fresh child on `/data1/11`, a distinct same-model XFS NVMe on each member (nvme6n1, nvme12n1, nvme4n1 respectively). The option moves KV, Raft log and snapshots together. No fragment payload was written by this workload.

For each transport, run paired stock/alternate, alternate/stock, stock/alternate arms using fresh stores and one mount. Each observer-off arm times 1,024 exclusive empty-file open/create, fsync and close sequences over 64 precreated parents, first at 8 workers and then at 64. Verify name count and zero sizes, and confirm stable authoritative leader/term snapshots. Twelve arms and 24 rate cells passed. An early bootstrap readiness failure stopped before timing and was excluded.

## Profiling and limits

A separate exclusive profiling phase used the same shape with 8,192 creates per worker setting. Server `strace -f -T -ttt -yy` captured successful fdatasyncs on the exact active `mdraft/log/raft.log` descriptor. There were 1,567,232 eligible samples across 72 member windows. Across the eight transport/load/placement cells, medians of member-window p50s were 0.227–0.229 ms and of p99s were 0.454–0.478 ms. Instrumentation alters workload timing. Use the observer-off table for rates.

One-second sysstat JSON supplies queue depth and utilization over whole intervals inside guarded workload windows. Complete device pair counts across all three members were TCP 8: 3/3, TCP 64: 2/3, RDMA 8: 3/3 and RDMA 64: 1/3. Twelve partial member windows are descriptive only and contribute no paired device aggregate. Their individually eligible log sync times remain in the log summary.

Durable commit p50/p99 and the log fraction of commit time are unknown. The proposal-to-first-durable-quorum join for the same group, term and index is still owed by M5. The placement comparison and marginal log syscall percentiles cannot isolate the device, network or deciding voter on that critical path. No dedicated AppendEntries connection or mixed fragment-I/O workload was tested. Normal teardown completed and all four hosts were released. See tracker #686 replies 4018–4020 and the sol-space report `k357-device-share-results.md` for screens, logs, coverage and reproduction.
