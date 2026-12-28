# A11-PROOF-WRITE · K365 on real members

Measured December 18, 2026 on `7255fc82bc37651d458c1828ab8c6a61180e27d8`.

The live comparison uses plain devel, the exact historical K365 early
writeback patch, Gate16 and a largest-piece scheduling variant. The
two size rules were isolated measurement builds. No merge, push,
product defaults or ior were involved.

## Build and fixture

Base `7255fc82bc37651d458c1828ab8c6a61180e27d8`; plain native O3,
stock members and independent plain verification mount throughout.
Use the published `k365.diff` from the K365 Dec 14 report
(`/Users/mike/Documents/Codex/2026-12-14/you-are-codex-4-task-measure/outputs/k365.diff`),
SHA-256 `ab5dd0f7a288b1d9f251263766f278c32e06b689bc4bb635571522ca7795ee9f`.
It applied with `git apply --check` to this base. Gate16 adds
`len >= 16u * 1024u` to the two chunk-completion scheduling sites in that
patch. It uses the completing piece inside a chunk, not the originating
POSIX request size when a write crosses a chunk boundary.

All results use fcstor004 as the client and fcstor011–013 as three separate
EPYC 7402P storage members, single writable XFS/NVMe slot per member,
default 128 KiB chunks and 2+1 stripes, private libfuse 3.18.3,
buffered client file operations and direct fragment storage. TCP uses
`/data1/09` and port 24711, RDMA uses `/data1/10` and port 24712.
All four `mlx5_2` ports were InfiniBand PORT_ACTIVE at preflight.
TCP and RDMA have distinct fresh stores and their results are compared
within each transport. Reported rates use 256 GiB quota per member.

Two initial TCP fixture attempts had no I/O samples. The first formatted
before election and returned `EFS_ERR_NOT_PRIMARY`. The second used a
case-sensitive readiness check that missed the uppercase LEADER status.
The measurement started after correcting the fixture readiness logic.
No workload or oracle was relaxed.

## Workload and counters

Each arm writes 1 GiB aggregate split evenly into one file per writer,
with one/four/eight simultaneous writers. Each file issues the stated
sequential write size and one final fsync. Throughput includes file close.
A separate plain reader mount hashes and verifies every byte before
that trial's own paths are unlinked. The 4 KiB tests alternate
plain–K365–Gate16 and Gate16–K365–plain within each five-round cell.
Other sizes alternate plain–candidate and candidate–plain. Fsync p50/p95/p99
use the nearest observed rank over individual files. With one writer, five
samples leave p95 and p99 at the observed maximum.

Commits are summed leader progress per group (max observed across members
per group) between pre-write and post-write snapshots, including unrelated
background commits in the isolated cluster. Member `io-stats` records
successful PUT and GET payload bytes. A separately instrumented run counts
distinct piece-completed chunk observations, early reclaim claims and
record-bearing REPORT invocations at the client serialization boundary.
Claims count scheduling attempts. REPORT invocation counts exclude retries
below the observed client call boundary. Timing results come from the
uninstrumented clients.

## Priority 4 KiB result

Both transports completed 45 timing arms and nine diagnostic arms with
full second-mount verification and zero logged degraded acknowledgements.
On TCP, K365's median paired throughput losses were 8.95%, 6.28% and 22.82%
at one, four and eight writers. All exceeded the plain min-to-max spread.
On RDMA the corresponding paired losses were 30.74%, 18.96% and 29.52%.
The median-rate separation exceeded the plain spread at four and eight
writers. The one-writer RDMA absolute median separation was within its
wider plain spread. Gate16's median rates were within the matching plain
spread in all six size/stream/transport cells. No timing comparison crosses
transports. Observed summed RDMA data-frame receive-byte deltas across the
three members were 1,676,186,249–1,722,432,212 per timing arm.

With eight writers, exact K365 lowered final fsync p95 from 332.24 to
17.37 ms on TCP and from 328.20 to 18.09 ms on RDMA while it increased
total completion time. Gate16 returned final fsync tails near plain.

Each diagnostic row had 262,144 calls and one GiB of logical writes.
The diagnostic early scheduling trace recorded about one claim per
128 KiB chunk in K365, and zero in plain and Gate16. At eight writers,
TCP REPORT invocations/GiB went from 167 to 2,423 with nearly unchanged
records (8,196 to 8,195); RDMA went from 148 to 2,455 (8,194 to 8,195
records). Per write this is TCP 0.000637 to 0.009243 REPORTs and
RDMA 0.000565 to 0.009365. The diagnostic Raft commit deltas per write
were TCP 0.010159 to 0.074265 and RDMA 0.010433 to 0.077755. Timed
per-GiB commit medians are in the table. PUT payload changed by less than
0.5% in the diagnostic eight-writer cells. This shows that the candidate
split about the same publication records across more metadata exchanges.
Commit deltas include ticket operations and background commits, so
the additional entries cannot all be attributed to REPORT. The diagnostic
did not separately count hash calls or measure time inside each RPC.

Beyond-spread compares the absolute median change from plain with max minus
min of the five corresponding plain rates. The timing and instrumentation
arms are separate scratch builds.

| Transport | Phase | Request | Writers | Arm | Rounds | GiB/s median [min, max] | Paired vs plain | Beyond plain spread | fsync p50/p95/p99 ms | Commits/GiB median | Degraded ACK log count |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| rdma | first4 | 4096 | 1 | plain | 5 | 0.142 [0.125, 0.159] | +0.0% | — | 105.49/268.19/268.19 | 1747 | 0 |
| rdma | first4 | 4096 | 1 | k365 | 5 | 0.110 [0.090, 0.128] | -30.7% | within spread | 11.22/59.77/59.77 | 11651 | 0 |
| rdma | first4 | 4096 | 1 | gate16 | 5 | 0.140 [0.135, 0.176] | +0.1% | within spread | 148.29/294.44/294.44 | 1757 | 0 |
| rdma | first4 | 4096 | 4 | plain | 5 | 0.303 [0.283, 0.311] | +0.0% | — | 292.66/477.41/496.05 | 2528 | 0 |
| rdma | first4 | 4096 | 4 | k365 | 5 | 0.246 [0.241, 0.248] | -19.0% | loss | 12.70/15.90/17.11 | 16266 | 0 |
| rdma | first4 | 4096 | 4 | gate16 | 5 | 0.293 [0.278, 0.308] | -5.1% | within spread | 289.94/462.70/614.00 | 2518 | 0 |
| rdma | first4 | 4096 | 8 | plain | 5 | 0.311 [0.304, 0.318] | +0.0% | — | 188.18/328.20/337.42 | 2774 | 0 |
| rdma | first4 | 4096 | 8 | k365 | 5 | 0.218 [0.212, 0.224] | -29.5% | loss | 12.35/18.09/19.25 | 19786 | 0 |
| rdma | first4 | 4096 | 8 | gate16 | 5 | 0.311 [0.297, 0.322] | -2.2% | within spread | 201.32/344.34/408.60 | 2858 | 0 |
| tcp | first4 | 4096 | 1 | plain | 5 | 0.193 [0.188, 0.196] | +0.0% | — | 115.83/131.48/131.48 | 1800 | 0 |
| tcp | first4 | 4096 | 1 | k365 | 5 | 0.175 [0.170, 0.199] | -8.9% | loss | 9.15/11.04/11.04 | 12155 | 0 |
| tcp | first4 | 4096 | 1 | gate16 | 5 | 0.196 [0.191, 0.203] | +2.0% | within spread | 139.01/215.15/215.15 | 1750 | 0 |
| tcp | first4 | 4096 | 4 | plain | 5 | 0.305 [0.304, 0.312] | +0.0% | — | 384.84/466.63/476.28 | 2360 | 0 |
| tcp | first4 | 4096 | 4 | k365 | 5 | 0.289 [0.285, 0.296] | -6.3% | loss | 11.46/15.90/19.43 | 15022 | 0 |
| tcp | first4 | 4096 | 4 | gate16 | 5 | 0.309 [0.307, 0.317] | +1.4% | within spread | 368.54/477.71/519.34 | 2307 | 0 |
| tcp | first4 | 4096 | 8 | plain | 5 | 0.325 [0.322, 0.327] | +0.0% | — | 212.36/332.24/372.84 | 2586 | 0 |
| tcp | first4 | 4096 | 8 | k365 | 5 | 0.251 [0.247, 0.252] | -22.8% | loss | 11.98/17.37/18.83 | 19549 | 0 |
| tcp | first4 | 4096 | 8 | gate16 | 5 | 0.321 [0.319, 0.324] | -1.2% | within spread | 223.46/347.54/374.88 | 2549 | 0 |

