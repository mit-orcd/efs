# F · Retained runs, evidence and build identity

All six clusters exited normally. The final checks matched the file sizes and verified the retained directories, 18 private stores and 21 detached mount points. Both shared tracker holds were released. No product changes, commits or board messages.

EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once. The times below are the server supervisor start and finish in UTC on 30 December 2026. F3 overlapped the other measurements after the anchor. No two other cases overlapped.

| Step | Run | Members | Control | Start | Finish | Mounts |
| --- | --- | --- | --- | --- | --- | --- |
| Anchor | astra-f-anchor-20261229f | 24280–24282 | 24283 | 03:49:22 | 03:49:46 | 2 |
| F3 | astra-f-split-20261229f | 24270–24272 | 24273 | 03:50:07 | 07:38:19 | 1 |
| F1 | astra-f-places-20261229f | 24290–24292 | 24293 | 03:50:28 | 03:52:29 | 8 |
| F2 | astra-f-shared-20261229f | 24300–24302 | 24303 | 03:52:47 | 04:00:41 | 8 |
| F4 | astra-f-one-20261229f | 24310–24312 | 24313 | 04:01:21 | 04:23:07 | 1 |
| F4 | astra-f-many-20261229f | 24320–24322 | 24323 | 04:24:33 | 04:37:56 | 1 |

## Run directories

Each block gives the server run directory and its three store top directories on fcstor012, then the client run directory and all mount points on fstor007. The raw files remain in the run directories. Each store includes its EFS-managed contents. A detached mount point is an empty directory. The test files remain in the stores.

### Anchor · astra-f-anchor-20261229f

```text
fcstor012
/data1/08/astra-f-anchor-20261229f
/data1/08/astra-f-anchor-20261229f/n1
/data1/08/astra-f-anchor-20261229f/n2
/data1/08/astra-f-anchor-20261229f/n3

fstor007
/data1/efs/runs/astra-f-anchor-20261229f
/data1/efs/mounts/astra-f-anchor-20261229f-prepare
/data1/efs/mounts/astra-f-anchor-20261229f-anchor-m0
```

### F3 · astra-f-split-20261229f

```text
fcstor012
/data1/07/astra-f-split-20261229f
/data1/07/astra-f-split-20261229f/n1
/data1/07/astra-f-split-20261229f/n2
/data1/07/astra-f-split-20261229f/n3

fstor007
/data1/efs/runs/astra-f-split-20261229f
/data1/efs/mounts/astra-f-split-20261229f-watch
```

### F1 · astra-f-places-20261229f

```text
fcstor012
/data1/08/astra-f-places-20261229f
/data1/08/astra-f-places-20261229f/n1
/data1/08/astra-f-places-20261229f/n2
/data1/08/astra-f-places-20261229f/n3

fstor007
/data1/efs/runs/astra-f-places-20261229f
/data1/efs/mounts/astra-f-places-20261229f-prepare
/data1/efs/mounts/astra-f-places-20261229f-writers8-m0
/data1/efs/mounts/astra-f-places-20261229f-writers16-m0
/data1/efs/mounts/astra-f-places-20261229f-writers32-m0
/data1/efs/mounts/astra-f-places-20261229f-writers48-m0
/data1/efs/mounts/astra-f-places-20261229f-writers96-m0
/data1/efs/mounts/astra-f-places-20261229f-dual-m0
/data1/efs/mounts/astra-f-places-20261229f-dual-m1
```

### F2 · astra-f-shared-20261229f

```text
fcstor012
/data1/06/astra-f-shared-20261229f
/data1/06/astra-f-shared-20261229f/n1
/data1/06/astra-f-shared-20261229f/n2
/data1/06/astra-f-shared-20261229f/n3

fstor007
/data1/efs/runs/astra-f-shared-20261229f
/data1/efs/mounts/astra-f-shared-20261229f-prepare
/data1/efs/mounts/astra-f-shared-20261229f-shared1-m0
/data1/efs/mounts/astra-f-shared-20261229f-shared2-m0
/data1/efs/mounts/astra-f-shared-20261229f-shared2-m1
/data1/efs/mounts/astra-f-shared-20261229f-shared4-m0
/data1/efs/mounts/astra-f-shared-20261229f-shared4-m1
/data1/efs/mounts/astra-f-shared-20261229f-shared4-m2
/data1/efs/mounts/astra-f-shared-20261229f-shared4-m3
```

### F4 · astra-f-one-20261229f

