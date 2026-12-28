# K290 rename controls and mounted-operation pilots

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

## K290 timings

Compare stock `2e855776f0988995a1632c77a146cb250e3d9fcc` to
`f5c298312868e0f522bc1a4d7582daa20778e782`. Alternate the leadership
geometry relative to the executor. Neither-led means that the member handling
the rename leads neither metadata group. For the AMD pilot use four private
TCP loopback members on amd-395. The matched comparison improved the
neither-led median but the both-led p95 worsened. Data and the timing
protocol are in `k290-step1-parallel/performance` in `rename-controls.tar.zst`.

| Placement | n stock/candidate | p50 ms | p95 ms | p50 change | p95 change |
|---|---:|---:|---:|---:|---:|
| dual | 120/120 | 30.16 → 29.76 | 37.89 → 43.63 | -1.3% | +15.2% |
| split | 120/120 | 65.79 → 40.35 | 77.47 → 55.27 | -38.7% | -28.7% |
| neither | 120/120 | 87.19 → 40.93 | 101.46 → 51.55 | -53.1% | -49.2% |

Repeat on fcstor007–010 with hardware RDMA port 1981, 1 MiB FUSE on
fstor007. Four blocks, stock first twice, candidate first twice. One or eight
workers each rename regular files across groups into absent names. Sync
4 KiB before timing. Check contents, inode, link count, old and new names and
directory listings through a peer. Record terms either side. Separate route
calibration, no observer during timed arms. Of 48 arms with 768 warmups and
3,072 timed moves, none were excluded. Overall FAIL on both-led p95 with
eight workers. In `k290-orcd-qualification/matched`, see
`final-timing-manifest.py`, `review/normalize.py` and `review/evaluate.py`.

| Executor leads | Workers | Stock p50 / p95 ms | Candidate p50 / p95 ms | Gate |
|---|---:|---:|---:|---|
| Both | 1 | 4.119 / 8.628 | 3.541 / 4.528 | PASS |
| Both | 8 | 29.821 / 34.857 | 33.038 / 67.061 | p95 FAIL, p50 HOLD |
| One | 1 | 5.602 / 7.499 | 4.474 / 5.955 | p95 PASS |
| One | 8 | 53.458 / 100.183 | 30.526 / 81.740 | p95 HOLD |
| Neither | 1 | 8.824 / 11.514 | 5.039 / 6.872 | PASS |
| Neither | 8 | 55.751 / 70.377 | 33.200 / 38.955 | PASS |

For the both-led follow-up use executor fcstor008 and eight workers, 1,024
calls per arm. Count 1,023 successive completion gaps.
In `k290-orcd-service-gaps-20261210`, run
`python3 kit/evaluate.py completed/arms`. The gap test was HOLD.
It did not overturn the earlier tail failure.

| Block | Build | Gap median ms | Gap p95 ms | Gap max ms | Gaps >40 ms | Sum >40 ms | Client p50/p95 ms | Renames/s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| b01 | stock | 3.930 | 6.444 | 51.555 | 1 | 51.555 | 31.733/47.687 | 246.36 |
| b01 | candidate | 3.861 | 6.672 | 53.089 | 2 | 104.778 | 31.156/52.345 | 249.00 |
| b02 | stock | 3.688 | 4.726 | 51.055 | 2 | 102.008 | 30.394/35.952 | 275.34 |
| b02 | candidate | 3.741 | 4.582 | 55.156 | 2 | 107.411 | 30.680/36.454 | 271.50 |
| b03 | stock | 3.835 | 6.304 | 51.945 | 2 | 102.900 | 31.164/45.802 | 256.10 |
| b03 | candidate | 3.784 | 4.588 | 75.393 | 4 | 233.172 | 30.810/36.641 | 262.63 |
| b04 | stock | 3.713 | 4.832 | 73.537 | 3 | 177.433 | 30.715/35.923 | 269.86 |
| b04 | candidate | 3.738 | 4.613 | 53.142 | 2 | 105.080 | 30.573/35.831 | 274.12 |

