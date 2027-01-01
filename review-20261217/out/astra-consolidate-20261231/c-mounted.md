**TCP and RDMA each matched 322 passes and one skip. The full-store, fourth-placement, refusal, stale-fragment and long unmount observations all reproduced. The unmount command itself refused an open file.**

## C1 · Changes and retained regression programs

| Note | Package | Earlier result | Joined source | Same? |
|---|---|---|---|---|
| K279 | astra/105 | Speed edit dropped | Wake, TCP loss and deadline unit PASS | Functional only |
| K588 | astra/105 | Shared precondition | Pend wake sleeps and is woken, PASS | Yes |
| K608 | grok/106 | Reverted rename shortcut | Parent inodes and second lookup PASS | No speed claim |
| K604 | grok/108 | 15 to 62 workers | 62/62 | Yes |
| K665 | grok/108 | Retained with no overall gain | Bucket and exhaustion checks PASS | Functional only |
| K667 | grok/108 | 48 waits to 1 of 64 | 1 from start, 3 midstream. 400 random reads used 400 fetches | Yes |
| K435 | astra/109, grok/114 | Seal remained, then 2 finished collected and 1 live kept | Immediate check 1 to 1. Ticket test first saw short reply. Protocol 33 run 3 to 1 within its 10 s window, old replay 4/4/4, both controls kept | Yes on later test |
| K466 | astra/109 | Log RELEASE failures | 8 ordered diagnostics, success silent. Paired run also logged surrender errors | Yes |
| K478 | astra/107 | Three incorrect errors corrected | BUSY to EIO on xattr and time flush PASS | Yes |
| K510 | astra/109 | No separate STATUS row | Joined truncate caller and budget checks PASS | No baseline |
| K517 | astra/107 | 44 callback errors and 104 range errors to zero | Both PASS, 0 wrong in 1–4200 | Yes |
| K530 | astra/109 | Reject invalid modes | All advertised options and three refusal controls PASS | Yes |
| K534 | astra/109 | Paused telemetry abort to PASS | Concurrent producers, overflow, flush and blocked stop PASS | Yes, one run |
| K676 | astra/109 | Oversized allocations succeeded, then EFBIG | Unit PASS. Mounted fallocate and posix_fallocate both errno 27 with unchanged size | Yes |
| K213 | astra/111 | Whole driver stops treating latency as failure | Driver unit PASS | Yes |
| K408 | astra/111 | Five waits stable across clock steps | Four units PASS. Forward and backward 1000, 1000, 250, 17 ms | Yes |
| K467 | astra/111,113 | Partial mode change to atomic setattr | One call, EIO and EPERM leave mode, uid and gid intact | Yes |
| K429 | astra/113,116 | 1000 failed sweeps to a park | Quota park, continuing progress and ticket wake PASS | Yes |
| K464 | astra/113,116 | One mark ignored, then counted | fsync 0, marks 1, total 1 | Yes |
| K340 | grok/114 | Fresh first write avoids per-root scan | 0 access calls at 4 and 14, replays covered | Yes |
| K355 | grok/114 | Cached root cuts opens | Cached, cold and displaced root unit PASS | Functional only |
| K391 | grok/114 | Restart avoids scan | Repeated displaced fragment on root 13, 1 access | Yes |
| K505 | grok/114 | Avoid failed opens on displaced read | Read-root unit PASS | Functional only |
| K483 | astra/116 | Count live callback during exit | Read and fsync counted, idle silent | Yes |
| K634 | astra/116 | Warm lookup 18/333 reads to 8/8 | 7/7 reads at 1/64 lanes. Imports held. 1000 two-mount rounds PASS | Same improvement |
| K638 | astra/116 | 6 reads to 5, race loser EEXIST | Both calls 5. Mounted mkdir won, create EEXIST | Same invariant |
| K439 | astra/109,116 | EIO to handoff | Held PUT, 0 premature REPORTs, successful retry, dead count 0 | Yes |
| K564 | astra/117 | 12 stale sizes to 0 | All 20 checks PASS, 64 ftruncate, 1123 competing stats, peer size 524288 | Yes |
| K570 | astra/117 | Existence 2000 visits to 1 | One entry, four ordered paths unchanged. Eight writers synced 256 MiB and peer matched | Yes |
| K551 | astra-k-review | STATUS gives no test result for this branch | K398 fsync fence and close errno checks PASS | No stated comparison |
| K674 | grok/118 | Hard link removal −3 to 0 | Both keep_last modes PASS, peer read renamed alias | Yes |
| K592 | grok/119 | Length diagnostic and intact bytes | 69732 vs 69632 logged once, data PASS | Yes |
| K677 | grok/119 | Read error wrongly counted as missing | EIO logged, read_errors 1, put_lost_finds 0, plain miss 1 | Yes |

