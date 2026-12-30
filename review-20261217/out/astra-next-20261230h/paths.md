# H · Runs and retained evidence

**All clusters stopped and all tracker holds were returned.** I verified that each recorded mount and server PID had exited, the mounts were detached and the private listeners were clear. I retained all run directories, including both aborted launches. There were no product edits, commits or board messages.

| Part | Run and screen prefix | TCP members / control | Server interval, UTC on 30 Dec 2026 | Mount paths |
| --- | --- | --- | --- | --- |
| H4 startup 1 | `astra-h-quiet-20261230h` | 24220–24222 / 24223 | 17:59:45–17:59:51 | 0 |
| H4 startup 2 | `astra-h-rest-20261230h` | 24210–24212 / 24213 | 18:00:50–18:00:57 | 1 |
| H4 | `astra-h-idle-20261230h` | 24200–24202 / 24203 | 18:15:14–23:11:22 | 1 |
| H2 | `astra-h-limit-20261230h` | 24230–24232 / 24233 | 18:31:04–18:53:28 | 25 |
| H3 | `astra-h-pause-20261230h` | 24240–24242 / 24243 | 19:40:11–19:43:36 | 5 |

## Run roots and file index

| Part | Host | Absolute run root | Top-level files |
| --- | --- | --- | --- |
| H4 startup 1 | fcstor012 | `/data1/05/astra-h-quiet-20261230h` | 16 |
| H4 startup 1 | fcstor003 | `/tmp/efs/runs/astra-h-quiet-20261230h` | 7 |
| H4 startup 2 | fcstor012 | `/data1/05/astra-h-rest-20261230h` | 16 |
| H4 startup 2 | fcstor003 | `/tmp/efs/runs/astra-h-rest-20261230h` | 9 |
| H4 | fcstor012 | `/data1/05/astra-h-idle-20261230h` | 25 |
| H4 | fstor007 | `/data1/efs/runs/astra-h-idle-20261230h` | 11 |
| H2 | fcstor012 | `/data1/08/astra-h-limit-20261230h` | 62 |
| H2 | fstor007 | `/data1/efs/runs/astra-h-limit-20261230h` | 109 |
| H3 | fcstor012 | `/data1/06/astra-h-pause-20261230h` | 28 |
| H3 | fstor007 | `/data1/efs/runs/astra-h-pause-20261230h` | 45 |

The following local CSV names all 328 top-level files individually, the 15 member stores and all 32 created mount points. Each file row includes bytes and the path of the local copy where one was made. Store subtrees remain intact on the host.

`/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexth/remote-files.csv`

Each server root contains `n1/`, `n2/`, `n3/`, `start-n1.log` through `start-n3.log`, member PID files, initialization and health output. The host-local supervisor logs are `run.out`, `run.err` and `run.exit`. Screen names were the run name suffixed with `-server` or `-client`. Each client root holds the mount logs and PID files. The detached mount roots were as follows.

- fcstor003 used `/tmp/efs/mounts/astra-h-rest-20261230h-writer`. The earlier startup ended before a path was created.
- fstor007 used `/data1/efs/mounts/astra-h-idle-20261230h-writer`.
- H2 used `/data1/efs/mounts/astra-h-limit-20261230h-` followed by `prepare` or one of `limit4a-m0` through `limit4a-m3`, `limit4b-m0` through `limit4b-m3`, `limit8a-m0` through `limit8a-m7`, and `limit8b-m0` through `limit8b-m7`.
- H3 used `/data1/efs/mounts/astra-h-pause-20261230h-` followed by `prepare` or `shared2-m0` through `shared2-m3`.

## Mac evidence

