# Retained EFS measurement paths · 29 December 2026

EFS `v1.0.2-alpha` at `4cdd730c418fd956f6159bcb3577854b9510a452`. Three `efsd` processes on fcstor012, one `efs-fuse` mount at a time on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. Step 1a alone uses the retained A stores and `v1.0.1-alpha`, commit `156e831bb7bdf2d3337ff3c8cca1f2d0e9835943`. No source changes or new build. All run directories and stores remain. The only namespace removals were operations in the requested test workloads. All mount points below are detached. The final checks confirmed all 117 current server paths and 38 client paths, plus the earlier inventory. The release receipts are in `nextc/ledger/1798571672142393000-release.json` and `nextc/ledger/1798571672148206000-release.json`. The final tracker query returned no holds for this session.

The six reports are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/outputs/` and `/Users/mike/git/efs/review-20261217/out/astra-next-20261229c/`. See [STATUS.md](STATUS.md) for the four results. Scripts archive SHA-256 is `7c3c239d764bbb9c80017140aa53c477c4f8740d41e0ca091add8e5b443431a3`.

## Reproduction from the Mac

The local driver is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextc/`. The scripts and compact results are also in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/outputs/astra-next-20261229c-scripts.zip`. The archive includes the exact `stage-server`, `stage-client`, `go-server`, `go-client` used for every case. Those are records of the original runs, including their original paths. Member traces remain on fcstor012. The rename logs and traces are on fstor007. Local copies of compact results and the host file inventories are at `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextc/<case>/data/{server,client}/`. The inventories `directory.json` map **every file in the run directory** to its byte size. The `n1/`, `n2/`, `n3/` entries below cover the full generated store trees, including the test namespace.

For a new run use a fresh working directory with the Mac scripts from the archive in `nextc/`. Keep the archived case directories outside the new driver directory. Set a fresh, dated suffix instead of `20261229c` in **both** `plan.py` and `cluster.py` in that working copy. Leave `astra-A-20261229` unchanged. That one retained input must be offline and still owned by the tester. Its original state cannot be recreated simply by reopening it. The driver checks both holds, normal login, host and volume, binary hashes, new directories and free ports. Confirm the tracker allocation and host addresses for the new session before launching. A 409 means the host is busy. Do independent work and check once later.

```sh
# From the parent of nextc, with CODEX_THREAD_ID set to the current session
export EFS_WORKER=astra
mkdir -p nextc/ledger
python3 -B nextc/track.py take 'EFS private performance measurements on shared hosts' cluster
python3 -B nextc/remote.py fcstor012 ver
python3 -B nextc/remote.py fstor007 ver
# Compare both version logs with the hashes and versions below before starting.
python3 -Bu nextc/series.py old size meta rename one four eight onenew fournew eightnew
# Once all member and mount exit checks have completed
python3 -B nextc/track.py release
```

The step reports give the individual case commands as an alternative to the series. The original run launched `old` separately, then used `series.py +old size meta rename one four eight onenew fournew eightnew` to collect that completed case and run the rest in order. The local wrapper uses the project’s `orcd` for the two held hosts. Each case starts a private server screen, waits for three healthy members and starts a client screen. Within each run directory, the screen executes the following command with `CASE`, `PORT` and `SLOTS` from `plan.py` and the host environment from `launch.py`.

```sh
export LD_LIBRARY_PATH="$HOME/efs/libfuse/3.18.3/lib" EFS_TRANSPORT=tcp TMPDIR="$PWD"
screen -dmS "$run-$side" bash -c 'python3 -Bu session.py >run.out 2>run.err; echo $? >run.exit'
```

Check `run.exit`, `run.out` and `run.err` on both hosts. The server records member PIDs, initialization, health and Raft views. The mount logs have suffix `.fuse.log`, with corresponding PID files. The client driver uses `fusermount3 -u` on its own mount and the member supervisor uses normal SIGTERM and waits. The Mac keeps the tracker receipts under `nextc/ledger/` and the sequential run log in `nextc/series.log`. These receipts are excluded from the archive.

## Binaries verified before use

The supplied 1.0.2 directory was usable at `/home/erbmi1/efs/src/4cdd730c418f-astra105/`. The old binaries were under `/home/erbmi1/orcd/scratch/efs/M1-20261228/verified/156e831bb7bd/`, with the retained manifest `/home/erbmi1/orcd/scratch/efs/M1-20261228/verified/binaries.sha256`. Both use `/home/erbmi1/efs/libfuse/3.18.3/lib`. Source tags and line references in the reports refer to the named commits in `/Users/mike/git/efs`. Version output is reproduced as reported by each host.

| Build | Program | SHA-256 on both hosts |
| --- | --- | --- |
| 1.0.2 | `efsd` | `327a0b09af3a0df2b98e7024474d3060efaff40aef629c58251ace3be12cc58f` |
| 1.0.2 | `efs-fuse` | `7a26ef46027d8c9222da27e3b5fb22b29b9b1eebb14805abe2aafbc09a94ea67` |
| 1.0.2 | `efs-mgmt` | `aa088beac89ed2e272b0a9dd1ea1f1749c3977e8b0bc415eed1c7a5d299d6af7` |
| 1.0.1 | `efsd` | `ffb165f71a25abb42367d3a3b686185851bcf9a54ebe6721cdfedfc0fecdf591` |
| 1.0.1 | `efs-fuse` | `692032733aea8150169cfbae8a2412d688606dec0e537bba258b4f2a96fd40c8` |
| 1.0.1 | `efs-mgmt` | `241f3aa5386a3541df12fb77f4efb7ddd16019dc4c239b66dfe1f72d0ebe8659` |

```text
fcstor012
efsd v1.0.2-alpha (branch v1.0.2-alpha, built 2026-12-29T15:33:38Z on fcstor012)
efs-fuse v1.0.2-alpha (branch v1.0.2-alpha, built 2026-12-29T15:33:38Z on fcstor012)
libfuse 3.18.3 io_uring=no
efs-mgmt v1.0.2-alpha (branch v1.0.2-alpha, built 2026-12-29T15:33:38Z on fcstor012)
efsd v1.0.1-alpha (branch archive, built 2026-12-28T20:53:36Z on fcstor012)
efs-fuse v1.0.1-alpha (branch archive, built 2026-12-28T20:53:36Z on fcstor012)
libfuse 3.18.3 io_uring=no
efs-mgmt v1.0.1-alpha (branch archive, built 2026-12-28T20:53:36Z on fcstor012)
fstor007-mgmt
efsd v1.0.2-alpha (branch v1.0.2-alpha, built 2026-12-29T15:33:38Z on fstor007-mgmt)
efs-fuse v1.0.2-alpha (branch v1.0.2-alpha, built 2026-12-29T15:33:38Z on fstor007-mgmt)
libfuse 3.18.3 io_uring=no
efs-mgmt v1.0.2-alpha (branch v1.0.2-alpha, built 2026-12-29T15:33:38Z on fstor007-mgmt)
efsd v1.0.1-alpha (branch archive, built 2026-12-28T20:53:36Z on fstor007-mgmt)
efs-fuse v1.0.1-alpha (branch archive, built 2026-12-28T20:53:36Z on fstor007-mgmt)
libfuse 3.18.3 io_uring=no
efs-mgmt v1.0.1-alpha (branch archive, built 2026-12-28T20:53:36Z on fstor007-mgmt)
```

## Current runs

### old · TCP 24280–24282, control 24283

- `fcstor012:/data1/07/astra-old-20261229c/` · server scripts and logs
  - Reopened the three retained A stores listed below. No duplicate stores.
- `fstor007:/data1/efs/runs/astra-old-20261229c/` · client scripts, measurements and mount logs
- `fstor007:/data1/efs/mounts/astra-old-20261229c-view/` · detached, PID 1893853

### size · TCP 24210–24212, control 24213

- `fcstor012:/data1/07/astra-size-20261229c/` · server scripts and logs
  - `fcstor012:/data1/07/astra-size-20261229c/n1/`
  - `fcstor012:/data1/07/astra-size-20261229c/n2/`
  - `fcstor012:/data1/07/astra-size-20261229c/n3/`
- `fstor007:/data1/efs/runs/astra-size-20261229c/` · client scripts, measurements and mount logs
- `fstor007:/data1/efs/mounts/astra-size-20261229c-create/` · detached, PID 1899515
- `fstor007:/data1/efs/mounts/astra-size-20261229c-large-rate/` · detached, PID 2892954
- `fstor007:/data1/efs/mounts/astra-size-20261229c-large-counts/` · detached, PID 2903139
- `fstor007:/data1/efs/mounts/astra-size-20261229c-small-rate/` · detached, PID 2904435
- `fstor007:/data1/efs/mounts/astra-size-20261229c-small-counts/` · detached, PID 2906521
- Server traces · `create-60000-counts.strace`, `create-70000-counts.strace`, `unlink-200000-counts.strace`, `unlink-60000-counts.strace`

### meta · TCP 24220–24222, control 24223

- `fcstor012:/data1/08/astra-meta-20261229c/` · server scripts and logs
  - `fcstor012:/data1/08/astra-meta-20261229c/n1/`
  - `fcstor012:/data1/08/astra-meta-20261229c/n2/`
  - `fcstor012:/data1/08/astra-meta-20261229c/n3/`
- `fstor007:/data1/efs/runs/astra-meta-20261229c/` · client scripts, measurements and mount logs
- `fstor007:/data1/efs/mounts/astra-meta-20261229c-calls/` · detached, PID 2939458
- Server traces · `append-1-files.strace`, `append-8-files.strace`, `create-1-files.strace`, `create-8-files.strace`, `fsync-1-files.strace`, `fsync-8-files.strace`, `mkdir-1-files.strace`, `mkdir-8-files.strace`, `rename-1-files.strace`, `rename-8-files.strace`, `unlink-1-files.strace`, `unlink-8-files.strace`

### rename · TCP 24230–24232, control 24233

- `fcstor012:/data1/11/astra-rename-20261229c/` · server scripts and logs
  - `fcstor012:/data1/11/astra-rename-20261229c/n1/`
  - `fcstor012:/data1/11/astra-rename-20261229c/n2/`
  - `fcstor012:/data1/11/astra-rename-20261229c/n3/`
- `fstor007:/data1/efs/runs/astra-rename-20261229c/` · client scripts, measurements and mount logs
- `fstor007:/data1/efs/mounts/astra-rename-20261229c-prepare/` · detached, PID 3068438
- `fstor007:/data1/efs/mounts/astra-rename-20261229c-fresh/` · detached, PID 3068482
- `fstor007:/data1/efs/mounts/astra-rename-20261229c-listed/` · detached, PID 3068504
- Client traces · `fresh.strace`, `listed.strace`

### one · TCP 24240–24242, control 24243

- `fcstor012:/data1/01/astra-one-20261229c/` · server scripts and logs
  - `fcstor012:/data1/01/astra-one-20261229c/n1/`
  - `fcstor012:/data1/01/astra-one-20261229c/n2/`
  - `fcstor012:/data1/01/astra-one-20261229c/n3/`
- `fstor007:/data1/efs/runs/astra-one-20261229c/` · client scripts, measurements and mount logs
- `fstor007:/data1/efs/mounts/astra-one-20261229c-rate1/` · detached, PID 3069631
- `fstor007:/data1/efs/mounts/astra-one-20261229c-rate2/` · detached, PID 3070087
- `fstor007:/data1/efs/mounts/astra-one-20261229c-rate3/` · detached, PID 3070408
- `fstor007:/data1/efs/mounts/astra-one-20261229c-checks/` · detached, PID 3070798
- Server traces · `checks.strace`

### four · TCP 24250–24252, control 24253

- `fcstor012:/data1/01/astra-four-20261229c/` · server scripts and logs
  - `fcstor012:/data1/01/astra-four-20261229c/n1/`
  - `fcstor012:/data1/01/astra-four-20261229c/n2/`
  - `fcstor012:/data1/01/astra-four-20261229c/n3/`
- `fcstor012:/data1/04/astra-four-20261229c/` · additional store directory
  - `fcstor012:/data1/04/astra-four-20261229c/n1/`
  - `fcstor012:/data1/04/astra-four-20261229c/n2/`
  - `fcstor012:/data1/04/astra-four-20261229c/n3/`
- `fcstor012:/data1/05/astra-four-20261229c/` · additional store directory
  - `fcstor012:/data1/05/astra-four-20261229c/n1/`
  - `fcstor012:/data1/05/astra-four-20261229c/n2/`
  - `fcstor012:/data1/05/astra-four-20261229c/n3/`
- `fcstor012:/data1/06/astra-four-20261229c/` · additional store directory
  - `fcstor012:/data1/06/astra-four-20261229c/n1/`
  - `fcstor012:/data1/06/astra-four-20261229c/n2/`
  - `fcstor012:/data1/06/astra-four-20261229c/n3/`
- `fstor007:/data1/efs/runs/astra-four-20261229c/` · client scripts, measurements and mount logs
- `fstor007:/data1/efs/mounts/astra-four-20261229c-rate1/` · detached, PID 3073427
- `fstor007:/data1/efs/mounts/astra-four-20261229c-rate2/` · detached, PID 3073575
- `fstor007:/data1/efs/mounts/astra-four-20261229c-rate3/` · detached, PID 3073718
- `fstor007:/data1/efs/mounts/astra-four-20261229c-checks/` · detached, PID 3073918
- Server traces · `checks.strace`

### eight · TCP 24260–24262, control 24263

- `fcstor012:/data1/01/astra-eight-20261229c/` · server scripts and logs
  - `fcstor012:/data1/01/astra-eight-20261229c/n1/`
  - `fcstor012:/data1/01/astra-eight-20261229c/n2/`
  - `fcstor012:/data1/01/astra-eight-20261229c/n3/`
- `fcstor012:/data1/04/astra-eight-20261229c/` · additional store directory
  - `fcstor012:/data1/04/astra-eight-20261229c/n1/`
  - `fcstor012:/data1/04/astra-eight-20261229c/n2/`
  - `fcstor012:/data1/04/astra-eight-20261229c/n3/`
- `fcstor012:/data1/05/astra-eight-20261229c/` · additional store directory
  - `fcstor012:/data1/05/astra-eight-20261229c/n1/`
  - `fcstor012:/data1/05/astra-eight-20261229c/n2/`
  - `fcstor012:/data1/05/astra-eight-20261229c/n3/`
- `fcstor012:/data1/06/astra-eight-20261229c/` · additional store directory
  - `fcstor012:/data1/06/astra-eight-20261229c/n1/`
  - `fcstor012:/data1/06/astra-eight-20261229c/n2/`
  - `fcstor012:/data1/06/astra-eight-20261229c/n3/`
- `fcstor012:/data1/07/astra-eight-20261229c/` · additional store directory
  - `fcstor012:/data1/07/astra-eight-20261229c/n1/`
  - `fcstor012:/data1/07/astra-eight-20261229c/n2/`
  - `fcstor012:/data1/07/astra-eight-20261229c/n3/`
- `fcstor012:/data1/08/astra-eight-20261229c/` · additional store directory
  - `fcstor012:/data1/08/astra-eight-20261229c/n1/`
  - `fcstor012:/data1/08/astra-eight-20261229c/n2/`
  - `fcstor012:/data1/08/astra-eight-20261229c/n3/`
- `fcstor012:/data1/09/astra-eight-20261229c/` · additional store directory
  - `fcstor012:/data1/09/astra-eight-20261229c/n1/`
  - `fcstor012:/data1/09/astra-eight-20261229c/n2/`
  - `fcstor012:/data1/09/astra-eight-20261229c/n3/`
- `fcstor012:/data1/10/astra-eight-20261229c/` · additional store directory
  - `fcstor012:/data1/10/astra-eight-20261229c/n1/`
  - `fcstor012:/data1/10/astra-eight-20261229c/n2/`
  - `fcstor012:/data1/10/astra-eight-20261229c/n3/`
- `fstor007:/data1/efs/runs/astra-eight-20261229c/` · client scripts, measurements and mount logs
- `fstor007:/data1/efs/mounts/astra-eight-20261229c-rate1/` · detached, PID 3075016
- `fstor007:/data1/efs/mounts/astra-eight-20261229c-rate2/` · detached, PID 3075158
- `fstor007:/data1/efs/mounts/astra-eight-20261229c-rate3/` · detached, PID 3075299
- `fstor007:/data1/efs/mounts/astra-eight-20261229c-checks/` · detached, PID 3075442
- Server traces · `checks.strace`

### onenew · TCP 24300–24302, control 24303

- `fcstor012:/data1/01/astra-onenew-20261229c/` · server scripts and logs
  - `fcstor012:/data1/01/astra-onenew-20261229c/n1/`
  - `fcstor012:/data1/01/astra-onenew-20261229c/n2/`
  - `fcstor012:/data1/01/astra-onenew-20261229c/n3/`
- `fstor007:/data1/efs/runs/astra-onenew-20261229c/` · client scripts, measurements and mount logs
- `fstor007:/data1/efs/mounts/astra-onenew-20261229c-rate1/` · detached, PID 3077315
- `fstor007:/data1/efs/mounts/astra-onenew-20261229c-checks/` · detached, PID 3077614
- Server traces · `checks.strace`

### fournew · TCP 24310–24312, control 24313

- `fcstor012:/data1/01/astra-fournew-20261229c/` · server scripts and logs
  - `fcstor012:/data1/01/astra-fournew-20261229c/n1/`
  - `fcstor012:/data1/01/astra-fournew-20261229c/n2/`
  - `fcstor012:/data1/01/astra-fournew-20261229c/n3/`
- `fcstor012:/data1/04/astra-fournew-20261229c/` · additional store directory
  - `fcstor012:/data1/04/astra-fournew-20261229c/n1/`
  - `fcstor012:/data1/04/astra-fournew-20261229c/n2/`
  - `fcstor012:/data1/04/astra-fournew-20261229c/n3/`
- `fcstor012:/data1/05/astra-fournew-20261229c/` · additional store directory
  - `fcstor012:/data1/05/astra-fournew-20261229c/n1/`
  - `fcstor012:/data1/05/astra-fournew-20261229c/n2/`
  - `fcstor012:/data1/05/astra-fournew-20261229c/n3/`
- `fcstor012:/data1/06/astra-fournew-20261229c/` · additional store directory
  - `fcstor012:/data1/06/astra-fournew-20261229c/n1/`
  - `fcstor012:/data1/06/astra-fournew-20261229c/n2/`
  - `fcstor012:/data1/06/astra-fournew-20261229c/n3/`
- `fstor007:/data1/efs/runs/astra-fournew-20261229c/` · client scripts, measurements and mount logs
- `fstor007:/data1/efs/mounts/astra-fournew-20261229c-rate1/` · detached, PID 3080677
- `fstor007:/data1/efs/mounts/astra-fournew-20261229c-checks/` · detached, PID 3081060
- Server traces · `checks.strace`

### eightnew · TCP 24320–24322, control 24323

- `fcstor012:/data1/01/astra-eightnew-20261229c/` · server scripts and logs
  - `fcstor012:/data1/01/astra-eightnew-20261229c/n1/`
  - `fcstor012:/data1/01/astra-eightnew-20261229c/n2/`
  - `fcstor012:/data1/01/astra-eightnew-20261229c/n3/`
- `fcstor012:/data1/04/astra-eightnew-20261229c/` · additional store directory
  - `fcstor012:/data1/04/astra-eightnew-20261229c/n1/`
  - `fcstor012:/data1/04/astra-eightnew-20261229c/n2/`
  - `fcstor012:/data1/04/astra-eightnew-20261229c/n3/`
- `fcstor012:/data1/05/astra-eightnew-20261229c/` · additional store directory
  - `fcstor012:/data1/05/astra-eightnew-20261229c/n1/`
  - `fcstor012:/data1/05/astra-eightnew-20261229c/n2/`
  - `fcstor012:/data1/05/astra-eightnew-20261229c/n3/`
- `fcstor012:/data1/06/astra-eightnew-20261229c/` · additional store directory
  - `fcstor012:/data1/06/astra-eightnew-20261229c/n1/`
  - `fcstor012:/data1/06/astra-eightnew-20261229c/n2/`
  - `fcstor012:/data1/06/astra-eightnew-20261229c/n3/`
- `fcstor012:/data1/07/astra-eightnew-20261229c/` · additional store directory
  - `fcstor012:/data1/07/astra-eightnew-20261229c/n1/`
  - `fcstor012:/data1/07/astra-eightnew-20261229c/n2/`
  - `fcstor012:/data1/07/astra-eightnew-20261229c/n3/`
- `fcstor012:/data1/08/astra-eightnew-20261229c/` · additional store directory
  - `fcstor012:/data1/08/astra-eightnew-20261229c/n1/`
  - `fcstor012:/data1/08/astra-eightnew-20261229c/n2/`
  - `fcstor012:/data1/08/astra-eightnew-20261229c/n3/`
- `fcstor012:/data1/09/astra-eightnew-20261229c/` · additional store directory
  - `fcstor012:/data1/09/astra-eightnew-20261229c/n1/`
  - `fcstor012:/data1/09/astra-eightnew-20261229c/n2/`
  - `fcstor012:/data1/09/astra-eightnew-20261229c/n3/`
- `fcstor012:/data1/10/astra-eightnew-20261229c/` · additional store directory
  - `fcstor012:/data1/10/astra-eightnew-20261229c/n1/`
  - `fcstor012:/data1/10/astra-eightnew-20261229c/n2/`
  - `fcstor012:/data1/10/astra-eightnew-20261229c/n3/`
- `fstor007:/data1/efs/runs/astra-eightnew-20261229c/` · client scripts, measurements and mount logs
- `fstor007:/data1/efs/mounts/astra-eightnew-20261229c-rate1/` · detached, PID 3085428
- `fstor007:/data1/efs/mounts/astra-eightnew-20261229c-checks/` · detached, PID 3085903
- Server traces · `checks.strace`

## Earlier paths still present

The 32 server and 24 client directory entries in the previous inventory were verified on the held hosts. This section carries forward those paths, including the old mount PIDs for reference. The original inventory is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/outputs/next-20261229-paths.md`, the previous local driver directory is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/dec29/` and its archive is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/outputs/next-20261229-scripts.zip`.