| Transport | Writers | Arm | Write calls | Piece-completed chunks | Early claims | Record REPORTs | REPORT records | Commits | PUT payload bytes |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| tcp | 1 | plain | 262144 | 8192 | 0 | 167 | 8192 | 1733 | 1610612736 |
| tcp | 1 | k365 | 262144 | 8192 | 8192 | 460 | 8192 | 12290 | 1616904192 |
| tcp | 1 | gate16 | 262144 | 8192 | 0 | 161 | 8192 | 1755 | 1610612736 |
| tcp | 4 | plain | 262144 | 8192 | 0 | 129 | 8192 | 2338 | 1610612736 |
| tcp | 4 | k365 | 262144 | 8192 | 8191 | 994 | 8200 | 14870 | 1617887232 |
| tcp | 4 | gate16 | 262144 | 8192 | 0 | 133 | 8192 | 2262 | 1610612736 |
| tcp | 8 | plain | 262144 | 8191 | 0 | 167 | 8196 | 2663 | 1611399168 |
| tcp | 8 | k365 | 262144 | 8192 | 8189 | 2423 | 8195 | 19468 | 1617494016 |
| tcp | 8 | gate16 | 262144 | 8190 | 0 | 153 | 8194 | 2438 | 1611005952 |
| rdma | 1 | plain | 262144 | 8192 | 0 | 146 | 8192 | 1693 | 1610612736 |
| rdma | 1 | k365 | 262144 | 8192 | 8190 | 433 | 8196 | 11945 | 1616707584 |
| rdma | 1 | gate16 | 262144 | 8192 | 0 | 155 | 8192 | 1783 | 1610612736 |
| rdma | 4 | plain | 262144 | 8192 | 0 | 122 | 8192 | 2485 | 1610612736 |
| rdma | 4 | k365 | 262144 | 8192 | 8191 | 1069 | 8195 | 15885 | 1617690624 |
| rdma | 4 | gate16 | 262144 | 8192 | 0 | 135 | 8192 | 2604 | 1610612736 |
| rdma | 8 | plain | 262144 | 8192 | 0 | 148 | 8194 | 2735 | 1611005952 |
| rdma | 8 | k365 | 262144 | 8192 | 8187 | 2455 | 8195 | 20383 | 1617690624 |
| rdma | 8 | gate16 | 262144 | 8192 | 0 | 136 | 8192 | 2615 | 1610612736 |

## Reproduction

1. Check out fcstor004 as client and fcstor011–013 as members. Verify the
   exact numbered slot mounts, emptiness, ownership, IPv4 addresses, and
   active `mlx5_2` devices. Use only a private fresh store per measured
   transport and a separate private store for each fault scenario.
2. Create `source-build.tar.gz` with
   `git archive --format=tar.gz 7255fc82bc37651d458c1828ab8c6a61180e27d8 Makefile src include deps scripts/deps`.
   Stage the tarball and original `k365.diff` in
   `/tmp/efs/logs/7255fc82bc37/a11_proof_write_1218` on fcstor004.
   Start `build-min.sh` there in screen. It builds stock once, copies its
   tree into the worker's candidate build tree, applies the original diff,
   and then builds the Gate16 cut. Both source trees are private task trees.
3. Run `python3 scripts/evidence/a11_proof_write/live.py ORCD_WRAPPER HELPER RAW first4 tcp rdma`.
   `HELPER` is the tested reusable Connection implementation in
   `scripts/evidence/a11_frag_settled_live.py` at A11-FRAG commit
   `23aab45e43a1e74fdc9b9e776ba73fa85f8996cf`. Use `decision tcp rdma`
   for the matched Gate16 16/64/100 KiB cells and `rest tcp rdma` for
   128 KiB and 1 MiB. Each invocation starts and tears down its own fixture.
   Use a distinct `--attempt` for recovery from a preflight failure.
   `python3 scripts/evidence/a11_proof_write/table.py RAW/*.jsonl` rebuilds
   the comparison tables from completed runs.

Raw checkpoint evidence and the binary fingerprints are in
`/Users/mike/Documents/Codex/2026-12-18/you-are-sol-frag-assigned-a11/work/a11_proof_write/raw`.
The larger request sizes and fault cases are pending at this checkpoint.

## 16 KiB Gate16 comparison

Both transports completed 45 timing arms and nine separately instrumented
arms. Second-mount byte verification passed for every arm and no degraded
acknowledgements were logged. Gate16 beat plain by more than plain spread
at all three writer counts on both transports. One-writer Gate16 median
was 10.5% below exact K365 on TCP and 15.5% below on RDMA. Each difference
was smaller than the corresponding full K365 spread, but both medians
were below K365's observed minimum. Four- and eight-writer Gate16 medians
fell inside the exact-K365 ranges on both transports.

Sixteen KiB restored piece-completion claims in both variants. For example,
the eight-writer diagnostic arms recorded 8,125 K365 and 8,010 Gate16
claims per GiB on TCP, and 7,866 and 7,879 on RDMA. Each diagnostic
arm made 65,536 POSIX writes per GiB. Timing and diagnostic fixtures were
fresh, with the same hosts, transport, numbered slot, build family and
coverage. REPORT counts are separately instrumented one-round observations,
placed next to the timed commit medians. No throughput number comes from
the instrumented arms.

