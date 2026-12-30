# G · Retained runs, evidence and build identity

All four clusters exited normally. The final checks matched the file sizes and verified the retained directories, 12 private stores and 27 detached mount points. Both shared tracker holds were released. No product changes, commits or board messages.

EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once with the verified binaries retained from F. The times below are the server supervisor start and finish in UTC on 30 December 2026. G2 overlapped the other measurements. No two other cases overlapped.

| Step | Run | Members | Control | Start | Finish | Mounts |
| --- | --- | --- | --- | --- | --- | --- |
| G1 | astra-g-members-20261230g | 24240–24242 | 24243 | 13:53:57 | 13:55:12 | 16 |
| G2 | astra-g-split-20261230g | 24250–24252 | 24253 | 13:55:11 | 17:43:23 | 1 |
| G3 | astra-g-shared-20261230g | 24260–24262 | 24263 | 13:55:53 | 14:00:27 | 9 |
| G4 | astra-g-hour-20261230g | 24270–24272 | 24273 | 14:01:02 | 15:14:46 | 1 |

## Run directories

Each block gives the server run directory and its three store directories on fcstor012, then the client run directory and all mount points on fstor007. The raw files remain in the run directories. Each store includes its EFS-managed contents. The detached mount directories remain on disk. The stores retain the measured state, including the workload unlinks in G2.

### G1 · astra-g-members-20261230g

```text
fcstor012
/data1/08/astra-g-members-20261230g
/data1/08/astra-g-members-20261230g/n1
/data1/08/astra-g-members-20261230g/n2
/data1/08/astra-g-members-20261230g/n3

fstor007
/data1/efs/runs/astra-g-members-20261230g
/data1/efs/mounts/astra-g-members-20261230g-prepare
/data1/efs/mounts/astra-g-members-20261230g-mounts1-m0
/data1/efs/mounts/astra-g-members-20261230g-mounts2-m0
/data1/efs/mounts/astra-g-members-20261230g-mounts2-m1
/data1/efs/mounts/astra-g-members-20261230g-mounts4-m0
/data1/efs/mounts/astra-g-members-20261230g-mounts4-m1
/data1/efs/mounts/astra-g-members-20261230g-mounts4-m2
/data1/efs/mounts/astra-g-members-20261230g-mounts4-m3
/data1/efs/mounts/astra-g-members-20261230g-mounts8-m0
/data1/efs/mounts/astra-g-members-20261230g-mounts8-m1
/data1/efs/mounts/astra-g-members-20261230g-mounts8-m2
/data1/efs/mounts/astra-g-members-20261230g-mounts8-m3
/data1/efs/mounts/astra-g-members-20261230g-mounts8-m4
/data1/efs/mounts/astra-g-members-20261230g-mounts8-m5
/data1/efs/mounts/astra-g-members-20261230g-mounts8-m6
/data1/efs/mounts/astra-g-members-20261230g-mounts8-m7
```

### G2 · astra-g-split-20261230g

```text
fcstor012
/data1/07/astra-g-split-20261230g
/data1/07/astra-g-split-20261230g/n1
/data1/07/astra-g-split-20261230g/n2
/data1/07/astra-g-split-20261230g/n3

fstor007
/data1/efs/runs/astra-g-split-20261230g
/data1/efs/mounts/astra-g-split-20261230g-watch
```

### G3 · astra-g-shared-20261230g

```text
fcstor012
/data1/06/astra-g-shared-20261230g
/data1/06/astra-g-shared-20261230g/n1
/data1/06/astra-g-shared-20261230g/n2
/data1/06/astra-g-shared-20261230g/n3

fstor007
/data1/efs/runs/astra-g-shared-20261230g
/data1/efs/mounts/astra-g-shared-20261230g-prepare
/data1/efs/mounts/astra-g-shared-20261230g-shared1-m0
/data1/efs/mounts/astra-g-shared-20261230g-shared1-m1
/data1/efs/mounts/astra-g-shared-20261230g-shared1-m2
/data1/efs/mounts/astra-g-shared-20261230g-shared1-m3
/data1/efs/mounts/astra-g-shared-20261230g-shared2-m0
/data1/efs/mounts/astra-g-shared-20261230g-shared2-m1
/data1/efs/mounts/astra-g-shared-20261230g-shared2-m2
/data1/efs/mounts/astra-g-shared-20261230g-shared2-m3
```

### G4 · astra-g-hour-20261230g

```text
fcstor012
/data1/05/astra-g-hour-20261230g
/data1/05/astra-g-hour-20261230g/n1
/data1/05/astra-g-hour-20261230g/n2
/data1/05/astra-g-hour-20261230g/n3

fstor007
/data1/efs/runs/astra-g-hour-20261230g
/data1/efs/mounts/astra-g-hour-20261230g-writer
```

## Evidence index

- G1 uses `results.jsonl` and the client `.pairs` timing files. Each server `-start.report.json` and `-end.report.json` holds the process and thread readings, with leaders in `member.jsonl`.
- G2 retains the raw `.getdents` outputs, `.mismatch.json` name checks and `results.jsonl` on the client. The server has `offsets.csv`, `offsets.py`, `tail.csv`, `member.jsonl`, `start-n1.log` through `start-n3.log`, `.raft.json` snapshots and per-interval `.entries.csv`, `.moves.report.json` and `.hook.json` where applicable.
  The two local `audit-log` transcripts contain the independently verified complete DIR record list used in G2. Both groups passed the contiguous-index check. The original m210 interval diagnostic and its incomplete CSV remain in place.
