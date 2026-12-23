# Astra Group B — operation counts

Stock devel `9c38d50927c6c2375e1dc88488662f54fb9418ec`. Planned fixture is
three TCP members on fcstor012, one store per member, with mounts and the
local comparison on fstor007.

## Storage projection before checkout

With fresh retained files in each of three rounds, K424 writes 17 GiB
per round across its three layouts. K401, K366 and K460 each need up to
1 GiB per round, and K365 needs 3 GiB per round. The remaining workloads
add under 1 GiB per round in logical data and metadata allowance. This
budgets 72 GiB logical total. At 2+1 with three members, each member
holds approximately half the logical data, or 36 GiB. Budget 1.95 GiB
more per member for allocation of 30,000 small-file fragments at
69,632 bytes each, and cap each member at 48 GiB. Require at least
152 GiB free per drive. Check actual allocated bytes and remaining
quota between groups and before the metadata fill or any handover. Actual usage remains to be measured.

## Fixture and K244 warm-up

The fresh fixture formed with three members up and full 2+1 protection.
One `efs-mgmt mkfs 10.1.223.66:32779` returned success. Ports were
32779–32781. One archive was copied and verified on both hosts by SHA-256
`8b8f80484e6104a4ba9829f98c47d79837a116a6c2279caa6d4ba29b7a02bd54`.
Both stock `make all` builds passed. The mount binary resolved libfuse
from `/data1/efs/libfuse/3.18.3/lib`. Timing is indicative because the
tracker grants were shared.

| Row | Check | EFS | Local | Comparison |
| --- | --- | --- | --- | --- |
| K244 | Same-name rename, windows 1–100, 4,900–5,000, 9,900–10,000 | 10,000 successful calls. Median µs 2760.573, 4445.196, 4124.102. Window ranges 2408.488–4317.233, 3557.599–6305.477, 3909.960–5440.635. | 10,000 successful calls. Median µs 6.149, 5.999, 6.009. Window ranges 5.999–23.916, 5.929–10.506, 5.949–13.881. | Later EFS windows were slower in this pair. |
| K244 | Rename distinct names, then link | 2,165 distinct renames recorded as successful before interruption. Link NOTRUN. | 10,000 distinct renames and 10,000 links succeeded. | Incomplete EFS arm. |

The exact probe invocation was `python3 "$e/group-b-probe.py" names
"$root/k244-r1" --count 10000`. The EFS output file remained empty in
two checks through 53 seconds despite buffered progress. After observing
the probe in a FUSE request wait, I interrupted it. Its shutdown
flushed 12,165 successful records, with no returned errno, and showed
the call in progress was a distinct rename. Fable confirmed the observed rate was consistent with the successful
call timings and released fresh rounds on the same live fixture.
The 12,165 successful EFS calls here are warm-up. Rounds 2–3 of
the original launcher did not start.

Retained evidence is under
`/home/erbmi1/orcd/scratch/efs/astra-k-b-779-9c38d509/{fcstor012,fstor007}`.
The raw files `fstor007/k244-efs-r1.jsonl` and
`fstor007/k244-local-r1.jsonl` have respective SHA-256 hashes
`3eed1128703840003f39b6cab1ed38f2661f0cc00490701b7294653755b758cd`
and `afc2d5e273c933d81b0a2bb7491b90086bbfd4c026b7ed5bacc7c61b351e288b`.
The first-round local files remain in
`/data1/efs/runs/astra-k-b-779-9c38d509/local/k244-r1`. The EFS files
remain on `/data1/efs/mounts/astra-k-b-779-9c38d509/k244-r1`.
Member stores remain at `/data1/{04,05,06}/astra-k-b-779-9c38d509`.

## Completed K244 pairs

The same three members stayed up. Each pair used fresh paths
`k244-resume-{1,2,3,distinct}` on EFS and on the local filesystem.
`group-b-k244-resume.sh` invoked the probe with `python3 -u` and
`--count 10000`. The three full rounds ran 10,000 alternating renames,
10,000 distinct renames, and 10,000 links each. The extra round ran
only 10,000 distinct renames. Setup creates are excluded from the
cumulative rename/link count. Every recorded call returned success
with zero errno.

