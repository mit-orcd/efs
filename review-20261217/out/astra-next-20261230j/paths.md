# J · Retained evidence

**Both clusters stopped, all 11 mount points detached and both shared holds were released.** All six members and the mount processes exited with code 0. The checks found no remaining run PIDs, mounted paths or listeners on the assigned ports. I left the run files and stores in place. There were no product edits, commits, board posts or messages to other sessions.

| Part | Run and screen prefix | Member ports / control | Started, UTC 2026 | Stopped, UTC 2026 |
| --- | --- | --- | --- | --- |
| J2 / J3a | `astra-j-single-20261230j` | 24310–24312 / 24313 | 31 Dec 00:57:11 | 31 Dec 01:00:52 |
| J3c | `astra-j-leaders-20261230j` | 24320–24322 / 24323 | 31 Dec 01:08:10 | 31 Dec 01:15:31 |

| Part | Host | Run root | Files at root |
| --- | --- | --- | --- |
| J2 / J3a | fcstor012 | `/data1/06/astra-j-single-20261230j` | 91 |
| J2 / J3a | fstor007 | `/data1/efs/runs/astra-j-single-20261230j` | 29 |
| J3c | fcstor012 | `/data1/08/astra-j-leaders-20261230j` | 50 |
| J3c | fstor007 | `/data1/efs/runs/astra-j-leaders-20261230j` | 45 |

The times span each server supervisor's start and finish. Tracker samples listed E0 cluster holds on both hosts. The two J runs were sequential. The tracker identifies other holds without measuring other users' processes.

## What remains on the hosts

`/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextj/remote-files.csv` lists all 215 top-level files with sizes and local copy paths where applicable. It also lists six store directories and 11 detached mount points. Store contents remain under `n1/`, `n2/` and `n3/` in each server root. The screen names used the run prefix followed by `-server` or `-client`. Each root has the staged sources, `run.out`, `run.err` and `run.exit`.

- fcstor012 retains `start.init`, `start.status`, each `start-nN.log` and `start-nN.pid`, `member.jsonl` and Raft readings. Every reading has the raw `-1.raft`, `-2.raft`, `-3.raft` outputs and a parsed `.raft.json` file. Each measured cell has `-start` and `-end` readings.
- fstor007 retains the mount logs and PID files, `writers`, `writers.c`, `results.jsonl` and one `.pairs` file per measured mount and cell. The first run also retains `timing.c`, `timing.so` and two timing streams.
- The first run's mount points are `/data1/efs/mounts/astra-j-single-20261230j-` with suffixes `plain`, `timed`.
- The second run's mount points are `/data1/efs/mounts/astra-j-leaders-20261230j-` with suffixes `prepare`, `s-m0`, `s-m1`, `s-m2`, `s-m3`, `t-m0`, `t-m1`, `t-m2`, `t-m3`.

## Inputs and results by part

Mac files below are relative to `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextj/`. The report mirror is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/outputs/astra-next-20261230j/` and the delivered reports are in `/Users/mike/git/efs/review-20261217/out/astra-next-20261230j/`.

### [J1 · Files in one publication](j1-files.md)

The nine input paths are in `j1-inputs.txt`. The retained I3 step 2 and step 5 reductions and inventories are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexti/view/data/server/`. H4's quiet-hour reduction and inventories are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexth/idle/data/server/`. The [I3](../astra-next-20261230i/paths.md) and [H4](../astra-next-20261230h/paths.md) inventories locate the original host evidence. The calculation is in `report1.py`, with the per-file values in `j1-files.csv`. No new host run was needed.

### [J2 · One mount](j2-one-mount.md)

`single/data/client/` and `single/data/server/` contain the local records. Cell labels in order are `w1`, `w4`, `w8`, `w12`, `w16`, `w20`, `w24`, `w32`, `timed`. The last is J3a. The untraced timings are `wN-m0.pairs`. The I2 row came from `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexti/i2-rates.csv` and was checked against `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexti/writers/data/client/m1w48-m0.pairs` and its adjacent `results.jsonl`. See `single-rates.csv`, `results.py`, `report2.py` and `j2-publish.log`. Tagged client lines are in `inode_rpc.c.lines`, `client_internal.h.lines` and `opid.h.lines`.

### [J3 · Create timing and leadership](j3-one-create.md)

`single/data/client/timed-m0.pairs` gives the writer times. The same directory holds `shared2-m0.callbacks.bin` and `shared2-m0.times.bin`. The helper kept its H3 label in the new run root. `j3-calls.csv` lists all 10,000 intervals, both exchanges, remaining time and its three components in nanoseconds. `split-verified.log` records the distribution checks. The source notes are in `server-waits.md`, with `raft_host.c.lines`, `raft.c.lines`, `host-times.txt` and `raft-times.txt`.

`leaders/data/client/` contains the four sets of writer triples per completed cell, in order `s`, `t`. `leaders/data/server/` holds `initial`, `before-move`, `voteNNN` and boundary readings along with `first.report.json`, `command.report.json`, `step.transfer`, and `moved.report.json`. See `leaders-rates.csv`, `results.py`, `report3.py` and `j3-publish.log`.

## Supervision and checks

Controller logs are `single.log` and `leaders.log`. Under `single/` and `leaders/`, `stage-client`, `stage-server`, `go-client`, `go-server`, `check-client`, `check-server`, `read-client` and `read-server` hold the commands with timestamped transcripts beside them. The stage files embed the exact run code. Each local data directory includes a `directory.json` inventory. All 163 retrieved files were checked against their recorded SHA-256 digests. `status-*.md` retains the report history.

The tracker was `127.0.0.1:8765`, session `01a2bfd1-fced-76e1-b24c-cd3b6f7d80b2`, agent `astra`, login `erbmi1`, shared activity `cluster`. The drivers used `track.py` and `remote.py` with the project connection and send lock. The server and client ran under screen independently of that lock. Checkout, hold and release receipts are in `ledger/`. `audit.log`, `final-check-server.1798679830778231000.log` and `final-check-client.1798679832503441000.log` record the final directory and inventory checks. `releases.log` confirms zero remaining holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextj
bash source
python3 -B -c 'from audit import audit; audit()'
python3 -B track.py release
python3 -B paths.py
```

## Verified binaries

Tag `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. The `source` script checked the tag before extracting the five allowed files. The preflight and final checks verified the retained F binaries below. The fault build was included in the checksum list only. The test members ran the ordinary `efsd`. The only compilations were the benchmark writer and the private timing helper.

- `/home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/efsd`  
  SHA-256 `d1f6c61c51e8b745ac21630fb0292515df4a0fee89343b285fd76a19049f2a99`
- `/home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/efs-mgmt`  
  SHA-256 `d8c6c88a18c8918163e3f68d838d8e71d55df9c4289382a173cc245049e06d47`
- `/home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/tests/faults/efsd`  
  SHA-256 `2468ef2ade43a78c504bc1d40f41f3433960c7e8227145cc6d078531ac432280`
- `/home/erbmi1/orcd/scratch/efs/astra-f-build-fstor007-20261229f/efs-fuse`  
  SHA-256 `0c85205d3e52f6ddc476d016f6915245d4d35a283965b2eb84b27c30b0df9e50`
- `/home/erbmi1/orcd/scratch/efs/astra-f-build-fstor007-20261229f/efs-mgmt`  
  SHA-256 `aae660a9a068b02a3d99a3e66007b311899ff5ac0c10781a6b55539d8da3f8fc`