- G3 retains the client `.pairs`, `.callbacks.bin`, `.times.bin`, `.attempts.csv` and `.report.json` reductions, and the member snapshots and logs on the server.
- G4 retains the server trace `hour.trace`, its `.json` command and `.err` companion, `hour.report.json`, `hour.reduced.json`, `hour.stages.json`, `start-n1.log`, `views.jsonl`, `generations.jsonl`, `window.json` and the individual generation `.files.json` inventories. EFS rotates its own published views, so the inventories preserve their sizes and inode identities.
- All run directories have `run.out`, `run.err`, `run.exit` and the scripts actually used. The local data subdirectories below contain selected verified copies and `directory.json` with every top-level filename and byte count on that side. The launch logs contain the post-run PID, mount and listener checks. The separate final checks compare the inventories and check ownership.

### Local reports and comparison inputs

```text
/Users/mike/git/efs/review-20261217/out/astra-next-20261230g/g1-members.md
/Users/mike/git/efs/review-20261217/out/astra-next-20261230g/g2-split-pace.md
/Users/mike/git/efs/review-20261217/out/astra-next-20261230g/g3-extra-pairs.md
/Users/mike/git/efs/review-20261217/out/astra-next-20261230g/g4-catalogue-hour.md
/Users/mike/git/efs/review-20261217/out/astra-next-20261230g/paths.md
/Users/mike/git/efs/review-20261217/out/astra-next-20261230g/STATUS.md
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/outputs/astra-next-20261230g
/Users/mike/git/efs/review-20261217/out/astra-next-20261229f/f1-places.md
/Users/mike/git/efs/review-20261217/out/astra-next-20261229f/f2-shared-mounts.md
/Users/mike/git/efs/review-20261217/out/astra-next-20261229f/f3-split-end.md
/Users/mike/git/efs/review-20261217/out/astra-next-20261229f/f4-catalogue-growth.md
/Users/mike/git/efs/review-20261217/out/astra-next-20261229f/paths.md
```

### Local harness, ledger and final checks

```text
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/ledger
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/adapt.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/audit-log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/audit-log.1798652039893120000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/audit-log.1798652635715944000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/boundary
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/catalogue.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/check-cuts
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/checklog.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/cluster.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/collect.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/deliver.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/entrycounts.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/final-check-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/final-check-client.1798652641385504000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/final-check-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/final-check-server.1798652639863751000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/first-extra
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/first-extra.1798639279209951000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/first-extra.1798639290201481000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/frames
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/g2-source.md
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/getcuts.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/hour.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/inspect-210
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/inspect-cuts
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/launch.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/listing.c
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/measure.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/memberdata.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/members.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/metrics.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/overlap.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/pathlist.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/plan.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/pre
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/pre-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/pre-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/progress-hour
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/progress-shared
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/progress-split
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/read-cuts
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/record-cuts
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/record-cuts.1798639475097264000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/remote.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/report1.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/report2.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/report3.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/report4.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/series.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/server-hour
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/server-split
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/session.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/shared.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/source-commands
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/source-lines.txt
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/split-review
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/split.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/split.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/splitdata.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/testreduce.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/timing.c
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/track.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/verify-hour
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/verify-hour.1798643916065751000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/verify-names
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/verify-names.1798643931464661000.log
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/workload.py
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/writers.c
```

### astra-g-members-20261230g · exact command files and local copies

```text
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/members/stage-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/members/stage-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/members/go-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/members/go-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/members/check-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/members/check-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/members/read-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/members/read-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/members/data/server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/members/data/client
```

### astra-g-split-20261230g · exact command files and local copies

```text
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/split/stage-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/split/stage-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/split/go-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/split/go-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/split/check-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/split/check-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/split/read-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/split/read-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/split/data/server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/split/data/client
```

### astra-g-shared-20261230g · exact command files and local copies

```text
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/shared/stage-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/shared/stage-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/shared/go-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/shared/go-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/shared/check-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/shared/check-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/shared/read-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/shared/read-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/shared/data/server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/shared/data/client
```

### astra-g-hour-20261230g · exact command files and local copies

```text
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/hour/stage-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/hour/stage-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/hour/go-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/hour/go-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/hour/check-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/hour/check-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/hour/read-server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/hour/read-client
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/hour/data/server
/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/hour/data/client
```

## Build and commands

G used the unchanged F build from tree `53f32962136e241476fecbccec3581b678b9d8e7`. No build or anchor run was repeated. Each build directory is listed under its home-directory path and its resolved scratch path. Each checkout was built under its own host-specific path with `screen`. The split used the test-hook target. The other three clusters used normal members. The build logs, exit files and all generated files remain under each build directory. Build checks and transcripts are in the local harness directory. These are the binaries verified before the runs and at the final check.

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

The local tracker ledger records the checkouts, session, agent, activity, shared hosts and release responses. All remote shell input went through `nextg/remote.py` with the tracker ownership check and the transfer lock. The saved stage and go files are literal shell input including the complete measurement code. The original runs were single-use. A new measurement needs new directories and available ports.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
git -C /Users/mike/git/efs rev-parse 'v1.0.3-alpha^{commit}' 'v1.0.3-alpha^{tree}'
python3 -B nextg/remote.py fcstor012 pre-server
python3 -B nextg/remote.py fstor007 pre-client
```

The step reports give the driver commands. For each run the driver staged the client and server, started the server in screen, waited for readiness and then started the client in screen. Each check and collection also verified the tracker holds. The final directory verification and tracker release used these commands.

```sh
python3 -B nextg/pathlist.py audit
python3 -B nextg/track.py release
```
