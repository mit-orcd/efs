# Buffered write scaling by dirty-reclaim target

## Matched 128 MiB default versus 1 MiB comparison

- K315 default four-worker throughput relative to one worker was 1.89× [1.70–2.07]. The four-writer collapse cleared at the default setting in every matched repeat.
- K311 default four-worker throughput relative to one worker was 1.97× [1.80–1.98]. The four-writer collapse cleared at the default setting in every matched repeat.

In this fixture the four-writer collapse appeared at 1 MiB and cleared at
the 128 MiB default for both workloads.

The stock client used one file per worker, a 2-second warmup and a 10-second
counting window. The 48 cells covered K315 and K311 at 1, 2, 4 and 8 workers
in three paired repeats, alternating threshold order. The first K315
one-worker 1 MiB cell began before group 2 had an elected leader. Its
pair remains in raw evidence and is excluded from the one-worker
comparison. K315 scale-vs-one ratios use the two matched repeats.
Other rates and within-repeat ratios use all three. Figures are median
[min–max]. A counted timed operation is one completed 64 KiB `pwrite()`
for K311 or one completed 4 KiB `pwrite()` for K315, overwriting a
128-slot ring after its first pass and touching at most 8 MiB or
512 KiB of distinct payload per worker, respectively. The 1 MiB arm
models writers outrunning the soft reclaim target, and these syscall
rates describe write acceptance while final fsync and storage throughput
are outside the timed window.

| Row | Workers | 128 MiB operations/s | 1 MiB operations/s | 128 MiB scale vs 1 | 1 MiB scale vs 1 | 128/1 MiB rate |
|---|---:|---:|---:|---:|---:|---:|
| K315 | 1 | 69509.1 [63346.3–75671.8] | 65617.8 [60122.1–71113.5] | 1.00 [1.00–1.00] | 1.00 [1.00–1.00] | 1.07 [0.89–1.26] |
| K315 | 2 | 107392.2 [103214.6–122965.7] | 98606.7 [97348.4–120110.5] | 1.53 [1.36–1.70] | 1.68 [1.37–2.00] | 1.10 [0.86–1.25] |
| K315 | 4 | 128887.5 [126173.3–131269.9] | 5971.0 [5814.3–6133.5] | 1.89 [1.70–2.07] | 0.09 [0.08–0.10] | 21.98 [20.57–22.17] |
| K315 | 8 | 122059.8 [121877.6–122749.8] | 5483.8 [5334.5–5962.0] | 1.77 [1.61–1.92] | 0.08 [0.08–0.09] | 22.23 [20.59–22.88] |
| K311 | 1 | 39483.2 [38705.1–42396.8] | 38659.5 [38632.5–39179.9] | 1.00 [1.00–1.00] | 1.00 [1.00–1.00] | 1.02 [1.00–1.08] |
| K311 | 2 | 62410.3 [62300.8–62819.2] | 55828.3 [54136.1–59088.3] | 1.58 [1.48–1.61] | 1.42 [1.40–1.53] | 1.13 [1.05–1.15] |
| K311 | 4 | 76319.9 [76073.8–78342.6] | 7090.0 [6962.5–9200.7] | 1.97 [1.80–1.98] | 0.18 [0.18–0.24] | 10.96 [8.27–11.05] |
| K311 | 8 | 107354.6 [103430.5–108132.9] | 7011.3 [6931.6–7013.9] | 2.67 [2.53–2.74] | 0.18 [0.18–0.18] | 15.42 [14.75–15.49] |

## Prior stock matrix at the non-default 1 MiB threshold