## C2 · Open findings, stopped changes and controls

| Note | Package | Earlier result | Joined source | Still there? |
|---|---|---|---|---|
| K637 | grok/106 | Totals OK, 44 incorrect times | 0 incorrect totals, 44 incorrect times | Yes |
| K380 | astra/109, grok/114 | Replay removed everything, rebuild retained 130 fragments | Replay 0, rebuild 130 and 9052160 B. Live data matched | Yes |
| K479 | astra/111 | fsync success with one good fragment | Original target failed to link. Linked unit returned success without detection, −1 when detected | Yes |
| K659 | astra/113 | Head stall not shown | 4097 writes, fsync success in 0.279 s | Not shown |
| K356 | grok/114 | Reverted reclaim thread experiment | Recovered test PASS at 1, FAIL at 4 and 14. Four deleters and one thread per file, 0 remaining | Yes |
| K504 | grok/114 | Only drive zero failure rejects admission | First drive −1, second 0. Control all failed −1 | Yes |
| K486 | grok/114 | One miss failed to trigger other repairs | First short reply. Protocol 33 returned 1, both copies still missing after 10 s. Three files read correctly | Yes |
| K271 | astra/116 | Delay changes rolled back | Recovered instrumented test PASS, ordinary 0 blocks, pressure 5 dispatches averaging 4.70 ms | Reverted path observed |
| K481 | astra/116 | 4 fsync EIO at 30 s, close ENOSPC | Unit A −13, C two calls. 0 available, 14386 quota refusals. Four fsync EIO at 30 s, four close ENOSPC in 2.6–54 ms | Yes |
| K683 | astra/116 | Refusal used 60 s | 59 probes, 60000 ms. Silent peer kept deadline, queued proof succeeded | Yes |
| K413 | astra/117 | Three attempts, sixth member unused, false full mark | 3 admits, QUOTA, last 5/2/3. Silence and explicit full both marked | Yes |
| K553 | astra/117 | Directory reduction captured 48 bytes, INVAL | Old fixture stops earlier at line 574 checking image size. D3 checks the current format | Different |
| K592 | astra-k-followups | STATUS for astra-k-review contains no such comparison | Store GC expected FRAG_FORMAT at 69633, aborted after log | Conflicting expectation |
| K568 | grok/118 | 1/54 remained | 72 before, 72 while stopped, 36 at 1.6 s, 1 at 1.8 and 120.05 s. Both reads PASS | Yes |
| K581 | grok/118 | Client present at 12 minutes | Stop rc 1, in use by Python. Still serving at 724.15 s. Stopped cleanly after recovery and close | Yes, fixture cause |
| K670 | grok/118 | Exit 1 without BENCH_FAIL | Same missing line, target failed | Yes |
| K493 | grok/119 | PUT and COMMIT succeeded on replacement | Both returned 0, bytes on replacement only | Yes |

## C3 · POSIX

| Transport | Passed | Skipped | Not passed |
|---|---:|---|---|
| TCP | 322 | 1, mmap_write_read, errno 19 | None |
| RDMA | 322 | 1, mmap_write_read, errno 19 | None |

Each total is 218 core, 5 extras, 72 two-client and 27 persistence verifications. Both 27-case preparations passed. A fresh process verified each set. Only the verification counts. The supplied astra/117 STATUS does not give the literal closing command. The suite entry points from the qualification driver were used on the requested split hosts.

## C4 · Owed by name