All relative paths here start at `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexth/`. The local report mirror is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/outputs/astra-next-20261230h/`. The review copies are in `/Users/mike/git/efs/review-20261217/out/astra-next-20261230h/`.

Each of `quiet/`, `rest/`, `idle/`, `limit/` and `pause/` contains `stage-client`, `stage-server`, `go-client`, `go-server`, `check-client`, `check-server`, `read-client` and `read-server`, plus the timestamped transcripts beside them. The stage files preserve the code actually run. `data/client/` and `data/server/` contain the copied outputs and `directory.json` inventories. The remote transfer checked each copied file's SHA-256. Controller logs have the case name and `.log` suffix. The earlier client scripts are also retained in `fcstor003/`.

| Part | Principal evidence |
| --- | --- |
| [H1](h1-split-second.md) | `hist.py`, `report1.py`, `h1-bins.csv`, `h1-gaps.csv`, `h1-read`, `h1-read.log`, `h1-constants.txt`. The original G2 member log on fcstor012 is `/data1/07/astra-g-split-20261230g/n1/mdraft/log/raft.log`. Mac inputs under `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextg/` are `split/data/server/offsets.csv` and the two `audit-log.*.log` scans. |
| [H2](h2-member-limit.md) | In the limit server root, `limit4a`, `limit4b`, `limit8a`, `limit8b` prefix the 24 raw `-start-N.raft` and `-end-N.raft` readings, parsed `.raft.json`, A thread `-nN.status` files and B `.summary` files with command and diagnostics. `member.jsonl` contains monotonic boundaries. The limit client has `results.jsonl` with rates' inputs and connections, plus raw `.pairs` files. Mac reduction `report2.py`, `limit-state.1798655961317991000.log`, `limit4b-stop.txt`, `limit8b-stop.txt`. |
| [H3](h3-fifty-ms.md) | Source commands `h3-read`, `h3-detail`, `h3-retry`, `h3-route`, `h3-stale`, `diagnose-stale`, `h3-pace` and corresponding logs, with `h3-waits.log` for the first. The pause client has `timing.c`, `timing.so`, `codes.json`, `shared2-mN.times.bin`, `.callbacks.bin`, `.pairs`, `shared2.attempts.csv`, `shared2.retries.csv` and `shared2.report.json`. The pause server has six raw Raft readings. See `overlap.py`, `verify-pause`, `verify-pause.1798659878553236000.log` and `report3.py`. |
| [H4](h4-quiet-hour.md) | The idle server has `idle.trace`, `idle.trace.json`, `idle.trace.err`, `window.json`, `views.jsonl`, `gen000.files.json` through `gen002.files.json`, `quiet.report.json` and the catalogue under `n1/mdraft/query-cache/`. The idle client has the fill, 22 probes and post-hour change in `results.jsonl`. See `catalogue.py`, `idle-monitor.log`, `verify-idle`, `verify-idle.1798672425323307000.log`, `idle-files`, `idle-files.1798672447749601000.log` and `report4.py`. |

## Stops, shared hosts and record checks

- H4 startup 1 ended with `RuntimeError: mount host or volume`. My preflight incorrectly expected a /data1 mount on fcstor003. Its empty-results collector also logged a missing `results.jsonl`. H4 startup 2 ended with `RuntimeError: mount exit` after `efs-fuse: fatal SIGILL (4)`. The build used `-march=native` on fstor007. No workload began on fcstor003. See `rest-diagnostic.1798653672236138000.log`.
- Both H2 B intervals hit their three-times cutoffs. [H2](h2-member-limit.md) includes the last worker lines, stop details, and the release-hold overlap. All eight 8B mount paths detached and those children exited on SIGTERM. All 15 server processes across the five launches returned zero.
- **NOTRUN** for an optional Mac process-list diagnostic during startup. The sandbox declined it. See `stops.txt`. No measurement depended on it.
- The Mac's H4 status check at 20:49:54 UTC ended with `Connection refused` from the tracker. Once it was reachable and both holds were confirmed, `+idle` resumed monitoring the same run. The remote writer and server records cover the gap.
- Tracker `127.0.0.1:8765`, session `01a2bfd1-fced-76e1-b24c-cd3b6f7d80b2`, agent `astra`, shared activity `cluster`, login `erbmi1`. Checkout, hold and release receipts are in `ledger/`. fcstor003 was returned after the two startup checks. The final fcstor012 and fstor007 checks matched all eight top-level inventories on those two hosts. See `final-check-server.1798672427324731000.log`, `final-check-client.1798672429337904000.log` and `releases.log`. Remaining owned holds were empty.
- `status-*.md` preserves each status snapshot. `line1.txt` through `line4.txt` supply the four final lines. The local scripts `audit.py` and `paths.py` checked the retained files and generated this index.

## Verified F/G binaries

Tag `v1.0.3-alpha`, commit `cb0b11071875293ca12c922ddaca019176bfc16a`. The hashes below were checked before launch. The F build trees contain the original binaries. The only new compiled files were private benchmark helpers.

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

## Commands

Run commands on the individual pages are historical. Each stage refuses to overwrite an existing run. `remote.py` checks both tracker holds and uses the project's shared connection under its existing send lock. The final commands were

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexth
python3 -B -c 'from audit import audit; audit()'
python3 -B track.py release
python3 -B paths.py
```
