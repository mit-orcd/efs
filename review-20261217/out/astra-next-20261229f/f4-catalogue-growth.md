# F4 · Catalogue generation size and publication cost

**The published size followed the number of names. Neither the name count nor the directory count alone predicted the write cost.** At 100,000 names, distributing them over 100 directories added only 48,834 bytes to the published size (0.086%). The single-directory publication wrote 188,087,787 bytes and the 100-directory publication wrote 1,219,091. The difference in reuse and the different triggers matter to this comparison.

| Names | Directories | Bytes written for one publication, all files | Of which manifest | Published generation, bytes | Publication, seconds |
| --- | --- | --- | --- | --- | --- |
| 10,000 | 1 | 1,214,042 | 1,212,544 | 6,754,187 | 0.012 |
| 50,000 | 1 | 1,214,042 | 1,212,544 | 28,914,187 | 0.011 |
| 100,000 | 1 | 188,087,787 | 1,212,544 | 56,623,367 | 7.702 |
| 100,000 | 100 | 1,219,091 | 1,212,544 | 56,672,201 | 0.059 |

These are the **second** publications after stopping the writer. There were no creates between publications. The 10,000 to 50,000 increment added 554.0 bytes per name to the generation. From 50,000 to 100,000 it added 554.2. The fixed manifest length was 1,212,512 bytes in all four cases. The trace counted its 96-byte header, 1,212,416-byte body and a 32-byte overwrite at offset 48 for the watermark, giving 1,212,544 bytes written.

## What changed between publications

| Names | Directories | Second view | Application change | Reused bytes | Bytes written under .tmp names | Write calls | Seconds from mkdir to current rename |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 10,000 | 1 | view-SkTm9R | Parent timestamp | 5,540,809 | 0 | 10 | 0.006063 |
| 50,000 | 1 | view-Okein2 | Parent timestamp | 27,700,809 | 0 | 10 | 0.007120 |
| 100,000 | 1 | view-RsEE2d | None | 548 | 133,864,000 | 14,427 | 7.687662 |
| 100,000 | 100 | view-KSqyOX | Parent timestamp | 55,453,774 | 0 | 10 | 0.042452 |

I updated the timestamps of the test parent `sets` once when 75 seconds passed after the first publication without a new view. This was needed at 10,000 and 50,000 names and for 100 directories. These points measure publication after a small metadata change. The server normally skips a clean, noninitial refresh. See `src/server/query_refresh.h` `efs_query_refresh_due` lines 40–48 and `src/server/raft_host.c` `host_query_thread` 15969–16006.

The 100,000-name single directory published again without intervention. Only 548 bytes carried over under the same filenames and inode numbers. Writes to temporary sort paths accounted for 71.2% of all bytes. The directory exceeded the split threshold, and this is consistent with continuing background migration. F4 did not measure layout directly. With 100 directories, 506 of 511 files were reused. These points do not isolate directory count as the cause of the difference.

In `src/meta/query_disk.c`, `efs_query_disk_build_checked` 1251–1299 links unchanged files and rebuilds changed shards. `names_build` 677–764 sorts and merges runs. A final alias run may itself become a published file, so temporary-path writes include some retained bytes. The manifest writes are at 1330–1338 and `efs_query_disk_checkpoint` 1744–1768.

## Method and commands

EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once. Ports 24310–24312 for one growing directory, 24320–24322 for a fresh cluster with 100 directories. F3 continued on its own cluster. One thread created and closed empty files. It used round-robin order for the 100 directories, giving 1,000 files in each. The name counts exclude the common parent and test directories. I checked the published name ordinal counts against names plus those directories, in both views of every pair.

After each size was reached I traced my own member 1 and watched `n1/mdraft/query-cache/current` through two changes. The table sums successful system call return bytes for the second view, including intermediate files, repeated writes and the manifest checkpoint. All matched writes were pwrite64. The count excludes unrelated files and filesystem metadata I/O. I rechecked the requested and returned byte counts for every path, including 355 resumed calls at the largest single-directory point. The generation size sums the logical lengths of regular files at publication, including hard links. Reused bytes require matching name and inode in the preceding view.

Seconds use the second successful `stage=checkpoint` line from `EFS_QUERY_STAGE_TRACE=1` on member 1. The elapsed interval includes the revision check, snapshot, build and disk checkpoint, through replacement of `current`. It excludes waiting for refresh eligibility and the subsequent in-memory swap. Timings include the overhead of strace. The shorter interval in the second table comes directly from the trace. See `src/server/raft_host.c` `host_query_thread` 15969, 16039–16092 and `src/common/query_stage_trace.h` 14–25.

These are the original driver commands on the Mac. The four saved scripts per run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nextf/series.py one >nextf/one.log 2>&1
python3 -Bu nextf/series.py many >nextf/many.log 2>&1
```

The server supervisor issued these commands in order, redirecting tracer diagnostics to the adjacent `.trace.err` files. The validation scripts read only retained outputs.

```sh
strace -f -y -ttt -T -s 0 -e trace=write,writev,pwrite64,pwritev,pwritev2,rename,renameat,renameat2,mkdir,mkdirat,copy_file_range,sendfile -o /data1/05/astra-f-one-20261229f/n10000.trace -p 3586350
strace -f -y -ttt -T -s 0 -e trace=write,writev,pwrite64,pwritev,pwritev2,rename,renameat,renameat2,mkdir,mkdirat,copy_file_range,sendfile -o /data1/05/astra-f-one-20261229f/n50000.trace -p 3586350
strace -f -y -ttt -T -s 0 -e trace=write,writev,pwrite64,pwritev,pwritev2,rename,renameat,renameat2,mkdir,mkdirat,copy_file_range,sendfile -o /data1/05/astra-f-one-20261229f/n100000.trace -p 3586350
strace -f -y -ttt -T -s 0 -e trace=write,writev,pwrite64,pwritev,pwritev2,rename,renameat,renameat2,mkdir,mkdirat,copy_file_range,sendfile -o /data1/01/astra-f-many-20261229f/n100000.trace -p 3608995
```

```sh
python3 -B nextf/remote.py fcstor012 catalogue-check
python3 -B nextf/remote.py fcstor012 catalogue-verify
python3 -B nextf/report4.py
```
