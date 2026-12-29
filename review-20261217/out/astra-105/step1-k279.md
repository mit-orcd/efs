# K279 · RDMA receive wake-ups, 29 December 2026

**Keep for fable’s review.** The highest same-run product was 5.88% of one member’s CPU. This is a screening estimate. There is no measured gain and no product patch.

## Step 1a · recovered Step 0 thread shares

One stock run on `4cdd730c418f`, RDMA mlx5_2, 29 December 2026. Columns below give percentages of each process’s own CPU samples. Each cell is **receive thread / FUSE workers / rest**. Members have no FUSE workers. Thread IDs were identified from the full recording and then counted even when an individual stack lost its callers. A client TID with any libfuse3, fuse_session_process, fuse_do_work, fuse_loop_mt, fuse_session_loop_mt or ll_ callback frame counts as a FUSE worker. Poller classification takes priority. Unidentified workers remain in the rest. This yielded 908 worker TIDs across the recording, including transient ones. The mount’s 16-thread open window under-sampled process CPU in Step 0. These shares describe the recorded samples.

| Call | Threads | fcstor004 mount | fcstor007 | fcstor008 | fcstor009 |
| --- | ---: | --- | --- | --- | --- |
| stat | 1 | 37.14 / 62.86 / 0.00 | 29.98 / 0.00 / 70.02 | 36.72 / 0.00 / 63.28 | 25.04 / 0.00 / 74.96 |
| stat | 16 | 28.00 / 71.99 / 0.01 | 10.19 / 0.00 / 89.81 | 31.26 / 0.00 / 68.74 | 10.23 / 0.00 / 89.77 |
| open | 1 | 38.41 / 55.88 / 5.71 | 25.02 / 0.00 / 74.98 | 30.52 / 0.00 / 69.48 | 28.32 / 0.00 / 71.68 |
| open | 16 | 59.76 / 28.35 / 11.89 | 16.33 / 0.00 / 83.67 | 28.18 / 0.00 / 71.82 | 19.25 / 0.00 / 80.75 |
| read | 1 | 30.78 / 68.94 / 0.27 | 26.52 / 0.00 / 73.48 | 32.91 / 0.00 / 67.09 | 30.88 / 0.00 / 69.12 |
| read | 16 | 21.74 / 74.71 / 3.55 | 4.63 / 0.00 / 95.37 | 33.08 / 0.00 / 66.92 | 27.51 / 0.00 / 72.49 |
| rename | 1 | 43.31 / 54.01 / 2.68 | 24.90 / 0.00 / 75.10 | 26.12 / 0.00 / 73.88 | 25.28 / 0.00 / 74.72 |
| rename | 16 | 43.00 / 52.81 / 4.18 | 21.87 / 0.00 / 78.13 | 19.36 / 0.00 / 80.64 | 22.10 / 0.00 / 77.90 |

With an `inspect` grant on each host, decoded each retained `/tmp/efs/logs/4cdd730c418f/astra105-step0/cpu.data` using `perf script --no-inline -i "$OLD/cpu.data" -F tid,time,event,ip,sym,symoff,dso`. Read the `offset` pair beside each profile and the original spans under `/home/erbmi1/efs/src/4cdd730c418f-astra105/astra105-step0/spans`. Used the full client interval and trimmed 200 ms from both ends of each server interval, as in [Step 0](step0.md). Poller TIDs were 3803970 on fcstor004, 1391881 on fcstor007, 2464913 on fcstor008 and 198251 on fcstor009. The original wake-stack numerators require a visible recv_poller and write on the same stack, divided by all samples in that process and window.

## Step 1b · measurement build

`astra/105` at `1f9ac02c9363bab62d7abd7ef88e71ec5096c0ac`, parent `1c41b72e0fa56c40d2ca5d1f40730dbfc444c0cb`. **Do not merge.** Only `src/common/rdma.c` changed. Removing the new blocks under the compile switch gives the parent source apart from blank lines. The K588 fence stays above the tail load. The instrumented tree was verified as `5cb4fea64967498004d0812db52c8ce3bedab4a9`. The 29 December build used fcstor006, private libfuse 3.18.3 and `mlx5_2`.

