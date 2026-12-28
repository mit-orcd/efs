# Alpha 1.4 physical transport echo floor

[Tracker #687](http://127.0.0.1:8765/ui/board/687) · [Alpha 1.4 decisions](../decisions.md)

The 80-byte empty Raft body returned in 25.918 µs over TCP and 26.620 µs
over RDMA at median p50. At 64 KiB the corresponding echo times were
200.162 and 66.413 µs. These are unloaded symmetric echo round trips
between two hosts, measured with one client and one outstanding request.
They do not measure consensus, mount latency, or the critical path of
a durable commit.

## Measurements

Each cell gives the median of three per-run percentiles and the observed
[min, max], in µs. The 124-byte synthetic populated probe is the small-size
exception. TCP p50 ranged from 25.988 to 64.710 µs and p99 from 29.164 to
106.999 µs. RDMA tails varied less across these small-payload repetitions.

Payload (B) | TCP p50 | TCP p99 | RDMA p50 | RDMA p99 | Size basis
---:|---:|---:|---:|---:|---
80 | 25.918 [25.317, 27.341] | 32.130 [30.647, 56.956] | 26.620 [25.768, 28.183] | 29.575 [28.744, 32.100] | Fixed 80-byte Raft body (empty AE and empty-entry semantic AE_REP)
124 | 41.567 [25.988, 64.710] | 100.707 [29.164, 106.999] | 27.861 [27.481, 27.912] | 31.438 [30.487, 31.939] | Assumed populated AE body (80 + 12 + hypothetical 32-byte command)
251 | 29.785 [26.449, 29.966] | 32.731 [31.629, 98.773] | 28.072 [25.868, 28.232] | 31.268 [29.194, 31.488] | Inline SEND boundary (251 + 5 = 256)
252 | 26.149 [22.592, 29.665] | 32.120 [25.507, 32.881] | 27.471 [26.138, 27.621] | 30.567 [29.695, 30.607] | First frame above the inline boundary
65,536 | 200.162 [188.730, 220.560] | 236.750 [199.942, 265.383] | 66.413 [66.233, 66.804] | 75.390 [74.448, 76.823] | 64 KiB fragment-shaped probe, source benchmark reference
131,072 | 248.371 [246.337, 263.790] | 297.613 [266.324, 305.497] | 111.326 [110.586, 111.738] | 122.668 [116.987, 125.573] | 128 KiB chunk-shaped probe, source benchmark reference
1,048,576 | 1192.144 [1181.595, 1200.710] | 1304.122 [1285.818, 1311.706] | 640.319 [639.468, 640.840] | 662.822 [660.066, 673.121] | Echo CLI ceiling probe

**Correction, Dec 28:** the labels of the 251 and 252 rows are wrong. With the 32-byte envelope both payloads were already sent
from a buffer; the last inline payload is at most 219 bytes. The measured times stand. The bench ran with 64 receive buffers
(its default; this page names no other), a mount has 6. [K597](../k/K597.md).

The fixed 80-byte body represents an empty AppendEntries request or an
empty-entry semantic reply by encoding size. The 124-byte probe assumes
one 32-byte command plus its 12-byte entry header. The 251- and 252-byte
probes straddle the 256-byte inline boundary after 5 bytes of framing.
The 64 KiB and 128 KiB sizes are fragment- and chunk-shaped probes. The
1 MiB size is the echo CLI ceiling. The zero-payload transport receipt
is a separate 5-byte frame and the echo CLI cannot time it. No populated
Raft frame distribution was measured. All requested sizes fit the observed
134,217,728-byte RDMA logical frame cap, which is distinct from the
individual buffer size. Payloads above 1 MiB remain outside this tool's sweep.

## Method and evidence

Unchanged `tests/perf/tcp_rdma/xprt_bench.c` from devel
`c4d498d4c6f6a40fcab1890c149b693720ad2752`. Server fcstor008 and client
fcstor009 used exclusive performance holds on physical AMD EPYC 7402P
hosts. TCP used ens10f0np0 and RDMA used mlx5_2 port 1 via ibs1f0. No
EFS cluster, leader placement, or background load applied. Three
pairs ran TCP–RDMA, RDMA–TCP, TCP–RDMA. Each size used a separate
connection with depth one, 200 warmup exchanges and 1,000 timed exchanges.
Client and server evidence agreed on transport, bytes and request counts.
There were no mismatches, fallbacks, or timeouts in measured arms.

The first RDMA listener reached the unchanged 15-second accept limit
before the client launched. It accepted zero connections and produced
zero samples. Its logs were retained. The five remaining arms used
scheduled host-clock launch on fresh ports. Both hosts were released
after final screened checks. Retained logs and exit codes are in
`/tmp/efs/logs/c4d498d4c6f6-sol-drive-echo/a14-xport-sol-drive-01a29967`
on both hosts. The binary SHA-256 was
`579a0e58d23e3ad7368492669f96493e44406ded6426058de2c4f5a8175a54ff`.

## How this relates to mounted results

The small unloaded echo times are tens of microseconds. The mounted
create measurement at 64 workers was on a millisecond scale. The echo
performs neither quorum durability nor metadata work. It cannot assign
the create's time to transport, evaluate the gain from a dedicated
AppendEntries connection, or answer the 5% decision threshold. Commit
share remains **unknown** pending the replicated benchmark and matched
durable boundaries.

The 64 KiB RDMA echo completes sooner under these conditions. In the
different mounted workloads, K427 observed more heartbeat-scale metadata
stalls on RDMA with differing leader placement, and K260 measured lower
stock RDMA sequential-write rates at 1 MiB and 128 KiB blocks with TCP run
first. The echo comparison does not explain those mounted observations.
[K427](../k/K427.md) · [K260](k260-mounted-write-report-waits.md)

Data-loaded echo, commit latency, per-commit posting and polling time,
and latency at the median observed Raft frame size were **NOTRUN**.
Counters and transport changes remain held.

## Scripts (tracker 675)

Astra's scripts behind this page, committed as they were used; paths and run names inside belong to those runs. Not run again when they were committed.

- [`scripts/evidence/a14-xport/a14-xport-reducer-fixtures.py`](../../../scripts/evidence/a14-xport/a14-xport-reducer-fixtures.py)
- [`scripts/evidence/a14-xport/a14-xport-reducer.py`](../../../scripts/evidence/a14-xport/a14-xport-reducer.py)
