# Package M · Retained evidence

**All member processes stopped normally. Every mount detached, the assigned ports were clear and each pair of tracker holds was returned.** M5's two supervisors exited with status 1 following the restart timeout. The post-restart file count and leadership verification are NOTRUN. Stores, mount directories, logs and other output remain in place. No product changes or commits.

| Part | Run and screen prefix | Member ports / control | Start UTC | Finish UTC | Mounts | Top-level files |
| --- | --- | --- | --- | --- | --- | --- |
| M1 | astra-m-m1-20261231m | 24210–24212 / 24213 | 2026-12-31 14:43:58 | 2026-12-31 15:06:25 | 2 | 336 |
| M2 | astra-m-m2-20261231m | 24220–24222 / 24223 | 2026-12-31 15:11:11 | 2026-12-31 15:11:24 | 1 | 46 |
| M2B | astra-m-m2b-20261231m | 24220–24222 / 24223 | 2026-12-31 15:12:48 | 2026-12-31 18:23:16 | 1 | 216 |
| M3 | astra-m-m3-20261231m | 24230–24232 / 24233 | 2026-12-31 18:28:42 | 2026-12-31 18:37:05 | 30 | 495 |
| M4 | astra-m-m4-20261231m | 24240–24242 / 24243 | 2026-12-31 18:40:25 | 2026-12-31 18:44:44 | 63 | 386 |
| M5 | astra-m-m5-20261231m | 24250–24252 / 24253 | 2026-12-31 18:49:40 | 2026-12-31 22:50:46 | 1 | 294 |

Times cover each member supervisor. For M5, the finish time is the last recorded orderly member shutdown. The 64 GiB quota applies to each member. Both hosts used the L builds of `7a1711b8fcea05ed47955c56dbe278e2334f2167` in `/home/erbmi1/orcd/scratch/efs/astra-l-build-<host>-20261231l`. Each launch verified the matching SHA-256 sums with `pre-server` and `pre-client`. The [L inventory](../astra-next-20261231l/paths.md) gives original build records.

## Where to find the evidence

The local root is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextm`. The original instructions are in `/Users/mike/git/efs/review-20261217/in/astra-next-20261231m.md`. The Mac drivers are `run.py`, `track.py`, `series.py`, `launch.py`, `remote.py` and `collect.py`. Each part has a driver transcript `mN.log`, its own subdirectory `mN` and the corresponding reduction code `reportN.py`. The tracker ledger is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextm/ledger`. Report copies are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/outputs/astra-next-20261231m`.

In each local part directory the exact scripts sent to the two hosts are `stage-*`, `go-*`, `check-*` and `read-*`. Stage scripts include the test sources as run. Timestamped transcripts sit beside the scripts. `series.log` includes the supervision record. The copies in `data/client` and `data/server` include `run.out`, `run.err`, `run.exit`, timing records, logs and the raw leadership checks. See `data/client/results.jsonl` and `data/server/member.jsonl` for the cell records. `inventory.csv` lists all top-level remote files and sizes with SHA-256 for retrieved copies. `mounts.csv` and `members.csv` list exact paths and PIDs. `leaders.csv` records boundary checks from all three members. The store trees were left in place without a directory walk. All listed times use UTC unless marked otherwise.

### [M1](m1-operations.md)

- fcstor012 held the supervisor logs in `/data1/06/astra-m-m1-20261231m` and the three stores in its n1, n2 and n3 directories.
- fstor007 held the client files in `/data1/efs/runs/astra-m-m1-20261231m`. The detached mount directories have prefix `/data1/efs/mounts/astra-m-m1-20261231m-`.
- Local evidence is in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextm/m1`. The helper files are `data/client/m1.callbacks.bin` (40-byte FUSE events) and `data/client/m1.times.bin` (48-byte send and answer records). The `*.ops` files contain start, end and thread ID triples. `decode.py` produced `*.analysis.json`, `rates.csv`, `direct.csv`, `positions.csv`, `protocol.csv` and `side.csv` in the part directory. `names.py`, `codes.json` and `kernel.json` give numeric mappings. The worker check is in worker.py with results in worker.json and work.csv.
- Release receipts in the local ledger are `1798729724588256000-release.json`, `1798729724591030000-release.json`.

### [M2](m2-directory-size.md)