| Transport | Phase | Request | Writers | Arm | Rounds | GiB/s median [min, max] | Paired vs plain | Beyond plain spread | fsync p50/p95/p99 ms | Commits/GiB median | Diagnostic REPORTs/GiB | Degraded ACK log count |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| rdma | first16 | 16384 | 1 | plain | 5 | 0.162 [0.152, 0.170] | +0.0% | — | 890.08/1077.04/1077.04 | 1530 | 108 | 0 |
| rdma | first16 | 16384 | 1 | k365 | 5 | 0.369 [0.340, 0.408] | +117.6% | gain | 13.80/58.41/58.41 | 5218 | 141 | 0 |
| rdma | first16 | 16384 | 1 | gate16 | 5 | 0.312 [0.287, 0.441] | +93.2% | gain | 16.18/17.98/17.98 | 6126 | 156 | 0 |
| rdma | first16 | 16384 | 4 | plain | 5 | 0.432 [0.428, 0.440] | +0.0% | — | 330.88/503.46/549.58 | 2664 | 123 | 0 |
| rdma | first16 | 16384 | 4 | k365 | 5 | 0.671 [0.666, 0.687] | +54.4% | gain | 205.55/257.81/266.37 | 3194 | 105 | 0 |
| rdma | first16 | 16384 | 4 | gate16 | 5 | 0.673 [0.657, 0.678] | +55.9% | gain | 159.46/247.66/289.00 | 3008 | 103 | 0 |
| rdma | first16 | 16384 | 8 | plain | 5 | 0.512 [0.499, 0.526] | +0.0% | — | 243.86/416.28/453.65 | 3047 | 155 | 0 |
| rdma | first16 | 16384 | 8 | k365 | 5 | 0.587 [0.573, 0.619] | +12.7% | gain | 104.72/245.01/340.23 | 3492 | 240 | 0 |
| rdma | first16 | 16384 | 8 | gate16 | 5 | 0.596 [0.568, 0.682] | +16.4% | gain | 49.30/288.05/309.57 | 5397 | 241 | 0 |
| tcp | first16 | 16384 | 1 | plain | 5 | 0.172 [0.168, 0.196] | +0.0% | — | 1077.54/1163.70/1163.70 | 1543 | 105 | 0 |
| tcp | first16 | 16384 | 1 | k365 | 5 | 0.394 [0.372, 0.418] | +124.7% | gain | 16.11/22.81/22.81 | 4997 | 161 | 0 |
| tcp | first16 | 16384 | 1 | gate16 | 5 | 0.353 [0.341, 0.372] | +105.1% | gain | 15.58/20.81/20.81 | 6160 | 185 | 0 |
| tcp | first16 | 16384 | 4 | plain | 5 | 0.381 [0.375, 0.391] | +0.0% | — | 368.92/713.28/716.33 | 2395 | 113 | 0 |
| tcp | first16 | 16384 | 4 | k365 | 5 | 0.620 [0.606, 0.637] | +62.1% | gain | 209.95/272.57/291.04 | 2506 | 137 | 0 |
| tcp | first16 | 16384 | 4 | gate16 | 5 | 0.608 [0.603, 0.631] | +59.4% | gain | 195.01/257.54/280.12 | 2533 | 120 | 0 |
| tcp | first16 | 16384 | 8 | plain | 5 | 0.447 [0.432, 0.451] | +0.0% | — | 269.61/513.00/528.18 | 2662 | 138 | 0 |
| tcp | first16 | 16384 | 8 | k365 | 5 | 0.580 [0.535, 0.596] | +30.1% | gain | 196.60/311.51/449.48 | 3602 | 405 | 0 |
| tcp | first16 | 16384 | 8 | gate16 | 5 | 0.590 [0.573, 0.600] | +32.7% | gain | 244.09/314.49/393.97 | 3513 | 347 | 0 |


| Transport | Request | Writers | Plain median | K365 median [min, max] | Gate16 median | Gate vs K365 | Difference ≤ K365 spread | Inside K365 range |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| rdma | 16384 | 1 | 0.162 | 0.369 [0.340, 0.408] | 0.312 | -15.5% | yes | no |
| rdma | 16384 | 4 | 0.432 | 0.671 [0.666, 0.687] | 0.673 | +0.3% | yes | yes |
| rdma | 16384 | 8 | 0.512 | 0.587 [0.573, 0.619] | 0.596 | +1.6% | yes | yes |
| tcp | 16384 | 1 | 0.172 | 0.394 [0.372, 0.418] | 0.353 | -10.5% | yes | no |
| tcp | 16384 | 4 | 0.381 | 0.620 [0.606, 0.637] | 0.608 | -1.9% | yes | yes |
| tcp | 16384 | 8 | 0.447 | 0.580 [0.535, 0.596] | 0.590 | +1.8% | yes | yes |
| Transport | Request | Writers | Arm | Write calls | Piece-completed chunks | Early claims | Record REPORTs | REPORT records | Commits | PUT payload bytes |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| tcp | 16384 | 1 | plain | 65536 | 8192 | 0 | 105 | 8192 | 1520 | 1610612736 |
| tcp | 16384 | 1 | k365 | 65536 | 8192 | 8168 | 161 | 8194 | 5962 | 1614151680 |
| tcp | 16384 | 1 | gate16 | 65536 | 8192 | 8160 | 185 | 8192 | 7093 | 1612578816 |
| tcp | 16384 | 4 | plain | 65536 | 8192 | 0 | 113 | 8192 | 2244 | 1610612736 |
| tcp | 16384 | 4 | k365 | 65536 | 8191 | 7921 | 137 | 8194 | 2474 | 1611005952 |
| tcp | 16384 | 4 | gate16 | 65536 | 8191 | 7958 | 120 | 8193 | 2431 | 1611005952 |
| tcp | 16384 | 8 | plain | 65536 | 8187 | 0 | 138 | 8202 | 2617 | 1612578816 |
| tcp | 16384 | 8 | k365 | 65536 | 8192 | 8125 | 405 | 8195 | 4119 | 1611988992 |
| tcp | 16384 | 8 | gate16 | 65536 | 8192 | 8010 | 347 | 8216 | 3943 | 1613365248 |
| rdma | 16384 | 1 | plain | 65536 | 8192 | 0 | 108 | 8192 | 1547 | 1610612736 |
| rdma | 16384 | 1 | k365 | 65536 | 8192 | 8136 | 141 | 8194 | 7053 | 1614938112 |
| rdma | 16384 | 1 | gate16 | 65536 | 8192 | 8146 | 156 | 8192 | 9158 | 1616904192 |
| rdma | 16384 | 4 | plain | 65536 | 8192 | 0 | 123 | 8192 | 3091 | 1610612736 |
| rdma | 16384 | 4 | k365 | 65536 | 8192 | 7721 | 105 | 8192 | 3545 | 1610612736 |
| rdma | 16384 | 4 | gate16 | 65536 | 8192 | 8035 | 103 | 8192 | 3197 | 1611005952 |
| rdma | 16384 | 8 | plain | 65536 | 8185 | 0 | 155 | 8200 | 3307 | 1612185600 |
| rdma | 16384 | 8 | k365 | 65536 | 8192 | 7866 | 240 | 8192 | 4251 | 1610612736 |
| rdma | 16384 | 8 | gate16 | 65536 | 8191 | 7879 | 241 | 8196 | 3995 | 1611595776 |

