# Package N · Retained evidence

**All member processes stopped normally. Every mount detached, the assigned ports were clear and each pair of tracker holds was returned.** Stores, mount directories, logs and other output remain in place. No product changes or commits.

| Part | Run and screen prefix | Member ports / control | Start UTC | Finish UTC | Mounts | Top-level files |
| --- | --- | --- | --- | --- | --- | --- |
| N1 | astra-n-n1-20261231n | 24260–24262 / 24263 | 2027-01-01 02:31:02 | 2027-01-01 02:42:59 | 2 | 102 |
| N2 | astra-n-n2-20261231n | 24270–24272 / 24273 | 2027-01-01 02:50:25 | 2027-01-01 04:28:51 | 2 | 283 |
| N3A | astra-n-n3a-20261231n | 24280–24282 / 24283 | 2027-01-01 04:34:57 | 2027-01-01 06:05:06 | 1 | 190 |
| N3B | astra-n-n3b-20261231n | 24290–24292 / 24293 | 2027-01-01 06:09:23 | 2027-01-01 07:39:38 | 1 | 190 |
| N4 | astra-n-n4-20261231n | 24300–24302 / 24303 | 2027-01-01 07:52:07 | 2027-01-01 07:53:18 | 9 | 137 |
| N5 | astra-n-n5-20261231n | 24310–24312 / 24313 | 2027-01-01 07:59:55 | 2027-01-01 08:30:54 | 2 | 224 |

Times cover each member supervisor. The 64 GiB quota applies to each member. Both hosts used the L builds of `7a1711b8fcea05ed47955c56dbe278e2334f2167` in `/home/erbmi1/orcd/scratch/efs/astra-l-build-<host>-20261231l`. Each launch verified the matching SHA-256 sums with `pre-server` and `pre-client`. The [L inventory](../astra-next-20261231l/paths.md) gives original build records.

## Where to find the evidence