| Command | Result |
|---|---|
| `python3 tests/test_d173_start_order.py` | FAIL, expected 86 for .efs-durable-epoch, got 1. Known baseline |
| `python3 tests/test_d173_shutdown_barrier.py` | PASS |
| `python3 tests/test_d173_refusals.py` | PASS |
| `python3 tests/test_d173_cycle.py --base 26440` | PASS |
| `python3 tests/test_d173_spread_dir.py` | PASS |
| `python3 tests/test_d173_spread_dir.py --full` | PASS |
| `python3 tests/test_d173_direct.py bench` | PASS |
| `python3 tests/test_d173_direct.py mgmt` | PASS |
| `python3 tests/test_d173_direct.py close` | PASS |
| `python3 tests/test_d173_interrupt.py kill --base 26410` | PASS |
| `python3 tests/test_d173_interrupt.py transfer --base 26420` | PASS |
| `python3 tests/test_d173_interrupt.py image --base 26430` | PASS |
| `python3 tests/test_k675_fence_wake.py` | Command exited 1, missing flock-client in second build. Fenced poll −27, read EIO at 2 ms. Both unfinished cut_off guards PASS separately |
| `python3 tests/test_k675_poll.py` | PASS, parked refusals, unreadable row and success controls |

The cycle default and interrupt bases 24640, 24610, 24620 and 24630 were mapped into 26400–26499. Both K675 cut guards saw zero stale reads starting after the replacement write returned. The named invocation is recorded separately from that completion.

## Commands and scope

The two main clusters each used three ordinary protocol 33, store 19 members on fcstor012 and the client on fcstor003. Both had active mlx5_2. The RDMA session logged three segmented-v1 connections. The first TCP formation timed out waiting for member 2 before launching 3. Both processes exited. The successful fresh tcp3 formation launched 2 and 3 together. No prior store was opened.

The ordinary build at `5c21e478512e` has the same src and include trees as the C head. The extra changes in `d8751349e343` repaired two test declarations and one link rule. Double-quoted protocol 28 declarations had escaped the inventory matching single quotes. The two original short replies and the incomplete K479 link are recorded above. After the fixture edits, the inventory saw 41 declarations and the recipe passed at 1730/1750 seconds. The earlier K435 program checked immediately after reformation. The later test waits up to ten seconds.

Of 45 initial focused commands, 37 passed. Eight missed their assertion or build (K481, K479, K504, K683, K413, K553, K592 GC and K493). Unit results refer to the package programs running alongside the mount. Where a STATUS supplied only a measurement, these are functional comparisons. No A/B speed ratios inferred. The later K380 test requires six local processes in a private loopback fixture. It and the other self-contained fault programs ran serially on fcstor003, separate from the three-member reference mounts. They created their own stores. C4 ran while the K581 process was waiting.

On each host, under a private screen, use the A build environment. The exact shell and Python jobs remain at the locations in [paths](paths.md). The screen scripts set `out=$top/$name`, `store=/data1/13/astra-cons-20261231/$name`, `TMPDIR=$store/$step` and a per-job directory. `run_case key command...` records the command's exit status and logs output to key.log.