| Row | Workers | Stock operations/s | Scale vs 1 | Scale vs previous |
|---|---:|---:|---:|---:|
| K310 | 1 | 12553.4 [12354.5–15978.8] | 1.00 [1.00–1.00] | — |
| K310 | 4 | 33384.9 [29720.0–37279.0] | 2.70 [1.86–2.97] | 2.70 [1.86–2.97] |
| K310 | 16 | 75983.6 [72982.4–78078.2] | 5.81 [4.76–6.32] | 2.34 [1.96–2.56] |
| K310 | 64 | 75585.3 [75583.5–76113.2] | 6.02 [4.73–6.16] | 0.99 [0.97–1.04] |
| K311 | 1 | 38934.1 [31067.6–39911.7] | 1.00 [1.00–1.00] | — |
| K311 | 4 | 9132.5 [9002.8–9279.4] | 0.23 [0.23–0.29] | 0.23 [0.23–0.29] |
| K311 | 16 | 8846.1 [7142.3–9513.4] | 0.24 [0.18–0.28] | 0.97 [0.77–1.06] |
| K311 | 64 | 5866.6 [4919.1–7144.5] | 0.16 [0.15–0.18] | 0.75 [0.56–0.82] |
| K314 | 1 | 3115.7 [2876.9–3129.0] | 1.00 [1.00–1.00] | — |
| K314 | 4 | 8706.6 [7893.7–9682.3] | 3.03 [2.52–3.11] | 3.03 [2.52–3.11] |
| K314 | 16 | 22682.4 [22327.5–23983.0] | 7.66 [7.17–7.88] | 2.61 [2.31–3.04] |
| K314 | 64 | 33588.6 [33511.9–36573.2] | 11.68 [10.71–11.74] | 1.48 [1.40–1.64] |
| K315 | 1 | 74814.0 [63085.0–95486.3] | 1.00 [1.00–1.00] | — |
| K315 | 4 | 6536.4 [6177.9–6581.3] | 0.08 [0.07–0.10] | 0.08 [0.07–0.10] |
| K315 | 16 | 6352.9 [6002.1–6451.2] | 0.08 [0.07–0.10] | 0.97 [0.97–0.98] |
| K315 | 64 | 4691.6 [4069.2–4711.3] | 0.05 [0.05–0.07] | 0.73 [0.68–0.74] |
| K316 | 1 | 671.6 [636.7–691.1] | 1.00 [1.00–1.00] | — |
| K316 | 4 | 1549.2 [1482.8–1619.6] | 2.33 [2.31–2.34] | 2.33 [2.31–2.34] |
| K316 | 16 | 3369.6 [3224.0–3515.2] | 5.09 [4.80–5.29] | 2.17 [2.08–2.27] |
| K316 | 64 | 6143.5 [4397.4–6192.0] | 8.96 [6.55–9.65] | 1.76 [1.36–1.82] |

Workloads were cached 4 KiB reads (K310), 64 KiB buffered writes (K311),
warm stat (K314), 4 KiB buffered sparse-ring writes (K315), and 64 KiB writes
with fsync every eighth write (K316). Dirty occupancy at full-store acceptance
was at most about 4.13 MiB in the separate [K260 workload](k260-mounted-write-report-waits.md).

Both studies used base `98ab8e02cc787e107d68857e0f423a29c4ebc725`,
fcstor003 XFS on `/dev/nvme13n1`, three TCP loopback members, one FUSE
mount through member 0, and group 0/2 leaders 0/1 at term 1. The stock
matrix set `EFS_DCACHE_BYTES=1048576`. The comparison's default arm
explicitly unset it, selecting the pinned 128 MiB soft reclaim target in
`src/client/write.c:12806–12820`.

Both results describe one host over loopback. A separate observer is
needed to attribute write wait time. Tracker #682 records the two runs
and their retained evidence.


## Sequential new data

| Writers | Total MiB/s | Scale vs one writer |
|---:|---:|---:|
| 1 | 283.32 [270.77–419.50] | 1.00 [1.00–1.00] |
| 2 | 300.08 [298.19–318.16] | 1.06 [0.76–1.10] |
| 4 | 327.17 [324.72–342.25] | 1.15 [0.82–1.21] |
| 8 | 313.57 [312.81–324.20] | 1.10 [0.77–1.16] |

