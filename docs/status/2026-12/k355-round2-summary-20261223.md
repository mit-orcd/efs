# K355 round 2, fixed method: results of 2026-12-23 (NOTHING deleted)

Commit 01879b30a (build 01879b30a-build-01879b30a-k355, base deleters = 4) and private build 01879b30a-plus-deleter-per-store-build-01879b30a-k355-d1 (one deleter per store, cap 16). RDMA mlx5_0, segmented-v1, 12 writers, nosuid, members fcstor007/008/012 (10.1.223.61/.62/.66), mount fcstor005.
Drain definition used: pending bytes 0 and journal 0, then df inodes and bytes flat for 10 s (flat_wait in k355_drive4.py/k355_drive6.py). It is not a per-file count.

## Item 1: journal empty vs files

- Fixed runs: pending bytes reach 0 about 0.5 s after the last unlink is credited; the journal reads 0 0.5 to 1.6 s later. df is at base then.
- After journal-empty only a step of 128-129 inodes and about 1.2 MiB per member appears, 0.7 to 29 s later, then stays flat. The 18 to 47 s gap in the earlier batch was this step, not the bulk of the files.
- Source (src/server/reclaim.c): retire_some() drops a journal segment only when every record in it has checkpointed=1 and deleted=1; deleted is set only when the unlink returned EFS_OK; server_gc_sync_roots() runs before the drop. Nothing is held in memory once the journal reads 0.
- Test: run r2fix-kill9-s4-d4-042436. Member .62 was SIGKILLed at journal-empty and restarted with its original argv 8 s later. Its counters restarted at 0 and its residual (128 inodes, 0.6 MiB) did not change. Freed on .62: 792,801 (peers 792,803 and 792,804).
- Not settled: the 128-inode step. Store01 after drain: 52 files, 15 dirs; base (dircount runs) 44 files, 14 dirs; stores 02 to 04 at base (4 files, 6 dirs). That accounts for 9 inodes, not 128. Settling it needs a file-list diff before and after the drain.
- Verdict: no fragment leak shown. The 128-inode step is unexplained; treat as open, not as proof.

## Item 2: unlink() curve (client trace, 4 stores, base deleters, 1 MiB files, 12 writers)

Median per-call time, all calls from calls.csv:

| directory files | unlinked | median ms | p95 ms | per-third medians ms |
|---|---|---|---|---|
| 100 | 100 | 25.1 | 25.4 | 25.1 / 25.1 / 25.1 |
| 5,000 | 100 | 30.8 | 31.2 | 30.7 / 30.8 / 31.0 |
| 20,000 | 100 | 61.7 | 62.2 | 61.6 / 61.7 / 61.7 |
| 98,304 | 100 | 59.0 | 69.8 | 58.2 / 58.9 / 59.4 |
| 5,000 | 5,000 (all) | 31.2 | 36.6 | 31.7 / 30.6 / 30.7 |
| 20,000 | 20,000 (all) | 41.4 | 70.6 | 51.1 / 40.2 / 36.6 |

Member CPU (efsd, seed .61) during calls: 5,000 all, 7.9 s over 14.0 s; 20,000 all, 53.7 s over 75.0 s (about 2.7 ms per call); 100-call arms 0.0 to 0.4 s.

Reading: (a) is not flat: per call rises from 25 ms at 100 entries to 62 ms at 20,000 and stays near 59 ms at 98,304 (within the run, flat). (b) does not climb: at 20,000 it falls over the run (51 to 37 ms) as the directory empties. So the cost follows the directory size at call time, and no delete-backlog climb is shown at 5,000 or 20,000. Round 1's 82 ms per call at 98,304 all-unlinked was averaged over the run and was not split by time; a 98,304 all-unlinked run would settle it and is not done.

Correction: the earlier "0.06 ms per call at 100 files" (strace run r2fix-st4-s4-d4-020321) is withdrawn. It was a total wall time divided by files and does not match the per-call trace (25 ms). Do not use it.

## Item 3: deleter count, all rounds (drain end after calls, s; members .61/.62/.66)

- 4 stores, base (4 deleters): r1 021437 20.0 to 20.5; r2 032217 19.9 (.61), 46.0 (.62), 46.0 (.66); r3 034252 46.9 to 47.3. Range 20 to 47.
- 4 stores, per-store build (4 deleters, same count as base): r1 022218 44.3 to 46.6; r2 032654 47.1 to 47.5; r3 034733 19.9 (.61), 46.9 to 47.4. Range 20 to 47.
- 14 stores, base (4 deleters): r1 023911 42.9 to 43.9; r2 033154 44.2 to 44.4; r3 035211 48.1 to 48.4. Range 43 to 48.
- 14 stores, per-store (14 deleters): r1 024453 44.2 to 46.8; r2 033755 46.5 to 46.8; r3 035720 45.4 to 46.4. Range 44 to 47.

No difference shown. At 4 stores the two arms have the same deleter count, and their spread (20 to 47 s) is wider than any gap. At 14 stores the two arms overlap (43 to 48 s vs 44 to 47 s). Within runs, some members drain in 20 s and others in 46 to 47 s, at 37k vs 16 to 18k frag/s; the cause is not found. The pre-fix 14-store base figure of 21 s was not reproduced in any of the three rounds.

## Item 4: truncate()

- 4 stores: drain 42 s; efsd CPU 48 to 51 s per member; disk busy 17.9 s per store over a 42 s window (corrects the earlier 1.6 s, which is superseded).
- 14 stores: drain 77 to 79 s; efsd CPU 102 to 111 s per member; disk busy 4.8 to 6.4 s per store.
- perf (run r2fix-t1gperf-s4-d4-041628; perf record -F 499 -g -p <efsd> for 15 s, starting when the journal first reads above 0, on seed .61; perf worked, perf_event_paranoid = -1): no single hot function. Kernel 56.8%, xfs 13.2%, efsd 16.8%, libc 11.3%. Largest self symbols are small: kv_mtab_pos 4.0%, memcmp 2.8%, __d_lookup_rcu 2.6%, memmove 2.1%, link_path_walk 1.9%. Inclusive: efs_raft_recv_batch 13.1%, of which efs_meta_apply_trunc_sweep 9.4% and merge_scan 3.2%. The sweep's cost is kernel path resolution (link_path_walk, lookup_fast, __d_lookup_rcu, inode_permission) plus efs_ino_path_segments.
- The window covers 15 of the 42 s drain; it is one sample, not a series.

## Item 5: holds and inventory

- Holds released 2026-12-23 after the last arm: fcstor005, fcstor007, fcstor008, fcstor012 (tracker confirms none held by this session). No k355 process or screen remains on any of the four hosts.
- Store inventory: results/inventory/INVENTORY_v2.txt. Run names and per-run MiB for each host (fcstor007 59 runs, 466 store dirs, 226,772 MiB; fcstor008 60 runs, 467 dirs, 214,231 MiB; fcstor012 58 runs, 452 dirs, 214,250 MiB; about 640 GiB). Paths are /data1/NN/k355-<RUN>.
- Controlled test store /data1/01..04/k355-r2t-seedtest (12 KB per host) is in the list.
- Failed arm r2fix-u1g-s4-d4-025036 (joiner start) was retried and cleaned up before the next arm.

## Not done

- Overwrite: still owed, with the freed-fragment counter in the member.
- 98,304 all-unlinked per-call trace (would test the 82 ms round 1 figure against the split by time).
- File-list diff for the 128-inode step.