| Round | EFS calls before round (renames / links) | EFS completed | Local completed |
| --- | --- | --- | --- |
| 1 | 12,165 (12,165 / 0) | 30,000 | 30,000 |
| 2 | 42,165 (32,165 / 10,000) | 30,000 | 30,000 |
| 3 | 72,165 (52,165 / 20,000) | 30,000 | 30,000 |
| distinct | 102,165 (72,165 / 30,000) | 10,000 | 10,000 |

Window timings below are median [min–max] in microseconds. The
number in the cumulative column is the first EFS call in that window,
counted from cluster start. The two additional windows use whole-round
indices, so 20,000–20,100 straddles the distinct-rename and link phases.

| Round | Operation | Window | Cumulative first EFS call | EFS µs | Local µs |
| --- | --- | --- | --- | --- | --- |
| 1 | rename-toggle | 1–100 | 12,166 | 2781.896 [2505.865–15101.557] | 6.259 [6.159–16.375] |
| 1 | rename-toggle | 4,900–5,000 | 17,065 | 5016.026 [4599.919–6675.866] | 6.339 [6.239–11.297] |
| 1 | rename-toggle | 9,900–10,000 | 22,065 | 8600.174 [8317.708–9684.978] | 6.359 [6.249–11.828] |
| 1 | rename-distinct | 1–100 | 22,166 | 2778.400 [2495.399–4515.943] | 15.624 [13.941–30.206] |
| 1 | rename-distinct | 4,900–5,000 | 27,065 | 4132.605 [3712.281–5655.408] | 15.052 [14.151–39.900] |
| 1 | rename-distinct | 9,900–10,000 | 32,065 | 3546.662 [3329.666–4482.763] | 17.016 [14.151–52.589] |
| 1 | round call | 20,000–20,100 | 32,165 | 3451.108 [3215.113–4563.403] | 11.537 [10.687–64.076] |
| 1 | link | 1–100 | 32,166 | 3448.619 [3215.113–4563.403] | 11.537 [10.687–64.076] |
| 1 | link | 4,900–5,000 | 37,065 | 3773.554 [3378.118–4431.655] | 11.608 [10.806–34.462] |
| 1 | link | 9,900–10,000 | 42,065 | 4176.662 [3770.740–4738.828] | 11.778 [10.716–38.478] |
| 1 | round call | 29,900–30,000 | 42,065 | 4176.662 [3770.740–4738.828] | 11.778 [10.716–38.478] |
| 2 | rename-toggle | 1–100 | 42,166 | 2787.629 [2522.069–3506.261] | 6.514 [6.399–17.987] |
| 2 | rename-toggle | 4,900–5,000 | 47,065 | 5421.657 [5196.717–8606.604] | 6.490 [6.430–15.443] |
| 2 | rename-toggle | 9,900–10,000 | 52,065 | 7927.251 [5538.743–12631.587] | 6.570 [6.429–13.300] |
| 2 | rename-distinct | 1–100 | 52,166 | 2911.055 [2585.334–4435.421] | 15.964 [14.172–32.479] |
| 2 | rename-distinct | 4,900–5,000 | 57,065 | 6628.674 [4840.320–19425.831] | 15.313 [13.961–82.814] |
| 2 | rename-distinct | 9,900–10,000 | 62,065 | 2857.464 [2587.147–3402.585] | 15.334 [14.171–43.576] |
| 2 | round call | 20,000–20,100 | 62,165 | 2741.479 [2506.565–4335.450] | 11.738 [10.736–47.922] |
| 2 | link | 1–100 | 62,166 | 2740.403 [2506.565–4335.450] | 11.738 [10.736–47.922] |
| 2 | link | 4,900–5,000 | 67,065 | 2918.195 [2671.034–3600.724] | 11.858 [10.456–35.934] |
| 2 | link | 9,900–10,000 | 72,065 | 7201.748 [6713.842–7830.735] | 11.768 [10.776–37.166] |
| 2 | round call | 29,900–30,000 | 72,065 | 7201.748 [6713.842–7830.735] | 11.768 [10.776–37.166] |
| 3 | rename-toggle | 1–100 | 72,166 | 2817.724 [2509.040–4040.837] | 6.239 [6.159–17.175] |
| 3 | rename-toggle | 4,900–5,000 | 77,065 | 4527.940 [3451.489–9165.757] | 6.179 [6.099–11.036] |
| 3 | rename-toggle | 9,900–10,000 | 82,065 | 5053.812 [4776.945–7070.470] | 6.180 [6.109–11.338] |
| 3 | rename-distinct | 1–100 | 82,166 | 2904.175 [2589.330–3867.806] | 15.283 [13.780–27.131] |
| 3 | rename-distinct | 4,900–5,000 | 87,065 | 2904.785 [2594.698–3781.616] | 14.923 [13.671–45.138] |
| 3 | rename-distinct | 9,900–10,000 | 92,065 | 4366.677 [4091.082–6441.733] | 14.852 [13.651–40.631] |
| 3 | round call | 20,000–20,100 | 92,165 | 4201.258 [3876.959–5696.059] | 11.707 [10.556–56.896] |
| 3 | link | 1–100 | 92,166 | 4197.292 [3876.959–5696.059] | 11.703 [10.556–56.896] |
| 3 | link | 4,900–5,000 | 97,065 | 4906.711 [3899.094–7080.646] | 11.537 [10.686–31.898] |
| 3 | link | 9,900–10,000 | 102,065 | 5125.720 [3894.135–7533.037] | 11.747 [10.596–43.956] |
| 3 | round call | 29,900–30,000 | 102,065 | 5125.720 [3894.135–7533.037] | 11.747 [10.596–43.956] |
| distinct | rename-distinct | 1–100 | 102,166 | 2916.538 [2622.510–4769.374] | 15.022 [13.410–27.922] |
| distinct | rename-distinct | 4,900–5,000 | 107,065 | 3138.467 [2714.289–3934.506] | 15.533 [14.251–43.316] |
| distinct | rename-distinct | 9,900–10,000 | 112,065 | 7893.510 [7588.791–16251.569] | 15.693 [14.031–37.046] |