| Commands run once on fcstor006 | Result |
| --- | --- |
| `make test-rdma-message` | PASS |
| `python3 tests/test_<name>.py` with rdma_reply_budget, rdma_progress_ready, k588_pend_wakeup, rdma_arena, rdma_gid, rdma_setup_reentry, rdma_handler_alignment, rdma_handoff, rdma_registry_probe, rdma_fork_poller, rdma_trace, k594_send_copy | 12 PASS including the K594 ASan and TSan harness |
| `python3 tests/test_rdma_memcheck.py` | NOTRUN, missing valgrind/memcheck.h |
| `./tests/test_rdma_xprt` | PASS, 68 application frames over verbs. Exit counters saw 140 data and 140 credit completions, 212 writes and zero failed writes. |
| `./tests/test_rdma_segmented MODE` with normal, interrupt, tcp-violation, deadline, burst, burst-asym, churn | 7 PASS |

The live binaries used the switch. Source extraction tests run their usual uninstrumented snippets. The unit results cover the exercised states, with no claim that counting has zero overhead.

## Step 1c · one counting run

All four processes exited cleanly. fcstor008 was unavailable, so fcstor011 took the second server slot. fcstor011 led groups 0 and 2. The cluster formed at 17:42:16 UTC and m0 started at 17:43:16. Each window lasted seven seconds plus drain. The client completed 341,704 calls. Labels below use the last three digits of each fcstor name and the thread count after the call. The read was a 64 KiB direct read.

The kind comes from the received envelope before publishing to the ring in `harvest_recv_wcs`. Other includes stale, invalid and failed completions. The two zero columns across every row are **other completions = 0** and **failed writes = 0**. Writes count successful eight-byte eventfd writes, including the owner’s own writes in `efd_arm`. Columns A, B and C are disjoint. A is the owner already running when it signals itself. B is a producer observing a disarmed reader or a consumed ring. C is another producer signal on an already marked arm. The numerator is A + B + C. N is its percentage of all writes.

Empty counts a signalled recheck with no frame consumed and no message available, including `message_pause` with POLLIN and an empty ring. Progress counts signalled `efs_rdma_message_ready` returns with no message after consuming frames, e.g. credit only. Add these for rechecks with nothing deliverable. They overlap the write population and are never added to the numerator. An external poll is inferred from an armed, marked return. There is no measurement of the exact instant a thread slept or which FD returned from an external poll. Races at arm boundaries can move counts between classes.