```text
fcstor012
/data1/05/astra-f-one-20261229f
/data1/05/astra-f-one-20261229f/n1
/data1/05/astra-f-one-20261229f/n2
/data1/05/astra-f-one-20261229f/n3

fstor007
/data1/efs/runs/astra-f-one-20261229f
/data1/efs/mounts/astra-f-one-20261229f-writer
```

### F4 · astra-f-many-20261229f

```text
fcstor012
/data1/01/astra-f-many-20261229f
/data1/01/astra-f-many-20261229f/n1
/data1/01/astra-f-many-20261229f/n2
/data1/01/astra-f-many-20261229f/n3

fstor007
/data1/efs/runs/astra-f-many-20261229f
/data1/efs/mounts/astra-f-many-20261229f-writer
```

## Evidence index

- Anchor and F1 use the client `results.jsonl`, per-mount `.pairs` timing files and `.fuse.log` counters, with server leader snapshots in `member.jsonl`.
- F2 adds per-mount `.callbacks.bin` and `.times.bin` and the per-case `.report.json` reductions.
- F3 uses `results.jsonl` on the client and `member.jsonl`, `start-n1.log` through `start-n3.log`, `.raft.json` snapshots and `.entries.csv` per sample on the server. The log intervals are disjoint.
- F4 uses the server's `generations.jsonl`, two `.files.json` inventories per point, `.trace` files with corresponding `.trace.json` commands and `.trace.err`, and `start-n1.log`. Client `results.jsonl` records writer stops and any parent metadata updates. EFS rotates published views itself. The saved inventories preserve the sizes and inode identities when published.
- All run top directories have `run.out`, `run.err`, `run.exit` and the scripts actually used. The local data subdirectories below contain selected verified copies and `directory.json` with every top-level filename and byte count on that side. The launch logs contain the post-run PID, mount and listener checks. The separate final checks compare the inventories and check ownership.

### Local reports and comparison inputs

```text
/Users/mike/git/efs/review-20261217/out/astra-next-20261229f/f1-places.md
/Users/mike/git/efs/review-20261217/out/astra-next-20261229f/f2-shared-mounts.md
/Users/mike/git/efs/review-20261217/out/astra-next-20261229f/f3-split-end.md
/Users/mike/git/efs/review-20261217/out/astra-next-20261229f/f4-catalogue-growth.md
/Users/mike/git/efs/review-20261217/out/astra-next-20261229f/paths.md
/Users/mike/git/efs/review-20261217/out/astra-next-20261229f/STATUS.md
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/outputs/astra-next-20261229f
/Users/mike/git/efs/review-20261217/out/astra-next-20261229e/step2-create-under-load.md
/Users/mike/git/efs/review-20261217/out/astra-next-20261229e/step1-directory-split.md
```

### Local harness, ledger and final checks

```text
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/ledger
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/adapt.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/adapttimer.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/anchor.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/build
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/build.1798602457121075000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/build.1798602464467322000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/buildstate
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/buildstate.1798602468160260000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/buildstate.1798602469828609000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/buildstate.1798602483205880000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/buildstate.1798602485156798000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/buildstate.1798602493131105000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/buildstate.1798602528262179000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/catalogue-check
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/catalogue-check.1798605504566198000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/catalogue-verify
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/catalogue-verify.1798605527605192000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/catalogue-verify.1798605532967052000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/catalogue.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/cluster.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/collect.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/deliver.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/entrycounts.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/final-check-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/final-check-client.1798616394358976000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/final-check-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/final-check-server.1798616383429855000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/final-check-server.1798616392911051000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/launch.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/locate.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/many-progress
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/many.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/measure.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/metrics.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/one-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/one-progress
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/one.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/overlap.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/pathlist.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/places-progress
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/places.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/plan.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/pre
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/pre-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/pre-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/remote.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/report1.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/report2.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/report3.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/report4.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/series.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/session.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/shared-progress
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/shared.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/split-progress
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/split.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/taglist.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/timing.c
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/track.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/watch
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/workload.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/writers.c
```

### astra-f-anchor-20261229f · exact command files and local copies

```text
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/anchor/stage-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/anchor/stage-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/anchor/go-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/anchor/go-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/anchor/check-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/anchor/check-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/anchor/read-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/anchor/read-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/anchor/data/server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/anchor/data/client
```

### astra-f-split-20261229f · exact command files and local copies

```text
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/split/stage-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/split/stage-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/split/go-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/split/go-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/split/check-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/split/check-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/split/read-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/split/read-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/split/data/server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/split/data/client
```

### astra-f-places-20261229f · exact command files and local copies

```text
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/places/stage-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/places/stage-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/places/go-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/places/go-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/places/check-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/places/check-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/places/read-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/places/read-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/places/data/server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/places/data/client
```