Wave 372 stock `86dfe13aa` versus landed `598346ee9` on the retained
RDMA stores was NOTRUN. Instead, `k290-wave372-retry-20261210` repeated
the existing 2e855776f build with the recorder off then on, 128 warmups
and 1,024 timed renames each. Both arms had two gaps above 40 ms.

| Recorder | Measured n | Gap median ms | Gap p95 ms | Gap max ms | Gaps over 40 ms | Per 1,000 |
|---|---:|---:|---:|---:|---:|---:|
| Inactive | 1,024 | 3.448 | 4.715 | 50.198 | 2 | 1.953 |
| Active | 1,024 | 3.795 | 6.737 | 54.221 | 2 | 1.953 |

On `598346ee94242127639679b50b5d4fad4b4ddca4` the separate functional
run in `k290-functional-598346ee` used Xorinox for ordinary tests,
Intel2 for TCP loopback FUSE, and NUC for sanitizer and memory checks.
The two inherited failures still count. Run the retained phase controllers
against private stores and check the focused forwarded-PREPARE cases
before the general gates.

| Gate | Result | Scope |
|---|---|---|
| Focused K290 | 5/5 pass | Real forwarded-PREPARE batching in rename, create, unlink and link, including refusal/no DECIDE and the mixed guard/exclusive entry with abort/resolve. |
| POSIX core | 218/218 pass | Three private peers, one TCP FUSE client and full 2+1. |
| POSIX extras | 5 pass, 1 skip | Shared writable mmap returned ENODEV and was recorded as unsupported. |
| POSIX two-client | 72/72 pass | Two simultaneous clients on different seed endpoints in the same private cluster. |
| POSIX persistence | Prepare 27/27, verify 27/27 | Clean writer exit, new FUSE process at the same pathname, and unchanged backing stores. Both clients were independently owned and all three peers reported full 2+1 before and after. |
| Docs/source consistency | Pass | Exact indexed copy. The first Linux source-archive attempt stopped because the doc-link check needs a Git index. |
| Ordinary `make test-all` | FAIL | Of 1,089 dispositions, 1,075 passed without a skip, two inherited cases failed and 12 were NOTRUN. There were 20 budget warnings in 1,142 s. A separate isolated rerun completed the cluster stop/remount check, leaving 11 RDMA-related rows unavailable. |
| TSan | 124/124 pass | Unmodified program probe and inherited TSan lane, 998 s. |
| ASan/UBSan/LSan | 137/137 pass | Unmodified ASan gate, including live recovery and clean-exit leak detection, 841 s. |
| Valgrind Memcheck | 44/44 pass | Unmodified Memcheck gate, 328 s. |
| Exact-build RDMA and existing-cluster POSIX | NOTRUN | The sole operator declined an in-place Wave 372 install because K282 changes log tags, including replay and rollback incompatibility with retained stores. The private hosts provide no approved exact-build physical RDMA fixture. |

## Filesystem calls and rename telemetry

For `fs-operations-intel-20261210` use stock 2e855776f with an optional
private client recorder, four TCP members split evenly across Intel1 and
Intel2 on local NVMe XFS. Two separate Intel1 FUSE clients bootstrap on
different members. Run the 12 operations in the table with observation off
and on. Check each outcome on the fresh mount. PASS on 1,152 operations,
including all 96 held descriptors across unlink. The second timing column
includes recording costs. Use the kit and orchestration scripts in the
retained folder. Interpret the two paired deltas separately.

