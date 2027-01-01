# J2 · Where one mount stops gaining throughput

**One mount reached about 1,120 creates/s at 12 writers and gained little beyond that, four writers short of the 16-slot ceiling.**

| Writers | Creates/s | Median create, ms | 99th percentile, ms |
| --- | --- | --- | --- |
| 1 | 160.32 | 6.208 | 8.628 |
| 4 | 488.68 | 7.863 | 13.648 |
| 8 | 897.80 | 8.421 | 16.108 |
| 12 | 1,120.87 | 9.877 | 21.312 |
| 16 | 1,105.38 | 13.004 | 34.804 |
| 20 | 1,137.97 | 15.159 | 45.288 |
| 24 | 1,108.80 | 18.209 | 63.000 |
| 32 | 1,124.22 | 23.399 | 88.592 |
| 48 (I2) | 1,114.36 | 34.669 | 139.969 |

Going from 8 to 12 writers raised throughput by 24.8%. From 12 through 32 the range was 1,105.38–1,137.97 creates/s. The fastest cell, 20 writers, gained only 1.5% over 12. The 99th percentile grew from 21.312 to 88.592 ms between 12 and 32. The [I2 result](../astra-next-20261230i/i2-create-limit.md) at 48 falls in the same rate range. We did not sample between 8 and 12 or measure slot occupancy, so the precise threshold and cause remain open.

Both shared hosts also had E0 cluster holds in the tracker samples for J2 and I2. No other J workload ran during these cells. Members 1 and 2 led groups 0 and 2 at both boundaries of all eight J2 runs. The earlier I2 comparison used leaders 1 and 3 on a separate cluster.

## How the mount admits a create

1. **At most 16** ordinary operation identities can be outstanding per mount, shared with other operations. `include/efs/opid.h:20` sets `EFS_OPID_REPLY_CACHE` to 16. `src/client/client_internal.h:165,173–179` uses it for `EFS_OPID_INFLIGHT` and keeps blocking lock waits separate.
2. `src/client/inode_rpc.c:2175–2190,469–475` takes an identity in `efs_client_create_begin`. Admission stops if every slot is taken or the next sequence is 16 ahead of the oldest outstanding one, even if newer operations have freed slots.
3. `src/client/inode_rpc.c:551–584,613–620,2235–2239` waits in `opid_begin` on `opid_cv` with `opid_mu`. Completion frees the slot and broadcasts. The 50 ms cap bounds one deadline recheck and a wake can come sooner.

## Method and commands

EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once with the verified binaries retained from F through I. On the fresh `astra-j-single-20261230j` cluster one untraced mount stayed up for all eight J2 cells in table order. Each cell used 10,000 empty files in all, one new directory per writer, with file numbers divided round-robin. Writers began together at a barrier and closed each exclusive create immediately. Setup and leadership checks were outside the measured interval. [J3](j3-one-create.md) used a separate mount afterward.

Timing matches I2. A sample spans the start of `openat(O_CREAT | O_EXCL | O_WRONLY)` through return from `close`. Rate uses the first start and last close on the same monotonic clock. The median averages the two middle observations and the 99th percentile is rank 9,900. I checked the copied I2 row against its retained 10,000 timing triples. [paths.md](paths.md) lists the raw readings and CSV.

These are the original driver commands on the Mac. The four saved scripts per run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nextj/series.py single >nextj/single.log 2>&1
```

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextj
bash source
python3 -B results.py single
python3 -B report2.py --publish
```