- fcstor012 held the supervisor logs in `/data1/08/astra-m-m2-20261231m` and the three stores in its n1, n2 and n3 directories.
- fstor007 held the client files in `/data1/efs/runs/astra-m-m2-20261231m`. The detached mount directories have prefix `/data1/efs/mounts/astra-m-m2-20261231m-`.
- Local evidence is in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextm/m2`. This phase saved the first 1,000 creations and their status before a logging error. The subsequent cells are in m2b. In both phases the `data/client/*.ops` triples contain start, return and numeric name index or listing count. `data/server/fill*.status` contains exact per-member counters. See `measurements.csv`, `rates.csv` and `stores.csv` for the reductions.
- Release receipts in the local ledger are `1798729939812248000-release.json`, `1798729939814848000-release.json`.

### [M2B](m2-directory-size.md)

- fcstor012 held the supervisor logs in `/data1/08/astra-m-m2b-20261231m` and the original M2 stores at /data1/08/astra-m-m2-20261231m/{n1,n2,n3}.
- fstor007 held the client files in `/data1/efs/runs/astra-m-m2b-20261231m`. The detached mount directories have prefix `/data1/efs/mounts/astra-m-m2b-20261231m-`.
- Local evidence is in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextm/m2b`. Continuation from create1000 through the million-name listing. Directory of the original M2 stores unchanged. Combined results in the m2 directory.
- Release receipts in the local ledger are `1798741653448371000-release.json`, `1798741653450710000-release.json`.

### [M3](m3-file-size.md)

- fcstor012 held the supervisor logs in `/data1/06/astra-m-m3-20261231m` and the three stores in its n1, n2 and n3 directories.
- fstor007 held the client files in `/data1/efs/runs/astra-m-m3-20261231m`. The detached mount directories have prefix `/data1/efs/mounts/astra-m-m3-20261231m-`.
- Local evidence is in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextm/m3`. The per-writer CSVs in data/client have size in KiB, concurrency, phase and writer index in their names. Prefix fs means fsync and cl means close only. They retain all digests, lengths, open-to-close and fsync intervals. verified.csv contains the checked rates, file counts and mismatches.
- Release receipts in the local ledger are `1798742359682311000-release.json`, `1798742359684726000-release.json`.

### [M4](m4-mounts.md)

- fcstor012 held the supervisor logs in `/data1/08/astra-m-m4-20261231m` and the three stores in its n1, n2 and n3 directories.
- fstor007 held the client files in `/data1/efs/runs/astra-m-m4-20261231m`. The detached mount directories have prefix `/data1/efs/mounts/astra-m-m4-20261231m-`.
- Local evidence is in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextm/m4`. All 62 timing files in data/client/*.pairs retain each start, open return and close return. The two s8.top transcripts and s8-top.report.json records are under data/server and data/client. See rates.csv and cpu.csv for cell results and individual CPU samples. The top headers use each host’s local clock.
- Release receipts in the local ledger are `1798742848703511000-release.json`, `1798742848705870000-release.json`.

### [M5](m5-four-hours.md)

- fcstor012 held the supervisor logs in `/data1/06/astra-m-m5-20261231m` and the three stores in its n1, n2 and n3 directories.
- fstor007 held the client files in `/data1/efs/runs/astra-m-m5-20261231m`. The detached mount directories have prefix `/data1/efs/mounts/astra-m-m5-20261231m-`.
- Local evidence is in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextm/m5`. The client files writer-*, continued-07.* and follow-* retain the minute logs and partial counts. The continuation scripts are resume5.py and follow5.py in the local root and remote client run. Their launch scripts and read-only progress checks are m5/continue-writer, remaining-writers, live-writers, inspect-worker and active-state. The original client and a writer-07 screen ran the same M5 workload. All data used the original mount and clock. See m5/segments.csv, interruptions.csv, errors.csv, pressure.csv, counts.csv and batches.csv for the reconciliation. minutes.csv, ten.csv, hours.csv and samples.csv hold rates, activity and store bytes. The clock is recorded in data/client/clock.report.json. Server files minute*.status, minute*.raft and minute*.report.json cover all 25 readings. Full logs start-n*.log and restart-n*.log, the two run.err files, series.log and releases.log document the restart timeout, shutdown and release. The helpers validate5.py, evidence5.py and logminutes.py check per-writer totals, match pressure timestamps and generate m5/log-counts.csv and log-examples.csv. No verification mount was reached.
- Release receipts in the local ledger are `1798757498497158000-release.json`, `1798757498499472000-release.json`.