## 64 and 100 KiB Gate16 decision

All 180 timing arms and 36 separately instrumented arms passed byte-for-byte
verification from the second plain mount. Healthy trials logged zero
degraded acknowledgements. Both candidate arms beat plain beyond its
observed spread in each measured cell.

At 64 KiB, Gate16's median was inside the exact-K365 range at every
writer count on both transports. At 100 KiB it was inside that range at
four and eight writers, but below the minimum at one writer on both
transports. TCP one writer went 0.170 plain, 0.637 exact K365 and
0.530 Gate16 GiB/s. The 16.9% Gate16 drop from K365 exceeded the
K365 spread. RDMA went 0.180, 0.656 and 0.533 GiB/s. The 18.7% gap
put the gate below the K365 minimum, though it was smaller than the
full width of the wider K365 range. Thus the 100 KiB one-writer result
does not establish preservation of the full K365 gain.

Only the two range-completion predicates in `src/client/write.c` differ
between Gate16 and exact K365. Both add an inclusive 16 KiB threshold
on the piece that completes the chunk. There is no additional scheduling,
REPORT, ticket, or configuration change. The traced build source hashes
were `70388c2cce76a67e4960fcbc62234ee5d27e96423a12841f3a85df3ad7a39765`
(K365) and `2fff819ae074119b2d51c545ce6d73078f9ab7af4182a422f927695d85b93730`
(Gate16), independently reconstructed and matched to the build backups.

At 16 KiB, exact-length completing pieces qualify and the one-writer
early-claim totals in K365 and Gate16 were nearly identical on both
transports. The one-writer timing gap therefore does not demonstrate
exclusion at equality. The timed commit totals and separately sampled
REPORT invocation counts were higher under Gate16 there. The tests did
not isolate why the timing and grouping differed among already eligible
claims.

At 100 KiB, write and chunk boundaries can leave 4, 8 or 12 KiB finishing
pieces. The aligned sequential one-writer workload presents 983 such
pieces per GiB by geometry. Observed one-writer early claims fell from
8,175 to 7,209 on TCP and 8,137 to 7,204 on RDMA. Median final fsync
increased from 93.32 to 221.73 ms on TCP and from 73.91 to 221.40 ms
on RDMA. The claim reduction and longer tails are consistent with the
cut deferring some completed chunks. In the separate RDMA diagnostic
arm, REPORT invocations went down (89 to 24), so extra REPORT calls
do not explain this particular large-write loss.

| Transport | Phase | Request | Writers | Arm | Rounds | GiB/s median [min, max] | Paired vs plain | Beyond plain spread | fsync p50/p95/p99 ms | Commits/GiB median | Diagnostic REPORTs/GiB | Degraded ACK log count |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| rdma | decision | 65536 | 1 | plain | 5 | 0.179 [0.177, 0.200] | +0.0% | — | 881.46/983.30/983.30 | 1513 | 102 | 0 |
| rdma | decision | 65536 | 1 | k365 | 5 | 0.596 [0.547, 0.687] | +233.4% | gain | 35.22/121.89/121.89 | 2750 | 84 | 0 |
| rdma | decision | 65536 | 1 | gate16 | 5 | 0.559 [0.530, 0.675] | +212.6% | gain | 22.22/85.48/85.48 | 3153 | 62 | 0 |
| rdma | decision | 65536 | 4 | plain | 5 | 0.472 [0.458, 0.490] | +0.0% | — | 345.74/555.12/692.59 | 2667 | 117 | 0 |
| rdma | decision | 65536 | 4 | k365 | 5 | 0.672 [0.664, 0.693] | +44.0% | gain | 146.23/350.69/387.08 | 2787 | 61 | 0 |
| rdma | decision | 65536 | 4 | gate16 | 5 | 0.667 [0.653, 0.672] | +41.4% | gain | 124.35/335.52/343.94 | 2843 | 66 | 0 |
| rdma | decision | 65536 | 8 | plain | 5 | 0.575 [0.557, 0.601] | +0.0% | — | 268.98/570.92/705.20 | 2938 | 124 | 0 |
| rdma | decision | 65536 | 8 | k365 | 5 | 0.678 [0.659, 0.684] | +15.1% | gain | 179.07/330.42/373.48 | 3218 | 87 | 0 |
| rdma | decision | 65536 | 8 | gate16 | 5 | 0.662 [0.598, 0.703] | +16.1% | gain | 188.28/363.17/422.66 | 2924 | 98 | 0 |
| rdma | decision | 102400 | 1 | plain | 5 | 0.180 [0.148, 0.195] | +0.0% | — | 832.33/1297.61/1297.61 | 1613 | 99 | 0 |
| rdma | decision | 102400 | 1 | k365 | 5 | 0.656 [0.558, 0.697] | +257.1% | gain | 73.91/146.75/146.75 | 2482 | 89 | 0 |
| rdma | decision | 102400 | 1 | gate16 | 5 | 0.533 [0.514, 0.594] | +230.1% | gain | 221.40/305.94/305.94 | 2735 | 24 | 0 |
| rdma | decision | 102400 | 4 | plain | 5 | 0.474 [0.400, 0.493] | +0.0% | — | 387.37/559.88/842.29 | 2750 | 106 | 0 |
| rdma | decision | 102400 | 4 | k365 | 5 | 0.665 [0.650, 0.696] | +41.2% | gain | 188.41/341.05/355.09 | 2911 | 49 | 0 |
| rdma | decision | 102400 | 4 | gate16 | 5 | 0.654 [0.611, 0.671] | +41.1% | gain | 199.37/294.09/386.99 | 2760 | 42 | 0 |
| rdma | decision | 102400 | 8 | plain | 5 | 0.578 [0.566, 0.596] | +0.0% | — | 259.96/502.02/588.82 | 3023 | 119 | 0 |
| rdma | decision | 102400 | 8 | k365 | 5 | 0.669 [0.656, 0.692] | +16.1% | gain | 193.79/346.60/415.02 | 2986 | 72 | 0 |
| rdma | decision | 102400 | 8 | gate16 | 5 | 0.659 [0.560, 0.670] | +13.1% | gain | 223.81/394.48/450.07 | 3145 | 73 | 0 |
| tcp | decision | 65536 | 1 | plain | 5 | 0.179 [0.171, 0.187] | +0.0% | — | 1068.97/1081.20/1081.20 | 1515 | 100 | 0 |
| tcp | decision | 65536 | 1 | k365 | 5 | 0.634 [0.606, 0.641] | +254.4% | gain | 92.47/128.49/128.49 | 1832 | 31 | 0 |
| tcp | decision | 65536 | 1 | gate16 | 5 | 0.607 [0.575, 0.622] | +237.1% | gain | 85.64/266.89/266.89 | 1915 | 53 | 0 |
| tcp | decision | 65536 | 4 | plain | 5 | 0.396 [0.391, 0.405] | +0.0% | — | 449.53/582.93/615.97 | 2324 | 117 | 0 |
| tcp | decision | 65536 | 4 | k365 | 5 | 0.626 [0.608, 0.646] | +59.9% | gain | 146.69/378.63/385.03 | 2180 | 65 | 0 |
| tcp | decision | 65536 | 4 | gate16 | 5 | 0.621 [0.601, 0.628] | +54.3% | gain | 190.51/368.88/384.16 | 2231 | 67 | 0 |
| tcp | decision | 65536 | 8 | plain | 5 | 0.490 [0.475, 0.501] | +0.0% | — | 302.76/607.13/730.45 | 2762 | 134 | 0 |
| tcp | decision | 65536 | 8 | k365 | 5 | 0.602 [0.540, 0.617] | +21.2% | gain | 208.44/452.57/458.26 | 2572 | 90 | 0 |
| tcp | decision | 65536 | 8 | gate16 | 5 | 0.608 [0.601, 0.621] | +24.7% | gain | 256.23/385.13/408.07 | 2502 | 89 | 0 |
| tcp | decision | 102400 | 1 | plain | 5 | 0.170 [0.164, 0.178] | +0.0% | — | 1097.37/1168.05/1168.05 | 1609 | 99 | 0 |
| tcp | decision | 102400 | 1 | k365 | 5 | 0.637 [0.619, 0.651] | +275.1% | gain | 93.32/205.28/205.28 | 1762 | 24 | 0 |
| tcp | decision | 102400 | 1 | gate16 | 5 | 0.530 [0.512, 0.532] | +211.2% | gain | 221.73/252.42/252.42 | 2193 | 28 | 0 |
| tcp | decision | 102400 | 4 | plain | 5 | 0.392 [0.380, 0.396] | +0.0% | — | 422.07/799.81/826.40 | 2431 | 107 | 0 |
| tcp | decision | 102400 | 4 | k365 | 5 | 0.629 [0.593, 0.643] | +59.9% | gain | 186.00/352.30/421.58 | 2122 | 49 | 0 |
| tcp | decision | 102400 | 4 | gate16 | 5 | 0.604 [0.596, 0.645] | +58.5% | gain | 173.54/331.86/342.71 | 2117 | 36 | 0 |
| tcp | decision | 102400 | 8 | plain | 5 | 0.490 [0.468, 0.498] | +0.0% | — | 317.94/534.09/640.66 | 2684 | 129 | 0 |
| tcp | decision | 102400 | 8 | k365 | 5 | 0.622 [0.610, 0.632] | +28.3% | gain | 259.75/361.49/384.69 | 2421 | 71 | 0 |
| tcp | decision | 102400 | 8 | gate16 | 5 | 0.611 [0.598, 0.621] | +24.7% | gain | 239.58/346.62/368.11 | 2389 | 70 | 0 |