At the 128 MiB default, total throughput across one to eight writers stayed
near 300 MiB/s in this single-mount loopback fixture. The four-to-one
within-repeat ratios were 0.82×, 1.15× and 1.21×. The run establishes the
observed throughput range and leaves the cause open.

Each writer wrote a new 4 GiB file in sequential 1 MiB writes. Time ran from
the first write through the last close, including fsync. Figures are median
[min–max] across three forward/reverse/forward repeats. Group 0/2 leaders
were 0/2 at term 1 throughout. A second mount compared one full 4 GiB file
per cell, covering 12 files and 48 GiB of the 180 GiB written. Evidence is
retained in tracker #682 reply 4197.


### Shared versus separate member drives

| Writers | Shared drive, logical MiB/s | Separate drives, logical MiB/s | Separate/shared |
|---|---:|---:|---:|
| 1 | 310.48 | 520.48 | 1.68× |
| 4 | 320.21 | 583.74 | 1.82× |
| 8 | — | 565.68 | — |

Steps A and A2 used the same stock client, default reclaim target, per-writer
4 GiB workload, timing through close, TCP loopback and mount member. Each
cell ran once and a second mount checked one full file per cell. Group 0/2
leaders were both member 0. Their terms were 1/1 in A and 1/2 in A2 after
matching placement. A used one XFS drive. A2 gave the three members separate
XFS drives on the same host and kept member 0 on the original drive.

The shared drive constrained the roughly 300 MiB/s ceiling in Step A.
Separate drives raised total throughput at one and four writers by 68% and
82%, respectively. Four writers stored 12% more than one on separate
drives. The follow-up does not identify the remaining approximately
566–584 MiB/s ceiling at four and eight writers.

The shared drive was active for 97.51–99.71% of the sampled windows. With
separate drives, individual busy shares ranged from 57.44% to 76.28%.
Busy time describes activity. The drive-layout comparison shows its effect
on throughput. Sampled per-process CPU and syscall wall times leave
internal waits unresolved. All three A2 roots logged async data-fragment
epochs of 200 ms or 256 MiB, with a barrier also requested by DATA_COMMIT.
Data-fragment PUTs on those roots do not sync each fragment before ACK.
Tracker #682 records both evidence sets.


### Metadata sync and REPORT sampling

In two five-second stock traces on fcstor003, Raft journal and KV WAL
`fdatasync` accounted for 99.4% and 96.3% of traced member sync calls at
one and four writers. Each stream showed at most one sync outstanding
and the source allows prefix batching. The traces showed zero individual
data-fragment file syncs. One extra root `syncfs` in the four-writer trace
had an unconfirmed trigger. The device flush count lacks a syscall join.

On fcstor004, a separate stock build of the same commit used
`EFS_RPC_PROF=1`, three XFS drives, three TCP loopback members and one FUSE
mount. Each writer wrote 4 GiB, then fsynced and closed. Each cell ran
once and passed a full-file second-mount readback. REPORT figures come
from 6.031 s and 24.141 s of internally bracketed profiler samples.

| Writers | Full-cell MiB/s | Sampled REPORTs | REPORT/s | Mean reply wait, µs | Mean receive-wait occupancy | Logical MiB per REPORT |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 554.72 | 347 | 57.54 | 3,406.4 | 0.196 | 9.59 |
| 4 | 619.10 | 2,089 | 86.53 | 5,141.2 | 0.445 | 7.18 |

At four writers, REPORT frequency and mean reply wait rose by about 50%
and logical bytes per REPORT fell by about a quarter. The samples leave
the location of the remaining wait open. Occupancy measures average
receive wait over elapsed time. Byte ratios count completed writes in the
same interval. All-RPC checkout totals were 3,885 and 43,886 µs, with 3
and 60 checkouts of at least 100 µs. The pool has 64 lazy slots per
member, and checkout attribution by REPORT or destination is unavailable.
Tracker #682 retains the traces and matched-window evidence.