| Operation | Off p50 / p95 ms | On p50 / p95 ms | On vs off p50, paired blocks |
|---|---:|---:|---:|
| Resize file (truncate) · shrink | 39.958 / 47.278 | 39.748 / 42.871 | -1.4% / -0.1% |
| Resize file (truncate) · sparse extend | 39.705 / 44.096 | 39.876 / 43.421 | +0.2% / +1.7% |
| Delete file (unlink) · closed last link | 4.133 / 5.055 | 4.176 / 5.119 | +4.5% / -2.8% |
| Delete file (unlink) · open last link | 3.649 / 4.029 | 3.722 / 4.573 | -0.7% / +3.5% |
| Create file (open) · exclusive create | 6.100 / 8.133 | 6.143 / 8.077 | -1.3% / -1.8% |
| Create directory (mkdir) · empty directory | 4.116 / 8.487 | 4.461 / 8.269 | +6.6% / +1.2% |
| Remove directory (rmdir) · empty directory | 3.910 / 4.766 | 3.897 / 4.749 | -2.4% / +4.8% |
| Get file attributes (stat) · warm name | 1.825 / 2.142 | 1.832 / 2.265 | +3.6% / +2.1% |
| List directory (getdents64) · one entry | 0.853 / 1.025 | 0.780 / 1.070 | -4.8% / -12.4% |
| Change permissions (chmod) · set mode 0640 | 38.843 / 42.293 | 38.972 / 41.074 | -0.6% / +0.5% |
| Rename file (rename) · same directory | 16.620 / 19.405 | 17.103 / 21.602 | +4.7% / +4.1% |
| Rename file (rename) · cross directory | 17.337 / 22.041 | 17.786 / 27.169 | +2.3% / +2.6% |

`k275-otel-pilot` instead used `63c910575d1cef1afa2745b5867858925227964a`
with receipt wrappers, libfuse 3.18.2, amd-395 TCP loopback and four members.
Move one name G0 to G2 via M1 with M2 executing and M1/M4 leading.
The call returned 0 after 92.307 ms, including PREPARE 66.359 ms and
the COMMIT envelope 23.847 ms. This one trace cannot isolate network or
device time.

## Separate GNU dd observations

Use the stock 2e855776f server and client, then one private recorder client
in off, on, on, off order. With fresh stores per arm write a pre-hashed
1 GiB input using `dd if=SOURCE of=NEW_EFS_FILE bs=1M count=1024 iflag=fullblock conv=fsync`.
On a new reader use `dd if=EFS_FILE of=/dev/null bs=1M iflag=fullblock`.
A third mount checks exact length, EOF and SHA-256. Each transfer moved
1,024 full records. Timing includes process launch and exit. Export was
outside timing. Alignment was not independently checked. Each pair is
descriptive, with varying placement and only two pairs.

On one i5-1135G7 NUC, use four TCP loopback members, libfuse 3.18.3,
8 GiB per member on XFS. In `dd-1g-otel-pilot` use `kit/summarize.py` on
`raw/paired`. All five arms passed the fresh-mount checks.

| Arm | Write elapsed | Write MiB/s | Read elapsed | Read MiB/s |
|---|---:|---:|---:|---:|
| Pristine stock client | 6.229 s | 164.40 | 2.317 s | 441.87 |
| Observer off | 6.149 s | 166.53 | 2.197 s | 465.99 |
| Observer on, exported | 5.772 s | 177.42 | 2.160 s | 473.99 |
| Observer on | 5.838 s | 175.40 | 2.156 s | 475.07 |
| Observer off | 5.726 s | 178.82 | 2.202 s | 465.01 |

Use two Intel Core Ultra 7 256V hosts for `dd-1g-otel-intel-pilot`.
Both hosts carry local NVMe XFS stores. Measure on Intel1 and collect
the remote member counters around each timed transfer. The logical read
includes both hosts. All five arms passed the byte checks.

| Arm | Write s / MiB/s | Read s / MiB/s | Intel2 write PUT payload MiB | Intel2 read GET payload MiB |
|---|---:|---:|---:|---:|
| Pristine stock | 11.4556 / 89.39 | 1.1855 / 863.78 | 604 | 492 |
| Observer off | 9.1163 / 112.33 | 1.1963 / 855.96 | 620 | 486 |
| Observer on, exported | 10.5280 / 97.26 | 1.1550 / 886.57 | 588 | 490 |
| Observer on | 9.4332 / 108.55 | 1.1773 / 869.78 | 612 | 494 |
| Observer off | 9.7757 / 104.75 | 1.2024 / 851.61 | 632 | 488 |

These operation and telemetry records are also in `rename-controls.tar.zst`.
The Wave 372 retry notes remain in the original folder.