| Transport | Request | Writers | Plain median | K365 median [min, max] | Gate16 median | Gate vs K365 | Difference ≤ K365 spread | Inside K365 range |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| rdma | 65536 | 1 | 0.179 | 0.596 [0.547, 0.687] | 0.559 | -6.3% | yes | yes |
| rdma | 65536 | 4 | 0.472 | 0.672 [0.664, 0.693] | 0.667 | -0.8% | yes | yes |
| rdma | 65536 | 8 | 0.575 | 0.678 [0.659, 0.684] | 0.662 | -2.4% | yes | yes |
| rdma | 102400 | 1 | 0.180 | 0.656 [0.558, 0.697] | 0.533 | -18.7% | yes | no |
| rdma | 102400 | 4 | 0.474 | 0.665 [0.650, 0.696] | 0.654 | -1.8% | yes | yes |
| rdma | 102400 | 8 | 0.578 | 0.669 [0.656, 0.692] | 0.659 | -1.6% | yes | yes |
| tcp | 65536 | 1 | 0.179 | 0.634 [0.606, 0.641] | 0.607 | -4.2% | yes | yes |
| tcp | 65536 | 4 | 0.396 | 0.626 [0.608, 0.646] | 0.621 | -0.8% | yes | yes |
| tcp | 65536 | 8 | 0.490 | 0.602 [0.540, 0.617] | 0.608 | +1.1% | yes | yes |
| tcp | 102400 | 1 | 0.170 | 0.637 [0.619, 0.651] | 0.530 | -16.9% | no | no |
| tcp | 102400 | 4 | 0.392 | 0.629 [0.593, 0.643] | 0.604 | -3.9% | yes | yes |
| tcp | 102400 | 8 | 0.490 | 0.622 [0.610, 0.632] | 0.611 | -1.8% | yes | yes |
| Transport | Request | Writers | Arm | Write calls | Piece-completed chunks | Early claims | Record REPORTs | REPORT records | Commits | PUT payload bytes |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| tcp | 65536 | 1 | plain | 16384 | 8192 | 0 | 100 | 8192 | 1468 | 1610612736 |
| tcp | 65536 | 1 | k365 | 16384 | 8192 | 8182 | 31 | 8192 | 1777 | 1610612736 |
| tcp | 65536 | 1 | gate16 | 16384 | 8192 | 8171 | 53 | 8192 | 2104 | 1610809344 |
| tcp | 65536 | 4 | plain | 16384 | 8189 | 0 | 117 | 8195 | 2435 | 1611202560 |
| tcp | 65536 | 4 | k365 | 16384 | 8191 | 7978 | 65 | 8194 | 2001 | 1611202560 |
| tcp | 65536 | 4 | gate16 | 16384 | 8192 | 8017 | 67 | 8194 | 2040 | 1611399168 |
| tcp | 65536 | 8 | plain | 16384 | 8190 | 0 | 134 | 8197 | 2633 | 1611595776 |
| tcp | 65536 | 8 | k365 | 16384 | 8187 | 7724 | 90 | 8204 | 2516 | 1613168640 |
| tcp | 65536 | 8 | gate16 | 16384 | 8188 | 7625 | 89 | 8315 | 2687 | 1612185600 |
| tcp | 102400 | 1 | plain | 10486 | 8192 | 0 | 99 | 8192 | 1581 | 1610612736 |
| tcp | 102400 | 1 | k365 | 10486 | 8192 | 8175 | 24 | 8192 | 1863 | 1610612736 |
| tcp | 102400 | 1 | gate16 | 10486 | 8192 | 7209 | 28 | 8192 | 2244 | 1610612736 |
| tcp | 102400 | 4 | plain | 10488 | 8192 | 0 | 107 | 8192 | 2368 | 1610612736 |
| tcp | 102400 | 4 | k365 | 10488 | 8191 | 7911 | 49 | 8193 | 2034 | 1611595776 |
| tcp | 102400 | 4 | gate16 | 10488 | 8192 | 7099 | 36 | 8192 | 2277 | 1610809344 |
| tcp | 102400 | 8 | plain | 10488 | 8173 | 0 | 129 | 8211 | 2723 | 1616314368 |
| tcp | 102400 | 8 | k365 | 10488 | 8189 | 7840 | 71 | 8195 | 2338 | 1613561856 |
| tcp | 102400 | 8 | gate16 | 10488 | 8186 | 7075 | 70 | 8198 | 2418 | 1613955072 |
| rdma | 65536 | 1 | plain | 16384 | 8192 | 0 | 102 | 8192 | 1482 | 1610612736 |
| rdma | 65536 | 1 | k365 | 16384 | 8192 | 8044 | 84 | 8192 | 2926 | 1610809344 |
| rdma | 65536 | 1 | gate16 | 16384 | 8192 | 8099 | 62 | 8192 | 2868 | 1610809344 |
| rdma | 65536 | 4 | plain | 16384 | 8192 | 0 | 117 | 8192 | 2562 | 1610612736 |
| rdma | 65536 | 4 | k365 | 16384 | 8191 | 7989 | 61 | 8337 | 2773 | 1611399168 |
| rdma | 65536 | 4 | gate16 | 16384 | 8192 | 7863 | 66 | 8192 | 2897 | 1610809344 |
| rdma | 65536 | 8 | plain | 16384 | 8187 | 0 | 124 | 8202 | 2928 | 1612578816 |
| rdma | 65536 | 8 | k365 | 16384 | 8183 | 7756 | 87 | 8202 | 3156 | 1612775424 |
| rdma | 65536 | 8 | gate16 | 16384 | 8190 | 7701 | 98 | 8217 | 3188 | 1612775424 |
| rdma | 102400 | 1 | plain | 10486 | 8192 | 0 | 99 | 8192 | 1591 | 1610612736 |
| rdma | 102400 | 1 | k365 | 10486 | 8192 | 8137 | 89 | 8192 | 3106 | 1611202560 |
| rdma | 102400 | 1 | gate16 | 10486 | 8192 | 7204 | 24 | 8192 | 2612 | 1610612736 |
| rdma | 102400 | 4 | plain | 10488 | 8192 | 0 | 106 | 8192 | 2688 | 1610612736 |
| rdma | 102400 | 4 | k365 | 10488 | 8190 | 7972 | 49 | 8194 | 2806 | 1611399168 |
| rdma | 102400 | 4 | gate16 | 10488 | 8190 | 7084 | 42 | 8194 | 2748 | 1611595776 |
| rdma | 102400 | 8 | plain | 10488 | 8184 | 0 | 119 | 8200 | 2820 | 1612185600 |
| rdma | 102400 | 8 | k365 | 10488 | 8180 | 7544 | 72 | 8204 | 2932 | 1614348288 |
| rdma | 102400 | 8 | gate16 | 10488 | 8187 | 6973 | 73 | 8197 | 3044 | 1614151680 |

