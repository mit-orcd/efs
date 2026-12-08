# K260: where a chunk waits in the client's write buffer

- **Purpose:** a measurement for [K260](../k/K260.md) (blocks alpha), asked for by the user. The row stays OPEN.
- **Verdict:** measured; no product change and no gate (NOTRUN). In short: the write alternates. The client uploads about 32 chunks at once at 5.4 ms each, then, for about 3 s of the 17.5 s, uploads nothing while a large REPORT is out and nothing is dirty.
- **Source:** devel `5eea08287`, unchanged. Counts come from a private client build with timing hooks (never committed); the members ran the plain build.

## Setup

Client fcstor007, members fcstor008, fcstor009, fcstor012, fcstor013 (nodes 1-4), 2+1, 128 KiB chunks, `EFS_TRANSPORT=rdma`, `mlx5_2`, port 1991, `/data1/{02..08}` per member, quota 35 TB each, libfuse 3.18.3 (a copy of another session's built `deps/libfuse`), buffered I/O, client write budget 256 MiB (2,048 chunks). Source: 10 GiB of `/dev/urandom` on the client's local disk. A fresh format before every run, leaders pinned (group 0 on node 2, group 2 on node 3), `dd bs=1M count=10240 conv=fsync,excl`. Dec 8 14:30-14:39 UTC. All runs returned 0; bytes compared after a remount for P1 and H1: identical. **Shared hosts:** another agent's port-1981 cluster (`efsd-candidate`) was running on the client fcstor007 and the members fcstor008 and fcstor009. It was not noticed until after the runs, because the process check looked for the name `efsd`; it was not touched. Before the runs those hosts had load 0.00-0.02; the client's load at each start was under 1.1, and its load during the runs was not recorded.

Binaries (sha256 prefixes): `efsd` `a1ec8d5feece2786`, `efs-mgmt` `b0b232d520ed4cf6`, `efs-fuse` `ab55fd53f51b41a5`; the hooked client was rebuilt once with one more timer (`432da860ac2c3404`, then `489e815c558daf29` for H4-H8).

dd+fsync wall, s: plain 17.57, 17.76; hooked H1-H8 17.23, 17.56, 17.59, 17.76, 17.56, 17.38, 17.59, 17.58. The hooks show no cost.

## A chunk's four stages (H6, H7, H8)

A chunk's buffer is held from `write()` until its REPORT is accepted.

| stage | mean ms a chunk | chunks in it, on average |
|---|---|---|
| dirty, upload not started | 102, 100, 105 | 483, 465, 488 |
| uploading | 5.4, 5.4, 5.4 | 25, 25, 25 |
| stored, not yet in a REPORT | 149, 149, 153 | 701, 694, 714 |
| in a REPORT | 67, 72, 67 | 315, 335, 314 |

## What limits the rate

| H6, H7, H8 | |
|---|---|
| time with exactly 32 uploads in flight, s | 8.9, 8.8, 8.9 |
| time with no upload and a REPORT in flight, s | 2.80, 3.00, 2.95 |
| time with no upload and no REPORT, s | 0.05, 0.05, 0.05 |
| in the no-upload time: chunks dirty / stored / in the REPORT | 0 / 147 / 1585, 0 / 167 / 1620, 0 / 185 / 1539 |
| time a REPORT send was in flight, s | 7.50, 7.65, 7.55 |
| REPORT send, fitted ms | 3.32 + 0.060 a record, 3.26 + 0.062, 3.45 + 0.061 (r² 0.94-0.95) |
| largest REPORT, records | 1888, 1872, 1912 |
| REPORTs that carry half of all records | 24 of 779, 24 of 786, 25 of 748 |
| releasing the buffers after the answer, s (all REPORTs) | 0.07 |
| `write()` wait at the buffer gate, s | 4.75, 4.56, 5.06 |

- **Stop and go.** About 24 REPORTs a run are very large (1,300 records or more). While one is out, it holds about 200 MiB of the 256 MiB, nothing is dirty and nothing uploads. That is 16-17% of the run.
- **The upload pipeline is a second limit.** In the rest of the run 30-32 uploads are mostly in flight at 5.4 ms each, about 5,700 chunks a second (about 0.7 GiB/s). Inferred, not tested: with free REPORTs this rate alone would still take about 14 s for 10 GiB.
- **Not the limit:** releasing buffers after the answer (0.0008 ms a record).
- **A correction to an earlier estimate:** per-record REPORT cost is about 0.06 ms, not the 0.18 ms read from two points on another cluster. A REPORT is in flight 43% of the run, not all of it.

## 64 uploads at once instead of 32

- **Verdict:** measured, same day, at the user's request. The 10 GiB write took a median **14.34 s against 17.75 s** (19% less; about 714 against 577 MiB/s). `write()` p99 did not change. A measurement variant only: not a product change, no gate (NOTRUN).
- **Variant:** `scripts/evidence/k260/stages/put64.py` sets `EFS_WRITE_PIPELINE` to 64 in the client's upload code (`write.c`) and parity reserve (`bufpool.c`) only. RDMA send buffers, reads and FUSE sizes keep 32. Members ran the same plain build for both sides.
- **Setup differences from above:** client fcstor006, members fcstor004, fcstor005, fcstor012, fcstor013 (nodes 1-4), quota 30 TB each (35 TB was refused on these disks). The port-1981 cluster was on none of them. fcstor004-006 had been in use by the K238 session earlier: before the series no efs process was found on these hosts and that session's tree was gone from the shared home; at 15:27, during a pause, only this run's members were running. The 32 side reproduces the first series, so other load is unlikely to have shaped the result. Source `5eea08287` (`src` is unchanged on devel `b053bf4ea`). A fresh format before every run; sides alternated. Dec 8 15:02-15:31 UTC.
- Binaries (sha256 prefixes): `efsd` `fe5cda8ab7a9a99d`, `efs-mgmt` `c2b05332ef7373e9`; `efs-fuse` 32 `a1c4196ad88a28eb`, 64 `cd334350dc9aa5e0`; hooked 32 `e1b8529b24a76f66`, 64 `8f25b84ea2b89633`.
- All runs returned 0; bytes after a remount identical for the first plain run of each side. One latency run (64) was discarded because the connection to the hosts dropped during it, and was run again.

| three runs a side | 32 | 64 |
|---|---|---|
| plain: dd+fsync, s | 17.66, 17.92, 17.75 | 14.34, 14.48, 14.26 |
| strace: dd+fsync, s (same runs as the five rows below) | 17.72, 17.30, 17.59 | 15.61, 14.65, 15.82 |
| strace: time in all `write()`, s | 15.70, 15.25, 15.66 | 13.66, 12.65, 13.71 |
| strace: `write()` p50, ms | 0.30, 0.31, 0.31 | 0.32, 0.31, 0.35 |
| strace: `write()` p95, ms | 5.59, 5.91, 5.09 | 7.49, 2.61, 8.40 |
| strace: `write()` p99, ms | 28.6, 24.2, 29.7 | 25.5, 24.3, 25.8 |
| strace: longest `write()`, ms | 159, 173, 148 | 139, 122, 129 |
| strace: `write()` calls over 100 ms | 25, 19, 20 | 1, 3, 1 |
| hooked: upload, mean ms a chunk | 5.4, 5.3, 5.4 | 10.0, 10.0, 10.3 |
| hooked: chunks a second | 4610, 4641, 4680 | 5715, 5726, 5589 |
| hooked: time at exactly 32 or 64 uploads, s | 9.0, 8.7, 8.9 | 5.3, 5.0, 5.5 |
| hooked: no upload while a REPORT is out, s | 2.95, 3.16, 2.76 | 0.77, 0.47, 0.68 |
| hooked: wait at the buffer gate, s | 4.62, 4.97, 5.18 | 1.61, 1.50, 1.19 |
| hooked: stored, waiting for a REPORT, ms | 152, 151, 153 | 109, 106, 106 |

- The `write()` figures come from traced runs. On the 64 side those were up to 1.5 s slower than its plain runs (32: no slower), and the two slowest have the higher p95.
- Twice the uploads gave about 22% more chunks a second, because each upload took almost twice as long. What stretches it is not measured. It need not be the servers: one candidate was the client's RDMA send buffers per connection (ruled out below), another is the ticket STATUS call on two connections found by [K261](k261-one-proof-20261207.md).
- Why the no-upload time shrank is not explained.
- **Not tested:** reads, many files or clients, small or random writes, TCP, server and client CPU or memory, the K171 waits and error paths with more jobs in flight, other counts than 32 and 64. A product change needs these first.
- Reproduce: build `src64` (and `hooked64`) as copies of `src` with `put64.py TREE` (then the private hooks), and run `QUOTA=30000000000000 MEMBERS="..." ADDRS="..." CLIENT=... bash all.sh A1:plain:verify B1:plain64:verify HA1:hooks HB1:hooks64 SA1:strace SB1:strace64 ...`. Cleanup as above; done after this run, no raw capture kept.

## 32, 48, 64, and 64 with 64 send buffers

- **Verdict:** measured the same day, as the "fable questions" review asked and the user approved. 64 gives a median **14.21 s against 17.71 s** (20% less); 48 gives 15.68 s (11%). Raising the RDMA send buffers with it changes nothing. Measurement variants only (NOTRUN as a gate).
- **Variants:** `scripts/evidence/k260/stages/put64.py TREE 48`, `TREE 64`, and `TREE 64 64` (the last also sets `EFS_RDMA_NSEND`). Same hosts, quota and source as the section above (`src` unchanged on devel `ee4c542c2`). A fresh format before each run, order rotated between rounds, five plain and three hooked runs a variant. Dec 8 15:51-16:14 UTC. 32 runs, all returned 0; bytes after a remount identical in the first plain run of each variant. An earlier attempt that ran one write only (a mistake in how the run list was passed) is discarded.
- Binaries (sha256 prefixes): `efsd` `40684b0d07e860f4`, `efs-mgmt` `de3b4aa5ea28caa4`; `efs-fuse` 32 `ac8a344c9141e182`, 48 `4209eaad08288f6f`, 64 `891652c46be85f41`, 64+buffers `fdf96734a52eada2`; hooked `b0c986eacc9d0cf7`, `d6e39a617e74379c`, `9f4206c2dfe3fba4`, `9d36a979fd57cf2f`.

| median (plain row: with range) | 32 | 48 | 64 | 64 + 64 buffers |
|---|---|---|---|---|
| plain dd+fsync, s | 17.71 (17.44-17.77) | 15.68 (15.65-15.95) | 14.21 (14.04-14.58) | 14.40 (14.06-14.55) |
| upload, mean ms a chunk | 5.4 | 7.6 | 10.0 | 9.9 |
| chunks a second | 4639 | 5323 | 5778 | 5677 |
| no upload while a REPORT is out, s | 3.06 | 1.51 | 0.48 | 0.43 |
| wait at the buffer gate, s | 4.52 | 2.77 | 1.37 | 1.21 |
| client sends that waited for a buffer or credit, per run | 225 | 143 | 47 | 45 |
| client peak resident memory, MiB | 588 | 614 | 656 | 646 |
| client pinned (registered) memory, MiB | 92 | 114 | 154 | 145 |
| connections to the members after the write | 116 | 147 | 203 | 187 |

- **Send buffers are not why uploads slow down.** Each upload takes its own connection to each member and sends one fragment on it (`put_fragments_parallel_once`, read in the source), so uploads do not share send buffers; the run with 64 of them agrees. Send waits are a few hundred among some 245,000 fragment sends.
- **Count:** of those tested, 64. 48 keeps a little under 60% of the gain.
- **Cost of 64 over 32:** about 70 MiB more resident and 60 MiB more pinned memory on the client, and about 90 more connections.
- **Still not known:** what stretches an upload from 5.4 to 10 ms. The members were not timed; the ticket STATUS call found by [K261](k261-one-proof-20261207.md) is a candidate, not a finding.
- `write()` latency was not traced in this series. The limits listed in the section above still hold.
- Reproduce: build `src48`, `src64`, `src64s` (and `hooked*`) as copies of `src` with `put64.py` (then the private hooks, which also print the send-wait count at exit), then `bash all.sh P32-1:plain:verify P48-1:plain48:verify H64s-1:hooks64s ...` with `QUOTA`, `MEMBERS`, `ADDRS`, `CLIENT` as above. Cleanup done; no raw capture kept.

## Not measured

- Why REPORTs grow that large and why stored chunks wait about 150 ms for one.
- What the 5.4 ms of an upload is made of here. The [K261 measurement](k261-one-proof-20261207.md) on other runs found the ticket STATUS call the largest part.
- Whether more uploads in flight raise the rate or only the latency (answered below for 64: some of both).
- In the no-upload time, whether `write()` waited at the buffer gate or for the REPORT's publication slot (this build had no slot timer).
- One file, one stream, one cluster shape.

## Reproduce

Scripts: `scripts/evidence/k260/stages/member.sh`, `scripts/evidence/k260/stages/pin.sh`, `scripts/evidence/k260/stages/run.sh`, `scripts/evidence/k260/stages/all.sh`, `scripts/evidence/k260/stages/reduce.py` (hosts, addresses and run names are written in them).

1. Unpack `git archive 5eea08287` as `~/k260st/src` (shared home) with `deps/libfuse`, run `make efsd efs-mgmt efs-fuse`, and copy the five scripts to `~/k260st/`.
2. Copy `src` to `~/k260st/hooked`, add the timers and `make efs-fuse` there. Private hooks: `k260-stage-hooks-5eea08287/` in the session's shared notes folder (`patch.py TREE`). To rebuild them, record a monotonic time per chunk index after `dcache_store_full_owned_run`, around `dcache_put_now_budgeted`, in `dcache_cycle_sent` and in the `owns_body` branch of `dcache_note_committed`; per REPORT around `report_send_records` and around the release loop after an OK answer; per `write()` around `fuse_write_admit_run` with the buffer use. Event kinds are the numbers at the top of `reduce.py`'s sections.
3. On the client: `/tmp/k260st/src.dat` (10 GiB random).
4. `ORCD=<orcd helper> bash all.sh P1:plain:verify H1:hooks:verify H2:hooks ...`
5. Cleanup: `member.sh wipe` on each member, then `edelete` `/tmp/k260st` and `~/k260st`.

Done after this run: members, run directories, client files and builds removed. No event file or other raw capture is kept.
