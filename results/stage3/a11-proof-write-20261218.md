# A11-PROOF-WRITE · K365 on real members

Scope: live comparison of plain devel with the exact historical K365 early
writeback patch and one Gate16 test-only scheduling cut. These were isolated
measurement builds. No merge, push, product defaults, or ior.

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
