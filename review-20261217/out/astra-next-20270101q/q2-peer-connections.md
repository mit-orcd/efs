# Q2 · MIRROR connections with two leaders

## Data slots and workload

| Data slots | Mounts | Creates/s in sum | Median ms in member | Median ms getting MIRROR connection | Starts with every slot in use | Median ms send through answer |
| --- | --- | --- | --- | --- | --- | --- |
| 32 | 4 | 2,772.79 | 64.347 | 37.516 | 93.45% | 9.750 |
| 64 | 4 | 2,837.06 | 56.634 | 8.650 | 63.40% | 17.219 |
| 128 | 4 | 2,817.45 | 66.954 | 0.001 | 30.73% | 29.303 |
| 32 | 1 | 1,166.78 | 8.810 | 0.001 | 0.00% | 4.052 |
| 32 | 2 | 2,015.51 | 11.569 | 0.001 | 0.37% | 5.051 |

## Inside the member receiving MIRROR

| Receiver stage · 32 slots, 4 mounts | Median ms | 99th percentile ms | Median / P3’s 9.785 ms | Share of measured exchange time |
| --- | --- | --- | --- | --- |
| Source check | 5.2750 | 25.9450 | 53.91% | 60.45% |
| Proposal | 1.4590 | 4.2100 | 14.91% | 12.98% |
| Wait for apply | 2.5840 | 6.9860 | 26.41% | 26.04% |
| Other handling and reply | 0.0090 | 0.0210 | 0.09% | 0.09% |
| Outside receiver · paired residual | 0.0340 | 0.2400 | 0.35% | 0.45% |

With four mounts, throughput rose 2.32% at 64 slots and slipped 0.69% at 128, a net gain of 1.61% over 32.
At 128 slots median MIRROR acquisition fell to 0.001 ms and the largest stage became the 29.303 ms MIRROR exchange, closely followed by 28.442 ms getting the SYNC proof connection.
On the 32-slot receiver the largest stage was the 5.275 ms source check, including 4.950 ms getting a proof connection.

## Method and commands

**Where the wait moved.** These medians separate the source proof required by the MIRROR recipient from the mirror proof required by the home member during SYNC. Both draw on the status pool, which stayed at two slots per peer. The last column is inside the preceding one.

| Data slots | Mounts | Timed requests | All busy / MIRROR starts | Home SYNC proof connection ms | Receiver source check ms | Of which, proof connection ms |
| --- | --- | --- | --- | --- | --- | --- |
| 32 | 4 | 160,445 | 149,415 / 159,888 | 8.424 | 5.275 | 4.950 |
| 64 | 4 | 160,488 | 101,367 / 159,893 | 18.322 | 12.724 | 12.421 |
| 128 | 4 | 160,401 | 49,122 / 159,848 | 28.442 | 24.873 | 24.584 |
| 32 | 1 | 40,119 | 0 / 39,986 | 0.068 | 0.145 | 0.041 |
| 32 | 2 | 80,138 | 298 / 79,969 | 0.862 | 0.769 | 0.489 |

The four-mount 32-slot rate differed from P3's 2,773.76 creates/s by -0.035%, within 10%. One observation per cell on shared hosts cannot establish the significance of the small rate differences. Even with 128 slots, acquisition had a 34.352 ms 99th percentile.

**Selection and matching.** Each writer had its own directory, prepared via a plain mount that then detached. Each helper mount used 12 concurrent writers for 20,000 empty files in total, each opened once with `O_CREAT|O_EXCL` and closed. The rate measures all creates from first open to last close. I kept P3's 1.5 s tail and matched command 112 in message 95 by FUSE ID, thread and interval. Table one measures each complete callback-linked DELEGATION request from frame receipt through reply at its home member. As in P3, a skipped stage contributes zero. I corrected the helper's inode offset to use all eight bytes, verified each against the member, and paired by member, port and order.

I paired all 600,000 MIRROR sends with receiving requests by destination member, connection port, inode and revision. All replies succeeded. The occupancy denominator includes only actual MIRROR attempts in timed callbacks. At each connection acquisition start I counted other outbound MIRROR exchanges on that member strictly spanning the timestamp, including background exchanges. Reaching the configured count proves all slots were in use. A lower count can miss other users or a connection held beyond its exchange. These percentages are lower bounds.