### A1–A4 · TCP 24280–24282 · control 24283

- `fcstor012:/data1/07/astra-A-20261229/` · server scripts, logs and stores
  - `fcstor012:/data1/07/astra-A-20261229/n1/`
  - `fcstor012:/data1/07/astra-A-20261229/n2/`
  - `fcstor012:/data1/07/astra-A-20261229/n3/`
- `fstor007:/data1/efs/runs/astra-A-20261229/` · client scripts, traces, tables and mount logs
- `fstor007:/data1/efs/mounts/astra-A-20261229-growth/` · mount PID 1725387
- `fstor007:/data1/efs/mounts/astra-A-20261229-reopen/` · mount PID 1847397
- `fstor007:/data1/efs/mounts/astra-A-20261229-setup60/` · mount PID 1848929
- `fstor007:/data1/efs/mounts/astra-A-20261229-ops-large/` · mount PID 1850643
- `fstor007:/data1/efs/mounts/astra-A-20261229-ops-small/` · mount PID 1850779

Host scripts in both primary run directories are `cluster.py`, `session.py` and `atest.py`. Staged commands, launch logs and the saved compact results are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/dec29/A/A/` on the Mac.

### A5 · TCP 24284–24286 · control 24287

- `fcstor012:/data1/07/astra-A5-20261229/` · server scripts, logs and stores
  - `fcstor012:/data1/07/astra-A5-20261229/n1/`
  - `fcstor012:/data1/07/astra-A5-20261229/n2/`
  - `fcstor012:/data1/07/astra-A5-20261229/n3/`
- `fstor007:/data1/efs/runs/astra-A5-20261229/` · client scripts, traces, tables and mount logs
  - `fstor007:/data1/efs/runs/astra-A5-20261229/member/` · trace and results copied from the traced server with SHA-256 checks
- `fstor007:/data1/efs/mounts/astra-A5-20261229-leader/` · mount PID 1851235

Host scripts in both primary run directories are `cluster.py`, `session.py` and `atest.py`. Staged commands, launch logs and the saved compact results are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/dec29/A/A5/` on the Mac.

