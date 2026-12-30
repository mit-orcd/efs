# EFS 1.0.10 (one-mount wait rows): status of grok/110

Base: v1.0.3-alpha = cb0b11071875293ca12c922ddaca019176bfc16a. Worktree /Users/mike/git/efs-wt-grok-110, branch grok/110. Brief: review-20261217/in/grok-110-start-20261230.md. Tracker session grok-110, ports 25100 to 25199, run names grok110-.

| Row | State (repaired / measured / not reproduced / dropped, below 5 % / changed / no gain shown / stopped / NOTRUN) | Figures or errno before and after | Test commit | Change commit | Median B over A | Tests run and result | Left on hosts (full paths) |
|---|---|---|---|---|---|---|---|
| K554 | stopped | unchanged: open() of the other file on the same stripe EIO (errno -5) after 30,000 ms in the red unit, Mac and node9900; flock release send to a silent member 16 receives, 489,550 ms of the unit's clock | dc2eecc7fb, f450f6f98f, d311b3fc3d, 219d924877, 9a160a3b59 (cherry-picked, red on the base) | none | not applicable | red units red on the base; make -i test branch and base: same 5 NOTRUN, no failure | node9900: /data1/efs/runs/grok110-build/ |
| K277 | stopped | base, node9900 alone, 1 thread, median ms: TCP mtime 1.484, chmod 1.105, atime 1.118; RDMA 1.890, 1.355, 1.394. 8 threads TCP 3.503, 2.051, 2.122; RDMA 3.941, 2.515, 2.520. Requests per call the same for all three (LOOKUP 2, GETATTR 3, SETATTR 1); receive time per call 1,048 µs mtime, 522 µs chmod | none | none | not applicable, no change | make -i test as above | node9900: /data1/efs/runs/grok110-k277-count/, /data1/efs/runs/grok110-k277-count2/, /data1/efs/runs/grok110-base-rates-tcp/, /data1/efs/runs/grok110-base-rates-rdma/ |
| K669 | stopped | base, node9900 alone, 20,000 empty creates, one directory per writer, creates/s at 8 / 16 / 32 / 48 writers: TCP 2,876 / 3,336 / 3,293 / 3,237; RDMA 2,740 / 3,272 / 3,205 / 3,140. Two CREATE_RETAINED per create | none | none | not applicable, no change | make -i test as above | same rate directories as K277 |
| K315 | dropped, below 5 % | bufpool functions inclusive, share of mount samples: writes 16 threads under 1.2 %, writes 32 threads under 1.3 %, 32 cold readers under 0.1 % | none | none | not applicable | make -i test as above | node9900: /data1/efs/runs/grok110-k315-perf/ |

## Waiting for Mike

- K554: which option, if any: (A) allow src/client/efs_fuse/release.c, where release() takes the stripe, so the existing red unit can turn green (1.0.9 also changes release.c); (B) keep the file list and accept a new red unit that runs the real send, with the stripe dropped inside open.c; (C) leave K554 to the later upload-wait rework (K536, K541).
- K669: allow src/client/inode_rpc.c for this row, where efs_client_create_resume sends the probe, or leave K669 as measured?
- K277: the extra time is in the server's mtime transaction (host_regular_mtime, src/server/raft_host.c). Should it go to the server owners as a server row?

## Declined or skipped steps