## Finishing-piece confirmation and functional fault cases

The one-writer completion logs counted all 8,192 pieces as exactly
16,384 bytes at the 16 KiB request size, on both transports and both
patched arms. The four one-writer 100 KiB traces each contained 327
4 KiB, 328 8 KiB and 328 12 KiB finishing pieces. These verify the
input to the threshold check independently of throughput and early-claim
counts. The histogram reducer is `scripts/evidence/a11_proof_write/piece_hist.sh`.

All four TCP functional runs passed on fresh disposable fcstor004 +
fcstor011–013 stores, with one 384 MiB file written in 64 KiB pieces.
Each used the respective trace-only candidate writer, a separate plain
reader mount, and base `7255fc82bc37651d458c1828ab8c6a61180e27d8`.
The failed-publication arms built members with `EFS_FAULTS=1` solely for
the existing single-record REPORT refusal trigger. Fault server SHA-256
`272f0014136464faa832fafe705d2311aa659b9ff43694e8e2c73f0ff36a1439`.
The stopped-member arms used stock members. No latency or throughput
figure was taken from these runs.

| Writer | Case | Fault evidence | Writer fsync | Second mount |
| --- | --- | --- | --- | --- |
| Exact K365 | REPORT refusal | Member logged one refusal of the file's chunk 1 | Success | 402,653,184 bytes exact by SHA-256 |
| Gate16 | REPORT refusal | Member logged one refusal of the file's chunk 1 | Success | 402,653,184 bytes exact by SHA-256 |
| Exact K365 | fcstor013 stopped | Early claim observed before stop; at least 2,930 degraded acknowledgements observed | Success | 402,653,184 bytes exact on the surviving pair |
| Gate16 | fcstor013 stopped | Early claim observed before stop; at least 124 degraded acknowledgements observed | Success | 402,653,184 bytes exact on the surviving pair |

The stopped-member counts are lower bounds from individual log lines and
the emitted rate-limit summary. The numbers are not a relative protection
or throughput comparison. The existing cap can leave markers from the
last partial second unsummarized. The REPORT-refusal cases logged zero
degraded acknowledgements.

Reproduce with `python3 scripts/evidence/a11_proof_write/fault_live.py ORCD_WRAPPER HELPER RAW`
after the timed fixtures are stopped. `HELPER` is the same connection
implementation as above. Each fault arm creates its own `/data1/09` run
directories. State latches require an observed completion-path claim before
the stopped member is taken down and before releasing the paused writer.
The private refusal marker is armed before writes and its consumption
is verified from member logs. All functional mounts and stores were torn
down. Fault cases were run over TCP. RDMA fault repetitions, which were
separate from the requested healthy transport comparison, were not run.

## Uncapped stopped-member counts

Each TCP arm wrote 402,653,184 bytes in 64 KiB requests on fcstor004
with plain members fcstor011–013 and base
`7255fc82bc37651d458c1828ab8c6a61180e27d8`. The writer paused at
1 MiB. The patched arms had an observed early claim before fcstor013
stopped, and plain used the same pause boundary. Each trial had a fresh
`/data1/09` store on every member and one run per arm. The only added
measurement in the writer was an atomic increment at entry to the
existing degraded ACK logger and a process-exit total. All fsyncs
succeeded. A separate plain mount verified every byte while fcstor013
remained stopped.

| Writer | Uncapped degraded ACKs | Final management degraded chunks | Physical two-fragment stripes |
| --- | ---: | ---: | ---: |
| Plain | 3072 | 3072 | 3072 |
| Exact K365 | 3064 | 3072 | 3064 |
| Gate16 | 3064 | 3072 | 3064 |