### astra-f-shared-20261229f · exact command files and local copies

```text
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/shared/stage-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/shared/stage-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/shared/go-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/shared/go-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/shared/check-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/shared/check-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/shared/read-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/shared/read-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/shared/data/server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/shared/data/client
```

### astra-f-one-20261229f · exact command files and local copies

```text
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/one/stage-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/one/stage-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/one/go-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/one/go-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/one/check-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/one/check-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/one/read-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/one/read-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/one/data/server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/one/data/client
```

### astra-f-many-20261229f · exact command files and local copies

```text
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/many/stage-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/many/stage-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/many/go-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/many/go-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/many/check-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/many/check-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/many/read-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/many/read-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/many/data/server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextf/many/data/client
```

## Build and commands

The two source trees came from the same Git tree. Each build directory is listed under its home-directory path and its resolved scratch path. Each checkout was built under its own host-specific path with `screen`. The split used the test-hook target. The other five clusters used normal members. The build logs, exit files and all generated files remain under each build directory. Build checks and transcripts are in the local harness directory. These are the binaries verified before the runs and at the final check.

### fcstor012 · SHA-256

```text
/home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f
/orcd/scratch/orcd/001/erbmi1/efs/astra-f-build-fcstor012-20261229f
/home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/build.log
/home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/build.exit
d1f6c61c51e8b745ac21630fb0292515df4a0fee89343b285fd76a19049f2a99  /home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/efsd
d8c6c88a18c8918163e3f68d838d8e71d55df9c4289382a173cc245049e06d47  /home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/efs-mgmt
2468ef2ade43a78c504bc1d40f41f3433960c7e8227145cc6d078531ac432280  /home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/tests/faults/efsd
```

### fstor007 · SHA-256

```text
/home/erbmi1/orcd/scratch/efs/astra-f-build-fstor007-20261229f
/orcd/scratch/orcd/001/erbmi1/efs/astra-f-build-fstor007-20261229f
/home/erbmi1/orcd/scratch/efs/astra-f-build-fstor007-20261229f/build.log
/home/erbmi1/orcd/scratch/efs/astra-f-build-fstor007-20261229f/build.exit
0c85205d3e52f6ddc476d016f6915245d4d35a283965b2eb84b27c30b0df9e50  /home/erbmi1/orcd/scratch/efs/astra-f-build-fstor007-20261229f/efs-fuse
aae660a9a068b02a3d99a3e66007b311899ff5ac0c10781a6b55539d8da3f8fc  /home/erbmi1/orcd/scratch/efs/astra-f-build-fstor007-20261229f/efs-mgmt
```

The local tracker ledger records the checkouts, session, agent, activity, shared hosts and release responses. All remote shell input went through `nextf/remote.py` with the tracker ownership check and the transfer lock. The saved stage and go files are literal shell input including the complete measurement code. The original runs were single-use. A new measurement needs new directories and available ports.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
git -C /Users/mike/git/efs rev-parse 'v1.0.3-alpha^{commit}' 'v1.0.3-alpha^{tree}'
python3 -B nextf/remote.py fcstor012 build
python3 -B nextf/remote.py fstor007 build
```

Both builds used the following shell input.

```sh
set -euo pipefail
umask 077
test "$(id -un)" = erbmi1
src=$HOME/orcd/scratch/efs/efs-src.git
tree=53f32962136e241476fecbccec3581b678b9d8e7
host=$(hostname -s | cut -d- -f1)
case $host in
 fcstor012) targets='efsd efs-mgmt tests/faults/efsd' ;;
 fstor007) targets='efs-fuse efs-mgmt' ;;
 *) exit 2 ;;
esac
d=$HOME/orcd/scratch/efs/astra-f-build-$host-20261229f
mkdir -m 700 "$d"
cd "$d"
git -C "$src" archive "$tree" Makefile src include deps scripts tests | tar xf -
sha256sum Makefile src/server/raft_host.c src/client/inode_rpc.c
export EFS_GIT_ID=cb0b11071875 EFS_GIT_BRANCH=v1.0.3-alpha EFS_GIT_DESCRIBE=v1.0.3-alpha EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3
export targets
screen -dmS "astra-f-build-$host-20261229f" bash -c 'timeout 360 make -j4 $targets >build.log 2>&1; echo $? >build.exit'
```

The step reports give the driver commands. For each run the driver staged the client and server, started the server in screen, waited for readiness and then started the client in screen. Each check and collection also verified the tracker holds. The last remote operations and the release were

```sh
python3 -B nextf/pathlist.py audit
python3 -B nextf/track.py release
```
