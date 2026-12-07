# WSL2 mtime comparison and held-descriptor deadline coverage

C7 remains open and failing. This private investigation ran the two authorized default-profile cycles. It did not merge canonical `devel` or rerun the other cache profiles.

## Source, regression and build

- `e496692e9` integrated canonical `devel` at `1adbb98c27f86ed0615b1ccbc6ddb3f49c514a91` into `investigation/mtime-deadlines`, preserving the prior private commits, reports and fixture receipts. Canonical advanced afterward to `0a82c15d5`, a documentation-only change.
- `198a06697` gives mounted reads and sparse seeks one 16,000 ms owner-query envelope. A tighter caller deadline still governs. The deadline is restored at callback exit. Aligned zero-copy owner or mapping errors are terminal; an eligible copy fallback shares the remaining budget. Pins are released on failed completion. Sparse seek checks the same bound between windows and before revision revalidation.
- `623ffd73e` repairs the mandatory read-refs harness and exercises the real public callbacks with deterministic authority and clock stubs. It retains PUT-window failure, pin release, W77 snapshot invalidation and K185 overlay coverage. It exercises a cached read authority failure, a copy fallback with the original deadline, deadline expiry with pin cleanup, an explicit held-unlinked fallback, multi-window seeks by held inode, dirty bytes, revision retries and exhaustion. The initial harness compile failure is retained. Synthetic clock coverage is distinct from mounted wall-clock fault measurements.
- `3114b35cca3c9905a43a6e04c2c28e07b6d3f053` is the exact normal source for both cycles. `2b4058c67` is a later documentation-only commit describing the procedure. On the frozen source, graph rebuild passed eight known-bug checks and the graph suite passed 15 tests. The extractor reported partial coverage for the GNU declaration in `ll_run.c`. The C callback harnesses and WSL2 compiler built the affected source. Docs checks passed after the procedure was linked. Before the first cycle, all six WSL2 checks passed for read references, sparse seeks, K167, C7 driver, K185 and read fencing.

The WSL2 host built the repository's private libfuse from the pinned upstream 3.17.4 tarball, SHA-256 `df9e40ae927b73dc702d0bce7925c0c618af47ad0b13204fbf2be66e54d8528b`. The library SHA-256 was `b1a876f3618dd92c70480b9eb318d02e6db5234f3e64f15a0f5e75107b86f39c`. The build resolved 3.17.4 through pkg-config, the executable's RPATH selected the private library, and running mount processes in both cycles mapped that exact path. These are TCP runs. The 3.17.4 library lacks the newer FUSE io_uring transport. The previous 3.16.2 measurements are historical and cannot isolate the effect of this library change.

| Item | SHA-256 |
| --- | --- |
| Source tar | `9ae0c1ef1be9230a1eb39f32580ac5dea08dafa89fd0b6ad867a98a8eb9a9c92` |
| `efsd` | `986bf28a28c301696e7295987209fe8175aea57b9031cc7dcc08d3f0b413aa05` |
| `efs-fuse` | `c6f39b87e5c2e0190d91da7d9558e70e53208433d60227cde0b78d16daa9a9d5` |
| `efs-mgmt` | `bc6950e089c0274c48707fb5a82ce60e7e075d1caa150966fdcb93692fc15581` |

## Comparison design

Sequential fresh clusters on the same Windows WSL2 host and frozen binaries. Each used three private loopback TCP members, 2 GiB quota per member, both 224-case basic lanes, four main mounts, two four-worker background groups, 72 peer, 29 identity, 54 persistence and 62 extended-root cases. Stock ordering, 80 writes/15 seconds, directory override 75 seconds, persistence 60 seconds and 1,200-second outer stages were unchanged. The service used a 90-second stop budget, 16 GiB memory and 1,000 tasks. The two mtime receipts per cycle measure spawn through result collection in the suite process.

The traced cycle added strace 6.12 only to the two target workers, kept their original sessions and PID-based worker handling, and sampled the owned client/server and target worker tasks and node I/O stats only near those target windows. Scheduler sample stacks were unavailable. Short before/after io-stats queries measure aggregate cluster work under concurrency. They cannot attach an individual RPC, ReadIndex or persistence cost to a particular syscall.

## Outcomes

**Control lane B reproduced the mtime failure. Both traced cases passed.** Counts below are PASS / FAIL / SKIP / NOTRUN.

| Suite | Untraced control | Traced |
| --- | ---: | ---: |
| Basic A | 220 / 1 / 3 / 0 | 220 / 1 / 3 / 0 |
| Basic B | 219 / 2 / 3 / 0 | 220 / 1 / 3 / 0 |
| Identity | 27 / 0 / 0 / 2 | 27 / 0 / 0 / 2 |
| Peer | 72 / 0 / 0 / 0 | 72 / 0 / 0 / 0 |
| Persistence prepare | 27 / 0 / 0 / 0 | 27 / 0 / 0 / 0 |
| Persistence verify | 27 / 0 / 0 / 0 | 27 / 0 / 0 / 0 |
| Extended root | 58 / 0 / 4 / 0 | 58 / 0 / 4 / 0 |
| **Total** | **650 / 3 / 10 / 2** | **651 / 2 / 10 / 2** |
| Background transactions | 711 passed, 0 failed | 649 passed, 0 failed |

