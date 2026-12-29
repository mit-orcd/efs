# K339 · Round 7 measured the limit of a local stand-in

Historical record written by Astra on December 28, 2026 from kept run data; not rerun. Figures are from the builds and hosts named below. Measured against a memory server on one machine: no drive, no Raft, no replication; not a figure for a cluster.

The single event loop in the memory server limited the measured write rate. Splitting it by endpoint lifted the one-writer median from 1.640 to 3.021 GiB/s. This is a result for the test server. It cannot predict durable cluster throughput. Calibration for K365 failed. Three application writes returned EIO.

## Method and coverage

The December 16 investigation used `8f6b8fd793ee929c0bda7f91ea67518627cde786`, private client variants, frame pointers, libfuse 3.18.3, a Ryzen 9 7940HS with 16 hardware threads, powersave and Rocky Linux 10.3 (kernel 6.12.0-264.22.1.el10_3). A FUSE mount talked over loopback TCP to a memory server. There was no disk durability, Raft, replication or recovery. Each worker used a 1 GiB file and a 4,096-byte-aligned buffer. Write time includes `fsync()` and `close()`. Reads followed stock prefill and a fresh mount.

The ledger records 1,772 attempts for 1,770 labels. Two interrupted attempts were retried successfully. The 1,767 completed measurements include those retries. Three EIO attempts count against reliability and are excluded from rates. Of 151 planned comparisons, 148 have five complete pairs in AB, BA, AB, BA, AB order. The five initial stock runs were unpaired.

## Selected comparisons

For sequential 128 KiB writes the medians in GiB/s were as follows. The cap is connections per endpoint.

| Writers | Cap | One event loop | Three loops |
|---:|---:|---:|---:|
| 1 | 64 | 1.640 | 3.021 |
| 8 | 64 | 1.575 | 2.442 |
| 1 | 24 | 1.913 | 3.063 |
| 8 | 24 | 1.619 | 2.497 |

- **K365.** Even the best of 12 delay settings, 16,250 µs per REPORT and 75 µs per PUT, missed the ±5% stock target. Independent residuals at 4, 64 and 128 KiB were −41.79%, +43.50% and −9.50%. The 4 KiB change improved the simulated rate from 0.07117 to 0.08201 GiB/s. The earlier real-cluster comparison on a different base went from 0.124 to 0.090. Do not use this simulation to qualify the change.
- **K401.** At 64 KiB, moving the hint to the open description raised one reader from 0.849 to 1.121 GiB/s and reduced eight readers from 2.463 to 2.271. With random 128 KiB reads across three seeds, one cursor cut fragment fetches per GiB from 241,684–243,212 to 16,388–16,478. It lost 35–41% with interleaved streams. Matching the cursor count to the stream count brought all four changes within 1.5% of control.
- **Reclaim.** At 128 KiB and one writer, inline reclaim changed rates by +1.5%, +6.9% and −9.5% at 0, 100 and 500 µs of injected reply delay. Cell 23 failed once in five with four 4 KiB writers at 500 µs. Two separate stock runs with eight 100 KiB writers failed in cells 81 and 90. All three failed calls took about 30 s. Their journals and the interrupted runs remain separate.

## Reproduction and provenance

In the retained `2026-12-13/task-the-ceiling-of-the-efs/outputs/K339/round7` kit (outside this repository), the base comes from `git archive` of the commit above. Apply each build’s listed diffs independently with `sh build.sh ARM`. The controller `python3 outputs/K339/round7/campaign.py BATCH.json` uses batches from `trials.json` and a 285 s timeout per trial. In `trial.py`, `R6_EPOLL=1` selects epoll and `R2_ENDPOINTS=1` separates the loops. Compare cells 3, 4, 7 and 8 in `cells-summary.csv` against `paired.csv`. Keep the scripts, diffs, ledgers and failed trials. Exact executable digests were not independently established.

The SHA-256 of `per-run.csv` is `690375d702e989f74772e20f1eaa7252ae22493e09f6e181c512ff300296e69a`. The SHA-256 of `paired.csv` is `9cbf577e92969a639dec88caf4e77774a47d6dc7f9d3499522802c95689fa4d3`. This review counted the ledger and matched successful run labels to directories. It did not rerun the workload.
