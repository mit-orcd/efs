# K · Retained evidence

**Both clusters stopped, all 11 mount points detached and both shared holds were released.** All six members and the mount processes exited with code 0. The checks found no remaining run PIDs, mounted paths or listeners on the assigned ports. I left the run files and stores in place. There were no product edits, commits, board posts or messages to other sessions.

| Part | Run and screen prefix | Member ports / control | Started, UTC 2026 | Stopped, UTC 2026 |
| --- | --- | --- | --- | --- |
| K1 / K2 | `astra-k-single-20261230k` | 24330–24332 / 24333 | 31 Dec 02:01:03 | 31 Dec 02:04:13 |
| K3 | `astra-k-leaders-20261230k` | 24340–24342 / 24343 | 31 Dec 02:07:06 | 31 Dec 02:07:45 |

| Part | Host | Run root | Files at root |
| --- | --- | --- | --- |
| K1 / K2 | fcstor012 | `/data1/06/astra-k-single-20261230k` | 58 |
| K1 / K2 | fstor007 | `/data1/efs/runs/astra-k-single-20261230k` | 28 |
| K3 | fcstor012 | `/data1/08/astra-k-leaders-20261230k` | 50 |
| K3 | fstor007 | `/data1/efs/runs/astra-k-leaders-20261230k` | 45 |

The times span each server supervisor's start and finish. Tracker samples listed E0 cluster holds on both hosts. The two K runs were sequential. The tracker identifies other holds without measuring other users' processes.

## What remains on the hosts

`/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextk/remote-files.csv` lists all 181 top-level files in the four cluster run roots with sizes and local copy paths where applicable. It also lists six store directories and 11 detached mount points. Store contents remain under `n1/`, `n2/` and `n3/` in each server root. The screen names used the run prefix followed by `-server` or `-client`. Each root has the staged sources, `run.out`, `run.err` and `run.exit`.

- fcstor012 retains `start.init`, `start.status`, each `start-nN.log` and `start-nN.pid`, `member.jsonl` and Raft readings. Every reading has the raw `-1.raft`, `-2.raft`, `-3.raft` outputs and a parsed `.raft.json` file. Each measured cell has `-start` and `-end` readings.
- fstor007 retains the mount logs and PID files, `writers`, `writers.c`, `results.jsonl` and one `.pairs` file per measured mount and cell. The first run also retains `timing.c`, `timing.so` and both timing streams, plus the operation-code lookup program and its output.
- The first run's mount points are `/data1/efs/mounts/astra-k-single-20261230k-` with suffixes `timed`, `plain`.
- The second run's mount points are `/data1/efs/mounts/astra-k-leaders-20261230k-` with suffixes `prepare`, `t-m0`, `t-m1`, `t-m2`, `t-m3`, `s-m0`, `s-m1`, `s-m2`, `s-m3`.

A separate helper directory `/data1/efs/runs/astra-k-kinds-20261230k/` on fstor007 retains `kinds.c`, `kinds`, `build.log` and `kinds.json`. I used the same build to resolve the delegation query codes outside the timed intervals. This directory is separate from the four cluster roots in the CSV. The exact command is in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextk/lookup-kinds`. The four checksums are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextk/kinds.log` and `lookup-kinds.1798683395750535000.log`. The local copies of `kinds.c` and `kinds.json` match those checksums.

## Inputs and results by part

