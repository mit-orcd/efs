# D · Paths, versions and procedure

EFS `v1.0.2-alpha`, commit `4cdd730c418fd956f6159bcb3577854b9510a452`. Three `efsd` processes on fcstor012 and one `efs-fuse` mount at a time on fstor007. Both hosts shared through tracker activity `cluster`, normal login `erbmi1`, TCP. One application thread. Every measurement below uses this configuration. The tracker granted both holds on the first request. Both were released on December 29 at 20:36:37.393 UTC. No run, store, log or mount directory was removed. All measurement screens completed, all supervised processes exited normally and all mountpoints were detached. Earlier retained paths are in package C’s inventory at `/Users/mike/git/efs/review-20261217/out/astra-next-20261229c/paths.md` in the review tree.

## Program verification

The shared build directory was `/home/erbmi1/efs/src/4cdd730c418f-astra105/`. All three programs reported `v1.0.2-alpha`, branch `v1.0.2-alpha`, built `2026-12-29T15:33:38Z` on the reporting host (`fcstor012` or `fstor007-mgmt`). The mount reported libfuse 3.18.3, io_uring=no. `preflight.*.log` holds the full output for each host. I checked the SHA-256 manifest from C on both hosts before testing and on each launch.

| Program | SHA-256, identical on both hosts |
| --- | --- |
| `efsd` | `327a0b09af3a0df2b98e7024474d3060efaff40aef629c58251ace3be12cc58f` |
| `efs-fuse` | `7a26ef46027d8c9222da27e3b5fb22b29b9b1eebb14805abe2aafbc09a94ea67` |
| `efs-mgmt` | `aa088beac89ed2e272b0a9dd1ea1f1749c3977e8b0bc415eed1c7a5d299d6af7` |

## All run directories

Use the case column literally in `astra-<case>-20261229d`. The CSV below expands all directories and lists every top-level output file by its full host path. Each member directory includes all of its backing files and exported test data.

* fcstor012 · `/data1/<slot>/astra-<case>-20261229d/` on each listed slot, with `n1/`, `n2/` and `n3/` for the three members. Logs and scripts are on the first slot. **Size exception** · the new log root is `/data1/07/astra-size-20261229d/`. The member stores are `/data1/07/astra-size-20261229c/n1/`, `/data1/07/astra-size-20261229c/n2/` and `/data1/07/astra-size-20261229c/n3/`.
* fstor007 · `/data1/efs/runs/astra-<case>-20261229d/` for all client output, `/data1/efs/mounts/astra-<case>-20261229d-<label>/` for each detached mount.
* The three service addresses are on `10.1.223.66`. A separate port for supervisor messages connects the same two held hosts, with client address `10.1.4.127`. The one-store tests used slot 01. The 12-store tests used every numbered slot 01–12 in ascending order.
* For uploads, p1–p5 are shared-host rate runs without tracing. p6 retains only `totals.txt` from `strace -c -f`. The initial pre-restart PIDs are also recorded in each restart case’s `first-n*.pid` and `run.out`.

| Case | Member ports | Control | Slots | Measured member PIDs 1/2/3 | Detached mount labels (PIDs) |
| --- | --- | --- | --- | --- | --- |
| `commands` | 24200–24202 | 24203 | 08 | 3382973, 3383004, 3383005 | calls (3129612) |
| `size` | 24210–24212 | 24213 | 07 | 3384779, 3384780, 3384782 | size (3136618), rpc (3145293) |
| `fresh1p1` | 24220–24222 | 24223 | 01 | 3402381, 3402412, 3402413 | rate (3145805) |
| `restart1p1` | 24225–24227 | 24228 | 01 | 3403528, 3403529, 3403531 | rate (3146194) |
| `fresh1p2` | 24230–24232 | 24233 | 01 | 3404296, 3404327, 3404328 | rate (3146574) |
| `restart1p2` | 24235–24237 | 24238 | 01 | 3405469, 3405470, 3405472 | rate (3146964) |
| `fresh1p3` | 24240–24242 | 24243 | 01 | 3406249, 3406280, 3406281 | rate (3147350) |
| `restart1p3` | 24245–24247 | 24248 | 01 | 3407401, 3407402, 3407404 | rate (3148501) |
| `fresh1p4` | 24250–24252 | 24253 | 01 | 3408143, 3408180, 3408181 | rate (3149254) |
| `restart1p4` | 24255–24257 | 24258 | 01 | 3409316, 3409317, 3409319 | rate (3149643) |
| `fresh1p5` | 24260–24262 | 24263 | 01 | 3410096, 3410127, 3410128 | rate (3150030) |
| `restart1p5` | 24265–24267 | 24268 | 01 | 3411180, 3411181, 3411183 | rate (3150422) |
| `fresh1p6` | 24270–24272 | 24273 | 01 | 3411951, 3411982, 3411983 | summary (3150803) |
| `restart1p6` | 24275–24277 | 24278 | 01 | 3413115, 3413116, 3413118 | summary (3151193) |
| `fresh12p1` | 24280–24282 | 24283 | 01–12 | 3413986, 3414031, 3414032 | rate (3151587) |
| `restart12p1` | 24285–24287 | 24288 | 01–12 | 3415251, 3415252, 3415253 | rate (3151974) |
| `fresh12p2` | 24290–24292 | 24293 | 01–12 | 3416086, 3416131, 3416132 | rate (3152368) |
| `restart12p2` | 24295–24297 | 24298 | 01–12 | 3417435, 3417436, 3417437 | rate (3152751) |
| `fresh12p3` | 24300–24302 | 24303 | 01–12 | 3418291, 3418340, 3418341 | rate (3153135) |
| `restart12p3` | 24305–24307 | 24308 | 01–12 | 3419551, 3419552, 3419553 | rate (3153528) |
| `fresh12p4` | 24310–24312 | 24313 | 01–12 | 3420424, 3420475, 3420476 | rate (3153915) |
| `restart12p4` | 24315–24317 | 24318 | 01–12 | 3421703, 3421704, 3421705 | rate (3154301) |
| `fresh12p5` | 24320–24322 | 24323 | 01–12 | 3422545, 3422596, 3422597 | rate (3154690) |
| `restart12p5` | 24325–24327 | 24328 | 01–12 | 3423836, 3423837, 3423838 | rate (3155076) |
| `fresh12p6` | 24330–24332 | 24333 | 01–12 | 3424690, 3424741, 3424742 | summary (3155461) |
| `restart12p6` | 24335–24337 | 24338 | 01–12 | 3425941, 3425942, 3425943 | summary (3155855) |