- K554 mounted figure (open() of file B while file A's close waits on a stopped member): NOTRUN. The row stopped before any change, so there is no after; the before is the unit's 30,000 ms.
- K554 close loop case, two-thread same-file order test, sanitizers: NOTRUN, they belong to a change that was not made.
- K669 share of a create's time between the two sends: NOTRUN. strace cannot attach on node9900 (ptrace not permitted) and tcpdump cannot capture as this user.
- K277 and K669 request counts by frame header: NOTRUN for the same reason; counted from RPC-PROF instead.
- K315 perf lock contention: NOTRUN, it needs BPF ("Lock owners are available only with BPF"); perf record used instead.
- Before and after (4f): not applicable, no speed row has a change.
- POSIX suites Q3T and Q3R: NOTRUN. Their ports are fixed by the matrix (private 18900, loopback 18940, A13 at private + 100, soak 19820), outside 25100 to 25199; moving the private base into 25100 puts the A13 members at base + 100, outside the range. Also grok/110 has no source change against the base.
- The first count cluster (grok110-k277-count) ended when its screen exited and took the mount and members with it; its files were written on the underlying directory, and that run is not used. Repeated as grok110-k277-count2 with detached processes.

## Commits of grok/110 in order

1. dc2eecc7fb2caa5e62e98de715e29a35e85950e6 test(K538): red unit, release()'s hold of the open stripe fails open() of another file (tests only, in no list while red) [cherry-pick of 406f0bf40a]
2. f450f6f98fda4f56b60cc6d75aeab592d74c8b99 test(K538): assert the errno and the time open() fails at [cherry-pick of 6ce0905ac0]
3. d311b3fc3d778f4aedd436cb136846d78e581863 test(K554): rename the open-stripe red unit [cherry-pick of 2703521bf9]
4. 219d924877133485cf9e56c40e81e2aae1f5e06b test(K554): one flock release send to a silent member runs 16 attempts, 489.6 s of the unit's clock [cherry-pick of fc4d18e656]
5. 9a160a3b59cc19dd32bb433a77da4ba7b7e00948 test(K554): the pack stub's signature matches its declaration (gcc 11) [cherry-pick of 429f8cc3c3]

No source file changed. Nothing pushed, nothing merged.

## End runs

- `make -i test` on node9900 (shared, `build`), branch 9a160a3b59 and plain base cb0b110718, once each, EFS_STORE_ROOT and TMPDIR under the run directory, EFS_EVIDENCE_PORTS=25100-25199: both 975 test commands, 0 failures, the same 5 NOTRUN (test_cluster_stop.py: cluster scripts absent; test_host_outbox.py, test_kv_key_prefix.py, test_readindex_pair.py: LeakSanitizer refused; test_rdma_memcheck.py: no valgrind). scripts/test_compare.py: difference 0 only in head, 0 only in base.

## Run directories left on hosts (nothing deleted)

node9900:
- /data1/efs/src/9a160a3b59cc-grok110
- /data1/efs/src/cb0b11071875-grok110
- /data1/efs/runs/grok110-tools
- /data1/efs/runs/grok110-build
- /data1/efs/runs/grok110-k277-count
- /data1/efs/runs/grok110-k277-count2
- /data1/efs/runs/grok110-base-rates-tcp
- /data1/efs/runs/grok110-base-rates-rdma
- /data1/efs/runs/grok110-k315-perf
- /data1/efs/runs/grok110-maketest
- /data1/efs/mounts/grok110-k277-count
- /data1/efs/mounts/grok110-k277-count2
- /data1/efs/mounts/grok110-base-rates-tcp
- /data1/efs/mounts/grok110-base-rates-rdma
- /data1/efs/mounts/grok110-k315-perf
- /data1/efs/mounts/grok110-maketest

No grok-110 hold is left at the tracker. No efsd or efs-fuse of this session is running.

## What 1.0.10 would contain

1.0.10 on grok/110 would contain no repair and no speed change. It contains only the five cherry-picked K554 test commits, whose red units are red on the base (open() of another file on the same stripe fails with EIO after 30,000 ms). K554 is left out because the stripe is taken in release() in src/client/efs_fuse/release.c, outside the allowed files, and the red unit stubs the send inside open.c, so only a change in release() turns it green. K277 is left out because mtime, atime and chmod send the same requests and the extra time of mtime (about 0.38 ms of 1.48 ms at 1 thread over TCP) is the server's mtime transaction. K669 is left out because the probe is sent inside efs_client_create_resume in src/client/inode_rpc.c, outside the allowed files. K315 is dropped, below 5 %: the bufpool functions together hold under 1.3 % of the mount's samples in every measured case. Not tested: the POSIX suites over TCP and RDMA, the K554 mounted figure and its close-loop and two-thread cases, the K669 split of time between the two sends, perf lock contention, and any before and after, since there is no change.