### Journal coverage and admission density

Step D used stock `98ab8e02cc78` with one FUSE mount, three TCP loopback
members on separate XFS drives on fcstor004, and both leaders on member 0.
One and four writers each wrote 4 GiB in 1 MiB sequential writes, timed
through fsync and close. One 4 GiB file per cell passed second-mount
comparison. Full-cell rates were 551.78 and 617.26 MiB/s, with leader
log densities of 4.227 and 4.348 entries/MiB.

At four writers, the matched 15 s shared-journal window covered 39,851
entries and 21,165 successful syncs (1,411.03/s). It averaged 1.883 entries
per sync, with exactly one entry in 54.72% of syncs. Admission accounted
for 33,316 entries (83.6%). Dividing sync rate times entries/sync by the
one-writer density predicts 628.48 MiB/s versus 620.28 measured in that
window. The model is consistent with the measured rate and does not
establish causation. The one-writer cell had no interior journal dumps.
The stock samples cannot split opcode counts by group or identify submitters.

Step E inferred approximately 2.2 tickets per admission entry from eight
128 KiB chunks per logical MiB and 3.581 admission entries/MiB in Step D.
The estimate assumes aligned work without retries or window-boundary
effects. It is distinct from entries per journal sync.

Step F's 128 KiB versus 1 MiB versus 8 MiB comparison is **NOTRUN**.
Both private override builds stopped at the 128 KiB parity-reserve static
assertion in `src/client/bufpool.c:65`. No timed control or variant ran.

### Admission design options

| Step G option | Ideal admission entries/MiB, sequential / separate 8 KiB files |
|---|---:|
| Pack consecutive chunks of one inode in each group (four tickets/entry) | 2 / 128 |
| Time sender drains to the next journal round (four eligible tickets/entry) | 2 / 32 |
| Batch across clients at the member (eight eligible tickets/entry) | 1 / 16 |

Consecutive chunks alternate groups, so an aligned eight-chunk run needs
two group-local entries. Every option must preserve exact grants and
per-ticket recovery after partial PUT, lost replies, or session revocation.

Step H used the same stock base on fcstor003, three separate XFS drives,
TCP loopback and both leaders on member 0. Alternating stock and diagnostic
cells ran once per arm, at 8 GiB for one writer and 4 GiB/writer for four.
Second-mount comparison covered every file. Stock/diagnostic MiB/s was
533.61/526.94 and 602.45/602.91. Observed penalties were +1.25% and −0.08%.

At one/four writers, 65.1%/72.1% of unique tickets overlapped a journal sync.
Only 20.2%/23.2% met the same-group, same-session and round criteria. Observed
width was 2.05/1.99 tickets per entry. The optimistic option 2 ceiling was
2.70/2.72 under the 32-ticket cap. These results do not establish achievable
sender packing, latency or throughput gains. The owner and tech lead still
need to choose the design. The remaining throughput limit and the causal
effect of chunk size remain undetermined. Tracker #682 records Steps D–H.

## Scripts (tracker 675)

Astra's scripts behind this page, committed as they were used; paths and run names inside belong to those runs. Not run again when they were committed.

- [`scripts/evidence/k310/k310-fixed-duration-reducer.py`](../../../scripts/evidence/k310/k310-fixed-duration-reducer.py)
- [`scripts/evidence/k310/k310-fixed-duration-workload.py`](../../../scripts/evidence/k310/k310-fixed-duration-workload.py)
- [`scripts/evidence/k310/k310-observer-workload.py`](../../../scripts/evidence/k310/k310-observer-workload.py)
- [`scripts/evidence/k310/k310-step-c-rpc-window.py`](../../../scripts/evidence/k310/k310-step-c-rpc-window.py)
