# L · Retained evidence

**Both fresh clusters stopped, all 11 mount points detached and both shared holds were released.** All six members and the mount processes exited with code 0. The checks found no remaining run PIDs, mounted paths or listeners on the assigned ports. All evidence and store directories remain in place. No older stores were opened. There were no branch switches, product edits, commits, board posts or messages to other sessions.

| Part | Run and screen prefix | Member ports / control | Started, UTC 2026 | Stopped, UTC 2026 |
| --- | --- | --- | --- | --- |
| L1 / L2 | `astra-l-single-20261231l` | 24350–24352 / 24353 | 31 Dec 14:31:40 | 31 Dec 14:34:47 |
| L3 | `astra-l-leaders-20261231l` | 24360–24362 / 24363 | 31 Dec 14:36:15 | 31 Dec 14:36:53 |

| Part | Host | Run root | Files at root |
| --- | --- | --- | --- |
| L1 / L2 | fcstor012 | `/data1/06/astra-l-single-20261231l` | 84 |
| L1 / L2 | fstor007 | `/data1/efs/runs/astra-l-single-20261231l` | 32 |
| L3 | fcstor012 | `/data1/08/astra-l-leaders-20261231l` | 57 |
| L3 | fstor007 | `/data1/efs/runs/astra-l-leaders-20261231l` | 45 |

The times span each server supervisor's start and finish. The two clusters ran sequentially. E0 shared cluster holds appeared in tracker samples on both hosts. The tracker identifies other holds without measuring those processes.

## Source and builds

| Host | Build directory | Resolved directory |
| --- | --- | --- |
| fcstor012 | `/home/erbmi1/orcd/scratch/efs/astra-l-build-fcstor012-20261231l` | `/orcd/scratch/orcd/001/erbmi1/efs/astra-l-build-fcstor012-20261231l` |
| fstor007 | `/home/erbmi1/orcd/scratch/efs/astra-l-build-fstor007-20261231l` | `/orcd/scratch/orcd/001/erbmi1/efs/astra-l-build-fstor007-20261231l` |

The requested local devel commit was `7a1711b8fcea05ed47955c56dbe278e2334f2167`, tree `11927bc35b29ca74d020ebb7638d64b37f05b5a4`. Both hosts' existing Git archive source already contained this exact tree. I extracted that tree into the two new build directories with the package F file selection. No push or synthetic commit was needed. I verified hashes for the Makefile, Raft host, inode RPC and protocol header against the Mac commit before compilation. The commit sets protocol 33 at `include/efs/protocol.h:518` and store identity version 19 at `src/server/member_store.c:31`.

The build screen names match the directory basenames. Each directory retains its source, products, `build.log` and `build.exit`. Both builds returned 0 and reported `v1.0.4-alpha-681-g7a1711b8fc` on branch devel. As in F, I built the normal targets and also verified `tests/faults/efsd`. Only the ordinary `efsd` ran. The mount build reported libfuse 3.18.3. The initial and final checks used the binary hashes below.

- `/home/erbmi1/orcd/scratch/efs/astra-l-build-fcstor012-20261231l/efsd`  
  SHA-256 `433cd8a36aa6fae91f77b9db1275f12db385168d787fe6d530d64dc093f01e4d`
- `/home/erbmi1/orcd/scratch/efs/astra-l-build-fcstor012-20261231l/efs-mgmt`  
  SHA-256 `3ff43e6662df0c144a39a11e56224b103d73b51394f810fe64b0d47bd8ca6ed0`
- `/home/erbmi1/orcd/scratch/efs/astra-l-build-fcstor012-20261231l/tests/faults/efsd`  
  SHA-256 `87e9a72a00928068f04dfdb5de7bc40d74c06d6137f34425c616cd62109006f0`
- `/home/erbmi1/orcd/scratch/efs/astra-l-build-fstor007-20261231l/efs-fuse`  
  SHA-256 `5dcd3cade4d1aa8b557716e5e3c8f89fef00c7fbc57695e9818e5d9185fdabb5`