SHA-256 of retained paired raw records:

- `k244-resume-efs-1.jsonl` `fe134459ec6c2e5cea3f080a767c67c6f556da02531876890b32964ebd8bfed7`
- `k244-resume-efs-2.jsonl` `c19fe96a1e6406b8f75e6bf4d03b8d6c0595ed0a2dbd111ea4a8085a29dfe604`
- `k244-resume-efs-3.jsonl` `6964981db023882dc6e0b21eda34103dcca86035a29b67afeb15a3f416cc586d`
- `k244-resume-efs-distinct.jsonl` `0f8b8296c263219c2bee0b47a2d906b3208ab1a5c0609a206dd9781561c25c5c`
- `k244-resume-local-1.jsonl` `86e4981cdd16e862bf14b5ec1039cfbfae1ea51c14ee7d3404341efe37baca1b`
- `k244-resume-local-2.jsonl` `3c2bd9baabe50d9ab906657c2e7b845b2b95dfc2d535572b4d545cbc3b565b56`
- `k244-resume-local-3.jsonl` `c448c17f976ed3a2147a7b2cda5f56085b63fae3aa44a68fd49aac4c8b072a95`
- `k244-resume-local-distinct.jsonl` `5a9de44b35b2fc9fa40c136170c72180e59e687a0888991cec3e0db298e3e804`

Repeated-name first windows were 2.782–2.818 ms across the three
rounds despite a rising cumulative call count. Later windows were
slower in all three repeated-name rounds. The extra distinct-name
round also rose from 2.917 ms to 7.894 ms. The measurements therefore
show within-round slowing for both name patterns. They do not establish
a monotonic relationship with total operations since startup.

## Remaining Group B measurements

The launcher `group-b-data-through-k277.sh` used three paired fresh
paths per row. The counter snapshots ran `efs-mgmt io-stats` on
each of ports 32779–32781 before each EFS arm and after a five-second
drain. These are aggregate server-side counter deltas, with batching
and background activity possible. The local filesystem has no
corresponding fragment transport.

