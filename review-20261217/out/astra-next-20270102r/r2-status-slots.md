# R2 · Status slots with two leaders

| Cell | Data slots | Status slots | Leaders | Creates/s in sum | Median ms in member | Median ms getting MIRROR connection | Median ms getting proof connection (home) | Median ms getting proof connection (receiver) | Median ms send through answer |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 32 | 2 | 2 | 2,771.43 | 66.2575 | 39.6070 | 8.5660 | 4.9940 | 9.8520 |
| 2 | 128 | 2 | 2 | 2,849.70 | 67.2010 | 0.0010 | 28.8740 | 25.0070 | 29.6880 |
| 3 | 128 | 8 | 2 | 3,468.63 | 12.3580 | 0.0010 | 0.3160 | 0.0860 | 5.4190 |
| 4 | 128 | 32 | 2 | 3,530.79 | 11.2190 | 0.0010 | 0.0010 | 0.0010 | 5.0060 |
| 5 | 32 | 32 | 2 | 3,533.19 | 11.4570 | 0.0010 | 0.0010 | 0.0010 | 5.0360 |
| 6 | 32 | 32 | 1 | 4,099.29 | 8.9820 | 0.0000 | 0.0000 | NOTRUN · no remote receiver | 0.0000 |

| Reference | Old creates/s | New creates/s | Old median ms in member | New median ms in member |
| --- | --- | --- | --- | --- |
| Two leaders · Q2 cell 1 vs R2 cell 1 | 2,772.79 | 2,771.43 | 64.347 | 66.2575 |
| One leader · P3 vs R2 cell 6 | 4,062.49 | 4,099.29 | 9.134 | 8.9820 |

Cell 5 led the two-leader runs at 3,533.19 creates/s, up 761.76 creates/s (27.49%) over cell 1.
Its largest stage was the 5.036 ms MIRROR exchange, with 3.959 ms spent waiting for apply on the receiver at the median.
It remained 566.10 creates/s (13.81%) below the same binary’s 4,099.29 creates/s with one leader.

## Method and commands

The old references are at `7a1711b8fcea`. Cell 1 repeats Q2’s four-mount reference on the merged source. I selected cell 5 on aggregate creates/s among cells 2–5, then used that same binary in cell 6 with both groups on one leader. The P3 one-leader reference used the original 32/2 slot counts. Cell 6 served both groups locally, so the measured home request had zero remote checkout and exchange time and no remote receiver sample.

Each cell used a separate cluster. As in Q2, a plain mount created 48 empty writer directories, then detached. Each of four helper mounts ran 12 writers creating 20,000 empty files per mount, using exclusive open and close. Aggregate rate is 80,000 divided by elapsed time from first open through last close, excluding preparation and the 1.5 s capture tail. These are single observations on shared hosts.

The helper paired FUSE callbacks and command 112 requests by ID, thread and time bounds. I matched each request to the home member by connection port, member, file and order. As in Q2, the member time is one callback-linked DELEGATION request from frame receipt to reply. Skipped stages contribute zero to the home medians. The send column covers MIRROR send through answer. I matched all 800,000 incoming MIRRORs by member, port, file and revision. Receiver medians use only MIRRORs from timed callbacks. All recorded replies succeeded.

The Q2 logger recorded monotonic microseconds in each handler and emitted `P3STEP` and `Q2PEER` after sending. Home and receiver intervals use each handler’s own timestamps. In `src/server/raft_host.c` connection checkout is at 6577–94 and exchange at 6623–26. The home member sends MIRROR at 19278 and then SYNC at 19283. The receiver proves the source and the home member proves the mirror through the proof step at 19773. Each proof uses the status class. Connection pool bounds are in `src/server/peer_pool.c:22–33,381–84`. The two sides’ proof waits occur at different times. The receiver’s wait is nested in the MIRROR exchange.

| Cell | Seconds | Timed requests | Paired MIRRORs in callbacks | Initial read ms | MIRROR checkout ms | MIRROR exchange ms | Home proof checkout ms | Home proof exchange ms | Home proposal ms | Home apply ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 28.865960 | 160,344 | 159,937 | 0.4020 | 39.6070 | 9.8520 | 8.5660 | 0.0830 | 1.4720 | 2.6220 |
| 2 | 28.073125 | 160,277 | 159,935 | 0.4260 | 0.0010 | 29.6880 | 28.8740 | 0.0850 | 1.4610 | 2.6160 |
| 3 | 23.063853 | 160,299 | 159,946 | 0.5320 | 0.0010 | 5.4190 | 0.3160 | 0.3580 | 0.4110 | 3.8550 |
| 4 | 22.657844 | 160,265 | 159,959 | 0.5370 | 0.0010 | 5.0060 | 0.0010 | 0.5030 | 0.2770 | 4.0390 |
| 5 | 22.642411 | 160,208 | 159,948 | 0.5440 | 0.0010 | 5.0360 | 0.0010 | 0.5130 | 0.2880 | 4.0560 |

With 128 data slots held fixed, moving from two to eight status slots raised the rate 21.72% and reduced the median home proof checkout from 28.874 to 0.316 ms. The receiver’s proof checkout fell from 25.007 to 0.086 ms. Going from eight to 32 status slots added 1.79%. With 32 status slots, the 32-data and 128-data rates differed by just 2.41 creates/s (0.07%). That small gap determined which binary ran in cell 6, but one observation per cell cannot establish a repeatable advantage.

