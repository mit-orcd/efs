# P2 · Where a cross-group unlink spends its time

All time columns are milliseconds. R refers to `src/server/raft_host.c` and G to `src/server/group_view.c` at the pinned commit.

| Lane | Unlinks | Median whole request in member (ms) | Gathering | PREPARE | DECIDE | RESOLVE | Wait for apply | Other |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Even | 5,000 | 1.5440 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 1.5440 |
| Odd | 5,000 | 6.3850 | 0.0890 | 2.5980 | 1.5260 | 1.2740 | 0.7860 | 0.0950 |

| Stage · odd lane | Median ms | 99th percentile ms | Runs one at a time for the whole member? |
| --- | --- | --- | --- |
| Gathering | 0.0890 | 0.1370 | No. Local participant set at R:28714–15, 28909–32 and independent reads at R:28755–76. |
| PREPARE | 2.5980 | 4.3450 | No. Thread-local cohort at R:24206, 28615–96. The member lock covers part of submission (R:24223–43). |
| DECIDE | 1.5260 | 3.2060 | No. Shared append lock at R:7743–7803, released before the durable wait at R:7822 and verdict at R:8065. |
| RESOLVE | 1.2740 | 2.5700 | No. Per-call batch at R:24911–25. Shared disk sync at R:24271 and R:33310 can delay several callers. |
| Wait for apply | 0.7860 | 2.2570 | No. Each caller waits for its indices at R:24154–62, 7371. The condition wait releases the mutex (G:250, 266). |
| Other | 0.0950 | 0.1770 | No. Routing and reads at R:29123–44 and cleanup at R:29003–16 are per request. |

PREPARE was the largest named stage at 2.5980 ms against a 4.8410 ms gap between lane medians.
PREPARE permits work on other directories because its cohort is thread-local and it releases the member lock before waiting, although this single-directory run had just one unlink RPC outstanding at a time.
The paired median outside the member was 0.0599 ms on an odd-lane mount median of 6.4496 ms here, while subtracting this member median from N2's 6.56 ms gives 0.1750 ms across runs.

## Method and commands

I filled one directory to 100,000 empty files using the plain mount, then created and unlinked 10,000 distinct additional names on the helper mount using 12 threads per phase. The unchanged N2 writer used `openat(O_CREAT|O_EXCL)`, close and `unlinkat`. Each filename was `x0100000-` plus a seven-digit index. I recomputed the 64 lanes with the source hash (`src/kv/kv_key.c:32–58`) and matched writer times and thread order to each FUSE callback and its one INODE_UNLINK exchange. The member logged the numeric suffix. Every odd-lane name took the branch at R:29233–35. All 5,000 transaction IDs were distinct. Even lanes used the single-group path and therefore spent zero in the five cross-group stages. The entire even-lane operation appears in Other.

The member stopwatch starts with the complete request in `server_handle_conn` (`src/server/handler.c:474`) and stops after the send at 1676–80. The P2STEP records use monotonic microseconds. They are buffered in the handler and emitted after its reply with the request ID and transaction ID, including for timestamps captured before the transaction ID was assigned. Single-group calls use the request ID alone and have a zero transaction field. Subtraction uses durations on each host, so no alignment of absolute host clocks is needed. The mount comparison uses the same callback boundaries as N2. The paired result measures what remains between helper send and complete answer outside those handler boundaries. The difference from N2 is a comparison only.

Gathering starts at R:28707 and ends after the participant list and transaction ID at 28932. PREPARE includes the cohort and its verdicts (R:28968, 28694–97). DECIDE includes the coordinator proposal and verdict (R:24850–70). RESOLVE covers packing and submission until the last cohort returns (R:24911–25). The separate apply column is the final local wait and verdict lookup (R:24926–27 and 24169–80). PREPARE and DECIDE already include their own apply waits. Their wait medians were 1.2905 and 0.1670 ms. Summed per unlink, the three wait intervals had a median of 2.2680 ms. Other subtracts the five stages from each whole before taking medians and includes the initial 0.0750 ms median before gathering. Medians need not add. The 99th percentile uses the nearest rank.

The stage concurrency answers apply to entire stages. Inside them, the local log append under `h->mu` and the shared physical log impose shorter serialization points (R:7794, 24223–43). The sum of both cohort sync intervals had a median of 2.5100 ms and the coordinator durable wait took 1.2590 ms. These are nested in the named stages. The overlap counts use half-open intervals on one monotonic clock. Up to 12 application calls overlapped, but the mount sent only one unlink at a time. The answer about other directories comes from the source. Peak concurrent calls in stage order were 1, 1, 1, 1, 1.

I used commit `7a1711b8fcea05ed47955c56dbe278e2334f2167` as `erbmi1` through the shared cluster tracker. Each fresh TCP cluster had three members on fcstor012 with one store and a 64 GiB quota each. Mounts ran on fstor007. The launch scripts checked the binary hashes, free ports, new directories and run identity. The controllers ran in detached screens. Every mount detached and exited cleanly before normal shutdown of the three members. See `paths.md` for retained evidence. On P2 I checked `efs-mgmt raft-status` on all three members before and after each interval. The views agreed and the terms and leaders matched at both ends. For fill100000, group 0 had member 1 (term 1) and group 2 had member 1 (term 2). For create100000, group 0 had member 1 (term 1) and group 2 had member 1 (term 2). For unlink100000, group 0 had member 1 (term 1) and group 2 had member 1 (term 2). Tracker samples showed Coordinator (tech lead), E0 shared cluster on fcstor012 and Coordinator (tech lead), E0 shared cluster on fstor007.

The logging copy of `efsd` is in `/home/erbmi1/orcd/scratch/efs/astra-p-build-fcstor012-20270101p`. Its SHA-256 is `4dc107ba72b1115e9263579aab926cdd85ef4e7f89a358a55afc05baf06b6c29`. The script unpacked Git tree `11927bc35b29ca74d020ebb7638d64b37f05b5a4` into a separate directory and checked each modified file against the pinned source before and after applying only additions. The private index supplies `git diff --stat` below. The actual diff is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextp/p2-applied.diff`.

```text
 src/server/handler.c    |   7 ++
 src/server/raft_host.c  | 170 ++++++++++++++++++++++++++++++++++++++++++++++++
 src/server/read_proof.c |  10 +++
 3 files changed, 187 insertions(+)
```

One member binary includes both sets of log sites. Only P2STEP was enabled here. The client used the L binary with the private N timer scoped to these three TCP ports. Run from `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextp`. The watcher invokes `gather.py p2 final` after shutdown.

```sh
python3 -B track.py take 'Package P2 / timed cross-group unlink, 24360-63, combined member logger' cluster >p2/checkout.log
python3 -B make2.py
python3 -B remote.py fcstor012 p2/build >p2/build.log
python3 -B remote.py fcstor012 p2/buildstate >p2/buildstate.log
python3 -B accept.py p2
python3 -B adapt2.py p2
python3 -Bu launch.py p2 start >p2/start.log 2>&1
python3 -Bu watch.py p2 >p2/watch.log 2>&1
python3 -B track.py release >p2/releases.log
python3 -B report2.py --publish
```
