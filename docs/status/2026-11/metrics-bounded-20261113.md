# Bounded metrics overhead comparison — November 13, 2026

User-requested W113 follow-up: finish four-mode sustained-write measurements,
fix repeatable overhead, retain compact results only, remove raw fixtures and
VM images, and do not push. This supersedes blanket raw retention. Prior
interrupted campaigns are not treated as complete or pooled with this run.

## Identity and method

Runtime implementation `e2c914ea2`, repository base `3eff94952`, with benchmark/
report/cleanup changes only. Fresh Linux normal build, build identity
`3eff94952-metrics-bounded`, branch `devel-metrics`. Initial source package missed
vendored `deps/blake3` and build failed before testing; corrected source package
includes the dependency. Build and metrics/report/pruning controls then PASS.
No runtime source changes or release gate changes.

Binary SHA256: efsd `03de23ddff78e9528442c5872f75f88e3bf02cc1fde657c9293ae23de1e9c633`;
efs-fuse `f863918f136c5b17fb8273ed7e3713d92734400976cea4cef40722c0dbb3fd5a`;
efs-mgmt `67bba9c412d5a5cecbc2313168923e7dc05be7ac433eff94508b395b9c6e74d4`.
Driver SHA256 `81626e10e2ab142baf431661ec3ae8362abfa4c8f2862df531e1f389d570541e`.

Disposable Fedora ARM64 VM, four CPUs/6 GiB RAM, local XFS virtio storage;
three normal TCP/O_DIRECT EFS members, 2 GiB quotas, two independent FUSE mounts,
four workload threads. Both metadata leaders fixed on member 1 and checked
before/after every timed phase. EFS_IO_STATS=counters fixed; phase mode rotates
off/counters/sampled/full with one-second reporter active for enabled modes.
Eight blocks repeat balanced Williams mode order twice. No profiler/cache drop.

Reproduce with built normal binaries on dedicated Linux/FUSE:

```
python3 tests/live/metrics_e2e.py --output NEW_CAMPAIGN --profile write --write-passes 64 --blocks 8 --leader 1 --compact
python3 scripts/metrics_e2e_report.py NEW_CAMPAIGN --output NEW_REPORT.json
```

Each arm precreates four 16 MiB files. Each worker overwrites its own file for
64 passes, fsyncing each pass: 4 GiB total application writes, 256 fsync calls.
Pass patterns are precomputed outside timing. Final 64 MiB exact verification
through the independent client is outside write timing. This is sustained
overwrite/fsync, not short file creation, and does not cover uncached reads.
Elapsed time includes EFS/FUSE work; process CPU sums owned daemons, mounts and
application, not all host CPU. Mixed write/fsync latency samples are not a
single-operation SLO. No timing samples or arms are excluded.

Investigation trigger stays >5% median paired elapsed or CPU increase;
exploratory bootstrap intervals and every block ratio are reported. This single
shared-Mac-host VM cannot establish a universal production overhead bound.

## Storage bound and lifecycle

Fresh data disk hard-capped at 16 GiB; OS overlay capped by its 20 GB backing
image. The cached base is read-only and is not a new retained test artifact.
Host free space >100 GiB checked before VM creation and campaign start; initial
guest available bytes 16,681,766,912. No disk enlargement is allowed/needed.
One raw arm at a time: `--compact` verifies process closure/no mounts, preserves
`result.json`, records its SHA256 in `pruned.json`, and removes its raw stores,
logs, snapshots and latency samples before the next arm. Before every arm,
guest headroom >=8 GiB is required. Cleanup refuses live EFS processes, mounted
or already-pruned arms. Failed/unclean arms stop the campaign; no silent retry.

Original temporary host root `metrics-bounded-vm-20261113` under the Codex
workspace; guest `/data/metrics`. Campaign launched once; all 32 arms completed PASS. The compact report verifies
all result/cleanup hashes, expected work, stable topology and full telemetry
coverage. No EFS process or FUSE mount remained after completion.
After verified compact export, shut down the owned VM and delete its data/OS/EFI
images, build/source copies, raw logs and keys. Keep concise results, source/
binary identities, reproduction instructions and cleanup receipts only.

## Results and disposition

Off median elapsed: 22.863 s (22.235–45.061 across blocks); process CPU 50.032 s.
Paired median changes versus off (negative estimates are variation, not gains):

| Mode | Elapsed change | Exploratory 95% interval | CPU change | Exploratory 95% interval |
|---|---:|---:|---:|---:|
| Off | reference | — | reference | — |
| Counters | -1.52% | -3.63% to +0.25% | -0.25% | -2.99% to +1.11% |
| Sampled | -2.13% | -4.65% to +1.10% | -0.49% | -2.58% to +0.47% |
| Full | -3.15% | -3.96% to +3.09% | -1.17% | -3.06% to +3.43% |

Every enabled-mode paired block increase was below the 5% investigation trigger
for elapsed and CPU (maximum +3.86% elapsed and +4.95% CPU). The last block was
slower in absolute time; it remains included. All block ratios are retained.
No repeatable metrics slowdown was established; no production-code optimization
is justified. Unlike the earlier short-write result, the exploratory upper
bounds are below 5% for this measured workload. These eight-block intervals
are not a universal production guarantee, and results are not pooled with
prior workload sizes or the old loop-backed/accumulating filesystem setup.

Compact report SHA256:
`db82497c57cb8ac983e193a1330ae33e5a3c0bb0c841122d6e495f1adca40ae1`.
Compact archive: local ignored `artifacts/metrics/bounded-results.tar.gz`,
12,215 bytes, SHA256
`91cb62519af303e71947504dcd89af8a5209228f36680f28cccd7f141f3b2ada`.
Contains manifest, launch identity, final comparison, all 32 aggregate result
receipts and all 32 hash-bound cleanup receipts. Their total campaign JSON size
is 68,494 bytes before compression. `bounded-identity.json` records the source
package and VM bounds; `bounded-cleanup.json` records final cleanup.

All 32 raw arm fixtures were removed after closure. After compact export and
hash verification, the VM was cleanly shut down and its temporary directory,
data/OS/EFI images, source/build copies, raw logs and keys were removed. The
preexisting read-only cached OS image was untouched. No push.

Corrected source package SHA256: `b57df1a64eb4c2afd5eada054b779f8eb9afcdc92593b6dc1f0c650a8a71c4b5`.

## Reproduction prerequisites and repository checks

Fresh Fedora guest packages: gcc, make, fuse3-devel, fuse3, rdma-core-devel,
libibverbs-devel, openssl-devel, python3, git, xfsprogs and pkgconf-pkg-config.
Include tracked `deps/` in source exports. Normal build command:
`make -j4 efsd efs-fuse efs-mgmt EFS_GIT_ID=3eff94952-metrics-bounded EFS_GIT_BRANCH=devel-metrics`.
Use a fresh dedicated XFS filesystem; never format an existing data device.
Normal binaries are identical across all arms, with recovery settings unchanged.

Linux build/collector/report/pruning controls PASS. Local report/pruning controls,
test-recipe budgeting, generated diagnostics/architecture, docs-check and all
13 canonical graph tests PASS. Graph rebuild reports 2,131 unresolved calls;
these are navigation coverage gaps, not runtime coverage. Staged evidence review
contains only source, concise documentation and generated navigation artifacts;
no raw VM files or stores. This base has no `evidence-check` Make target, so the
evidence review was manual. Redundant historical local source archives, helper
binaries and raw validation logs were also pruned after compact inventories.