**Receiver accounting.** The second table uses 159,888 paired MIRROR requests in the first cell. Among actual exchanges the median was 9.7750 ms. The receiver's whole median was 9.7210 ms. The reference column divides the stage median by the requested historical 9.785 ms. The final column divides summed stage durations by summed exchange time in Q2. It includes the paired remainder outside the receiving handler. Medians are not additive. The 99th percentile is nearest rank.

The P member logger buffers monotonic microsecond timestamps in the handler thread and writes after send. The added `Q2PEER` records mark the incoming command in `src/server/handler.c:474,1924–46` and reuse the wait markers in `src/server/raft_host.c`. The source proof at 19696–19703 goes back to the home leader. Connection checkout spans 6577–6594 and send through answer spans 6623–6626. Proposal spans 8149 and the local apply wait spans 8065. The receiver's proof exchange alone had a 0.086 ms median. A checkout includes any connection setup. The data and status classes use distinct slots (`raft_host.c:6403–07,6591–93` and `src/server/peer_pool.c:18–34,381–421,500–519`).

I used commit `7a1711b8fcea05ed47955c56dbe278e2334f2167` as `erbmi1` through the shared cluster tracker. Each fresh TCP cluster had three members on fcstor012 with one store and a 64 GiB quota each. Mounts ran on fstor007. The launch scripts checked the binary hashes, free ports, new directories and run identity. The controllers ran in detached screens. Every mount detached and exited cleanly before normal shutdown of the three members. See `paths.md` for retained evidence. Tracker samples showed E0 shared cluster holds on both hosts. All three `efs-mgmt raft-status` views agreed before and after each run. In group 0/group 2 order the leaders were Q2A · 1/2 (terms 1/1), Q2B · 1/3 (terms 1/1), Q2C · 1/2 (terms 1/1), Q2D · 1/3 (terms 1/1), Q2E · 1/2 (terms 1/2).

I verified the three applied diffs against tree `11927bc35b29ca74d020ebb7638d64b37f05b5a4`. The P log lines remain. The new log code is identical across all copies. Only `EFS_PEER_DATA_CONNS` changes between them.

`astra-q-build-b32-fcstor012-20270101q` · SHA-256 `04f768ff3b050a0dd81d0a65bccf6faed69a652ce43b3645e0eb106183f8be0a` · `git diff --stat`

```text
 src/server/handler.c    |   7 ++
 src/server/raft_host.c  | 204 ++++++++++++++++++++++++++++++++++++++++++++++++
 src/server/read_proof.c |  10 +++
 3 files changed, 221 insertions(+)
```

`astra-q-build-b64-fcstor012-20270101q` · SHA-256 `6451b6b09d724e58bad275e0ab700dc028b5f1136914ed3e469d6310f9b7403e` · `git diff --stat`

```text
 src/server/handler.c    |   7 ++
 src/server/peer_pool.c  |   2 +-
 src/server/raft_host.c  | 204 ++++++++++++++++++++++++++++++++++++++++++++++++
 src/server/read_proof.c |  10 +++
 4 files changed, 222 insertions(+), 1 deletion(-)
```

`astra-q-build-b128-fcstor012-20270101q` · SHA-256 `da70760ca208cc7b14a8f3ecc345707029b8f17f92a402785279b881a379efcf` · `git diff --stat`

```text
 src/server/handler.c    |   7 ++
 src/server/peer_pool.c  |   2 +-
 src/server/raft_host.c  | 204 ++++++++++++++++++++++++++++++++++++++++++++++++
 src/server/read_proof.c |  10 +++
 4 files changed, 222 insertions(+), 1 deletion(-)
```

I ran the following from `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextq`. `build2.sh` builds and checks each copy. `run2.sh` prepares, starts, watches and gathers each cell in order. `collect2.sh` analyzes the saved logs using `read2.py`.

```sh
python3 -B make2.py
python3 -B track.py take 'Package Q2 / MIRROR slots and receiving member, five fresh clusters 26510-53' cluster >q2a/checkout.log
bash build2.sh >build2.log 2>&1
python3 -B buildcheck.py >buildcheck.log
bash run2.sh q2a q2b q2c q2d q2e >run2.log 2>&1
python3 -B release.py q2e
bash collect2.sh q2a q2b q2c q2d q2e >collect2.log 2>&1
python3 -B stats2.py
python3 -B report2.py --publish
```