The physical census matched authoritative live chunk-map roles and
generations to the actual fragments on all three slots with the fcstor013 daemon
still down. Exactly the eight stripes in the 1 MiB prefix had a third
fragment on that member's disk for both candidates. The management
count describes degraded protection with the member unavailable.
The earlier 2,930 and 124 lower bounds came from the separate, capped log runs.
The first uncapped plain attempt also verified the bytes and emitted
3072 ACKs, but its management observer timed out. The table uses the
fresh three-arm run with both management and physical evidence.

Raw files under `work/a11_proof_write/raw/` match
`*-stopped-member-uncapped-census*`. Reproduce the scratch builds with
`followup-build.sh`, then use `fault_live.py ORCD_WRAPPER HELPER RAW --uncapped`.

## Largest contributing piece

This scratch variant changes the two K365 completion predicates to use a
flag for the maximum inserted piece across the current dirty range's
lifetime. It resets when the range list is empty, and a piece of at least
16 KiB sets it on insertion. This preserves eligibility across a short
finishing piece. A qualifying piece can also leave the range eligible
across later small writes or overwrites that replace its bytes. The
uniform sequential tests do not exercise mixed request sizes, overlapping
writes or requalification after retries.

TCP only, one writer on fcstor004 with plain fcstor011–013 members, fresh
slot 09. Every size had five alternating matched pairs against unchanged
plain, 1 GiB per arm, full second-mount verification, and a separate
single instrumented pair. Rates include the final fsync and close.
Earlier exact K365 results share the pinned base, topology and workload,
and came from their own matched rounds. The cross-campaign comparison is
descriptive. Largest-piece source SHA-256
`330d98194e0e984b1027e13909c6af56b8726d44db6cf18b61e6560fbba3b937`.
The uninstrumented writer SHA-256 is
`55829de6cfb8ac078aa50e5f49aa612d03042c24f77ad51b84c6d71b557892f4`.

| Transport | Phase | Request | Writers | Arm | Rounds | GiB/s median [min, max] | Paired vs plain | Beyond plain spread | fsync p50/p95/p99 ms | Commits/GiB median | Diagnostic REPORTs/GiB | Degraded ACK log count |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| tcp | largest | 4096 | 1 | plain | 5 | 0.186 [0.184, 0.193] | +0.0% | — | 144.98/269.25/269.25 | 1767 | 163 | 0 |
| tcp | largest | 4096 | 1 | largest | 5 | 0.188 [0.185, 0.193] | +0.7% | within spread | 165.96/272.55/272.55 | 1765 | 163 | 0 |
| tcp | largest | 16384 | 1 | plain | 5 | 0.203 [0.196, 0.206] | +0.0% | — | 978.61/1002.12/1002.12 | 1513 | 104 | 0 |
| tcp | largest | 16384 | 1 | largest | 5 | 0.432 [0.413, 0.451] | +112.6% | gain | 11.88/18.37/18.37 | 5465 | 146 | 0 |
| tcp | largest | 65536 | 1 | plain | 5 | 0.203 [0.202, 0.207] | +0.0% | — | 993.60/1011.24/1011.24 | 1501 | 103 | 0 |
| tcp | largest | 65536 | 1 | largest | 5 | 0.627 [0.613, 0.637] | +208.1% | gain | 191.70/205.87/205.87 | 1639 | 22 | 0 |
| tcp | largest | 102400 | 1 | plain | 5 | 0.200 [0.198, 0.206] | +0.0% | — | 1002.71/1016.41/1016.41 | 1606 | 99 | 0 |
| tcp | largest | 102400 | 1 | largest | 5 | 0.622 [0.599, 0.644] | +207.9% | gain | 198.37/267.93/267.93 | 1624 | 18 | 0 |

| Transport | Request | Writers | Arm | Write calls | Piece-completed chunks | Early claims | Largest-rule qualifications | Record REPORTs | REPORT records | Commits | PUT payload bytes |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| tcp | 4096 | 1 | plain | 262144 | 8192 | 0 | 0 | 163 | 8192 | 1777 | 1610612736 |
| tcp | 4096 | 1 | largest | 262144 | 8192 | 0 | 0 | 163 | 8192 | 1761 | 1610612736 |
| tcp | 16384 | 1 | plain | 65536 | 8192 | 0 | 0 | 104 | 8192 | 1517 | 1610612736 |
| tcp | 16384 | 1 | largest | 65536 | 8192 | 8162 | 8192 | 146 | 8192 | 5454 | 1614348288 |
| tcp | 65536 | 1 | plain | 16384 | 8192 | 0 | 0 | 103 | 8192 | 1520 | 1610612736 |
| tcp | 65536 | 1 | largest | 16384 | 8192 | 8192 | 8192 | 22 | 8192 | 1590 | 1610612736 |
| tcp | 102400 | 1 | plain | 10486 | 8192 | 0 | 0 | 99 | 8192 | 1606 | 1610612736 |
| tcp | 102400 | 1 | largest | 10486 | 8192 | 8190 | 8192 | 18 | 8192 | 1596 | 1610612736 |

| Request KiB | Largest-piece median | Earlier K365 median [min, max] | Median difference |
| ---: | ---: | ---: | ---: |
| 4 | 0.188 | 0.175 [0.170, 0.199] | +7.7% |
| 16 | 0.432 | 0.394 [0.372, 0.418] | +9.6% |
| 64 | 0.627 | 0.634 [0.606, 0.641] | -1.1% |
| 100 | 0.622 | 0.637 [0.619, 0.651] | -2.4% |

The 4 KiB rate and commit count returned to the plain range, with
zero qualified chunks and the same 163 record-bearing REPORTs per GiB.
At 16, 64 and 100 KiB all 8,192 chunks qualified. At 100 KiB the median
0.622 GiB/s fell inside exact K365's earlier 0.619–0.651 range. Gate16's
earlier 0.530 GiB/s fell below that range. At 16 KiB the variant still
increased commits and REPORT count over plain. All 40 timed and eight
diagnostic arms verified exactly. The raw inputs are
`work/a11_proof_write/raw/tcp-largest-*.jsonl`; run `live.py ... largest tcp`
after the private follow-up build, then `check_matrix.py RAW largest`
and `check_matrix.py RAW diag-largest`.

## Product-only diff size

The counts are against pinned devel `7255fc82bc37651d458c1828ab8c6a61180e27d8`
and exclude diagnostic instrumentation and evidence scripts.

| Scratch variant | Product files | Added lines | Removed lines |
| --- | ---: | ---: | ---: |
| Exact K365 | 1 | 35 | 6 |
| Gate16 | 1 | 35 | 6 |
| Largest piece | 1 | 38 | 6 |

All three affect only `src/client/write.c`. Generate the plain file
with `git show 7255fc82bc37651d458c1828ab8c6a61180e27d8:src/client/write.c`.
In a scratch checkout at that commit, apply the archived `k365.diff`
identified above. For Gate16, apply the two predicate substitutions in
`scripts/evidence/a11_proof_write/build-min.sh`. For the largest-piece
version, start from exact K365 and run `variants.py largest` from the
scratch checkout root. Compare the plain file with each resulting file
using `git diff --no-index --numstat`. The Gate16 SHA-256 is
`2fff819ae074119b2d51c545ce6d73078f9ab7af4182a422f927695d85b93730`;
the locally reproduced largest-piece file matched the measured build
source SHA-256 above.