### B1–B4 · TCP 24260–24262 · control 24263

- `fcstor012:/data1/11/astra-B-20261229/` · server scripts, logs and stores
  - `fcstor012:/data1/11/astra-B-20261229/n1/`
  - `fcstor012:/data1/11/astra-B-20261229/n2/`
  - `fcstor012:/data1/11/astra-B-20261229/n3/`
- `fstor007:/data1/efs/runs/astra-B-20261229/` · client scripts, traces, tables and mount logs
  - `fstor007:/data1/efs/runs/astra-B-20261229/member/` · trace and results copied from the traced server with SHA-256 checks
- `fstor007:/data1/efs/mounts/astra-B-20261229-prepare/` · mount PID 1859256
- `fstor007:/data1/efs/mounts/astra-B-20261229-b1/` · mount PID 1859289
- `fstor007:/data1/efs/mounts/astra-B-20261229-b2/` · mount PID 1859311
- `fstor007:/data1/efs/mounts/astra-B-20261229-b3/` · mount PID 1859359
- `fstor007:/data1/efs/mounts/astra-B-20261229-b4/` · mount PID 1859410

Host scripts in both primary run directories are `cluster.py`, `session.py` and `btest.py`. Staged commands, launch logs and the saved compact results are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/dec29/B/B/` on the Mac.

### C1 · TCP 24290–24292 · control 24293

- `fcstor012:/data1/08/astra-C1-20261229/` · server scripts, logs and stores
  - `fcstor012:/data1/08/astra-C1-20261229/n1/`
  - `fcstor012:/data1/08/astra-C1-20261229/n2/`
  - `fcstor012:/data1/08/astra-C1-20261229/n3/`
- `fstor007:/data1/efs/runs/astra-C1-20261229/` · client scripts, traces, tables and mount logs
- `fstor007:/data1/efs/mounts/astra-C1-20261229-futex-64k/` · mount PID 1866685
- `fstor007:/data1/efs/mounts/astra-C1-20261229-futex-1m/` · mount PID 1866897
- `fstor007:/data1/efs/mounts/astra-C1-20261229-counts-64k/` · mount PID 1867129
- `fstor007:/data1/efs/mounts/astra-C1-20261229-counts-1m/` · mount PID 1867325

Host scripts in both primary run directories are `cluster.py`, `session.py` and `ctest.py`. Staged commands, launch logs and the saved compact results are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/dec29/C/C1/` on the Mac.

