# Client file and function size inventory

Base `7c4f50cab`. The inventory covers tracked files and function
definitions under `src/client/`, including its subdirectories. It lists
files over 2,000 lines and functions over 200 lines, largest first.

Line counts use physical source lines, including blanks, comments, and
preprocessor lines. A file starts at line 1. A function spans the first line
of its definition signature through the closing brace, inclusive.

Branch counts include each written `if` (including `else if`), `for`,
`while` (including the trailing `while` of a `do` loop), and `case`
label. Files sum their function branch counts. The scan includes code
inside preprocessor alternatives and skips directive lines, comments,
literals, and macro expansion.

Nesting counts enclosing control statements, with the first control
statement at depth 1. Each `if`, loop, or `switch` adds one level to
its body, including unbraced bodies. An `else if` stays at the depth of
its preceding `if`. Case labels and standalone blocks add no level.
A file reports its maximum function depth.

| Item | File and line | Lines | Branches | Deepest nesting |
| --- | --- | ---: | ---: | ---: |
| `write.c (file)` | `src/client/write.c:1` | 13904 | 1883 | 6 |
| `inode_rpc.c (file)` | `src/client/inode_rpc.c:1` | 5905 | 952 | 5 |
| `read.c (file)` | `src/client/read.c:1` | 3324 | 501 | 6 |
| `ops.c (file)` | `src/client/ops.c:1` | 2439 | 291 | 5 |
| `delegation.c (file)` | `src/client/efs_fuse/delegation.c:1` | 2195 | 303 | 5 |
| `report_dirty_ino_run()` | `src/client/write.c:3626` | 752 | 108 | 5 |
| `put_fragments_parallel_once()` | `src/client/write.c:5422` | 495 | 134 | 5 |
| `client_read_run()` | `src/client/read.c:2714` | 328 | 56 | 6 |
| `stripe_prove()` | `src/client/data_commit.c:526` | 323 | 81 | 6 |
| `rpc_send_recv_shard_once()` | `src/client/inode_rpc.c:1251` | 320 | 47 | 4 |
| `main()` | `src/client/efs_bench.c:1215` | 309 | 68 | 5 |
| `append_reserve_offset()` | `src/client/efs_fuse/append.c:1007` | 288 | 65 | 4 |
| `dcache_flush_slot_inner_budgeted()` | `src/client/write.c:9982` | 270 | 36 | 4 |
| `efs_client_decode_placed_chunk_attempts()` | `src/client/read.c:484` | 269 | 48 | 4 |
| `efs_client_conn_get()` | `src/client/node_cache.c:909` | 265 | 43 | 7 |
| `put_chunk_fanout()` | `src/client/efs_bench.c:105` | 247 | 49 | 5 |
| `dcache_put_now_budgeted()` | `src/client/write.c:7341` | 239 | 21 | 3 |
| `fuse_write_admit_run()` | `src/client/efs_fuse/write.c:47` | 238 | 47 | 4 |
| `stale_repull_replay()` | `src/client/write.c:2507` | 233 | 43 | 4 |
| `dcache_reclaim_main()` | `src/client/write.c:13087` | 227 | 31 | 6 |
| `dcache_replay_stale_ex_budgeted()` | `src/client/write.c:12777` | 218 | 27 | 2 |
| `put_fragments_parallel_run()` | `src/client/write.c:6145` | 214 | 39 | 5 |
| `efs_fuse_main_mt()` | `src/client/efs_fuse/main.c:1270` | 213 | 27 | 3 |
| `rpc_send_recv_dual_once()` | `src/client/inode_rpc.c:4565` | 205 | 30 | 4 |
| `main()` | `src/client/efs_fuse/main.c:1028` | 204 | 32 | 2 |