I ran each cell once at `5b7c4a916bc1e65c0bca1541dd390b4140358b6f` as `erbmi1` on shared hosts, with fresh three-member TCP clusters on fcstor012 and mounts on fstor007. Each member had one store and a 64 GiB quota. The tracker held both hosts for this part only. I checked `efs-mgmt raft-status` on all members before and after each phase. The table gives the leaders and terms that agreed at both ends. All mounts detached, all three members exited normally in every run, and the holds were returned.

| Run | Phase | Start UTC | End UTC | Group 0 member / term | Group 2 member / term |
| --- | --- | --- | --- | --- | --- |
| R2A | t4 | 2027-01-02 08:04:37.341 | 2027-01-02 08:05:07.753 | 3 / 1 | 1 / 1 |
| R2B | t4 | 2027-01-02 08:05:49.114 | 2027-01-02 08:06:18.738 | 1 / 1 | 2 / 2 |
| R2C | t4 | 2027-01-02 08:07:22.689 | 2027-01-02 08:07:47.259 | 1 / 1 | 2 / 1 |
| R2D | t4 | 2027-01-02 08:08:26.175 | 2027-01-02 08:08:50.343 | 1 / 1 | 2 / 2 |
| R2E | t4 | 2027-01-02 08:09:27.230 | 2027-01-02 08:09:51.398 | 1 / 1 | 2 / 2 |
| R2F | t4 | 2027-01-02 08:10:28.719 | 2027-01-02 08:10:49.767 | 1 / 1 | 1 / 2 |

The builds share the same log sites. Only the two slot definitions differ between builds. The same unmodified client ran throughout. I reused the exact binary from cell 5 for the last cell.

`astra-r-build-r2a-fcstor012-20270102r/efsd` · SHA-256 `967d44cd16e1f912bd20b85fec89d907498a7c35c4047035e135ef35e175fc0d` · `git diff --stat`

```text
 src/server/handler.c    |   7 ++
 src/server/raft_host.c  | 204 ++++++++++++++++++++++++++++++++++++++++++++++++
 src/server/read_proof.c |  10 +++
 3 files changed, 221 insertions(+)
```

`astra-r-build-r2b-fcstor012-20270102r/efsd` · SHA-256 `9b2380e23701f7ff870f43f77597c66ea3aeac8d2054667d8c5f2e73dec84f7a` · `git diff --stat`

```text
 src/server/handler.c    |   7 ++
 src/server/peer_pool.c  |   2 +-
 src/server/raft_host.c  | 204 ++++++++++++++++++++++++++++++++++++++++++++++++
 src/server/read_proof.c |  10 +++
 4 files changed, 222 insertions(+), 1 deletion(-)
```

`astra-r-build-r2c-fcstor012-20270102r/efsd` · SHA-256 `ad842a9ebc74794e7e3c961bc3e0d1d9f9b3b73aee33d9e6f9e3d6bb5ea3a742` · `git diff --stat`

```text
 src/server/handler.c    |   7 ++
 src/server/peer_pool.c  |   4 +-
 src/server/raft_host.c  | 204 ++++++++++++++++++++++++++++++++++++++++++++++++
 src/server/read_proof.c |  10 +++
 4 files changed, 223 insertions(+), 2 deletions(-)
```

`astra-r-build-r2d-fcstor012-20270102r/efsd` · SHA-256 `9e6f0668f4a104a9e2f3445f24711830ef8664ca8025c31938c4e132345c662e` · `git diff --stat`

```text
 src/server/handler.c    |   7 ++
 src/server/peer_pool.c  |   4 +-
 src/server/raft_host.c  | 204 ++++++++++++++++++++++++++++++++++++++++++++++++
 src/server/read_proof.c |  10 +++
 4 files changed, 223 insertions(+), 2 deletions(-)
```

`astra-r-build-r2e-fcstor012-20270102r/efsd` · SHA-256 `e3965eb12845f48fe5e4077c355e3e4f9d66d4307ffcf97037c025de5f70abc9` · `git diff --stat`

```text
 src/server/handler.c    |   7 ++
 src/server/peer_pool.c  |   2 +-
 src/server/raft_host.c  | 204 ++++++++++++++++++++++++++++++++++++++++++++++++
 src/server/read_proof.c |  10 +++
 4 files changed, 222 insertions(+), 1 deletion(-)
```

`astra-r-build-plain-fstor007-20270102r/efs-fuse` · SHA-256 `fedd27795549e2b79569ca80d3850177614f93bee251c898597efaf5b940e952` · `git diff --stat`

```text
(empty)
```

Run from `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr`. The run script starts and collects cells sequentially and returns both holds. `rate2.py` chooses the winner from the writer records. The collector reads only completed local files.

```sh
python3 -B make2.py
python3 -B track.py take 'Package R2 / status and data slot comparisons on 26626-69' cluster >r2a/checkout.log
bash build2.sh >build2.log 2>&1
bash run2.sh >run2.log 2>&1
bash collect2.sh >collect2.log 2>&1
python3 -B report2.py --publish
```