| fcstor | Window | Data | Credit | Writes | A | B | C | N % | Empty | Progress |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 007 | stat1 | 232521 | 232521 | 309824 | 77482 | 0 | 0 | 25.0084 | 78309 | 154253 |
| 007 | stat16 | 611948 | 611945 | 764084 | 307685 | 7 | 15 | 40.2714 | 226633 | 348156 |
| 007 | open1 | 112539 | 112541 | 153294 | 31832 | 0 | 2 | 20.7666 | 47175 | 66761 |
| 007 | open16 | 520236 | 520236 | 637133 | 225607 | 9 | 28 | 35.4155 | 185623 | 289917 |
| 007 | read1 | 314845 | 314845 | 386523 | 133312 | 1 | 2 | 34.4908 | 111384 | 181334 |
| 007 | read16 | 601264 | 601264 | 741454 | 296992 | 19 | 38 | 40.0630 | 220671 | 333710 |
| 007 | rename1 | 139499 | 139499 | 183379 | 48023 | 0 | 6 | 26.1911 | 50888 | 83036 |
| 007 | rename16 | 109188 | 109188 | 143467 | 39078 | 0 | 4 | 27.2411 | 36440 | 67192 |
| 011 | stat1 | 503262 | 503263 | 544596 | 3635 | 5 | 10 | 0.6702 | 154797 | 194761 |
| 011 | stat16 | 1378391 | 1378376 | 1589454 | 427302 | 371 | 2698 | 27.0767 | 398946 | 630862 |
| 011 | open1 | 249089 | 249099 | 310365 | 37474 | 34 | 177 | 12.1422 | 79595 | 115570 |
| 011 | open16 | 1244526 | 1244534 | 1532217 | 371221 | 410 | 2740 | 24.4333 | 348221 | 629522 |
| 011 | read1 | 712056 | 712044 | 810989 | 189851 | 187 | 1548 | 23.6237 | 188371 | 337679 |
| 011 | read16 | 1373250 | 1373244 | 1596134 | 444612 | 379 | 2666 | 28.0463 | 382527 | 655602 |
| 011 | rename1 | 298847 | 298850 | 351617 | 45503 | 30 | 64 | 12.9678 | 99034 | 132701 |
| 011 | rename16 | 237179 | 237180 | 273879 | 35330 | 16 | 58 | 12.9269 | 79252 | 102721 |
| 009 | stat1 | 232262 | 232262 | 310115 | 77357 | 1 | 0 | 24.9449 | 78685 | 154257 |
| 009 | stat16 | 612781 | 612782 | 762487 | 310314 | 11 | 20 | 40.7017 | 221901 | 350364 |
| 009 | open1 | 111844 | 111843 | 150602 | 32844 | 0 | 0 | 21.8085 | 44744 | 66789 |
| 009 | open16 | 518610 | 518608 | 627068 | 222276 | 7 | 21 | 35.4513 | 178310 | 287199 |
| 009 | read1 | 350429 | 350429 | 393827 | 125927 | 0 | 2 | 31.9757 | 126688 | 173324 |
| 009 | read16 | 612039 | 612039 | 726037 | 296659 | 2 | 27 | 40.8640 | 208631 | 331741 |
| 009 | rename1 | 140107 | 140107 | 182652 | 48112 | 0 | 1 | 26.3413 | 50518 | 82930 |
| 009 | rename16 | 112449 | 112449 | 147574 | 39600 | 0 | 3 | 26.8360 | 40451 | 67342 |
| 004 | stat1 | 38498 | 38497 | 76988 | 0 | 0 | 0 | 0.0000 | 4 | 38490 |
| 004 | stat16 | 153675 | 153690 | 307360 | 2 | 0 | 0 | 0.0007 | 8 | 153683 |
| 004 | open1 | 24779 | 24767 | 49540 | 0 | 0 | 0 | 0.0000 | 5 | 24759 |
| 004 | open16 | 206351 | 206347 | 412658 | 83 | 0 | 0 | 0.0201 | 3 | 206307 |
| 004 | read1 | 46927 | 46938 | 93843 | 17 | 0 | 1 | 0.0192 | 244 | 46794 |
| 004 | read16 | 174049 | 174049 | 347782 | 91 | 1 | 0 | 0.0265 | 228 | 173613 |
| 004 | rename1 | 19272 | 19270 | 38535 | 0 | 0 | 0 | 0.0000 | 3 | 19263 |
| 004 | rename16 | 15561 | 15560 | 31114 | 0 | 0 | 0 | 0.0000 | 7 | 15553 |

## Step 1d · threshold

Apply the requested product within each process and window of the counting run. CPU % is 100 × visible `recv_poller` stacks containing `eventfd_write`, `__write`, `sys_write` or `vfs_write` / all CPU samples. Product % is CPU % × N / 100. The last two columns instead weight the same counters by the earlier [Step 0](step0.md) stack percentage. These are a sensitivity check only. The 011 row there uses the 008 slot. Leadership, load and sample coverage differ across runs.

