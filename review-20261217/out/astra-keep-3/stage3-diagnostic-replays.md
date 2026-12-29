# Independent recovery, read and profile checks

Historical measurements, reviewed December 28, 2026. No reruns or new release verdicts.
Figures describe only the stated builds. Missing counters are unknown. All source
folders below are relative to `2026-11-25/efs-stage3-review-20261125/outputs/`
in the Codex workspace. The retained archive directory is
`2026-12-18/read-the-efs-tracker-check-for/part3/stage3/` in that workspace.
Its `archives.tsv` lists SHA-256 digests. Each full archive preserves the original
folder under `outputs/`. Restore to private scratch when needed. The historical
drivers contain site paths. For a repeat, use fresh approved local stores and mounts,
check binary hashes and leader placement, and collect receipts before stopping
only the private processes. No historical store or live service is a test fixture.

## Recovery on the NUC

Use a Linux NUC with a private local XFS directory. The comparison in
`recovery-verify-review/audit` used the harness from
`f5c298312868e0f522bc1a4d7582daa20778e782`. Replace only
`src/server/store.c` with the file from
`2967a3e313646530892e8129efdf42c796b2d3e6` for the candidate.
No mount is required. Build both versions with identical options using
`reproduction.md` and `bench-run.sh` from `test-controls.tar.zst`.
Use 16 proofs each as controls followed by the four 160-proof arms in
the order below. Each phase in the main comparison verified 671,088,640
payload bytes and counted 160 successful pread calls for 671,744,000 bytes.
The peak resident sets describe these processes only. These are 4 MiB
payloads. Do not use this benchmark to assess the later width-restricted
64 KiB optimization.

| Arm | Phase 0 seconds | Phase 1 seconds | Peak KiB |
|---|---:|---:|---:|
| Candidate | 1.958298 | 1.836630 | 6,760 |
| Stock | 2.132644 | 2.141373 | 10,852 |
| Stock | 1.939873 | 2.040239 | 10,884 |
| Candidate | 1.866467 | 1.836103 | 6,940 |

## Separate December 7 RDMA checks

The earlier `dd-rdma1981-profile-20261207` control used the
`e5f7b961884d3bad983952158872803b93fae109` client and hardware RDMA
on port 1981. On fstor007 use a new file on the private mount, 1,024
1 MiB records from /dev/urandom and retain the dd syscall trace. The measured
1 GiB took 3.90499 s. Input reads occupied 2.490489 s and destination writes
1.346829 s. This includes random input generation. It is not a storage limit.

The `k263-stock-deep-20261207` stock-client startup receipt names
`8e46b1c54a2c2e32ad8240ccc548c70d95e7f9da`, private p3e build. Follow
`run.sh` with four members on fcstor007–010, a separate fstor007 client,
mlx5_2 and port 1981. Use a fresh reader and
`dd if=MOUNT/006.dat of=/dev/null bs=1M count=10240 iflag=fullblock`
with a 100-second limit. Record leader and disk counter deltas around each
read. Each row measures a 10 GiB file. The instrumented passes have observer
costs. The two plain times bracket them.

| Client | Tracing | Elapsed seconds |
|---|---|---:|
| Stock | Off | 9.55521 |
| Stock | strace | 10.1702 |
| Private observer | strace | 9.97993 |
| Stock | Off | 9.65443 |

## K290 recorded gaps

`k290-shared-stall-20261210` rejoined the 1,024 stock calls on
`2e855776f` from the Wave 372 fallback described in
[the rename controls](stage3-rename-controls.md). Match consecutive completion
gaps to the exact serving callback and RPC boundaries. The 54.221 ms gap
included 53.433 ms from RENAME_AT send to receive. A 53.017 ms gap included
47.127 ms on a source-parent GETATTR plus a later 5.168 ms rename RPC.
Both returned success on the first attempt. Neither interval established
an internal Raft cause.

## Windows workload samples

`windows-workload-profiles-20261130/independent-review.md` checked the
WSL2 Linux guest captures on a Windows fixture. Match endpoint symbols
before using the sampled stack. The sampler digest was
`2ba5d6f2a304b77f5697420c4b6aacdb795384f709c30ea3224478f192350a22`.
The independent report alone does not pin the EFS image or physical
machine. Keep the original manifests. The samples are sparse and do not
measure request latency.

| Endpoint | Measured seconds | Samples | Kernel | User |
|---|---:|---:|---:|---:|
| Node 0, all events | 60.000390 | 436 | 358 | 78 |
| Normal group 0 FUSE client | 180.000164 | 38 | 26 | 12 |
