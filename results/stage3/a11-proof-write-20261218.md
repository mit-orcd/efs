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

## Priority 4 KiB TCP checkpoint

All 45 timing arms and nine diagnostic arms passed second-mount verification.
K365's median paired throughput losses were 8.95%, 6.28% and 22.82% for
one, four and eight writers. Each median loss exceeded the plain
min-to-max spread. Gate16 kept the medians within the plain spread.
K365 substantially shortened final fsync while increasing total write time.
The eight-writer p95 was 332.24 ms plain, 17.37 ms K365 and 347.54 ms Gate16.

The 4 KiB diagnostic arms issued 262,144 write calls per GiB. K365 made
8,192/8,191/8,189 early reclaim claims at one/four/eight writers, about one
per completed 128 KiB chunk. Plain and Gate16 had zero such claims.
At eight writers REPORT records were nearly unchanged (8,196 versus 8,195),
but record-bearing invocations rose from 167 to 2,423 and commits from
2,663 to 19,468. The candidate's PUT-payload increase was only about
0.38% over plain in that cell. Gate16 returned REPORT and commit counts
near plain. This isolates a publication work increase in the current
candidate. Aggregate commits also include ticket work and background commits.
The measurement does not attribute all added commits to REPORT.

Each row below uses the build, topology and measured fixture above.
Rounds are per arm. Beyond-spread compares the absolute median change
with max minus min of the five corresponding plain rates.

| Transport | Phase | Request | Writers | Arm | Rounds | GiB/s median [min, max] | Paired vs plain | Beyond plain spread | fsync p50/p95/p99 ms | Commits/GiB median | Degraded ACK log count |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: |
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

Raw checkpoint evidence is under
`/Users/mike/Documents/Codex/2026-12-18/you-are-sol-frag-assigned-a11/work/a11_proof_write/raw`.
RDMA 4 KiB, other sizes and fault cases are pending at this checkpoint.
