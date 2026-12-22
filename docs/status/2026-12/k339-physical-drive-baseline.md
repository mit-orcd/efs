# K339 physical drive baseline

Fable accepted the [8 GiB baseline and matched-leader RDMA repeat](http://127.0.0.1:8765/ui/board/689) for Alpha 1.1. With 1 MiB direct I/O and one writer, the mount delivered roughly one fifth of each member drive's median write rate. TCP reads reached 60–64% and RDMA reads reached 86–93% of the respective drive medians in the original runs.

## Original three-repetition baseline

Rates are MiB/s. Each cell is median [min, max]. The source commit was
`d56afb17e74d8ea8592b2e55403ca1e33fada767`.

| Physical member | XFS device | Write | Write + fdatasync | Read |
|---|---|---:|---:|---:|
| fcstor003 | `/dev/nvme13n1` | 3255.8 [1365.1, 3573.5] | 3399.2 [715.8, 3515.9] | 2988.1 [2601.2, 3001.0] |
| fcstor006 | `/dev/nvme10n1` | 3410.7 [3348.7, 3453.9] | 3388.9 [3312.1, 3407.1] | 2790.4 [2782.2, 2982.2] |
| fcstor007 | `/dev/nvme5n1` | 3459.9 [3312.5, 3510.5] | 3489.9 [3346.9, 3591.3] | 3003.7 [2996.7, 3043.2] |

| EFS transport | Write | Write + fdatasync | Read | Metadata leaders g0 / g2 |
|---|---:|---:|---:|---|
| TCP | 644.9 [630.6, 707.1] | 555.1 [525.4, 599.1] | 1790.2 [1786.2, 1802.1] | fcstor003 / fcstor006 |
| RDMA | 709.7 [677.9, 717.4] | 693.9 [657.7, 707.7] | 2585.7 [2556.7, 2618.4] | fcstor003 / fcstor003 |

## Matched-leader RDMA repeat

On `c089a79b639a335f30acebd16bce5e728f675697`, one RDMA repetition
with g0 on fcstor003 and g2 on fcstor006 delivered **620.7 MiB/s write,
615.2 MiB/s write plus fdatasync, and 2776.7 MiB/s read**. Both files
passed a full second-mount byte comparison. The fixture hashes matched
original trial 1. Both mounts recorded mlx5_2 payload and zero post-setup
TCP bytes and violations in their connection counters. Tracked changes
between the tested commits were confined to `docs/` and `review-20261217/`.
The repeat used a fresh build identity and provides a single observation
alongside the original medians.

## Method and limits

The client ran on fcstor004 with private libfuse 3.18.3 and three
physical members. The write mount seeded fcstor003. Each timed mounted
read used a fresh independent mount seeded on fcstor006 and read the
synced file. The host and member caches remained as found. Some
server-side data can therefore have been warm. Each 8 GiB write used a
position-specific pseudorandom fixture, generated before measurement.
Fixture hashes matched across the drive and mount arms. Fincore
verified source pages were resident before timed writes. Source-only
reads established an 8.4–11.2 GiB/s source rate on the drive hosts.

The timed operations used `dd bs=1M count=8192`. Writes used
`oflag=direct conv=excl` and the sync arm added final `fdatasync`.
Reads used `iflag=direct,fullblock`. The drive table uses the
post-fdatasync read cohort. The independent mount compared the exact
length and all bytes of both files against their references with
`cmp`. All 12 original full-file comparisons passed. The test saved
both leader identities before and after each timed mount operation.

Leader placement differed between the original TCP and RDMA arms.
The matched repeat lacks a corresponding series of TCP repeats at its
commit and provides no repeat spread. These measurements establish a
drive gap under the measured topology and cache conditions. They do
not isolate transport or rank the transport choices for EFS. The
fcstor003 write spread was large and unexplained. The 1 GiB write plus
fsync target and restart durability were **NOTRUN**. The matched repeat
did not rerun drive or TCP measurements.

## Retained paths

The host directories below were retained after normal unmount and graceful
member stops. The tracker confirmed release of the four host holds for
each run. Job logs start with the exact command. In the log directories,
each job has a matching log and exit-code file. The original report
contains binary hashes, per-store ratios and per-repetition evidence.
The private reproduction scripts are under `scripts/evidence/k339/`
in evidence commit `c7f78a25185dfa16f668a02001fd7ad2445bca57`.

### Original baseline

Logs, rc files, scripts and status snapshots use `/tmp/efs/logs/d56afb17e74d-sol-drive/k339-sol-drive-1730-01a29967` on the respective hosts. Each job's screen was named `k339-sol-drive-1730-01a29967-<job>`, with corresponding `<job>.log` and `<job>.rc` in that directory. The first line of each log records the command. Timed mount logs include leader snapshots before and after each operation. Mount startup and transport counters are in the `{tcp,rdma}-primary.log` and `{tcp,rdma}-reader-{1,2,3}.log` files.

- fcstor003 source tree `/home/erbmi1/efs/src/d56afb17e74d-sol-drive`.
- Pinned binaries `/tmp/efs/bin/d56afb17e74d-sol-drive-id` on all four hosts. Initial archive-only build retained in `/tmp/efs/bin/d56afb17e74d-sol-drive` on fcstor003. It was excluded from all measurements.
- fcstor004 references `/data1/14/k339-sol-drive-1730-01a29967-ref`, mount roots `/tmp/efs/mounts/k339-sol-drive-1730-01a29967-tcp` and `/tmp/efs/mounts/k339-sol-drive-1730-01a29967-rdma`.
- fcstor003, `/dev/nvme13n1` (XFS) — `/data1/14/k339-sol-drive-1730-01a29967-ref`, `/data1/14/k339-sol-drive-1730-01a29967`, `/data1/14/k339-sol-drive-1730-01a29967-tcp`, `/data1/14/k339-sol-drive-1730-01a29967-rdma`.
- fcstor006, `/dev/nvme10n1` (XFS) — `/data1/14/k339-sol-drive-1730-01a29967-ref`, `/data1/14/k339-sol-drive-1730-01a29967`, `/data1/14/k339-sol-drive-1730-01a29967-tcp`, `/data1/14/k339-sol-drive-1730-01a29967-rdma`.
- fcstor007, `/dev/nvme5n1` (XFS) — `/data1/13/k339-sol-drive-1730-01a29967-ref`, `/data1/13/k339-sol-drive-1730-01a29967`, `/data1/13/k339-sol-drive-1730-01a29967-tcp`, `/data1/13/k339-sol-drive-1730-01a29967-rdma`.

### Matched-leader repeat

Each workload, mount, placement or member job ran as screen `k339-sol-drive-match-01a29967-<job>`, with separate `<job>.log` and `<job>.rc` in `/tmp/efs/logs/c089a79b639a-sol-drive/k339-sol-drive-match-01a29967` on its host. Logs start with the command. Writes used `dd bs=1M count=8192 oflag=direct conv=excl`, adding `fdatasync` for the synced arm. Read used `dd bs=1M count=8192 iflag=direct,fullblock`. Verification used `cmp -n 8589934592` and an exact file size check.

- fcstor003 source: `/home/erbmi1/efs/src/c089a79b639a-sol-drive`. Archive: `/tmp/efs/logs/c089a79b639a-sol-drive/k339-sol-drive-match-01a29967/source.tar.gz`.
- All four hosts' binaries: `/tmp/efs/bin/c089a79b639a-sol-drive-id`.
- fcstor004 references: `/data1/14/k339-sol-drive-match-01a29967-ref`. Mount directories: `/tmp/efs/mounts/k339-sol-drive-match-01a29967-rdma/primary` and `/tmp/efs/mounts/k339-sol-drive-match-01a29967-rdma/reader-1`.
- fcstor003 on `/dev/nvme13n1` (XFS): `/data1/14/k339-sol-drive-match-01a29967-rdma`.
- fcstor006 on `/dev/nvme10n1` (XFS): `/data1/14/k339-sol-drive-match-01a29967-rdma`.
- fcstor007 on `/dev/nvme5n1` (XFS): `/data1/13/k339-sol-drive-match-01a29967-rdma`.