| fcstor | Window | Wake / samples | CPU % | Product % | Step 0 CPU % | Cross-run product % |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 007 | stat1 | 499 / 2874 | 17.363 | 4.3421 | 13.887 | 3.4729 |
| 007 | stat16 | 900 / 6383 | 14.100 | **5.6782** | 3.355 | 1.3513 |
| 007 | open1 | 288 / 1878 | 15.335 | 3.1847 | 11.513 | 2.3910 |
| 007 | open16 | 862 / 6776 | 12.721 | 4.5053 | 5.926 | 2.0986 |
| 007 | read1 | 559 / 3399 | 16.446 | **5.6724** | 11.256 | 3.8823 |
| 007 | read16 | 939 / 6397 | 14.679 | **5.8808** | 1.553 | 0.6220 |
| 007 | rename1 | 367 / 2877 | 12.756 | 3.3410 | 7.893 | 2.0673 |
| 007 | rename16 | 276 / 3731 | 7.397 | 2.0152 | 6.017 | 1.6390 |
| 011 | stat1 | 483 / 9281 | 5.204 | 0.0349 | 13.704 | 0.0918 |
| 011 | stat16 | 1080 / 89532 | 1.206 | 0.3266 | 9.212 | 2.4943 |
| 011 | open1 | 298 / 4784 | 6.229 | 0.7563 | 9.320 | 1.1316 |
| 011 | open16 | 1030 / 27020 | 3.812 | 0.9314 | 7.411 | 1.8107 |
| 011 | read1 | 582 / 9889 | 5.885 | 1.3903 | 8.796 | 2.0780 |
| 011 | read16 | 1107 / 93080 | 1.189 | 0.3336 | 9.194 | 2.5786 |
| 011 | rename1 | 316 / 6414 | 4.927 | 0.6389 | 8.034 | 1.0418 |
| 011 | rename16 | 249 / 5838 | 4.265 | 0.5514 | 5.853 | 0.7567 |
| 009 | stat1 | 490 / 2929 | 16.729 | 4.1731 | 9.503 | 2.3706 |
| 009 | stat16 | 757 / 6460 | 11.718 | 4.7695 | 2.984 | 1.2146 |
| 009 | open1 | 251 / 1867 | 13.444 | 2.9319 | 7.188 | 1.5676 |
| 009 | open16 | 717 / 6831 | 10.496 | 3.7211 | 5.101 | 1.8084 |
| 009 | read1 | 403 / 3763 | 10.710 | 3.4245 | 7.263 | 2.3224 |
| 009 | read16 | 688 / 6368 | 10.804 | 4.4150 | 6.810 | 2.7830 |
| 009 | rename1 | 276 / 2880 | 9.583 | 2.5244 | 5.949 | 1.5671 |
| 009 | rename16 | 218 / 2916 | 7.476 | 2.0063 | 5.877 | 1.5771 |
| 004 | stat1 | 75 / 1908 | 3.931 | 0.0000 | 3.557 | 0.0000 |
| 004 | stat16 | 281 / 6976 | 4.028 | 0.0000 | 5.323 | 0.0000 |
| 004 | open1 | 52 / 1223 | 4.252 | 0.0000 | 4.139 | 0.0000 |
| 004 | open16 | 458 / 5657 | 8.096 | 0.0016 | 12.416 | 0.0025 |
| 004 | read1 | 70 / 2835 | 2.469 | 0.0005 | 3.144 | 0.0006 |
| 004 | read16 | 367 / 10830 | 3.389 | 0.0009 | 4.074 | 0.0011 |
| 004 | rename1 | 26 / 866 | 3.002 | 0.0000 | 4.204 | 0.0000 |
| 004 | rename16 | 25 / 725 | 3.448 | 0.0000 | 5.195 | 0.0000 |

The deciding cell is fcstor007 read16. Its 939 / 6,397 sampled stacks multiplied by 297,049 / 741,454 writes yield **5.88%**. The same member crosses 5% for stat16 and read1. The cross-run product peaks at 3.88%. The result depends on which process hosted the work. Most of the “nobody waiting” writes are owner self-signals outside the poller. The requested product uses the Step 0 definition of the stack share. It implicitly prices owner and producer writes alike. In the peak cell only 57 of 297,049 candidates were producer writes, so the stack sample and candidate populations differ substantially. A poller-only change would miss most candidates. This estimate cannot establish an actual speedup or justify simply deleting the self-signal.

### Smallest change for fable to review

Keep K588’s publication fence, release/acquire edges, the error wake, credit processing and TCP retirement. The observable opportunity is in `src/common/rdma.c` at `efd_arm`. Today the owner sees work, writes to itself, then enters a poll that depends on the write. Giving the caller a “ready now” outcome would let it recheck progress directly. Start with the private waiting path in `message_pause`. For a caller that only receives an FD and can block in an external poll, preserve the existing readable-FD contract until it can consume the same outcome. Measure coverage of those callers before enlarging scope.