The local root is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextn`. The original instructions are in `/Users/mike/git/efs/review-20261217/in/astra-next-20261231n.md`. The Mac drivers are `run.py`, `track.py`, `series.py`, `launch.py`, `remote.py` and `collect.py`. Each part has a driver transcript `nX.log`, its own subdirectory `nX` and the corresponding reduction code `reportN.py`. The tracker ledger is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextn/ledger`. Report copies are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/outputs/astra-next-20261231n`.

In each local part directory the exact scripts sent to the two hosts are `stage-*`, `go-*`, `check-*` and `read-*`. Stage scripts include the test sources as run. Timestamped transcripts sit beside the scripts. `series.log` includes the supervision record. The copies in `data/client` and `data/server` include `run.out`, `run.err`, `run.exit`, timing records, logs and the raw leadership checks. See `data/client/results.jsonl` and `data/server/member.jsonl` for the cell records. `inventory.csv` lists all top-level remote files and sizes with SHA-256 for retrieved copies. `mounts.csv` and `members.csv` list exact paths and PIDs. `leaders.csv` records boundary checks from all three members. The store trees were left in place without a directory walk. All listed times use UTC unless marked otherwise.

### [N1](n1-rename-across.md)

- fcstor012 held the supervisor logs in `/data1/06/astra-n-n1-20261231n` and the three stores in its n1, n2 and n3 directories.
- fstor007 held the client files in `/data1/efs/runs/astra-n-n1-20261231n`. The detached mount directories have prefix `/data1/efs/mounts/astra-n-n1-20261231n-`.
- Local evidence is in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextn/n1`. See data/client/*.ops for individual call times and thread IDs, and n1.callbacks.bin and n1.times.bin there for the raw helper events. intervals.csv contains paired call, callback and send times. phases.csv, lookups.csv and requests.csv give durations and counts. The kernel-version script and transcript identify the client kernel. source.txt contains the cited lines of EFS source from the specified commit. source.py, lookup.py and decode.py are in the local root.
- Release receipts in the local ledger are `1798771499592541000-release.json`, `1798771499595127000-release.json`.

### [N2](n2-directory-steps.md)

- fcstor012 held the supervisor logs in `/data1/08/astra-n-n2-20261231n` and the three stores in its n1, n2 and n3 directories.
- fstor007 held the client files in `/data1/efs/runs/astra-n-n2-20261231n`. The detached mount directories have prefix `/data1/efs/mounts/astra-n-n2-20261231n-`.
- Local evidence is in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextn/n2`. The individual operations are data/client/*.ops. The request and callback files are n2.times.bin and n2.callbacks.bin there. See requests.csv, pooled.csv, lanes.csv and parity.csv for matched results and source.txt for code lines. The ten data/server/unlink*-*.top files and two unlink*-top.report.json files support thread-cpu.csv. The source reader is source2.py in the local root.
- Release receipts in the local ledger are `1798777980057459000-release.json`, `1798777980060333000-release.json`.

### [N3A](n3-drift.md)

- fcstor012 held the supervisor logs in `/data1/06/astra-n-n3a-20261231n` and the three stores in its n1, n2 and n3 directories.
- fstor007 held the client files in `/data1/efs/runs/astra-n-n3a-20261231n`. The detached mount directories have prefix `/data1/efs/mounts/astra-n-n3a-20261231n-`.
- Local evidence is in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextn/n3a`. See data/client/writer-*.csv, writer-*.report.json and errors-*.csv there, plus clock.report.json and listed.csv. Minute-by-minute totals are in minutes.csv. The run summaries are ten.csv, writers.csv, errors.csv and samples.csv. The ten sets of status and Raft outputs are data/server/minute*. The reduction uses drift.py and report3.py in the local root.
- Release receipts in the local ledger are `1798783692000434000-release.json`, `1798783692003442000-release.json`.

### [N3B](n3-drift.md)

- fcstor012 held the supervisor logs in `/data1/08/astra-n-n3b-20261231n` and the three stores in its n1, n2 and n3 directories.
- fstor007 held the client files in `/data1/efs/runs/astra-n-n3b-20261231n`. The detached mount directories have prefix `/data1/efs/mounts/astra-n-n3b-20261231n-`.
- Local evidence is in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextn/n3b`. See data/client/writer-*.csv, writer-*.report.json and errors-*.csv there, plus clock.report.json and listed.csv. Minute-by-minute totals are in minutes.csv. The run summaries are ten.csv, writers.csv, errors.csv and samples.csv. The ten sets of status and Raft outputs are data/server/minute*. The reduction uses drift.py and report3.py in the local root.
- Release receipts in the local ledger are `1798789577743359000-release.json`, `1798789577746170000-release.json`.

### [N4](n4-leaders.md)

- fcstor012 held the supervisor logs in `/data1/06/astra-n-n4-20261231n` and the three stores in its n1, n2 and n3 directories.
- fstor007 held the client files in `/data1/efs/runs/astra-n-n4-20261231n`. The detached mount directories have prefix `/data1/efs/mounts/astra-n-n4-20261231n-`.
- Local evidence is in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextn/n4`. Raw files are data/client/{s4,t4}-m*.pairs, *.callbacks.bin and *.times.bin there, plus the ten data/server/*.top snapshots and two *-top.report.json records. See rates.csv, requests.csv, pooled.csv, linked.csv, outside.csv and cpu.csv for the reductions. data/server/*command.report.json and *moved.report.json record the placements.
- Release receipts in the local ledger are `1798790135818354000-release.json`, `1798790135820790000-release.json`.

### [N5](n5-restart.md)

- fcstor012 held the supervisor logs in `/data1/08/astra-n-n5-20261231n` and the three stores in its n1, n2 and n3 directories.
- fstor007 held the client files in `/data1/efs/runs/astra-n-n5-20261231n`. The detached mount directories have prefix `/data1/efs/mounts/astra-n-n5-20261231n-`.
- Local evidence is in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextn/n5`. Writer lists and digests are data/client/expected-*.csv. See found.csv, verify.files.json, readback.csv, writer-*.csv and errors-*.csv there. data/server has both sets of member logs, *-launch.report.json, restart-poll-*.status and associated .report.json files, recovery*.raft*, and the recount views. Local reductions include listeners.txt, polls.csv, restart.csv, writers.csv, minutes.csv, ten.csv, samples.csv and errors.csv. The root also contains final-check.py and final-check.log.
- Release receipts in the local ledger are `1798792373270052000-release.json`, `1798792373272301000-release.json`.
