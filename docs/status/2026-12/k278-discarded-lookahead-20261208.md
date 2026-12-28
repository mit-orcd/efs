# K278 · Discarding speculative lookahead reduced read throughput

Historical record written by Astra on December 28, 2026 from kept run data; not rerun. Figures are from the builds and hosts named below.

The December 8 pass 3 diagnostic moved speculative mapping work off the foreground path and discarded the result. It passed the exercised data checks. Throughput fell in both layouts even though the slowest callbacks got shorter. This experiment did not test a cache that installs late replies.

## Setup

The private build used `1f28b0e28c149fcf8c2d80ca672ef11fa97e82ed` and the pass 3 observer on the ORCD RDMA fixture. One reader used a fresh mount for each run against the same durable 1 GiB file. The harness wrote the fixture with `dd bs=1M iflag=fullblock conv=excl,fsync`. The aligned reader used an anonymous mapping and unbuffered `readinto()`. The split reader used unbuffered `read()`. Both requested 1 MiB per call. The observed callbacks numbered 1,024 and 2,048 per file respectively.

Three alternating pairs per layout compared the same instrumented binary, baseline prefetch against discard mode. Uninstrumented stock ran before and after each layout. Each timed read had a 90 s timeout. The observed ranges below cover three runs separately. Steady-state analysis omits the first eight aligned or 16 split callbacks.

| Layout | Mode | GiB/s | Steady p50, ms | Steady p99, ms |
|---|---|---:|---:|---:|
| Aligned | Baseline | 1.409–1.455 | 0.554–0.570 | 2.116–2.177 |
| Aligned | Discard | 0.977–0.998 | 0.888–0.932 | 1.240–1.275 |
| Split | Baseline | 0.861–0.891 | 0.531–0.553 | 1.098–1.167 |
| Split | Discard | 0.777–0.780 | 0.586–0.634 | 1.055–1.073 |

The aligned baseline used cached vectors in 3,000 of 3,072 callbacks. Discard used none. Stock bracket times were 0.677 and 0.676 s aligned and 1.192 and 1.157 s split. Cache state and observation overhead were not isolated.

All 16 timed reads delivered 1,073,741,824 bytes and passed the EOF checks. Two fresh reopens matched SHA-256. Two open-descriptor checks passed peer overwrite, truncate and extend. The latter checks did not demonstrate a late worker response overlapping the peer change. No production prefetch change was qualified.

## Reproduction record

The retained kit under `2026-12-08/efs-alpha11-qualification/outputs/orcd-parallel-hotpaths-20261208/read/pass3` (outside this repository) includes `build-v1.sh`, `run-v1.sh`, the private diff, and the aligned and split readers. The coordinator wrappers supply the original build and run parameters. Use the same event recorder for each paired arm and set `EFS_EXPERIMENT_FUTURE_MAP=probe` only for discard. The experiment predates the later passes in K278 that consumed speculative results.

The SHA-256 of the private client was `29953128f1c68e89a5e7446a3c78e46f442904f69b3840f953f6c32308111e88`. The stock client was `1f05904e552120d1939cf3902b29d07400a7927f382274902d1655feffddc052`. Keep the compressed receipt archive `capture-receipts.tar.gz`, SHA-256 `ec5de322c64e0cb0c9ac7f56a308adcb1dcd09b190d00ac95872378ca4673960`. Only the expanded copy is a proposed cleanup candidate.