Mac files below are relative to `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextk/`. The report mirror is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/outputs/astra-next-20261230k/` and the delivered reports are in `/Users/mike/git/efs/review-20261217/out/astra-next-20261230k/`.

### [K1 · CREATE and RELEASE](k1-after-answer.md)

The mount evidence is in `single/data/client/`. Each `w1-m0.pairs`, `w12-m0.pairs` and `w24-m0.pairs` contains 10,000 writer timing triples. The helper wrote `k1.callbacks.bin` and `k1.times.bin` under the single client root. The code lookup is `codes.json` with compiler output `codes.build`. The two corresponding client logs are `timed.fuse.log` and K2's `plain.fuse.log`.

The helper is `timing.c`. The operation labels come from `codes.c` and `kinds.c` compiled against the same build. See `read-kinds.py` and `kinds.json`. `decode.py` reads the two streams and checks the matching between the kernel, writer and member timings. `k1-calls.csv` lists one row per CREATE and accompanying RELEASE. `k1-exchanges.csv` retains every timed exchange including those outside those callbacks, with nanosecond timestamps, kind, member, callback ID and thread. `k1-kinds.csv` gives counts and elapsed times by location and member. `k1-medians.csv` includes the split, residuals and separate writer close timings.

The mount logged 295,758 sends and 295,756 completed exchanges across its lifetime. `k1-startup.csv` contains the two sends without matched answers. Both predate the first CREATE and have no kernel callback ID. All measured sends matched replies. The binary includes one extra prefix byte for delegation queries, as described in K1. The decoded CSV uses the subcommand column only for SESSION. See `check-intervals.py` and `intervals.log` for the separate per-thread cross-check and per-position medians. `decode1.log` records the initial strict check that flagged the startup sends and `decode2.log` the subsequent separation.

The numbered lines in `open.c.lines`, `namespace.c.lines`, `release.c.lines`, `inode_rpc.c.lines` and `ops.c.lines` are the five permitted source extracts. See `source`, `source-steps.md`, `report1.py` and `k1-publish.log`. The earlier timing reference is in [J3a](../astra-next-20261230j/j3-one-create.md).

### [K2 · Sync time](k2-sync-share.md)

`single/data/client/sync-m0.pairs` records the uninstrumented writer. `single/data/server/` has `sync-start` and `sync-end` readings for all three members. The two raw strace tables are `sync-n1.summary`, `sync-n3.summary`. The adjacent `.summary.err` and `.summary.json` files contain diagnostics and invocations. `k2-sync.csv` records the totals and individual kinds. See `report2.py` and `k2-publish.log`. J2’s rate comes from `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextj/single-rates.csv`.

### [K3 · T then S](k3-leaders.md)

`leaders/data/client/` holds the eight `t-mN.pairs` and `s-mN.pairs` files with N from 0 through 3. `leaders/data/server/` holds `initial`, `before-move`, `voteNNN` and boundary readings, `first.report.json`, `command.report.json`, `step.transfer` and `moved.report.json`. The initial placement was T. The J3c reference files are `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextj/leaders-rates.csv` and the writer records under `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextj/leaders/data/client/`. See `report3.py` and `k3-publish.log`.

The K summaries are `single-rates.csv` and `leaders-rates.csv`. The shared calculation and consistency checks are in `analysis.py`, `metrics.py` and `statsutil.py`. The first run measured `w1`, `w12`, `w24`, `sync` in order. The second measured `t`, `s`.

## Supervision and checks

The local driver `after-single.py` waited for shutdown and retrieval of the first run, then started the second and ran the final audit. Controller logs are `single.log` and `leaders.log`. Under `single/` and `leaders/`, `stage-client`, `stage-server`, `go-client`, `go-server`, `check-client`, `check-server`, `read-client` and `read-server` hold the commands with timestamped transcripts beside them. The stage files embed the exact run code. Each local data directory includes a `directory.json` inventory. All 126 retrieved files were checked against their recorded SHA-256 digests. `status-*.md` retains the report history.

The tracker was `127.0.0.1:8765`, session `01a2bfd1-fced-76e1-b24c-cd3b6f7d80b2`, agent `astra`, login `erbmi1`, shared activity `cluster`. The drivers used `track.py` and `remote.py` with the project connection and send lock. The server and client ran under screen independently of that lock. The checkout output is `checkout.log`. Checkout, hold and release receipts are in `ledger/`. `audit.log`, `final-check-server.1798683419544780000.log` and `final-check-client.1798683423164857000.log` record the final directory and inventory checks. `releases.log` confirms zero remaining holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextk
bash source
python3 -B -c 'from audit import audit; audit()'
python3 -B track.py release
python3 -B paths.py
```

## Verified binaries

Tag `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. The `source` script checked the tag before extracting the five allowed files. The preflight and final checks verified the retained F binaries below. The fault build was included in the checksum list only. The test members ran the ordinary `efsd`. The only compilations were the benchmark writer, the private timing helper and its code lookup.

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