| Row | Check | EFS, rounds 1 / 2 / 3 | Local, rounds 1 / 2 / 3 | Comparison |
| --- | --- | --- | --- | --- |
| K222 | `group-b-probe-resume.py sync-write PATH --count 256 --size 4096` | 45,350,912 / 52,625,408 / 49,545,216 PUT payload bytes per 1,048,576 B written, or 43.25× / 50.1875× / 47.25×. | All 768 writes returned 4,096 B and all 768 fsync calls succeeded, as on EFS. | Fragment traffic only applies to EFS. |
| K496 | Same with `--size 16` | 142,080 / 146,688 / 145,152 member GET payload B per fsync. Median fsync 3400.237 / 3365.595 / 3407.427 µs. | Median fsync 44.007 / 45.017 / 46.290 µs. All 768 writes returned 16 B and all 768 fsync calls succeeded on each arm. | EFS median fsync was longer in all pairs. |
| K401 | 1 GiB checked pattern read through a second fresh EFS mount. `group-b-probe-resume.py pread PATH --count 256 --size 131072 --seed SEED`, seeds 780–782. | 4,288 / 4,224 / 4,256 member fragment GETs, or 16.750 / 16.500 / 16.625 per pread. Member disk-read op deltas matched and GET errors were zero. | All preads returned 131,072 matching bytes on both arms. | Only the EFS arm has member GETs. |
| K365 | `group-b-throughput.py PATH SIZE MOUNT ARM` with 64, 100 and 128 KiB writes, exactly 1 GiB per new file. Rates are for write calls through the last return, before final fsync. | MiB/s by size, in each round, 225.35/218.32/538.82, 220.60/213.74/521.10, 206.96/214.18/421.16. Relative to 128 KiB, 0.418/0.405, 0.423/0.410, 0.491/0.509. | 1222.87/1149.85/1101.47, 844.67/951.71/1234.57, 1043.20/1195.46/1252.84 MiB/s. Relative to 128 KiB, 1.110/1.044, 0.684/0.771, 0.833/0.954. | 128 KiB led on EFS in all three pairs. Every write returned its requested length, including the 100 KiB cell's last short-sized request. |
| K366 | Same probe with size 4,096 B, sequential only. Mount CPU from process user and system ticks during writes. | 104.79 / 110.41 / 108.72 MiB/s and 6.04 / 5.99 / 6.09 efs-fuse CPU-s/GiB. | 685.24 / 804.71 / 829.72 MiB/s, no mount daemon. All 262,144 writes per round returned 4,096 B on both arms. | Local writes were faster in all three pairs. |
| K424 | `group-b-metadata.py K424 ROOT`. Eight readers made 16,384 verified 64 KiB reads each per layout after prefill. Relative rates use the shared file as 1. | Shared / one directory / eight directories in MiB/s. 1744.4/621.9/983.6, 1817.0/613.6/1032.5, 1689.9/574.3/979.7. Distinct/shared ratios 0.357/0.564, 0.338/0.568, 0.340/0.580. | 11573.8/12148.7/11970.0, 9832.5/9204.4/8315.5, 11293.5/11515.7/11064.7. Distinct/shared ratios 1.050/1.034, 0.936/0.846, 1.020/0.980. | Same-mount reads followed prefill and could use cache. The one-directory layout was slowest on EFS in all three pairs. |
| K277 | `group-b-metadata.py K277 ROOT`. 1,000 timestamp calls via `os.utime`, then 1,000 alternating mode calls. | Median timestamp / chmod µs 3629.570/2015.450, 3704.307/2166.303, 3622.514/2026.402. | 3.125/3.085, 3.135/3.095, 3.125/3.085. | All operations returned success on each arm. Timestamp medians exceeded mode medians on both. |

## Controlled K244 follow-up

