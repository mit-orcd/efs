# K15 lost append replies on distinct hosts, 23 December 2026

[Thread 761](http://127.0.0.1:8765/ui/board/761) · [K015](../k/K015.md)

**Both cells completed with NOTRUN (exit 77).** Each recorded four lost
reservation replies and four failed writes. The application sequence is per
writer and the reservation sequence is per session. Equal counts cannot
identify which reservation belonged to each failed call. The existing
driver explicitly withholds PASS without that evidence.

## Measured results

Four writers each attempted 500 records of 4,096 bytes on one shared file
opened with O_APPEND. The first two writers used the fault-enabled client.
Every acknowledged write returned 4,096. Each failed write returned −1
with EIO (5). All four writers successfully called fsync and closed their
descriptors in each run. No peer write failed.

| Observation | TCP | Hardware RDMA |
| --- | ---: | ---: |
| Acknowledged records | 1,996 | 1,996 |
| Failed writes / lost replies | 4 / 4 | 4 / 4 |
| Missing acknowledged records, each view | 0 | 0 |
| Duplicates / order errors / bad records | 0 / 0 / 0 | 0 / 0 / 0 |
| Holes / failed records visible | 0 / 0 | 0 / 0 |
| Longest write, seconds | 0.894 | 0.576 |
| REPORT receive timeouts observed | 0 | 0 |
| Exact longest REPORT, 30 s bound | unavailable | unavailable |

The writer timer measures write(), not REPORT. Neither pair of client
logs had a type 67 retry, slow success or report-loop exhaustion line.
[The slow-success logger](../../../src/client/inode_rpc.c) omits
successful calls shorter than 1 s. There is no measured maximum for all
REPORTs and no logged evidence of a wait reaching 30 s.

TCP failed writer sequences were 0/48, 0/145, 1/96 and 1/193.
Reservation sequence numbers were 223, 586, 823 and 1118.
RDMA failed sequences were 0/48, 0/96, 0/193 and 1/145.
Reservation sequence numbers were 264, 647, 961 and 1322.
These sets are independent. The driver printed the following in both runs.

```text
NOTRUN: INCOMPLETE: cannot join failed writer calls to lost reservations
```

### Failed calls and cold reads

Pairing is by count only. Every row below is a write() returning −1 with EIO (5). The driver retained each writer’s longest call across all 500 attempts, not individual call durations. The writer maximum is an upper bound for the listed call.

| Transport | Writer | Sequence | Writer max (ms) | Cold fcstor003 | Cold fcstor004 |
| --- | ---: | ---: | ---: | --- | --- |
| TCP | 0 | 48 | 604.497 | absent | absent |
| TCP | 0 | 145 | 604.497 | absent | absent |
| TCP | 1 | 96 | 529.699 | absent | absent |
| TCP | 1 | 193 | 529.699 | absent | absent |
| RDMA | 0 | 48 | 435.989 | absent | absent |
| RDMA | 0 | 96 | 435.989 | absent | absent |
| RDMA | 0 | 193 | 435.989 | absent | absent |
| RDMA | 1 | 145 | 471.252 | absent | absent |

The four measured FUSE write-handler EIO durations in log order were 12, 41, 19 and 22 ms on TCP and 11, 15, 52 and 57 ms on RDMA (ll_write_buf_run). The handler records no writer or sequence. These timings cannot be assigned to individual rows. The longest caller intervals across all writes were 893.692 ms and 575.997 ms respectively. These intervals include record construction.

## Warm, peer and cold readback

Both clients read the file. Both then unmounted normally before all three
servers stopped. The servers restarted from their private stores, both
clients mounted afresh and both read the file again. Each of the four
views per transport returned 8,175,616 bytes and matched every acknowledged
sequence. The different runs have independent append interleavings.

| Transport | SHA-256 shared by all four views in that run |
| --- | --- |
| TCP | `5cc9cd942fd74d6f1699cd8d8af7f1bbbf60999e6ca8cf4ae12f0e254691b859` |
| RDMA | `c7feadb082a02e964fa1e9d833b0df0649a1f7316902f73608743f31a778c73e` |

RDMA used mlx5_2. Client logs collected before final teardown show
43 and 42 RDMA counter lines respectively, all with post_setup_tcp=0/0
and violations=0. TCP logs contained no RDMA counter lines.

## Build and invocation

Stock servers and peer, plus an EFS_FAULTS=1 first client, built from
f62b1db5a1eeef3b39adc03b073a358c97dd03a1. Launch heads
4a16846c29342ad7d4e09ab81b96f9443156ae7b (TCP) and
c183083d042e3d9b26819474171c5460498cb0e2 (RDMA) differed from that build
only under docs. Test branch astra/verify-k015-761, commit 7efa7cfa2,
adds screen supervision and retention to the existing Task GD cell.
All seven local K015 verdict tests passed. No production code changed.

Used mk_cluster.py k015 with the ORCD wrapper. Members fcstor007, 008, 009
used port 21761 over TCP and 21762 over RDMA. Clients fcstor003 and 004
used separate mounts. The stock peer ignored the fault settings by design.
The first client used EFS_FAULT_APPEND_LOSE_EVERY=97 and
EFS_FAULT_APPEND_LOSE_MAX=4. After private cluster setup the command was

```sh
python3 -Bu scripts/evidence/task-gd/k15_append.py --cluster "$out/cluster.json" \
  --out "$out/k15" --source "$src/stock" --records 2000 --lost-reply --cold --keep
```

All final client and member stops returned zero. All Astra grants released.
The historical W52 comparison and separate kill modes were outside this run.

## Retained receipts

The two run names are k15-761-t1 (TCP) and k15-761-r1 (RDMA).
For each run, the private paths are

- fcstor007, fcstor008, fcstor009 respectively under
  `/data1/11/<run>/n1`, `/data1/11/<run>/n2`, `/data1/11/<run>/n3`.
- fcstor003 and fcstor004 respectively under
  `/tmp/efs/mounts/<run>/mnt-0` and `/tmp/efs/mounts/<run>/mnt-1`.
- All five hosts under `/tmp/efs/logs/f62b1db5a1ee-astra761/<run>`.
  Writer errno receipts on fcstor003 are 4efe910f78ad.log (TCP) and
  bd6783df81f5.log (RDMA).
- Shared source and binaries at `/home/erbmi1/orcd/scratch/efs/f62b1db5a1ee-astra761`
  and build screen directory `/home/erbmi1/efs/screen-f62b1db5a1ee-astra761`.

Local root `/Users/mike/Documents/Codex/2026-12-18/read-the-efs-tracker-check-for/outputs`.
Each run contains cluster.json, live.log, k15/logs and the result below.

```text
9da50eb0d3f5d9aa51c848ad750a986b08bce705d76d4c5a5a07505ee41ce976  k15-761-t1/k15/result.json
9257d3f5214f1d4c80f4c8bfe5b93c83e4cad01c730d4fe15b58e7d07e3814a2  k15-761-r1/k15/result.json
```

## The driver since 24 December: judged by record, not by count

The runs above are unchanged: they ended NOTRUN with the old driver. No host run has used the new one.

[k15_append.py](../../../scripts/evidence/task-gd/k15_append.py) now judges by identity. Each record carries its writer number and
its sequence number. PASS needs every acknowledged record once, byte-exact and in its writer's order in all views. A record
whose write() returned an error may be there or not, and the result names it (`failed_records`). A record that was never
written fails. The longest write() or fsync() is recorded beside the bound; a REPORT runs inside one of them, and the client
logs no time for a REPORT under 1 s, so no REPORT time of its own is recorded. The injected-loss count checks stay.

To run on a private cluster (`cluster.json` from [mk_cluster.py](../../../scripts/evidence/task-gd/mk_cluster.py), the first mount's
client built with `EFS_FAULTS=1` and `EFS_FAULT_APPEND_LOSE_EVERY=97`, `EFS_FAULT_APPEND_LOSE_MAX=4` in its environment):

```sh
python3 -Bu scripts/evidence/task-gd/k15_append.py --cluster "$out/cluster.json" \
  --out "$out/k15" --source "$src/stock" --records 2000 --lost-reply --cold --keep
```

The offline self-test feeds made-up file images through the driver's own reader: one record lost, one doubled, two swapped and
one never written each fail; a failed call's record that is there passes and is named.

```sh
python3 tests/test_k015_append_verdict.py
```
