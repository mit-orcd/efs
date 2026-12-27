# K581: an unmount without a majority of servers keeps `efs-fuse` running (Dec 26)

Known limit in 1.0.1, planned for a later release. The row is not on this commit.

| what | value |
|---|---|
| Row | an unmount while the metadata servers have no quorum keeps efs-fuse running about 30 s for each unsaved 128 KiB, with no total limit |
| Kind | client / unmount; availability and notes |
| Blocks alpha | the lead's / user's call. 1.0 has it too (by source) |
| POSIX terms | umount returns 0; the process stays; close() had returned EIO; unsaved bytes are lost when the process ends, fsync()ed bytes are kept |

## Cause
efs_dcache_flush_all() (src/client/node_cache.c:1614 -> write.c:10445) flushes dirty chunks one after another with no
deadline of its own and no past-deadline check between chunks. Each takes its own 30 s (base read inode_rpc.c:3876,
or PUT write.c:6393). It runs after the drain has already given up. At most EFS_DCACHE_HARD_BYTES (256 MiB default,
4 GiB maximum) / 128 KiB chunks: 2048, about 17 h; 32768, about 11 days. Those two are calculated, not run.
It logs nothing while it runs (240 s of silence with 8 chunks).

## Owed
1. One limit for the whole final flush (the drain's no-progress rule would do).
2. A log line while it flushes, saying what it waits for.

## Measured (24adeffd6e5c, fcstor005, Dec 26; 3 members + 1 mount on loopback, TCP, functional only, host shared)
efs-fuse a55ad0cf9e5e, efsd (fault build, no fault armed) f86df421474e, libfuse 3.18.3. Seconds from killing members
2 and 3 (SIGKILL). File of N x 128 KiB, fsync(); 100 bytes rewritten in each part without fsync(); close() = EIO at
30.5; fusermount3 -u returns 0 at 30.5.

| round | efs-fuse ended | exit | after members back (read by a second mount) |
|---|---|---|---|
| 8 parts | 381.6 (final flush 126.7-366.6) | 1, "8 chunks never put" | not read (driver had no retry) |
| 2 parts | 221.9 (final flush 127.1-199.7) | 1, "2 chunks never put" | read() EIO for 606 s, no fence tried |
| 8 parts, members started at 90.5 | 91.1 | 0 | all 8 rewrites stored |
| 8 parts, SIGTERM at 40.5 and 70.5 | 70.5 (second one) | signal 15 | EIO; after raft-session fence: all fsync()ed bytes, no rewrite |

- The first SIGTERM did nothing: the kernel's release of the closed file was answered only at 64.4, and until the
  session loop ends libfuse's handler takes the signal (main.c removes it after the loop).
- The EIO from the second mount is the accepted limit L30 / D150 (a dead client's files answer EIO after about 30 s per
  call until an operator fences its session; K234: still EIO after 900 s). The fence is in docs/using/alpha-1.0-guide.md
  about 327 to 389. An unmount that ends with exit 1 without a majority leaves its session unfenced too: the guide's stop
  section and L29 say the leases and locks stay; neither says another mount's read() answers EIO meanwhile, and L29's
  "until enough members are back" reads as if no fence were needed (here: EIO 606 s after they were back).
- One round got EBUSY from fusermount3 -u (twice): a getattr of the mount root by another process on the shared host
  was waiting out its 30 s. The driver now retries.

## Reproducer
The driver `unmount_rounds.py` (with the session, not in this tree): build make all tests/faults/efsd; set EFS_STORE_ROOT (a /data1 store) and
EFS_MOUNT_ROOT; python3 unmount_rounds.py TREE WORK r1 r2 r3 r4 (WORK new and empty). The fence in round 4 was run by
hand: efs-mgmt raft-session NODE:PORT fence <uuid from the mount log>. Run logs: fcstor005:/data1/12/unm-1226.

## Register search (devel = 24adeffd6e5c)
No row for the total time. Near: K54/K109/L29 (session revoke at unmount, another step), D131/L41 (kept bytes stored
later), K566 (a process that never ends: other cause, FIXED), K425, K531; known-errors.md has none.

## Released 1.0 (d6c2a095ec2a), by source, no run
Same: efs_dcache_flush_all, dcache_flush_all_slots, efs_client_shutdown, the PUT and its 30 s, the end of main.c,
efs_client_stop_meta_flush. Differs: the per-chunk flush only in how own bytes are recorded and a stop check;
efs_fuse_destroy only in a log line and the surrender status; and the base read has no fixed 30 s end there (K465 came
later): 16 attempts instead, about 10 s with refused connections, up to 16 x 30 s with silent members (calculated).
So 1.0 has the same unlimited flush, with another time per chunk.