Both cycles retained both strict Linux `pwrite(O_APPEND)` failures. The original mtime timeout is the third control failure. All unqualified cases remain visible, including two identity ACL NOTRUNs and four root ACL SKIPs per cycle. Supplemental fixture cold exact-byte checks, persistence and root clean remount passed. Each cycle has all 28 default settings samples with zero mismatches and 14 mount lifetimes. Both cycle verdicts are FAIL. Source and executable checksums matched before and after. Independent closure recorded no owned mounts, daemon or tracer PIDs, and service MainPID zero.

| mtime worker | Control | Traced |
| --- | ---: | ---: |
| Basic A | PASS, 9.783 s | PASS, 6.908 s |
| Basic B | FAIL, 15 s timeout, 15.084 s including collection | PASS, 7.108 s |

The comparison matched the configuration and ordering. Host starting load averages differed (2.18 / 0.64 / 0.27 for control, 14.48 / 11.13 / 5.37 for the traced cycle immediately after the control), as did the aggregate background work. These uncontrolled differences and the untraced timeout prevent estimating observer overhead by subtracting the case durations. Strace and the scheduler/I/O observers themselves added work.

## Measured path and limits

Both traced PID suffixes match the suite's worker receipts. Each worker has paired entry and exit records for all 81 target opens, writes, closes, descriptor stats and path stats, including its setup write. No unmatched target syscalls were recorded. The worker phase markers are incomplete. Both terminal phase markers are absent, but the final target stats show size 81 and both worker result files recorded PASS followed by normal exit. The last received phase marker is therefore not a blocking location.

| Traced target syscall | A total / max (s) | B total / max (s) |
| --- | ---: | ---: |
| `close` | 1.964 / 0.055 | 1.912 / 0.048 |
| `openat` | 1.242 / 0.029 | 1.324 / 0.048 |
| `write` | 0.784 / 0.024 | 0.907 / 0.022 |
| Path stat | 0.827 / 0.035 | 0.842 / 0.027 |
| Descriptor stat | 0.144 / 0.006 | 0.138 / 0.006 |
| **Target syscall time** | **4.960** | **5.223** |

The first target open through last target stat took 6.123 s in A and 6.306 s in B. The spawn-to-worker-entry phase was about 0.73 s and 0.71 s, respectively. Worker result file fsync took 4.36 ms and 3.58 ms; worker exit followed the last target stat by roughly 18–20 ms. The remaining in-body time includes Python execution, scheduling, trace handling and phase bookkeeping. It is not attributable to one subsystem.

The largest accumulated syscall cost in both passing windows was close, followed by open. The workers were sampled waiting on FUSE replies. Across the overlapping 7.74-second server sample range, the three nodes accumulated roughly 19.66 CPU-seconds and 15.55 runnable-delay seconds across their threads. Some sleeping server tasks were sampled in block I/O or journal commit wait channels. Aggregate disk-write counters increased by 256 operations per node, with interval average disk-write times near 1.9–2.0 ms. These counters include concurrent work. The trace provides no bounded per-operation RPC/ReadIndex split or evidence that a single Raft, storage or FUSE substep caused the untraced miss.

No performance code change follows from this pair. A future authorized capture can correlate FUSE close/FLUSH and open request IDs with append grant, publication and persistence phases while reproducing the 15-second miss. The current successful traces identify which callbacks deserve measurement, while the timeout cause remains open.

## Evidence and reproduction

Run `scripts/evidence/mtime-comparison/run.py control` followed by `traced`, with the same `--candidate`, fresh `--work`, fresh `--out` and `--as-user` arguments shown in the archived launcher. Use `make libfuse LIBFUSE_VERSION=3.17.4 LIBFUSE_TARBALL=/path/to/fuse-3.17.4.tar.gz` before the normal build.

Raw evidence is retained on Windows WSL2 at `/home/mike/efs-artifacts/efs-mtime-3114b35-wsl2`. Fixtures remain under `/tmp/efs-mtime-3114b35-control` and `/tmp/efs-mtime-3114b35-traced`. The remote control and traced manifests are SHA-256 `2013d5504392ebd97203d7109a8463baefc95aa2f31f02dd2664dc6f86829606` and `7a029233646358aff32b331d05d7630d3beadd5c0da541f5a6b367ec626cf6a0` respectively. The compact receipts SHA-256 is `6c0f078c6a480bc2308bafd51ab3295b3b902631e511bece28216d1ccbe29cc9`. Historical WSL2 results, prior failures and the regression harness's original compile error remain retained. Later cache-profile qualification and a compliant platform for strict pwrite remain outstanding.