- `/home/erbmi1/orcd/scratch/efs/astra-l-build-fstor007-20261231l/efs-mgmt`  
  SHA-256 `a846ef029f437bd80e3c3c4a7be535fd08fd1427195abb0a8a51ad6cb28eaeed`

## Files left on both hosts

`/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextl/remote-files.csv` lists all 218 top-level files in the four run roots with sizes and local copy paths where applicable, plus the six stores and 11 detached mount points. Store contents remain under `n1/`, `n2/` and `n3/` in each server root. The screen names used the run prefix followed by `-server` or `-client`. Every run root has the code that ran, `run.out`, `run.err` and `run.exit`.

- fcstor012 retains `start.init`, `start.status`, each `start-nN.log` and `start-nN.pid`, `member.jsonl` and Raft readings. Each reading includes raw `-1.raft`, `-2.raft`, `-3.raft` and parsed `.raft.json` files. Each timing has `-start` and `-end` readings.
- fstor007 retains the FUSE logs and PID files, `writers`, `writers.c`, `results.jsonl` and a `.pairs` file per measured mount and cell. The first run also retains `timing.c`, `timing.so`, both timing streams and the code lookup program and output.
- The first run’s mount points are `/data1/efs/mounts/astra-l-single-20261231l-` with suffixes `plain`, `timed`.
- The second run’s mount points are `/data1/efs/mounts/astra-l-leaders-20261231l-` with suffixes `prepare`, `s-m0`, `s-m1`, `s-m2`, `s-m3`, `t-m0`, `t-m1`, `t-m2`, `t-m3`.

## Mac inputs and results

Files below are relative to `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextl/`. The delivery directory is `/Users/mike/git/efs/review-20261217/out/astra-next-20261231l/` and the verified local mirror is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/outputs/astra-next-20261231l/`.

### [L1 · One mount](l1-one-mount.md)

`single/data/client/` has `w1-m0.pairs`, `w8-m0.pairs`, `w12-m0.pairs`, `w16-m0.pairs`, `w24-m0.pairs` and `w48-m0.pairs`. The corresponding server files are in `single/data/server/`. See `single-rates.csv`, `report1.py`, `l1-finding.txt` and `l1-publish.log`. The reference rates in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextj/single-rates.csv` were checked against the writer records in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextj/single/data/client/` and `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexti/writers/data/client/`.

### [L2 · CREATE and RELEASE](l2-one-create.md)

`single/data/client/` holds `h1-m0.pairs`, `h24-m0.pairs`, `l2.callbacks.bin`, `l2.times.bin`, `timed.fuse.log`, `codes.json` and `codes.build`. See `decode.py`, `check-intervals.py`, `intervals.log`, `report2.py` and `l2-publish.log`. `l2-calls.csv` records the matched intervals by kernel ID and inode. `l2-exchanges.csv` has send and answer times in nanoseconds, member and request type. It also keeps exchanges outside those callbacks. `l2-startup.csv` lists the two unmatched RAFT_STATUS sends before the first CREATE. All measured sends matched replies.

`l2-medians.csv` retains the complete decomposition, including the gap between probe and submit and the writer's close syscall. `l2-kinds.csv` gives counts and median waits per kind and member. `l2-positions.csv` and `k1-positions.csv` keep repeated visits separate. `extra.py` compares both writer counts in `l2-counts.csv` with `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextk/k1-kinds.csv`. `l2-finding.txt` retains the interpretation. The K1 comparison uses `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextk/k1-calls.csv` and `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextk/k1-exchanges.csv`.

### [L3 · Leadership](l3-leaders.md)

`leaders/data/client/` holds the eight `s-mN.pairs` and `t-mN.pairs` files for N from 0 through 3. `leaders/data/server/` contains `initial`, `before-move`, `voteNNN` and boundary readings, `first.report.json`, `command.report.json`, `step.transfer` and `moved.report.json`. The setup- files document the placement change to S before timing. See `leaders-rates.csv`, `report3.py` and `l3-publish.log`. The earlier rates are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextk/leaders-rates.csv` and were checked against `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextk/leaders/data/client/`.

