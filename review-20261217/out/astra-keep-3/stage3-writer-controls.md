# K339 and K341 historical write diagnostics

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

## The 1 GiB buffer under eight writers

The historical combined build lost throughput in every 256 versus 1,024 MiB pair
in each of two instrumentation rounds. This result does not measure stock K341.
The units are GiB/s, calculated from 8 GiB divided by the common elapsed time
through the last fsync. The paired values come directly from the client timing
records. Do not pool the two recorder versions.

| Block | r02 256 MiB | r02 1,024 MiB | r04 256 MiB | r04 1,024 MiB |
|---:|---:|---:|---:|---:|
| 1 | 0.90054 | 0.58247 | 0.89314 | 0.54859 |
| 2 | 0.89306 | 0.58547 | 0.76493 | 0.49368 |
| 3 | 0.88510 | 0.57285 | 0.82965 | 0.55104 |
| 4 | 0.83257 | 0.58191 | 0.88750 | 0.55909 |
| 5 | 0.88892 | 0.57952 | 0.83760 | 0.56522 |

Byte verification PASS on all 20 arms. Each of eight separate 1 GiB files had
1,024 full writes of 1 MiB. Every file matched its expected SHA-256 on a fresh
peer. Each run and teardown exited zero. The application records establish
timing and byte integrity. **r02 instrumentation FAIL.** Its first pair dropped
600,320 and 4,783,125 client events. Do not infer an operation split from r02.
The r04 normalized records and coverage checks remain under
`k339-stock-k341/report-normalized-r04/`. No attribution is assumed from a
difference in elapsed time.

Repeat with four RDMA members on fcstor007–010, four roots per member,
G0 on member 1, G2 on member 2, one FUSE mount on fstor007, libfuse 3.18.3,
64 PUT workers and an eight-writer common start. Use the historical member
composition on `485c730cb02c` and private clients on
`49b127718951f4c2cbb3579935b85bf3f9f1e35f`. The server digest is
`b5c65c7417d1d8ae70bf32d9a19c162eb51d740fbb499e6de57663854bafe554`.
In `k339-stock-k341`, see `operator-buffer/` for r02 and
`operator-report-r04/HANDOFF.md` for the r04 plan. Alternate the two limits
for five pairs. Record each final sync, time from start through last return
and verify through a new reader. Alignment and callback correspondence are
not assumed from application sizes. Original names, binary identities, settings,
mount logs, per-call timing and peer receipts are in
`report-receipts.tar.gz`, which omits raw trace spools. The corresponding
`captures.json` records individual rates, omitted trace counts and original
archive hashes. Keep the first excluded launch separate.

## Single writer on node9900 and node9901

One client wrote 1 GiB in 1,024 requests of 1 MiB with a final fsync and
reopen checksum. Four members used private XFS roots and hardware RDMA.
The observer and source identity differ across the following checks.
The private counters on `485c730cb02ced04fe2226673da9dde84d34de4f` used
libfuse 3.18.3. In `k339-counters-20261211` v5, 1,024 aligned requests
had one 1 MiB FUSE callback each. The 153 REPORT intervals from first send
return to last reply totaled 628.225 ms. The other counter intervals totaled
40.972 ms before and 6.656 ms after. A separate placement test forwarded
16,384 versus 18,432 out of 24,576 questions as G2 leadership moved.
These counts and overlapping intervals cannot be added to give wall time.

Replay `k339-pipeline-20261211` using its `standard-writer.md` and
`evidence-index.md`. With the same older pin and a reused buffer, five matched
blocks gave the following medians. One malformed root layout was excluded.

| Arm | Median GiB/s | Range GiB/s | Median slot wait ms | Median buffer admission ms |
|---|---:|---:|---:|---:|
| Stock | 0.70136 | 0.69245–0.78437 | 418.33 | 559.86 |
| Bypass + shared guard | 0.94093 | 0.92561–0.97319 | 452.42 | 95.62 |
| Bypass + shared guard + next set | 0.93501 | 0.88980–0.99968 | 338.33 | 232.03 |

The three-pair stock comparison in `k339-publication-followup-20261211` gave
median 586.33 versus 514.18 MB/s. The third comparison reversed direction and
G2 leader placement differed. Multiple factors changed.

For the next checks use the historical combined build based on
`49b127718951f4c2cbb3579935b85bf3f9f1e35f`, four roots per member, node9900
writing via member 1, G0 and G2 led by members 1 and 2. Record both terms.
Use a monotonic clock per host. The `k339-device-20261211/resumed-results.md`
run supersedes its initial tracker refusal. Bracket the primary WAL fdatasync
only. Member 2 had 4,104 stock calls at 24.1/246.6 microseconds p50/p95
and 1,764 combined at 32.8/309.8. The two single observations were
0.674 and 0.874 GiB/s with no scoped syscall errors. Rotation and queue
time were outside this counter.

| Capture | Measurement | Limit |
|---|---|---|
| `k339-connections-20261211` | 24,576 PUTs, peak simultaneous service 37, 35, 38, 37 by member | No overlapping service observed on one handler |
| `k339-leader-20261211` | G0 and G2 used 1,777 and 2,065 covering rounds, respectively | One heavily observed run of 1.701 s |
| `k339-blocks-diagnostic` | 64 and 128 KiB application writes drained at 226–228 and 693–705 MiB/s | Separate stock replay on 4f25c5c2a5fa, first 4 KiB control missed 36 wrappers |
| `native-rate-gap-20261212` | 0.1019 and 0.1001 GiB/s median, four roots with G0 mount session | Native GCC 11.5.0 builds 49b127718951 and 4f25c5c2a5fa, no private overlays |

For `k339-slot-sweep-20261211` vary only the outstanding exchanges per
sender and group. Keep the 32-question frame limit and the same instrumented
images. The last column counts complete observed writes. Lower full-slot
frequency alone did not imply higher throughput.

| Arm | n | Median GiB/s (range) | Sender questions full % | PUT window p50/p95 ms | M1 ticket p50/p95 µs | M2 | M3 | M4 | Full writes |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| s2 | 5 | 0.733 (0.607–0.806) | 68.7 | 57.35/146.96 | 136/1784 | 286/1906 | 306/2030 | 531/2603 | 5,120/5,120 |
| s4 | 5 | 0.741 (0.619–0.790) | 53.7 | 65.43/161.89 | 333/1625 | 223/1964 | 716/3209 | 559/2700 | 5,120/5,120 |
| s8 | 5 | 0.721 (0.645–0.724) | 27.2 | 74.53/215.41 | 315/2097 | 177/1958 | 871/3293 | 670/3356 | 5,120/5,120 |
| s16 | 5 | 0.640 (0.607–0.701) | 7.0 | 83.27/189.20 | 129/2089 | 275/1610 | 404/2945 | 893/4903 | 5,120/5,120 |

Use `writer-controls.tar.zst` for the native rate comparison and
`writer-overlays.tar.zst` for the v1–v5 validation trees and overlay build.
The private per-experiment reports, recipes and diagnostic changes remain in
the named folders. The single-writer checks do not establish the distribution
of first writes over 1 ms on node9900.