## Mac evidence

* Five Markdown reports in `/Users/mike/git/efs/review-20261217/out/astra-next-20261229d/` and `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/outputs/astra-next-20261229d/`.
* Full retained directory and output-file manifest in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/outputs/astra-next-20261229d/retained-paths.csv`.
* Driver sources, staged jobs, downloaded compact outputs and check logs in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextd/`. The complete inventory for each primary run root, with byte sizes, is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextd/<case>/data/{server,client}/directory.json`. Original count CSVs and pwrite64 traces remain in the corresponding server run root.
* Mac run transcripts in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextd/commands.log`, `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextd/size.log` and `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextd/uploads.log`. Tracker receipts in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextd/ledger/`, including `1798576597390074000-release.json` and `1798576597393794000-release.json`. The archive excludes tracker receipts.
* Scripts, exact stage/launch inputs, manifest and compact measurements in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/outputs/astra-next-20261229d/astra-next-20261229d-scripts.zip`. SHA-256 `5ed71e31c504807302f28e0628aab1f94b04fa1d149d37a6e32effebaf905a10`.

## Repeat on the two shared hosts

The Mac driver uses the project `orcd` wrapper after checking both tracker holds, the normal login, the assigned data volumes and the program hashes. For a new series use a clean copy of the top-level Python drivers and `pre2` and `preflight` from the scripts archive. Keep the old case directories separate. Choose a new dated suffix in both `plan.py` and `cluster.py` so no existing measurement directory is reused. Preserve the designated input `astra-size-20261229c` in `session.py`. Reopening these now-grown stores is not an exact replay of the original size run. For a fresh reproduction supply equivalent offline test stores at the original starting sizes and addresses. The project tracker must assign the corresponding volumes, hosts and network addresses. The driver checks the four TCP ports for a case with `ss -Hltn` before starting it.

```sh
# On the Mac, with CODEX_THREAD_ID supplied by the current session
export EFS_WORKER=astra
mkdir -p nextd/ledger
python3 -B nextd/track.py take 'EFS private package D measurements' cluster
python3 -B nextd/remote.py fcstor012 preflight
python3 -B nextd/remote.py fstor007 preflight
# Verify both preflights against the table before proceeding
python3 -Bu nextd/series.py commands
python3 -Bu nextd/series.py size
python3 -Bu nextd/uploads.py
python3 -B nextd/paths.py verify
python3 -B nextd/track.py release
```

The series runs each case once. It stages the drivers in the server and client run directories, then launches a server screen, waits for three healthy members and launches the client screen. `nextd/launch.py` generates the exact per-host shell commands preserved in each `nextd/<case>/stage-{server,client}` and `go-{server,client}`. It sets `PORT`, `CASE`, `SLOTS`, `EFS_TRANSPORT=tcp`, `TMPDIR=$PWD` and `LD_LIBRARY_PATH=$HOME/efs/libfuse/3.18.3/lib`. Each screen runs the following command in its run root.

```sh
screen -dmS "$run-$side" bash -c 'python3 -Bu session.py >run.out 2>run.err; echo $? >run.exit'
```

The supervisor checks its child processes and mount, detaches its own mount with `fusermount3 -u`, sends normal SIGTERM to its members and waits. The driver checks PIDs, mount paths and ports. `run.out`, `run.err`, `run.exit`, member logs, `*.pid` and `*.fuse.log` are retained. No product file was changed. The only files deliberately unlinked were newly made workload files for the specified unlink tests.