## Commands and verification

The tracker was `127.0.0.1:8765`, session `01a2bfd1-fced-76e1-b24c-cd3b6f7d80b2`, agent `astra`, login `erbmi1`, shared activity `cluster`. `ledger/` stores the receipts. `track.py` and `remote.py` used the project connection and shared send lock after checking both holds. `checkout.log` and `releases.log` record the holds and their return.

`identity.json` records the exact version and source hashes. `prepare-build.py`, `builds.py`, `pre`, `build`, `buildstate`, `pre-server` and `pre-client` contain the build and verification commands. `builds.log`, `pre-*.log`, `build-*.log`, `buildstate-*.log` and the timestamped transcripts retain output and version checks. Driver commands on the Mac and remote build commands below describe the original runs. Reproduction requires new run names, free ports and valid holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextl
python3 -B track.py take 'Package L. Private builds of 7a1711b8fcea and fresh 3-member EFS runs. One-mount create rates, CREATE and RELEASE timings, leader S then T. TCP 24350-24353 and 24360-24363.' cluster
python3 -B remote.py fcstor012 pre
python3 -B remote.py fstor007 pre
python3 -B prepare-build.py
python3 -Bu builds.py >builds.log 2>&1
python3 -Bu run-series.py >series.log 2>&1
python3 -B track.py release >releases.log
python3 -B paths.py
```

The build driver ran the following script on each host.

```sh
set -euo pipefail
umask 077
test "$(id -un)" = erbmi1
test "$(id -u)" -ne 0
src=$HOME/orcd/scratch/efs/efs-src.git
tree=11927bc35b29ca74d020ebb7638d64b37f05b5a4
host=$(hostname -s | cut -d- -f1)
case $host in
 fcstor012) targets='efsd efs-mgmt tests/faults/efsd' ;;
 fstor007) targets='efs-fuse efs-mgmt' ;;
 *) exit 2 ;;
esac
d=$HOME/orcd/scratch/efs/astra-l-build-$host-20261231l
mkdir -m 700 "$d"
cd "$d"
git -C "$src" archive "$tree" Makefile src include deps scripts tests | tar xf -
sha256sum -c - <<'SUMS'
3e6411e15583a89317c5d21088f35b30634cf076c717c6bada77888853f77f52  Makefile
d4183d9acab2b03c426f1312db3dbd23afb75797b9bb27cd0adb273845516f2b  src/server/raft_host.c
09c1654a07aedc22fd9da0e8001e2014a27fb86bc0e96995615f43eb9ac8cfbf  src/client/inode_rpc.c
855a004acb77720788d2cc345673204b37f212ee90955ae7a903fb56a8e704ca  include/efs/protocol.h
SUMS
grep -E '^#define EFS_PROTOCOL_VERSION ' include/efs/protocol.h
echo "$host $tree $d"
pwd -P
export EFS_GIT_ID=7a1711b8fcea EFS_GIT_BRANCH=devel EFS_GIT_DESCRIBE=v1.0.4-alpha-681-g7a1711b8fc EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3
export targets
screen -dmS "astra-l-build-$host-20261231l" bash -c 'timeout 360 make -j4 $targets >build.log 2>&1; echo $? >build.exit'
```

`run-series.py` waited for shutdown and collection of the first run before launching the second, then ran `audit.py`. The controller logs are `series.log`, `single.log` and `leaders.log`. In `single/` and `leaders/`, `stage-client`, `stage-server`, `go-client`, `go-server`, `check-client`, `check-server`, `read-client` and `read-server` hold the exact host commands with timestamped transcripts beside them. Each local data directory includes a `directory.json`. All 163 retrieved run files were checked against the recorded SHA-256 digests.

The common calculations are in `analysis.py`, `metrics.py`, `statsutil.py` and `compare.py`. Earlier reference rates are in `reference-rates.csv`. Final directory checks are in `audit.log`, `final-check-server.1798727855542251000.log` and `final-check-client.1798727857256414000.log`. `status-*.md` retains the status history. `paths-check.log` gives the five report digests.