### C2 · TCP 24340–24342 · control 24343

- `fcstor012:/data1/01/astra-C2-20261229/` · server scripts, logs and stores
  - `fcstor012:/data1/01/astra-C2-20261229/n1/`
  - `fcstor012:/data1/01/astra-C2-20261229/n2/`
  - `fcstor012:/data1/01/astra-C2-20261229/n3/`
- `fcstor012:/data1/04/astra-C2-20261229/` · additional stores
  - `fcstor012:/data1/04/astra-C2-20261229/n1/`
  - `fcstor012:/data1/04/astra-C2-20261229/n2/`
  - `fcstor012:/data1/04/astra-C2-20261229/n3/`
- `fcstor012:/data1/05/astra-C2-20261229/` · additional stores
  - `fcstor012:/data1/05/astra-C2-20261229/n1/`
  - `fcstor012:/data1/05/astra-C2-20261229/n2/`
  - `fcstor012:/data1/05/astra-C2-20261229/n3/`
- `fcstor012:/data1/06/astra-C2-20261229/` · additional stores
  - `fcstor012:/data1/06/astra-C2-20261229/n1/`
  - `fcstor012:/data1/06/astra-C2-20261229/n2/`
  - `fcstor012:/data1/06/astra-C2-20261229/n3/`
- `fstor007:/data1/efs/runs/astra-C2-20261229/` · client scripts, traces, tables and mount logs
  - `fstor007:/data1/efs/runs/astra-C2-20261229/member/` · trace and results copied from the traced server with SHA-256 checks
- `fstor007:/data1/efs/mounts/astra-C2-20261229-checks/` · mount PID 1871667

Host scripts in both primary run directories are `cluster.py`, `session.py` and `ctest.py`. Staged commands, launch logs and the saved compact results are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/dec29/C/C2/` on the Mac.
