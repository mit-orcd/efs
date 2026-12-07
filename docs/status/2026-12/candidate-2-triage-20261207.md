<!-- Written by the triage session (Sonnet, fcstor004/005/006), Dec 7; committed by the coordinator unchanged below this note. Scripts named under "Repeat" are on the coordinator's Mac in /Users/mike/efs-artifacts/candidate-d1b39f19b/triage/. -->

# Triage of the four unit failures not known on devel, candidate 2 (d1b39f19b)

Dec 7, 2026. No source, test, budget or ceiling changed; nothing committed.

## Verdict

| Test | d1b39f19b alone / eight at once | de9775ccc alone / eight | Transport | First failing |
| --- | --- | --- | --- | --- |
| test_k201_mounted | FAIL 20/20, 24/24 | PASS 0/20, 0/24 fail | RDMA mlx5_0 (TCP too, see below) | wave 294 (merge c788b9780) |
| test_k191_late_reserve | FAIL 20/20, 24/24 | 0/20, 0/24 | TCP (set by the test) | wave 294 (merge c788b9780) |
| test_k42_peer_stop_open | FAIL 20/20, 24/24 | 0/20, 0/24 | RDMA mlx5_0 | wave 294 (merge c788b9780) |
| test_k131_rename_open | 0/20, 0/24 fail; race rate down (not reproduced) | 0/20, 0/24 | TCP | rate drop with c788b9780 |

Measured: 113742933 passes (k201 3/3, k191 5/5, k42 3/3) and wave 294's head 92b5e4b3b fails (k201 3/3,
k191 5/5). 113742933 is the first parent of c788b9780, "Merge reviewed POSIX and K236 client integration; park
mtime investigation" (second parent fd6ed4e3c, 118 commits touching src/include); its src, include, tests,
scripts and Makefile equal de9775ccc's. c788b9780 as committed cannot be measured: a non-root user gets -1
EACCES under the export root, and three test binaries do not link. The scratch copy **c788root** (c788b9780 plus
all nine src/include/test files of c788b9780..92b5e4b3b) fails k201 3/3, k191 5/5, k42 3/3, but it has the same
code as 92b5e4b3b, so those runs repeat the wave 294 result. That the merge and not the follow-up (39 added
lines: root owner at formation, test stubs; no client file) brought the change is from reading that diff.
Not bisected inside the merge. Waves 295 to 305 were not built.

## 1. test_k201_mounted, case w-hole