1. **Ring ready.** After arming and the ordered recheck, disarm and make progress immediately, without writing or entering a blocking poll. Keep checking for a complete message, credits, deadlines and socket retirement.
2. **Reader blocked after arming.** If the ordered recheck sees an empty ring, keep the existing wait. The producer in `pend_push` must still signal the empty-to-ready transition when armed. No change to errors or broken connections.
3. **Completion during arming.** Keep the two-sided ordering. Either the recheck observes publication and takes the immediate path or the producer observes the arm and writes. If both happen, tolerate and drain a stale notification only after the ring is empty. Never clear the only signal before a blocking poll.

First add a deterministic test beside `tests/test_k588_pend_wakeup.py`. Force the three interleavings with barriers and a counted eventfd. With one prequeued frame require immediate progress, zero owner writes and zero blocking polls. Today the owner-write assertion fails. With empty-then-published require a real producer wake and bounded completion. Insert publication on each side of the arm fence, then a credit followed by data, and verify exact delivery and no stale readable FD or stranded waiter. Retain the socket-death and deadline checks. This is a proposed red test. No implementation or red run in this package.

## Repeat and limits

Use fresh tracker performance grants and private names, through orcd in screen as the login user. Reserve build or inspect separately. Use [the Step 0 run commands](step0.md#how-to-repeat-the-stock-measurements) with only the following substitutions. Use the tree already sent via `send-src.sh`. In a fresh build directory run

```sh
git -C "$HOME/orcd/scratch/efs/efs-src.git" archive src/1f9ac02c9363-tree Makefile include src tests scripts deps | tar -x
export EFS_GIT_ID=1f9ac02c9363 EFS_GIT_DESCRIBE=astra105-count-1f9ac02c9363 EFS_GIT_BRANCH=astra/105
export EFS_FUSE_PREFIX="$HOME/efs/libfuse/3.18.3"
make -j8 EXTRA_DEFS=-DEFS_RDMA_WAKE_COUNT=1 efsd efs-mgmt efs-fuse tests/test_rdma_xprt tests/test_rdma_segmented
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
```

Run the test commands above once. For the timed run set the seed to `172.16.223.61:24371` and the two joiners to `172.16.223.65:24372` and `172.16.223.63:24373`. Use fcstor004 m0 against the seed and only the eight-window driver and 16 fixtures in Step 0. Check ports, formation and the 60 s wait. Use `perf record -k 1 -e cpu-clock -c 1000000 -g -p "$PID" -o "$R/cpu.data"` per process, plus `perf record -k 1 -e context-switches -c 1 --switch-events -g -p "$FUSE_PID" -o "$R/cs.data"` on m0. Recorders stopped by SIGINT and flushed. The mount's context-switch recording reports three out-of-order events. No scheduler time was used for this rule. Decode CPU with the Step 1a command and edge convention.

Capture stderr from normal shutdown. Use the following with `LOG` pointing to `daemon.log` or `fuse0.log` and `C` the shared run directory. The fields after the key are data, credit, other, writes, A, B, C, empty, progress and failed. Ten-millisecond bins are assigned by midpoint, allowing up to 5 ms edge error plus inter-host clock skew. No overflow bin occurred. The full-span counter windows include the server edge intervals trimmed from CPU profiles. The relaxed atomic increments, clock reads and diagnostic marks can affect timing. No product comparison, sender changes or end-to-end gain measurement was made.

```sh
python3 - "$C/spans" "$LOG" <<'PY'
import sys,re
from pathlib import Path
b={}
for l in open(sys.argv[2],errors='replace'):
    if 'K279 ' in l:
        a=list(map(int,l.split('K279 ')[1].split()))
        if len(a)==11:b[a[0]]=a[1:]
print("bins",len(b),"overflow",-1 in b)
for line in open(sys.argv[1]):
    k,a,z=line.split()
    v=[0]*10
    for t,row in b.items():
        if float(a)*100<=t+.5<float(z)*100:v=[x+y for x,y in zip(v,row)]
    print("WAKE",k,*v)
PY
```