The completed order was K244, then K222/K496/K401/K365/K366/K424/K277,
then the follow-up conditioning arm. The active K424/K277 batch finished
before the follow-up. No client rename/link workload ran between the
main K244 rounds and conditioning. The first conditioning arm added
30,000 successful alternating renames to the prior 112,165 measured
rename/link calls. It took 133.947 s. The next arm did not start
because the member observer produced its after-CPU snapshot 32.965 s
after the request, beyond the client's 30 s handshake timeout. The
conditioner is retained as `fstor007/k244-control-conditioning-efs.jsonl`,
SHA-256 `03fb52f03654f75cfbba583777610104a34637ca6a90795a1310d762d7bdaa34`.

The timed sampler retry started from fresh paths on the same fixture.
The old probe had exited, so the retry conditioned the same process
that ran the new-directory arm. Before the retry, the measured EFS
rename/link count was 142,165, including the original 30,000 conditioning
renames. The fresh conditioning, new-directory, new-process and
after-idle EFS arms then each completed 30,000 calls. Their starting
counts were 142,165, 172,165, 202,165 and 232,165 respectively. The
new-process arm took 149.023 s, followed by 120.099 s idle and a
143.988 s after-idle arm. The local conditioning, new-directory
and new-process arms each completed 30,000 calls in 0.370, 0.362 and
0.372 s respectively.

Preflight chrony estimated a combined clock error of under 55 ms
from system-time offset, half root delay and root dispersion. The
sampler produced timestamped process ticks for members 04–06
locally on fcstor012, independently of client progress. I selected
one sample per second from the retained higher-rate log and bracketed
each client boundary with a ±55 ms clock guard. The observed bracket
spans were 1.002–2.004 s. Member CPU values are the lower and upper
deltas from these brackets. Mount CPU comes from direct boundary
reads of the mount process's user and system ticks.

| Arm | EFS calls before arm | EFS PID / starting directory entries | EFS latency first / last 100, ms | Local latency first / last 100, µs | Member CPU-s 04 / 05 / 06 | Mount CPU-s |
| --- | --- | --- | --- | --- | --- | --- |
| Fresh conditioning | 142,165 | 296895 / 1 | 3.108 / 5.717 | 6.736 / 7.176 | 59.44–60.10 / 91.86–93.03 / 55.14–55.88 | 5.63 |
| Same process, new directory | 172,165 | 296895 / 1 | 2.995 / 4.524 | 7.261 / 7.000 | 57.26–58.43 / 90.74–92.72 / 54.73–55.82 | 5.45 |
| New process, same directory | 202,165 | 420726 / 1 | 4.644 / 3.963 | 8.243 / 7.676 | 63.37–64.10 / 93.79–94.96 / 58.64–59.30 | 5.66 |
| Same process and directory after 120.099 s idle | 232,165 | 420726 / 1 | 4.054 / 3.262 | 6.545 / 6.585 | 59.03–59.43 / 93.29–93.84 / 56.26–56.60 | 5.94 |

Each of the four arms recorded 30,000 successes on EFS and on the
local filesystem, with zero errno. The new-directory arm had the
lowest initial EFS median. The new-process and after-idle arms
started higher and ended lower. The single sequence does not
isolate a cause. The local PID was 556685 for conditioning and
new-directory, and 557203 for new-process and after-idle.

Raw arm files are `fstor007/k244-control-retry-{arm}-{efs,local}.jsonl`
alongside corresponding `.json` metadata, and CPU ticks are in
`fcstor012/k244-control-cpu-retry.jsonl`. SHA-256 of each arm, in
conditioning, new-directory, new-process and after-idle order:

- EFS `28040dfb8f2e4b21845eaf9c1ca473fcf529841590037e50fbe4e4fd8552aa71`,
  `58b5d8b737ab7d7a04468b751f1a7f9dfff43e9f54b8018813b2dd1c1c204b35`,
  `9672e73910fc3f67be32bdeb0aec8a1683c9675955474d3c726b57d330dada40`,
  `c3fb471a979505a86d55fd38cd36c6b39d9ed652bb9e295e8951a41b448cdacc`.
