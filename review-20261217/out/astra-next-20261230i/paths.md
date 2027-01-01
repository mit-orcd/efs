# I · Retained measurements and verification

**Both clusters stopped, all 19 mount points detached and both shared holds were released.** All six member processes and all mount children exited with code 0. The PID and port checks passed. I retained every run directory, made no product changes or commits and sent no board or session messages.

| Part | Run and screen prefix | Member ports / control | Started, UTC 2026 | Stopped, UTC 2026 |
| --- | --- | --- | --- | --- |
| I3 | `astra-i-view-20261230i` | 24280–24282 / 24283 | 30 Dec 23:42:43 | 31 Dec 00:03:49 |
| I2 | `astra-i-writers-20261230i` | 24290–24292 / 24293 | 31 Dec 00:06:00 | 31 Dec 00:07:50 |

| Part | Host | Run root | Files at root |
| --- | --- | --- | --- |
| I3 | fcstor012 | `/data1/05/astra-i-view-20261230i` | 48 |
| I3 | fstor007 | `/data1/efs/runs/astra-i-view-20261230i` | 11 |
| I2 | fcstor012 | `/data1/08/astra-i-writers-20261230i` | 78 |
| I2 | fstor007 | `/data1/efs/runs/astra-i-writers-20261230i` | 81 |

## Complete file inventory

`/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexti/remote-files.csv` lists each of the 218 top-level files, its byte count and the path of any local copy, plus all six stores and 19 retained mount points. Store subtrees remain intact. Each host ran in screen with the run name suffixed by `-server` or `-client`. Every run root has `run.out`, `run.err`, `run.exit` and the code that ran.

- The two server roots contain `n1/`, `n2/`, `n3/`, `start.init`, `start.status` and `start-nN.log` and `start-nN.pid` for each member. I3's observed catalogue was under `n1/mdraft/query-cache/`.
- I3 used `/data1/efs/mounts/astra-i-view-20261230i-writer` on fstor007.
- I2 used the prefix `/data1/efs/mounts/astra-i-writers-20261230i-` with suffixes `prepare`, `m1w48-m0` and each of `m4w3`, `m4w6`, `m4w24`, `m4w48` followed by `-m0`, `-m1`, `-m2` or `-m3`. Client roots retain all FUSE logs and PID files.

## Evidence by part

Mac paths below are relative to `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexti/`. The report mirror is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/outputs/astra-next-20261230i/`. The final reports are in `/Users/mike/git/efs/review-20261217/out/astra-next-20261230i/`.

### [I1 · Pause cost](i1-pause-cost.md)

H3's original files are in `/data1/efs/runs/astra-h-pause-20261230h/` on fstor007. The input set was `shared2.attempts.csv`, `shared2.retries.csv` and the four sets of `shared2-mN.callbacks.bin`, `shared2-mN.times.bin` and `shared2-mN.pairs`. For I2's comparison the twelve untraced `limit4a-mN.pairs` and `limit8a-mN.pairs` files came from `/data1/efs/runs/astra-h-limit-20261230h/`. These existing files were read only. No H run was repeated.

The 26 local copies and checksums are in `historical/`. See `historic.py`, `retained-h`, `retained-h.1798674150499034000.log`, `historic.log` and `historical/checksums.json`. The H run summaries and file lists were retained at `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexth/pause/data/client/` and `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexth/limit/data/client/`. The header at the tag is in `busy_pace.h.txt`. The per-call output is `i1-calls.csv`. Calculation and verification are in `cost.py`, `statsutil.py` and `report1.py`.

### [I2 · Create limit](i2-create-limit.md)

The writers server root retains `member.jsonl` and five cell prefixes, `m4w3`, `m4w6`, `m4w24`, `m4w48`, `m1w48`. Each has `-start` and `-end` readings. The suffixes `-1.raft`, `-2.raft` and `-3.raft` are the three raw outputs per reading. The suffix `.raft.json` is the parsed version. The ten `.raw.json` files contain full task status snapshots on the server. Their `.task.json` extracts retain the TIDs, start ticks, names and switch counters. The client has 17 writer `.pairs` files, `results.jsonl`, `writers.c` and the compiled workload binary.

The Mac outputs are `i2-rates.csv`, `i2-switches.csv` and `rate.log`, from `rate.py` and `report2.py`. The switch CSV keeps both counter differences for every observed name. The missing fourth and fifth names in each cell are marked NOTRUN in I2.

### [I3 · One create](i3-one-create.md)

The view server root retains `views.jsonl`, `step1.report.json` through `step7.report.json` and the per-view `stepN-vK.files.json` inventories. For steps 2, 4, 5, 6 and 7, `stepN.trace` contains the raw trace, `stepN.trace.json` the exact invocation and `stepN.trace.err` the tracer diagnostics. The client root contains `results.jsonl` with the close times and confirmations. The Mac has `i3-publications.csv`, `views.py`, `report3.py`, `verify-views`, `verify-views.1798676085304370000.log` and `views-check.log` for the second scan. The million-name scenarios in I3 are conditional estimates.

## Commands and supervision

The controller logs are `writers.log` and `view.log`. In `writers/` and `view/`, the files `stage-client`, `stage-server`, `go-client`, `go-server`, `check-client`, `check-server`, `read-client` and `read-server` retain the exact host commands, with timestamped transcripts beside them. The stage files embed the scripts used at launch. The copies in `data/client/` and `data/server/` under each case include a `directory.json` inventory. Collection verified the SHA-256 of every file copied. `status-*.md` preserves the status history.

Tracker `127.0.0.1:8765`, session `01a2bfd1-fced-76e1-b24c-cd3b6f7d80b2`, agent `astra`, login `erbmi1`, shared activity `cluster`. `track.py` and `remote.py` checked the holds and used the project's shared connection and send lock. After staging queued on that lock, I delayed I2 startup through I3's final publication interval. All five cells then ran once without a tracer. Both hosts also had E0 cluster holds. Tracker entries establish co-tenancy, without measuring anyone else's processes.

Checkout, hold and release receipts are in `ledger/`. Final inventory checks against all four roots are in `audit.log`, `final-check-server.1798676092713164000.log` and `final-check-client.1798676097502979000.log`. `releases.log` confirms zero remaining holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexti
python3 -B -c 'from audit import audit; audit()'
python3 -B track.py release
python3 -B paths.py
```

## Verified binaries

Tag `v1.0.3-alpha`, commit `cb0b11071875293ca12c922ddaca019176bfc16a`. The preflight and final checks verified the retained F build. The private I2 writer was the only new compilation.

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
