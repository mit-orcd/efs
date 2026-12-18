# K398: sightings and the 10+10 k106 tsan comparison (Dec 18)

Companion to the K398 row (`docs/status/k/K398.md`, owned by the coordinator; the row carries a pointer). Branch `claude/k398-fence-2`, heads `c6b9f752b` (sightings, comparison) and `ec311921b` (step-4 tree).

## Entries

Dec 18 (comparison, 10 + 10, not a fix): `tests/test_k106_accept_starved.py` under tsan (`EFS_SAN_ONLY=k106_accept_starved`), one run at a time, alternating devel and K398 on host intel1 (8 CPU, libtsan present, load near zero). One tsan build per tree (`EFS_SAN_LOGDIR`, reused by `EFS_SAN_BUILD`). Trees: devel `b2aec3e56` (`/data1/efs/runs/k398cmp/b2aec3e56-devel-cmp`), K398 `c6b9f752b` (`/data1/efs/runs/k398cmp/c6b9f752b-k398-cmp`). Log: `/data1/efs/runs/k398cmp/cmp.out`.

| run | devel b2aec3e56 | K398 c6b9f752b |
|---|---|---|
| warm-up build run | FAIL, 66 s (two fsync EIO at 30.0 s) | PASS, 48 s |
| 1 | PASS, 45 s | FAIL, 76 s (fsync EIO at 34.8 s and 30.4 s) |
| 2 | PASS, 44 s | PASS, 51 s |
| 3 | PASS, 45 s | PASS, 54 s |
| 4 | PASS, 46 s | PASS, 50 s |
| 5 | PASS, 49 s | PASS, 49 s |
| 6 | PASS, 49 s | PASS, 45 s |
| 7 | PASS, 45 s | PASS, 49 s |
| 8 | PASS, 50 s | PASS, 50 s |
| 9 | PASS, 44 s | PASS, 49 s |
| 10 | PASS, 54 s | PASS, 45 s |

Ten runs: devel 10 of 10 PASS; K398 9 of 10 PASS, 1 FAIL. With the warm-up, one failing run in eleven on each tree. The comparison does not separate them.

The K398 failing run (run 1 on intel1) has two fsync EIO calls: start 0.2 s, 34.8 s, errno 5, and start 5.9 s, 30.4 s, errno 5. The 34.8 s call is 4.8 s past the 30 s bound, the same overshoot as K329. Its run dir is kept: `/data1/efs/runs/k398cmp/c6b9f752b-k398-cmp-run1/` (log `entries-zm1z9wr0/k106_accept_starved.out`) on intel1, for K329's mapping. The devel warm-up failure's run dir is `/data1/efs/runs/k398cmp/b2aec3e56-devel-cmp-tsanbuild/entries-dwlry0di/` (two fsync EIO at 30.0 s).

Dec 18 (sighting, not a fix; matched to K387, the client half of K106, open): one tsan run of `tests/test_k106_accept_starved.py` at `c6b9f752b` failed: `write()/fsync()/close() failed: (start 0.4 s, fsync, 31.8 s, errno 5)` (`test_k106_accept_starved.py:346`), 1 of 3 runs at that head; the other two passed. Host intel2. Kept: `/data1/efs/runs/k398step3b/c6b9f752b-k398-tsan1/entries-50v9xg65/k106_accept_starved.out`; mount `/data1/efs/runs/k398step3b/c6b9f752b-k398-tmp1/es.tmyjxwwg/0/efs-k106-starved-5xno76wu` (mount log `mnt1-*.log`); members `/data1/efs/runs/k398step3b/c6b9f752b-k398-store1/c-j6zpknz_` (`n1.log` to `n3.log`). Mount log: `accept: Too many open files` on the members at 14:05:23.993 (`accept-starved: set`, the test's `noaccept.so` shim returns EMFILE, not a configured cap or ulimit); `reply-eio call=ll_fsync_run ms=31784` at 14:05:55.777. Source: the declaration-failure path is the same on devel and this head (`src/client/node_cache.c` 1026 on `b2aec3e56`, 1051 on `c6b9f752b`: the same "refused or did not answer the protocol N declaration (rc=-6): incompatible server" line, and the same `node-dial-silent ... marked down` path, 1091 and 1116); `member_declared()` returns at once for `EFS_ERR_NET`, so an unanswered declaration neither fences nor counts as foreign. Devel `b2aec3e56` shows the same class in the same test: two `fsync()` EIO at 30.0 s (warm-up run, intel1, `/data1/efs/runs/k398cmp/b2aec3e56-devel-cmp-tsanbuild/entries-dwlry0di`). The run dirs are kept. The "incompatible server" wording for an unanswered declaration is misleading on both trees; raised separately, not changed on this branch.