- Local `1dac55cf8e0d155f164f3aa14c638c7ee6fd5150421c393718cbd3650f5cd450`,
  `b89b673ab68e03d8902479cd7f6cde597045a904ae433e3a4d2a62ecabaedce0`,
  `d80e3cfbba1a1ef09d7e2c41fc7f7c253bd6ebf3905b2aa35d0ebcd2c8826a51`,
  `b42104d7c7f4c9b83b284c89affcecb0b9752929742f43bf4f7e60c955719b27`.

The shared ORCD socket temporarily prevented evidence collection.
The workload was left running. After access returned, the original
members and mount were still live, the local after-idle arm was complete,
and the raw records and CPU ticks were recovered.

## Connection, session and metadata counts

The first final-phase launcher exited after its initial idle snapshot
because its shell helper returned the status of the file-existence
test. The restarted launcher used fresh observer paths and started
the previously unreached rows. No K460 write or additional mount from
the first launcher needed repeating.

| Row | Check | EFS, rounds 1 / 2 / 3 | Local | Comparison |
| --- | --- | --- | --- | --- |
| K460 | Member `ss -Htn state established` on ports 32779–32781. Static snapshots filtered to fstor007 peer IP 10.1.4.127. | One idle mount 1/1/1 in every round. Two mounts, sampled after writing, 65/64/61, 64/65/61, 65/64/61. Four mounts 4/4/4 in every round. During the 1 GiB write probe, all-peer per-port ranges were 32–75/36–92/23–66, 62–74/91–97/60–66, and 61–75/79–98/56–64 from 10/10/11 samples. Mount-only write-time count NOTRUN because the sampler discarded peer addresses and totals include member-to-member sockets. | Same 1 GiB write succeeded in each round, with no EFS member connection. | The two-mount snapshots were taken earlier in the postwrite interval than the four-mount snapshots. The counts do not isolate scaling with mount count. |
| K435 | Three sets of 50 mounts on the same auxiliary path, with `scripts/client.sh stop` each time and no forced stop. Count regular UUID-named files in each member store's `meta/put-session`. | Seals were 12→62, 62→112, and 112→162 on **each** of members 04–06. All 150 mount-and-stop cycles completed. | No EFS session or seal directory on the local filesystem. | Net growth was one seal per stopped session per member. |

### K362 and K368 allocation

The probe was `python3 -u group-b-metadata.py {empty,small} ROOT`
for 100,000 empty files and 10,000 files of 4,096 bytes, on both EFS
and local XFS. The initial observer used `du -sB1` on each whole
store and its `mdraft` subdirectory. During the first after-small
scan, live data paths disappeared during traversal and `du` failed.
The partial scan stayed in the evidence directory. Its incomplete
whole-store delta is NOTRUN. No application syscall failure was
reported and no workload was repeated.

The later observer read each member's `mdraft` allocated bytes only
using `du -sB1` and recorded `efs-mgmt status` for quota checks.
Round one's replacement after-small read is delayed, and is
reported outside the timely comparison. Allocation deltas include
any concurrent internal storage activity during the sample window.
Local directory allocations describe the direct filesystem and have
no `mdraft` counterpart. Times below are UTC sample completion
timestamps on fcstor012.

| Scope and workload | UTC before → after | Δ allocated bytes on 04 / 05 / 06 | Δ bytes per completed file on 04 / 05 / 06 |
| --- | --- | --- | --- |
| Round 1 full store, empty | 22:30:30.394 → 22:38:30.637 | 192,233,472 / 192,249,856 / 192,299,008 | 1,922.33 / 1,922.50 / 1,922.99 |
| Round 1 full store, 4 KiB | 22:38:30.637 → 22:40:30.063 (partial scan) | NOTRUN, complete comparable snapshot unavailable | NOTRUN |
| Round 1 `mdraft`, empty | 22:30:30.394 → 22:38:30.637 | 192,233,472 / 192,249,856 / 192,299,008 | 1,922.33 / 1,922.50 / 1,922.99 |
| Round 2 `mdraft`, empty | 22:45:09.314 → 22:53:09.700 | 205,721,600 / 205,762,560 / 205,721,600 | 2,057.22 / 2,057.63 / 2,057.22 |
| Round 3 `mdraft`, empty | 22:55:40.045 → 23:03:40.432 | 208,539,648 / 208,568,320 / 208,531,456 | 2,085.40 / 2,085.68 / 2,085.31 |
| Round 2 `mdraft`, 4 KiB | 22:53:09.700 → 22:55:09.879 | 22,269,952 / 22,265,856 / 22,265,856 | 2,227.00 / 2,226.59 / 2,226.59 |
| Round 3 `mdraft`, 4 KiB | 23:03:40.432 → 23:05:40.612 | 23,552,000 / 23,543,808 / 23,539,712 | 2,355.20 / 2,354.38 / 2,353.97 |