```sh
export EFS_EVIDENCE_PORTS=26400-26499 EFS_TEST_NORMAL_UNMOUNT=1 EFS_RDMA_DEV=mlx5_2
# tcp3 used tcp, ip=10.1.223.66 base=26400. rdma used rdma, ip=172.16.223.66 base=26450.
export EFS_TRANSPORT=$transport
seed="$ip:$((base+1))"
# fcstor012, nodes.py. Start member 1, then 2 and 3 without waiting on 2.
./efsd --init-cluster "$seed" "$store/n1"
./efsd "$seed" "$store/n1" --quota 16G --writers 2 --discovery-port 0
./efsd --join "$seed" --listen "$ip:$((base+i))" "$store/n$i" --quota 16G --writers 2 --discovery-port 0
./efs-mgmt raft-status "$ip:$((base+i))"   # groups 0,2 voters=0x7 on each
# fcstor003, mount_one and detach_one for each main and peer process
m=/tmp/efs/mounts/astra-cons/$EFS_TRANSPORT
peer=$m-peer
./efs-fuse "$seed" "$dst" -f -ofsname=none,subtype=efs-fuse
fusermount3 -u "$dst"
# In tcp3/notes.sh
mountpoint -q "$m" || exit 3
ulimit -c 0
run_case u1-0 python3 tests/test_k279_message_pause.py
run_case k588 python3 tests/test_k588_pend_wakeup.py
run_case u2-2 python3 tests/test_k608_rename_parents.py
run_case u2-3 ./tests/test_k637_unlink_rollup totals
run_case u3-0 python3 tests/test_k604_fetch_spread.py
run_case u3-1 python3 tests/test_k665_bucket_keep.py
run_case u3-2 python3 tests/test_k667_interrupted_reader.py
run_case u4-4 python3 tests/test_k466_release_log.py
run_case u4-5 python3 tests/test_k478_errno.py
run_case u4-9 python3 tests/test_k510_truncate_caller.py
run_case u4-10 python3 tests/test_k517_reply_errno.py
run_case u4-11 python3 tests/test_k517_reply_range.py
run_case u4-13 python3 tests/test_k530_driver_options.py
run_case u4-18 ./tests/test_telemetry
run_case u4-14 python3 tests/test_k676_fallocate_size.py
run_case k481 python3 tests/test_k481_flush_quota.py
run_case u5-2 python3 tests/test_k213_whole.py
run_case u5-3 python3 tests/test_k408_evict.py
run_case u5-4 python3 tests/test_k408_metrics.py
run_case u5-5 python3 tests/test_k408_ticket.py
run_case u5-6 python3 tests/test_k408_wb.py
run_case u5-0 python3 tests/k467_setattr.py
run_case u5-1 make red-k479
run_case u6-3 python3 tests/test_k176_flush_park.py
run_case u6-0 make red-k464
run_case u7-0 ./tests/test_k340_first_write
run_case u7-1 ./tests/test_k355_delete_root
run_case u7-2 ./tests/test_k391_restart_upload
run_case u7-4 bash -c 'make tests/test_k504_first_drive && ./tests/test_k504_first_drive'
run_case u7-5 ./tests/test_k505_read_root
run_case u8-0 python3 tests/k483_exit.py
run_case u8-1 python3 tests/k634_lookup.py
run_case u8-2 python3 tests/k638_names.py
run_case u8-3 python3 tests/k683_commit_wait.py
run_case k439 python3 tests/live/k439_discard_wait.py
run_case u9-2 python3 tests/test_k147_placement_cap.py
run_case u9-7 ./tests/test_mtime_barrier --directory-reduce
run_case u9-5 python3 tests/test_late_getattr.py
run_case u9-4 python3 tests/test_k570_pressure.py
run_case u10-0 python3 tests/test_k398_fsync_fence.py
run_case u10-1 ./tests/test_store_gc
run_case u11-0 ./tests/test_hardlink_alias
run_case u12-1 ./tests/test_k592_fragment_longer
run_case u12-2 ./tests/test_k677_fragment_read_error
run_case u12-0 bash -c 'gcc -O2 -g -std=c99 -Wall -Wextra -D_GNU_SOURCE -Iinclude -Isrc/common -Ideps/blake3 -ffunction-sections -fdata-sections -Wl,--gc-sections -o tests/test_k493_lost_mount tests/test_k493_lost_mount.c src/bench/writer.o libefs.a -lpthread -lm -ldl -libverbs && ./tests/test_k493_lost_mount'
# tcp3/named.sh. Self-contained mount fixtures below the designated mount parent.
export EFS_MOUNT_ROOT=/tmp/efs/mounts/astra-cons EFS_EVIDENCE_PORTS=26400-26499 K106_KEEP=1
ulimit -c 0
run_case builds make -j3 tests/faults/efsd tests/faults/flock-client tests/faults/fullwait-client
run_case one435 python3 tests/live/k435_ended_sessions.py
run_case both435 python3 tests/test_k435_ended_sessions.py
run_case journal380 python3 tests/live/k380_reclaim_rebuild.py
run_case copy486 python3 tests/test_k486_other_copies.py
run_case head659 python3 tests/k659_head.py
run_case closed670 make test-k670-manual
run_case full481 python3 tests/test_k106_halt_fsync_live.py full_store
# Fresh archive d8751349e343, fixtures.sh
export EFS_MOUNT_ROOT=/tmp/efs/mounts/astra-cons
ulimit -c 0
run_case mkc make -j3 all tests/faults/efsd
run_case new435 python3 tests/test_k435_ended_sessions.py
run_case new486 python3 tests/test_k486_other_copies.py
run_case new479 make red-k479
# Extract to the private prior TMPDIR only. Include cluster_nodes.c and meta_nodes.c
# after store.c in the old K356 unit as in K355.
git show dc213436b2:tests/test_k356_reclaim_threads.c
git show 8b13fdf9c6eb:tests/k271_timing.py
run_case old356 bash -c 'gcc -O2 -g -std=c99 -D_GNU_SOURCE -Iinclude -Isrc/common -Ideps/blake3 -Itests -ffunction-sections -fdata-sections -Wl,--gc-sections -o "$TMPDIR/old356" "$TMPDIR/test_k356_reclaim_threads.c" src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o libefs.a -lpthread -lm -ldl -libverbs && "$TMPDIR/old356"'
run_case old271 env PYTHONPATH=tests python3 "$TMPDIR/k271_timing.py"
# In tcp3/posix.sh and rdma/posix.sh
mountpoint -q "$m" || exit 3
main=$(cat "$out/primary.pid")
run_case core python3 tests/posix/posix_suite.py "$m" --suite core --results "$out/core.tsv" --jobs 3 --timeout-s 150 --keep
run_case extras python3 tests/posix/posix_extras.py "$m" --results "$out/extras.tsv" --jobs 3 --timeout-s 150 --keep
mount_one "$peer" peerpos || exit 1
run_case two python3 tests/posix/posix_2client.py --local "$m" "$peer" --results "$out/two.tsv" --keep
detach_one "$peer" "$client" || exit 2
run_case prepare python3 tests/posix/posix_persist.py "$m" --tag "$EFS_TRANSPORT" --phase prepare --results "$out/prepare.tsv" --timeout-s 150 --keep
detach_one "$m" "$main" || exit 2
mount_one "$m" fresh || exit 1
run_case verify python3 tests/posix/posix_persist.py "$m" --tag "$EFS_TRANSPORT" --phase verify --results "$out/verify.tsv" --timeout-s 150 --keep
detach_one "$m" "$client" || exit 2
# C4 commands above run as listed in owed.sh. Full path retained in paths.md.
make -j3 tests/faults/flock-client
# In cutoff.sh, only the two unfinished subcases, with the original Python module
# and fresh Cluster, EFS_DCACHE_TRACE=1 and EFS_FAULT_DELEG_POLL_TRACE=1
# import test_k675_fence_wake as a
# import os,tempfile
# from pathlib import Path
# work=Path(tempfile.mkdtemp(prefix='efs-k675-cut-',dir=os.environ['TMPDIR']))
# stores=Path(tempfile.mkdtemp(prefix='efs-k675-cut-n-',dir=os.environ['EFS_STORE_ROOT']))
# env=dict(os.environ,EFS_DCACHE_TRACE='1',EFS_FAULT_DELEG_POLL_TRACE='1')
# c=a.Cluster(work,'c',[1,2,3],env)
# try:
#     for i in (1,2,3):
#         c.start(i,join=1 if i>1 else None,store=str(stores/f'n{i}'))
#     for i in (1,2,3):c.wait_log(i,r'raft-host: formed: 3 members')
#     bad=[x for x in (a.cut_off(c,env,work,'cut','EFS_FAULT_CLIENT_CUT_FILE'),a.cut_off(c,env,work,'poll','EFS_FAULT_CLIENT_POLL_CUT_FILE')) if x]
#     assert not bad,bad
#     print("cut and poll guards PASS")
# finally:c.stop_all()
```

TCP's additional mounted probes were `python3 -u -` in probes.sh. They tested the first byte beyond (2³²−1) × 131072, alternating 128 and 512 KiB truncates with a stat sampler, 8 × 32 one-MiB writes with fsync and bytewise peer reads, simultaneous exclusive create and mkdir, alternating create and peer inode comparisons and a renamed alias. K479 was also linked by hand against progress.c and degraded_reason.c before the Makefile repair.

The two cross-host adaptations used the actual file workloads in tests/live/gc_reclamation.py and tests/live/k581_unmount_wait.py. Member actions were confined to children of nodes.py. In gc.sh the client kept the descriptor open, wrote nine 1 MiB blocks, synced, overwrote with 2304 distinct 4 KiB blocks with member 3 down and compared before and after restart. In umount.sh a new `-d` client with DCACHE, PUT ticket and verbose OPID traces received 262144 bytes without fsync. The member stop notification crossed the shared filesystem after both REPORTs. `scripts/client.sh stop "$m"` refused the open descriptor. SIGUSR1 at 90 s captured the client's own stack. Both members returned before descriptor close and the second normal stop. All three members on each transport were then sent TERM and waited for individually.
