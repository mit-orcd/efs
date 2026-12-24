# Client name families

Source snapshot: `7c4f50cab`. Locations refer to definitions in that snapshot. Paths in the table are relative to `src/client/` unless they start with `include/`.

| Kind | Name | File and line | Note |
| --- | --- | --- | --- |
| (a) | `dcache_flush_slot` → `dcache_flush_slot_inner` → `dcache_flush_slot_inner_budgeted` | `write.c:10265`, `:10253`, `:9982` | The entry forwards. `_inner` establishes the drain scope. `_budgeted` implements the slot flush. |
| (a) | `dcache_put_now` → `dcache_put_now_budgeted` | `write.c:7581`, `:7341` | The entry establishes the drain scope and marks the PUT window on success. `_budgeted` does the PUT and its cache bookkeeping. |
| (a) | `dcache_replay_stale_ex` → `dcache_replay_stale_ex_budgeted` | `write.c:12996`, `:12777` | `_ex` establishes the drain scope. `_budgeted` implements stale replay and handles the `absent` argument. |
| (a) | `dcache_snapshot_done` → `dcache_snapshot_done_locked` | `write.c:7034`, `:7014` | `_locked` completes snapshot bookkeeping under the shard mutex. The entry finds the record, holds the mutex and acts on the returned disposition after unlocking. |
| (a) | `dcache_steal_dirty` → `dcache_steal_dirty_budgeted` | `write.c:9644`, `:9456` | The entry establishes the drain scope. `_budgeted` captures the dirty entry and returns the snapshot and associated metadata. |
| (a) | `efs_client_ino_is_dirty` → `efs_client_ino_is_dirty_locked` | `write.c:1790`, `:1802` | `_locked` checks inode dirtiness and publication state. The entry rejects inode zero and takes `dirty_mu`. |
| (a) | `efs_dcache_admit_lane_write` → `efs_dcache_admit_lane_write_run` | `write.c:9151`, `:9107` | `_run` performs lane-write admission and cache work. |
| (a) | `efs_dcache_bind_writer` → `efs_dcache_bind_writer_run` | `write.c:7991`, `:7950` | `_run` implements writer binding. |
| (a) | `efs_dcache_write_lane` → `efs_dcache_write_lane_run` | `write.c:8051`, `:8018` | `_run` applies the lane write to the cache entry. |
| (a) | `efs_dcache_store_full_owned` → `dcache_store_full_owned_run` | `write.c:8819`, `:8801` | The public entry adds an `efs_` prefix. `_run` performs the full owned-buffer store through the cache helpers. |
| (a) | `efs_dcache_try_patch` → `dcache_try_patch_run` | `write.c:8870`, `:8830` | The public entry adds an `efs_` prefix. `_run` checks whether a cached chunk can be patched and applies the patch. |
| (a) | `efs_client_write` → `client_write_run` | `write.c:13780`, `:13763` | The public entry adds `efs_` and handles write admission. `_run` checks the inode, delegates chunk writes and records a metadata change on success. |
| (a) | `efs_client_report_dirty_ino` → `report_dirty_ino_complete` → `report_dirty_ino_run` | `write.c:4616`, `:4393`, `:3626` | `_complete` coordinates the passes. `_run` implements the REPORT pass. |
| (a) | `efs_client_put_fragments_parallel` → `put_fragments_parallel_body` → `put_fragments_parallel_run` → `put_fragments_parallel_once` | `write.c:6507`, `:6366`, `:6145`, `:5422` | The public entry scopes the body phase. `_body` handles ticket setup and orchestration, `_run` handles retries, and `_once` implements an attempt. |
| (a) | `unit_gate_drop` → `unit_gate_drop_locked` | `write.c:11162`, `:11148` | The entry takes `g_unit_mu`. `_locked` removes the gate, drops its watch and wakes waiters. |
| (a) | `put_win_flush_add` → `put_win_flush_add_locked` | `put_window.c:392`, `:352` | The entry takes `put_win_mu`. `_locked` finds or creates the chunk slot and sets its membership flag. |
| (a) | `efs_client_create` → `efs_client_create_ex` → `efs_client_create_result` → `efs_client_create_result_inode` | `ops.c:1737`, `:1743`, `:1863`, `:1820` | The entry supplies default flags. `_ex` exposes flags and returns an inode number. `_result` exposes status, and `_result_inode` handles admission, the create RPC and local staging. |
| (a) | `overlay_one_delta` → `overlay_one_delta_ex` | `read.c:1336`, `:1259` | The entry passes a null transient-status output. `_ex` reads and overlays the delta and can report transient failure. |
| (a) | `get_pool_run` → `get_pool_run_budgeted` | `read.c:2105`, `:2048` | `_run` sets the batch deadline. `_budgeted` runs inline or dispatches to the pool and waits. |
| (a) | `get_two_parallel` → `get_two_parallel_run` | `read.c:304`, `:196` | The entry scopes the deadline and adjusts deadline-related results. `_run` does the paired fetch. |
| (a) | `packed_fetch` → `packed_fetch_run` | `read.c:400`, `:338` | The entry bounds the deadline and handles the result. `_run` fetches the packed fragment. |
| (a) | `efs_client_get_fragment` → `get_fragment_run` | `read.c:1028`, `:931` | The public entry adds `efs_client_` and scopes the deadline. `_run` implements the fragment GET. |
| (a) | `efs_client_read` → `client_read_run` | `read.c:3256`, `:2714` | The public entry adds `efs_` and owns retry and shared-read selection. `_run` implements a read round on the ordinary path. |
| (a) | `efs_rdcache_put_owned` → `rdcache_put_inner` | `read.c:1565`, `:1442` | The owned-buffer entry checks the key, then `_inner` performs read-cache insertion. |
| (a) | `efs_append_flush_report` → `append_flush_room_run` → `efs_append_flush_report_run` | `efs_fuse/append.c:316`, `:253`, `:183` | The entry sets the wait and ownership scopes. The middle helper handles room and retry. The final `_run` performs the flush and REPORT. |
| (a) | `efs_open_release_pending` → `efs_open_release_pending_run` | `efs_fuse/open.c:634`, `:545` | `_run` handles the pending close. The entry updates the retry order if the close remains pending. |
| (a) | `efs_open_acquire_fileid` → `efs_open_acquire_fileid_mode` → `efs_open_acquire_fileid_run` | `efs_fuse/open.c:892`, `:853`, `:762` | The entry supplies the default mode. `_mode` coordinates acquisition and `_run` implements the OPEN and file-ID acquisition path. |
| (a) | `efs_fuse_open_ino` → `efs_fuse_open_ino_run` | `efs_fuse/open.c:1775`, `:1673` | The entry pins ordinary inodes during open. `_run` implements open for ordinary and virtual inodes. |
| (a) | `efs_fuse_truncate_ino` → `efs_fuse_truncate_run` | `efs_fuse/namespace.c:859`, `:806` | `_ino` handles entry checks and the barrier path. `_run` implements the truncate within that context. |
| (a) | `fuse_write_admit` → `fuse_write_admit_run` | `efs_fuse/write.c:296`, `:47` | `_run` implements buffer admission. The entry manages waiter cleanup and maps deadline and capacity failures. |
| (a) | `efs_fuse_write_admitted` → `efs_fuse_write_admitted_run` → `efs_fuse_write_admitted_run_inner` | `efs_fuse/write.c:477`, `:397`, `:414` | The entry forwards. `_run` brackets append and write-span state. `_inner` handles the admitted write. |
| (a) | `efs_fuse_write_buf_admitted` → `efs_fuse_write_buf_admitted_run` → `efs_fuse_write_buf_admitted_run_inner` | `efs_fuse/write.c:973`, `:790`, `:807` | The entry forwards. `_run` brackets append and write-span state. `_inner` handles the admitted buffer-vector write. |
| (a) | `efs_fuse_write` → `efs_fuse_write_run`, `efs_fuse_write_buf` → `efs_fuse_write_buf_run` | `efs_fuse/write.c:737`, `:522`, `:1024`, `:1009` | The entries handle wait scopes, delegation and write setup. The `_run` helpers retry refused passes around the unit gate. |
| (a) | `efs_fuse_fsync_ino` → `fuse_fsync_run` | `efs_fuse/write.c:1128`, `:1075` | `_run` implements flush, REPORT and durability checks. The inode entry also scopes the operation. |
| (a) | `ll_{setattr,mkdir,unlink,rmdir,symlink,rename,link,open,write,write_buf,flush,fsync,fallocate,mknod,create,setxattr,removexattr}` → corresponding `_run` names | `efs_fuse/main.c:252,264,275,285,295,311,323,339,350,364,378,393,406,418,429,445,456` → `efs_fuse/ll_run.c:96,146,181,191,211,230,244,261,403,417,431,458,484,727,751,872,960` | The low-level FUSE entries apply the stop-mutation guard. The respective `_run` functions handle the operation and reply, delegating as needed. |
| (b) | No macro-assembled function or field names found | `include/efs/meta_cmd.h:401`, `:436` (`include/` path), `write.c:6875` | The header pastes `EFS_MD_CMD_` with a command suffix to emit case labels for existing constants. The client occurrence uses `##__VA_ARGS__` for optional comma elision. |
| (c) | `run` | `write.c:6752`, `efs_fuse/open.c:1673` | In `dcache_run`, a run is a contiguous range of owned bytes. In `efs_fuse_open_ino_run`, run means execute the open operation. |