POSIX terms. Only one mount has the file open. open(O_CREAT|O_EXCL), ftruncate(1 MiB), pwrite(128 KiB, 0)
while that mount's upload of the chunk is held by the test (8 s at most).
- de9775ccc: pwrite() returns 131072 while the upload is still held.
- d1b39f19b: pwrite() does not return until the upload ends (8 s). Then 131072 (41 of 44; the test fails with
  "the hold ended before the look") or -1 EIO (3 of 44, the candidate's failure). On EIO the written bytes are
  discarded; no earlier acknowledged byte was involved. POSIX allows a slow pwrite() and EIO on an I/O failure;
  the change from "returns at once" is the finding.

Log (mount w-hole, EFS_DCACHE_TRACE=1 is set by the test itself):
- why shared: after ftruncate() the mount gives up its own cache rights:
  `delegation metadata ino=16385 rev=2 phase=4 barrier=1 owner=1`, rev=3 phase=5, then
  `delegation observe ino=16385 rev=4 phase=0 owner=0`.
- `u1-held phase=detached ci=0` ... 8.0 s ... `u1-released ... rc=-13`; EIO runs then
  `dcache-flush-fail stage=put rc=-13`, `shared-take-back chunks=[0,1) ... of a failed write(), discarded`.
- Same run, passing cases w-new and w-overwrite: `phase=2 owner=1`, pwrite() returns during the hold.
- The mount asks for rights again only after several writes (rev=5 phase=1 at the seventh chunk).
- The failing call is on line 191 (EIO) or the assert on line 199; both are write_held().

Forced TCP (EFS_TRANSPORT=tcp): d1b39f19b fails 5 of 5, case w-hole, line 199 "the hold ended before the look"
(no EIO among the five); de9775ccc passes 5 of 5 over TCP (fcstor006).

## 2. test_k191_late_reserve (setup step, first O_APPEND write())

POSIX terms. One mount. touch(x) (create, close), open(O_APPEND), write(128 KiB) while the member answers BUSY
to that file's publication (test hold).
- de9775ccc: write() returns 131072 at once; the idle publication starts 1 s later, stops at its 1 s bound and
  keeps the data: `retry-stop type=67 attempts=5 reason=deadline elapsed_ms=997`,
  `append-idle-publish ... rc=-1 retained`.
- d1b39f19b, shape 1 (33 of 44; traced 9 of 10): write() returns -1 EIO after 30.4 s, bytes discarded,
  reservation abandoned: `retry-stop type=67 attempts=41 reason=no-progress elapsed_ms=30357 deadline_ms=0`,
  `report-resolve ... outcome=unknown -> EIO`, `append-abandon ... retired=1`, `shared-take-back`.
- d1b39f19b, shape 2 (11 of 44): write() returns 131072, but a publication with no 1 s bound runs until the hold
  is removed, so "append-idle-publish ... retained" is not seen within 15 s:
  `inode-rpc: slow-ok type=67 attempts=23 saw_busy=1 status=0 us=15154222`.

Traced runs (EFS_DCACHE_TRACE=1 in the test's environment; the test passes it to its mount, no copy or edit).
10 runs, 10 failed (9 shape 1, 1 shape 2), so tracing did not change the rate. One run of each shape was read.

Shape 1 (touch()'s close() had finished before the reopen: not an overlap):
```
42.663 release ino=4097 begin                                   (RELEASE of touch()'s descriptor)
42.664 delegation observe rev=1 phase=2 owner=1 open=0 close=2
42.665 delegation observe rev=2 phase=0 owner=0 open=0 close=2  (rights given back)
42.665 release ino=4097 rc=0
42.684 delegation observe rev=2 phase=0 owner=0 open=1 close=0  (reopen, 19 ms later)
42.685 append-reserve len=131072                                (the write(): owner=0, phase=0)
       no further delegation line; rev stays 2, so no rights were granted (an ask that is sent is not logged)
13.043 retry-stop type=67 attempts=41 reason=no-progress elapsed_ms=30356  -> EIO
```
Shape 2 (the reopen overlapped the RELEASE, and the mount kept the rights):
```
57.419 release ino=4097 begin
57.419 delegation observe rev=1 phase=2 owner=1 open=1 close=0  (reopen before the RELEASE ends)
57.420 delegation observe rev=1 phase=2 owner=1 open=0 close=2
57.420 append-reserve len=131072                                (the write(): owner=1, phase=2; it returns)
57.422 put-record, install; member: hold of ino=4097 starts
       no mount line for 15 s; member: report resolve ... why=fault-hold, up to 11.776
12.576 inode-rpc: slow-ok type=67 attempts=23 saw_busy=1 us=15153929
12.576 report-irec ino=4097 size=131072 sync=1 rc=0
12.577 delegation observe rev=2 phase=0 owner=0
12.577 release ino=4097 rc=0                                    (the RELEASE ends here)
12.628 append-idle-publish published left=0
```
So in shape 2 the long publication was sent right after the write()'s upload, and the RELEASE of the earlier
descriptor does not end until it does; the idle publisher runs only afterwards. Which thread sent the RPC is
not logged. (The interim message said the idle publication had lost its 1 s bound; these lines do not show that.)

## 3. test_k42_peer_stop_open, part 1

POSIX terms. Mount "peer1" appends two lines to a file and closes it. On mount "primary", one thread does
open(O_APPEND), write(13 bytes) while the member holds that publication. The test then starts
`fusermount3 -u peer1` from the same process.
- d1b39f19b: write() does not return; after 30.4 s it is -1 EIO and the line is not stored. Meanwhile the
  child Python 3.9 forked for fusermount3 is stuck in close() of its inherited copy of the primary's
  descriptor, so fusermount3 does not even start. Seen 4 s into the hold with
  `ps -o pid,ppid,stat,wchan:30,args --ppid <test pid>`: the third child, beside the two efs-fuse, is
  `D fuse_flush python3 tests/test_k42_peer_stop_open.py`; the test's threads are in `pipe_read` (waiting for
  that child's exec) and `request_wait_answer`, syscall 1 (the writer's write()). The unmount begins after
  the EIO, and the test reports "the OPEN append was not held when the peer exited" (44 of 44; node9900 also
  reported the writer's EIO). A close() of a duplicate of a descriptor waits for a write() in progress on it.
- de9775ccc (writer thread's calls timed with iotrace.sh): write() returns 13 after 1 ms, before the release;
  close() is the call that waits (362 ms, until the release). Inference: a descriptor being closed is already out of the table, so
  the forked child does not have it; peer1 unmounts and the test passes.
  On d1b39f19b the same trace: write() -1 EIO after 30.42 s, then close() returns at once.

Log (primary, traced): `delegation observe rev=5 phase=0 owner=0 open=1` just before `append-reserve` (shared mode:
owner=0 phase=0 at the write, as expected for its first data operation; `rev=6 phase=1 owner=1` follows 35 ms
after the reservation), then
`retry-stop ... reason=no-progress elapsed_ms=30358`, `report-resolve ... -> EIO`, `append-abandon`,
`shared-take-back`. peer1's log is silent from its last close() to its unmount 30.5 s later; its stacks during
the wait are all idle and it is still mounted. Members: `report resolve ino=4097 rc=-13 why=fault-hold`.

The unmount of the other mount is not itself slow: it was never started. Whether the fork() effect would also
hit a real program: any process that fork()s (or closes a dup) while one of its threads is inside such a
write() would wait with it.

## 4. test_k131_rename_open, UNLINK-OPEN part

Not reproduced: no run had 0 raced rounds (lowest 3). The race rate is about 8 times lower alone than on
de9775ccc. On d1b39f19b it is lower alone (3 to 27) than eight at once (40 to 80), which would fit candidate 2's
0 on a lightly loaded 192-CPU host (not tested).

raced_rounds of 200, sorted:
- de9775ccc alone: 87 88 91 93 95 96 97 98 99 99 100 104 105 106 107 107 109 112 112 114
- de9775ccc eight: 65 65 66 69 71 73 73 73 75 75 76 76 78 78 79 80 81 82 83 84 84 85 90 91
- d1b39f19b alone: 3 4 6 8 9 11 11 11 11 12 12 12 13 13 13 16 18 22 23 27
- d1b39f19b eight: 40 48 51 52 52 56 56 58 59 60 61 61 63 66 67 68 68 70 74 74 75 78 79 80

Timed with k131_time.py (same loop, 200 rounds, idle host), ms, p50:

| tree | raced | unlink() | opens in flight at unlink(): duration | openers with an open over 15 ms |
| --- | --- | --- | --- | --- |
| de9775ccc (3 runs) | 105, 102, 127 | 0.55 to 0.62 | 1.6 to 4.8 | 30 of 600 (one run) |
| d1b39f19b (3 runs) | 9, 9, 14 | 0.50 to 0.56 | 20.4 to 21.4 | 400 of 600 (one run) |
| c788root (2 runs) | 10, 10 | 0.53 | 20.3 to 21.3 | 389 of 600 (one run) |

So unlink() did not change. On the new code the second open() of a round usually (index p50 1) stops for about
21 ms, which spans the unlink() the script issues 20 ms after starting the openers; that open returns success,
and the next one starts after unlink() was issued, so the round does not count as raced. What waits for 21 ms
inside that open() is only partly shown: one traced run (EFS_DCACHE_TRACE=1, d1b39f19b, 40 rounds, 5 raced,
80 of 120 openers slow, index p50 2) had six silences of 15 to 45 ms in mntB's log; the one read was
`delegation metadata rev=9 phase=5 barrier=1 owner=0`, 18 ms with nothing, `delegation observe rev=10 phase=0`,
i.e. a wait for a rights barrier on the file to clear. No wrong result: every open() returned success or ENOENT, and in two
further d1b39f19b runs no open() that began after unlink() had returned succeeded.
Side effect: the whole test is slower (alone 22 to 25 s against 17 to 19 s; eight at once 58 to 62 s against
39 to 41 s). Alone it stays under its 30 s budget row; inside the suite it ran 36.0 s and 31.3 s.

### Whole unit suite on d1b39f19b

`EFS_TEST_JOBS=8 bash scripts/make_test_summary.sh`, one run on fcstor004 and one on fcstor005 at the same time:
both `TOTAL 1079 FAIL 12 NOTRUN 3`. The 12 are nine known red tests plus k201 (line 199 both times), k191 (EIO
both times) and k42 ("not held" both times). test_txn_stack_frames passed. test_k131_rename_open passed both
times (36.0 s and 31.3 s against its 30 s budget row, so listed OVERBUDGET).

## Conditions

- fcstor004 and fcstor005 (also fcstor006 for the 5 forced-TCP de9775ccc runs; 24 CPUs, mlx5_0, kernel as installed); node9900 has 192 CPUs, so eight copies at once
  is a heavier relative load here. Both hosts were idle before (load 0.00).
- Trees from `git archive`, built as scripts/make_test_summary.sh does (private libfuse 3.18.3,
  `make test-bins`). TMPDIR on local disk /tmp. Home (trees) on NFS.
- The runner added only a sitecustomize.py that stops the tests deleting their efs-k* work directory.
- Some of the placement and trace runs ran on fcstor005 beside another single series; the failure was
  deterministic there too.

## Repeat

Scripts beside this file: triage-build.sh, triage-series.sh, triage.py, sitecustomize.py, k131_time.py, and
iotrace.sh (`bash iotrace.sh <commit>`: k42 with the writer's write()/close() timed).
On an ORCD host (home shared), with `$HOME/build/triage-<commit>` holding `git archive <commit>`:

```bash
cp triage.py ~/build/ && mkdir -p ~/build/triage-shim && cp sitecustomize.py ~/build/triage-shim/
```
```bash
bash triage-build.sh d1b39f19b
```
```bash
python3 ~/build/triage.py d1b39f19b test_k201_mounted alone 20
```
```bash
python3 ~/build/triage.py d1b39f19b test_k191_late_reserve eight 3
```
```bash
EFS_DCACHE_TRACE=1 TRIAGE_KEEP=1 python3 ~/build/triage.py d1b39f19b test_k42_peer_stop_open alone 1
```
From a built tree's root:
```bash
LD_LIBRARY_PATH=$PWD/deps/libfuse/lib TMPDIR=/tmp/mytmp python3 /path/to/k131_time.py
```
One test without the scripts: `LD_LIBRARY_PATH=$PWD/deps/libfuse/lib TMPDIR=<dir> python3 tests/<test>.py`.

c788root: `git archive c788b9780`, then in the tree
`git diff c788b9780 92b5e4b3b -- src include tests/test_open_interface.c tests/test_meta_apply.c tests/delegation_lifetime.py tests/test_read_errno.py | patch -p1`.

## Not checked

- Which commit inside the c788b9780 merge.
- Waves 295 to 305 individually (the failures are already present before them and still on d1b39f19b).
- k201's other budget rows (`dropped`, `window tail`) and k42 part 2.
- The writer's call times on the merge itself (measured on de9775ccc and d1b39f19b only).
- Why a held flush ends sometimes in a retry and sometimes in EIO (k201).
- Which client or member step makes the 21 ms barrier last (k131); only one silence was read.
- That k201 w-hole's 28.7 s on node9900 is the same arithmetic as the 18 s here.
- Candidate 2's other failures, including groups Hb and Hc.

## Coordinator, after the triage (Dec 7)

- k201: a defect (a mount counts its own `ftruncate()` and other metadata changes as a loss of the file's cache rights). Go given; fix on `claude/k236-own-barrier` in review.
- k42: the test's shape. Reshaped in wave 308; K112 stays VERIFY until a candidate passes.
- k191: shape 1 is the same kind of defect for the mount's own `close()`; shape 2 (reopen during the earlier RELEASE) is open. Proposal asked of the K236 session; no go yet.
- k131: no wrong result; the 21 ms wait in `open()` is asked of the K236 session (a fixed pause would be a defect).