Full-store samples in rounds 2–3 were NOTRUN because the revised
observer measured `mdraft` only. The delayed round-one `mdraft`
after-small snapshot at 22:44:39.142 was 1,086,312,448 /
1,086,390,272 / 1,086,308,352 allocated bytes. Compared with its
22:38:30.637 `mdraft` baseline, that is +33,816,576 / +33,816,576 /
+33,820,672 B, or 3,381.66 / 3,381.66 / 3,382.07 B per file over the
longer window. No timely three-member `mdraft` after-small sample is
available for round one.

The final observer status showed three members up, zero degraded
chunks and segments, and 14,430,101,504 bytes of quota available per
member. The primary mount and three member stores stayed live for
review. No Group C handover occurred.

Each round on each arm recorded 100,000 successful empty-file creates
and 10,000 successful 4,096-byte writes, with zero recorded errno.
Local allocations were 3,792,896 B per empty-file directory (37.93 B
per created file) and 41,361,408 B per small-file directory (4,136.14 B
per file) in all three rounds. These totals include user data and
directory allocation and do not measure the same scope as `mdraft`.

Metadata raw file hashes (SHA-256) under the retained fstor007 evidence
directory:

- `K362-K368-empty-efs-1.jsonl` `3b34923eef7d758ef89074a1b43d5739d4dfeaf316dc15c7b98aee89a2b663f5`
- `K362-K368-empty-efs-2.jsonl` `3a793863107ee87d931a6fa1afabfc6ae62cb487c9704cbcaaf17828e1d69b60`
- `K362-K368-empty-efs-3.jsonl` `6b94bb1d12e6eed042c5a7d57b1931b49029e6c82457cf7a58b142c5aeccff17`
- `K362-K368-empty-local-1.jsonl` `29ba75ccb57aabfa23ae57bcef638d6c559cdc5b490ece18fa9de3acff20b150`
- `K362-K368-empty-local-2.jsonl` `ebf556ef49b511a9bd163c5cf1b2a476cc75c060d294466e46ace0848e8dad56`
- `K362-K368-empty-local-3.jsonl` `563a58a4510bd170f6b4c34998cfe847db2dbfb124983ff40f8adf8b7ecc37e5`
- `K362-K368-small-efs-1.jsonl` `c5db5a087b47e0d22b8935d20326a57965bb6cae9ac1333206241489efd456a1`
- `K362-K368-small-efs-2.jsonl` `e8282aef030b392aa75b9413cf63f52fed490662d153dbf7195fa5498f4c3567`
- `K362-K368-small-efs-3.jsonl` `e4a723be30f14d6851f712f46d17f2e96745815b227e917fd1f1b753c310dd1d`
- `K362-K368-small-local-1.jsonl` `7f051ca8ace53023ec9c7792f7fb508fa596816e941e6b66fa1fd268b370d9ac`
- `K362-K368-small-local-2.jsonl` `5d72b1acadad7e3b0a00f3a318119083a90afc5bc0258d7e48cfe372a7ad3a0b`
- `K362-K368-small-local-3.jsonl` `813e0a50ca940d08c4eadb9d5482b853b007e06467436d5bb2d94352e5604c64`

K521 random writes were NOTRUN as assigned. All host evidence and
run directories remain in place. Host-local build trees were
`/tmp/astra-k-b-779-9c38d509.y4LrKm` (fcstor012) and
`/tmp/astra-k-b-779-9c38d509.HtugAg` (fstor007). The source archive
remains at `/home/erbmi1/efs/src/9c38d50927c6-astra/source.tar.gz`.
