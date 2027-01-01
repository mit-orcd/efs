# N1 · Cross-directory rename

**INODE_RENAME_AT was the slowest request, but its median went from 6.62 ms at one thread to 6.59 ms at 24 while the whole call rose from 7.97 to 186.85 ms. The largest wait was the 178.75 ms gap after the second lookup, where Linux takes the filesystem rename mutex before looking up the final names. Even unrelated directory pairs on this mount have to wait for one another.** [Linux directory locking, rule 6](https://docs.kernel.org/filesystems/directory-locking.html)

| Threads | Calls/s | Median ms | Request type sent | Requests per call | Median ms of that request |
| --- | --- | --- | --- | --- | --- |
| 1 | 121.84 | 7.966 | INODE_RENAME_AT | 1.0000 | 6.616 |
| 1 | 121.84 | 7.966 | INODE_LOOKUP | 6.0000 | 0.103 |
| 1 | 121.84 | 7.966 | INODE_GETATTR | 4.0000 | 0.096 |
| 2 | 121.52 | 15.787 | INODE_RENAME_AT | 1.0000 | 6.828 |
| 2 | 121.52 | 15.787 | CLIENT_HELLO | 0.0001 | 0.150 |
| 2 | 121.52 | 15.787 | INODE_LOOKUP | 6.0000 | 0.106 |
| 2 | 121.52 | 15.787 | INODE_GETATTR | 4.0000 | 0.095 |
| 4 | 124.49 | 31.461 | INODE_RENAME_AT | 1.0000 | 6.763 |
| 4 | 124.49 | 31.461 | CLIENT_HELLO | 0.0001 | 0.108 |
| 4 | 124.49 | 31.461 | INODE_LOOKUP | 6.0000 | 0.108 |
| 4 | 124.49 | 31.461 | INODE_GETATTR | 4.0000 | 0.098 |
| 8 | 129.12 | 62.205 | INODE_RENAME_AT | 1.0000 | 6.564 |
| 8 | 129.12 | 62.205 | CLIENT_HELLO | 0.0005 | 0.123 |
| 8 | 129.12 | 62.205 | INODE_LOOKUP | 6.0000 | 0.109 |
| 8 | 129.12 | 62.205 | INODE_GETATTR | 4.0000 | 0.098 |
| 24 | 130.99 | 186.847 | INODE_RENAME_AT | 1.0000 | 6.592 |
| 24 | 130.99 | 186.847 | CLIENT_HELLO | 0.0011 | 0.181 |
| 24 | 130.99 | 186.847 | INODE_LOOKUP | 6.0000 | 0.108 |
| 24 | 130.99 | 186.847 | INODE_GETATTR | 4.0000 | 0.097 |
| 24 shared | 124.42 | 192.334 | INODE_RENAME_AT | 1.0000 | 6.662 |
| 24 shared | 124.42 | 192.334 | CLIENT_HELLO | 0.0011 | 0.132 |
| 24 shared | 124.42 | 192.334 | INODE_LOOKUP | 6.0000 | 0.112 |
| 24 shared | 124.42 | 192.334 | INODE_GETATTR | 4.0000 | 0.099 |

The first five cells give each thread its own directory pair. The last uses a single shared pair with distinct file names. Tracker samples showed E0 shared cluster holds on both hosts. They identify shared use without measuring the other workloads.

## Where the time goes

Each call produced four FUSE LOOKUPs followed by RENAME. In table order, the median intervals from the second LOOKUP reply to the third LOOKUP request were 0.01 → 7.61 → 23.28 → 54.12 → 178.75 → 183.99 ms. At 24 threads with private pairs, up to 24 rename system calls were in progress. At most one FUSE RENAME callback and one INODE_RENAME_AT round trip were in progress at once across the six cells. The trace places the large gap before delivery to EFS. It does not directly time a kernel lock.

The client reported kernel `5.14.0-687.66.1.el9_8.x86_64`. The following line numbers refer to upstream 5.14, since the vendor's matching `fs/namei.c` was unavailable on the client. [do_renameat2, lines 4324–4442](https://github.com/torvalds/linux/blob/v5.14/fs/namei.c#L4324-L4442) resolves the two parents, calls `lock_rename` before the two final name lookups, calls `vfs_rename` and only then unlocks. [lock_rename and unlock_rename, lines 2677–2716](https://github.com/torvalds/linux/blob/v5.14/fs/namei.c#L2677-L2716) take and release `s_vfs_rename_mutex` on the superblock for distinct parents. The same-parent path skips this mutex.

## EFS source at 7a1711b8fcea

- `src/client/efs_fuse/ll_run.c:286–301` dispatches `ll_rename_run` and replies to FUSE. `efs_fuse_rename_at` in `src/client/efs_fuse/release.c:127–160` refreshes the parents and looks up the source. `efs_client_rename_at` in `src/client/ops.c:2351–2357` checks the destination and calls `efs_client_rpc_rename_at`. In `src/client/inode_rpc.c:4045–4057` it takes an operation slot, sends INODE_RENAME_AT through `rpc_send_recv_owner` and waits for its answer. The directory and index locks at `ops.c:2387–2388` follow the RPC.
- `src/server/handler.c:1603–1613` dispatches `server_raft_host_rename_at` in `src/server/raft_host.c:31238`. Lines 31959–31985 run PREPARE and commit. `host_rename_txn_prepare` waits at 31218–31220. `host_txn_commit_ex` waits for DECIDE at 24869 and RESOLVE at 24923–24927. `host_command_cohort_flush` holds the host mutex while checking the local group prefix at 24223–24243. `host_wait_ref_groups` waits through the highest required index for each group at 24135–24164. `host_wait_applied_mode` sleeps for group progress at 7367–7380. These waits are inside the request interval. The observed serialization was already present before the mount sent it.

## Method and commands

EFS `devel` at `7a1711b8fcea05ed47955c56dbe278e2334f2167`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 64 GiB quota per member. Each cell ran once with the verified binaries from L. The initial leaders of groups 0 and 2 were members 1 and 1. All three raft-status views agreed on member 1 for both groups before and after all 6 cells. A plain preparation mount made 24 source and destination pairs and 60,000 nonempty 4 KiB files, with disjoint names per cell. It detached before the one timed mount started. Each cell renamed 10,000 files to absent names. Rates span the first start to the last return, with one monotonic clock across workers. Rows pool each request type across all callbacks in the cell, including lookups. The helper records a timestamp immediately before replying to RENAME. I matched caller thread IDs to callback IDs and send/answer records, checking the order and overlap for every call. Traffic outside callbacks is recorded separately in requests.csv.

These are the original driver commands on the Mac. The saved scripts for each run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd "/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextn"
python3 -Bu run.py n1 >n1.log 2>&1
```

```sh
python3 -B source.py
python3 -B lookup.py
python3 -B report1.py --publish
```