## Remaining size-rule evidence

Gate16 has TCP and RDMA evidence at one, four and eight writers and
four fault-case comparisons across the two early-writeback candidates.
The largest-piece rule has one-writer TCP evidence. Its four- and
eight-writer behavior, RDMA behavior, and functional fault outcomes
remain unmeasured. The requested mixed-size follow-up would write a
1 MiB prefix with 100 KiB requests, then 1 GiB with 4 KiB requests, and
compare the 4 KiB portion with plain. A qualification bit belongs to
the dirty range entry, so this follow-up must measure the small-write
phase directly. The completed fixtures are torn down by the controller
and were released for #617 without setting up another fixture.

## 128 KiB and 1 MiB controls

The final controls used uninstrumented plain and exact K365 client
builds on base `7255fc82bc37651d458c1828ab8c6a61180e27d8`, with one,
four and eight concurrent writers. Five alternating pairs per cell
wrote 1 GiB per arm through fcstor004 to plain fcstor011–013. TCP used
fresh `/data1/09` stores and RDMA used fresh `/data1/10` stores with
`mlx5_2`. Every arm used one fsync per file and was fully verified
from the separate plain mount. Commits report whole-cluster deltas.
Record-bearing REPORT diagnostics focused on 4/16/64/100 KiB and were
outside these two control sizes.
| Transport | Phase | Request | Writers | Arm | Rounds | GiB/s median [min, max] | Paired vs plain | Beyond plain spread | fsync p50/p95/p99 ms | Commits/GiB median | Diagnostic REPORTs/GiB | Degraded ACK log count |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| rdma | priority | 131072 | 1 | plain | 5 | 0.681 [0.659, 0.738] | +0.0% | — | 24.15/138.60/138.60 | 2933 | — | 0 |
| rdma | priority | 131072 | 1 | k365 | 5 | 0.676 [0.665, 0.722] | -2.0% | within spread | 45.63/159.53/159.53 | 2962 | — | 0 |
| rdma | priority | 131072 | 4 | plain | 5 | 0.715 [0.680, 0.730] | +0.0% | — | 211.70/342.33/365.36 | 3306 | — | 0 |
| rdma | priority | 131072 | 4 | k365 | 5 | 0.695 [0.648, 0.704] | -1.6% | within spread | 132.88/291.55/446.51 | 3414 | — | 0 |
| rdma | priority | 131072 | 8 | plain | 5 | 0.700 [0.543, 0.712] | +0.0% | — | 215.14/355.49/431.99 | 3645 | — | 0 |
| rdma | priority | 131072 | 8 | k365 | 5 | 0.693 [0.546, 0.709] | -1.7% | within spread | 225.69/340.45/421.61 | 3605 | — | 0 |
| rdma | priority | 1048576 | 1 | plain | 5 | 0.539 [0.483, 0.549] | +0.0% | — | 212.55/270.83/270.83 | 3353 | — | 0 |
| rdma | priority | 1048576 | 1 | k365 | 5 | 0.701 [0.685, 0.719] | +30.1% | gain | 165.99/202.06/202.06 | 2656 | — | 0 |
| rdma | priority | 1048576 | 4 | plain | 5 | 0.672 [0.671, 0.691] | +0.0% | — | 236.48/290.34/386.60 | 3217 | — | 0 |
| rdma | priority | 1048576 | 4 | k365 | 5 | 0.707 [0.695, 0.723] | +4.1% | gain | 167.30/321.16/376.83 | 2977 | — | 0 |
| rdma | priority | 1048576 | 8 | plain | 5 | 0.700 [0.646, 0.722] | +0.0% | — | 199.23/339.33/417.36 | 3401 | — | 0 |
| rdma | priority | 1048576 | 8 | k365 | 5 | 0.679 [0.541, 0.707] | -3.1% | within spread | 233.30/394.33/493.16 | 3303 | — | 0 |
| tcp | priority | 131072 | 1 | plain | 5 | 0.675 [0.644, 0.703] | +0.0% | — | 134.16/207.82/207.82 | 2048 | — | 0 |
| tcp | priority | 131072 | 1 | k365 | 5 | 0.647 [0.630, 0.677] | -1.4% | within spread | 117.14/157.12/157.12 | 2067 | — | 0 |
| tcp | priority | 131072 | 4 | plain | 5 | 0.655 [0.633, 0.667] | +0.0% | — | 199.41/332.55/345.51 | 2408 | — | 0 |
| tcp | priority | 131072 | 4 | k365 | 5 | 0.658 [0.631, 0.671] | -1.0% | within spread | 174.82/387.48/406.05 | 2420 | — | 0 |
| tcp | priority | 131072 | 8 | plain | 5 | 0.631 [0.570, 0.649] | +0.0% | — | 254.42/441.57/459.04 | 2775 | — | 0 |
| tcp | priority | 131072 | 8 | k365 | 5 | 0.641 [0.623, 0.654] | +2.4% | within spread | 270.67/382.57/389.20 | 2697 | — | 0 |
| tcp | priority | 1048576 | 1 | plain | 5 | 0.552 [0.538, 0.561] | +0.0% | — | 201.64/217.19/217.19 | 2539 | — | 0 |
| tcp | priority | 1048576 | 1 | k365 | 5 | 0.653 [0.635, 0.679] | +18.2% | gain | 130.44/241.52/241.52 | 1913 | — | 0 |
| tcp | priority | 1048576 | 4 | plain | 5 | 0.633 [0.604, 0.655] | +0.0% | — | 210.53/374.72/420.65 | 2396 | — | 0 |
| tcp | priority | 1048576 | 4 | k365 | 5 | 0.648 [0.626, 0.662] | +4.1% | within spread | 208.05/362.11/374.85 | 2205 | — | 0 |
| tcp | priority | 1048576 | 8 | plain | 5 | 0.632 [0.606, 0.649] | +0.0% | — | 220.28/400.42/421.44 | 2747 | — | 0 |
| tcp | priority | 1048576 | 8 | k365 | 5 | 0.629 [0.524, 0.670] | -0.8% | within spread | 250.56/408.71/506.28 | 2586 | — | 0 |

At 128 KiB all six K365 median effects were within the corresponding
plain spread. At 1 MiB the paired median gains exceeded the plain spread
with one writer on TCP (+18.2%) and one and four writers on RDMA
(+30.1% and +4.1%). The remaining 1 MiB cells were within plain spread.
All 120 arms and 520 file verifications passed. Raw results are
`work/a11_proof_write/raw/{tcp,rdma}-rest-priority.jsonl`.

Both control fixtures tore down successfully. Named releases for
fcstor004, fcstor011, fcstor012 and fcstor013 were confirmed, and
the tracker showed zero remaining holds for the session.
Release evidence is `work/a11_proof_write/raw/final-releases.json`.
