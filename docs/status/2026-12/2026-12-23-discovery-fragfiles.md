# D3 fragment-file storage cost · 2026-12-23

K351 discovery, tracker #767. All six workload batches passed readback. The 4 KiB file batches added **52.004 bytes of allocated store space per logical byte written** across the three stores. The 16 MiB batches added **1.786 bytes per logical byte**. Every counted fragment file occupied 69,632 bytes (68 KiB) on XFS in both phases. The delete-rate follow-up measured five batches after the first batch stopped on a listing mismatch. The client and all three members shut down cleanly, and both tracker holds were released.

## Configuration

Stock `devel` at `d469e12e18bb3caa5095e1fc566d361d77f9e4df`. Built from `git archive` via `make -j8 efsd efs-fuse efs-mgmt` on `fcstor012`. The archive omitted Git metadata, so the binaries report an unknown commit. SHA-256 of `efsd` was `4ff6221790e6fab275e172fd4b69a419030f8af460b8c770faf81d730e5d0fc5` and of `efs-fuse` was `6ab836263fd42bbbdf6b3a7e46be7e00a628e10f937c5d3f8924a13b61f5f00a`. The client ran the build from shared scratch with private libfuse 3.18.3 and the ordinary FUSE path.

One TCP FUSE client on `fstor007`, three co-located members on physical host `fcstor012`, one physical drive per member and a 4 GiB quota per member. Both hosts had shared tracker holds. The visible EFS tenant on `fcstor012` used `/data1/12`. The client log confirmed a three-member view.

| TCP listener | Store on `fcstor012` | XFS device | Drive serial |
|---|---|---|---|
| 10.1.223.66:22767 | `/data1/08/d3-767-a-01a2a43b` | /dev/nvme2n1 | 12E0A022TDU8 |
| 10.1.223.66:22768 | `/data1/09/d3-767-a-01a2a43b` | /dev/nvme11n1 | 2260A07RTDU8 |
| 10.1.223.66:22769 | `/data1/10/d3-767-a-01a2a43b` | /dev/nvme3n1 | 1260A01XTDU8 |

## Workload and accounting

The client created three batches of 256 × 4 KiB files, then three batches of 4 × 16 MiB files. Each batch wrote a fresh directory with one writer, exclusive creates, then flush, `fsync` and close for each file. The timer covered this file loop. The directory creation, payload generation and readback were outside the timer. Full-byte readback passed for all 780 files. Each batch used a fresh random payload reused within that batch.

Server inspection recursively enumerated each store baseline and after each batch. A regular file with the EFS fragment basename `<chunk>.<fragment 0–2>.<nonzero generation>` was counted as a fragment. Each snapshot summed `st_blocks × 512` for all entries including the store root. Listing timed three consecutive recursive `os.scandir` walks, using directory entry types and no per-file stat. The read-only inspection contacted only the run's stores. The measured allocation includes tree entries visible to stat. XFS inode allocation, free-space metadata and journal space can add costs outside this accounting. The volume used 4 KiB blocks. On `/data1/08`, `xfs_info` reported 512-byte inode records.

The 69,632-byte fragment files had equal apparent and allocated size. Each used 17 XFS blocks. [The store format](../../../src/server/store.c) describes direct-I/O fragment files with a payload followed by a 4 KiB tail. There was zero block rounding above the observed file length. The measurement includes all matched fragment files present at each snapshot, including any retained generations.

## Results

The inventory was identical across the three stores at these checkpoints. Directory counts include the store root.

| Checkpoint | Logical bytes added in phase | Files per store | Directories per store | Fragments per store | Allocated bytes per store | Increment per store | All-store increment / logical bytes |
|---|---:|---:|---:|---:|---:|---:|---:|
| Baseline | 0 | 22 | 10 | 0 | 12,853,248 | — | — |
| After small files | 3,145,728 | 790 | 1,657 | 768 | 67,383,296 | 54,530,048 | 52.004 |
| After large files | 201,326,592 | 2,627 | 1,681 | 2,328 | 187,248,640 | 119,865,344 | 1.786 |

The three stores added 163,590,144 bytes in the small-file phase and 359,596,032 bytes in the large-file phase. The large-file increment uses the end of the small-file phase as its baseline.

Each 4 KiB file contributed three 69,632-byte fragment files, one per store, for 208,896 fragment bytes (51× the logical size). Other measured store allocations brought the small-file phase to 52.004×. That phase added 1,647 directories per store for 768 small files, averaging 2.145 directories per small file per store. The [store path layout](../../../src/server/store.c) nests five inode shards and a chunk bucket under the export. Higher shard prefixes can be shared, while the terminal inode shard and chunk bucket contribute directories for distinct inodes.

| Phase | Net fragments created per store per batch | Batch seconds, range (median) | Fragments/s per store, range (median) |
|---|---:|---:|---:|
| Small | 256 | 1.726–1.740 (1.726) | 147.17–148.34 (148.33) |
| Large | 520 | 0.213–0.292 (0.272) | 1,781.36–2,445.99 (1,911.52) |

These are end-to-end net fragment creation rates, calculated from observed count changes divided by the timed client write loop. The rates are indicative for a shared-host topology and include client-side and protocol costs.

| Store slot | List after small files, ms (range and median) | List after large files, ms (range and median) |
|---|---:|---:|
| 08 | 7.498–8.587 (7.600) | 8.551–9.599 (8.602) |
| 09 | 7.349–8.261 (7.506) | 8.563–9.131 (8.665) |
| 10 | 7.426–8.471 (7.546) | 8.613–9.244 (8.861) |

Listing figures are repeated warm-cache traversals on the shared server. Each traversal returned 2,447 descendants after the small-file phase and 4,308 after the large-file phase.

## Reproduction and retained evidence

Use the tracker checkout script for shared cluster grants before ORCD access through the existing socket. Verify the drives are mounted, isolate the run paths and check that the three ports are unused. In screen, launch the seed with `efsd 10.1.223.66:22767 STORE --quota 4G --discovery-port 0` and the other members with `efsd --join 10.1.223.66:22767 --listen ADDR STORE --quota 4G --discovery-port 0`, using the table's matching listener and store. Use explicit per-job `TMPDIR`, `SCREENDIR` and `EFS_STORE_ROOT`, and `EFS_TRANSPORT=tcp`. Check `efs-mgmt raft-getattr ADDR 1` for every member before starting `efs-fuse 10.1.223.66:22767 MOUNT -f` in screen. Run the workloads and scans above in order. Check readback and retain logs, then stop the mount normally before stopping the owned daemons and releasing holds.

- Server build, member logs and return-code files, and inventory scripts and results on `fcstor012` under `/home/erbmi1/orcd/scratch/efs/d469e12e18bb-d3-767-a-01a2a43b`.
- Client logs, workload scripts and results on `fstor007` under `/data1/efs/logs/d469e12e18bb/d3-767-a-01a2a43b`.
- Client mount on `fstor007` at `/data1/efs/mounts/d3-767-a-01a2a43b`. Server stores at the three exact paths in the configuration table.
- Controller scripts, copies of inventory and workload output, and drive geometry on the coordinator under `/Users/mike/Documents/Codex/2026-12-23/efs-discovery-d3/work/d3`.

Delete rate was NOTRUN in the original measurement. The proposed operation is a timed unlink of only the workload-created files through the `fstor007` mount, followed by the same read-only counts in each store. Under the retained mount path, the exact sets are `small-1/file-0000` through `small-1/file-0255`, `small-2/file-0000` through `small-2/file-0255`, `small-3/file-0000` through `small-3/file-0255`, `large-1/file-0000` through `large-1/file-0003`, `large-2/file-0000` through `large-2/file-0003` and `large-3/file-0000` through `large-3/file-0003`. Direct store unlink is outside this procedure.

After measurement, the first `efs-fuse --stop` returned 3 while looking for the control socket in `/data1/efs/logs/d469e12e18bb/d3-767-a-01a2a43b/tmp`. Before the authorized second drain, PID 3251386 matched the expected binary and mount, the run's temporary directory was empty, and the foreground client had no `TMPDIR` in its environment. Its control socket was `/tmp/efs-control-92b87f491a39bdc1.sock`. Set the same `TMPDIR` inside the mounting screen command and in the stop invocation on follow-up runs.

With `TMPDIR=/tmp`, `efs-fuse --stop` returned 0. After 30 seconds, the kernel mount and PID 3251386 were still present, the foreground client's return-code file was absent, and its log had no unmount line. The drain command's log was empty. The pre- and post-drain captures are `client-drain.log` and `client-after-drain.log` in the coordinator's evidence directory. Tracker replies 5225 and 5233 record the two outcomes. The three members and both holds remained in place pending disposition.

Fable confirmed in reply 5236 that the normal stop has two steps. After the drain, plain `fusermount3 -u` returned 0. The mount was absent, PID 3251386 exited with code 0, and the final client log recorded control socket release, zero outstanding PUT tickets and a successful session revoke. Member PIDs 3430575, 3430539 and 3430477 then exited 0 on ordinary stop. The tracker confirmed both hold releases in the sequence reported in reply 5237. The coordinator evidence directory retains `client-unmount.log`, `server-stop.log`, `server-exits.log` and `shutdown-releases.json`. All workload and evidence paths were retained.

## Authorized delete-rate follow-up

Tracker #771 authorized only the six named file sets. The original stores restarted without formatting, and the client confirmed the same TCP cluster ID `9051c55e3de3767e` and mount. The preflight checked all six directories and 780 exact names, regular-file type without symlink traversal, expected sizes, and byte equality within each batch. The current SHA-256 digests are in `delete-timed.log`. The original run recorded successful readback and kept no independent historical digests.

All 256 unlink calls for `small-1` returned success. The immediate directory enumeration was nonempty, so the assertion halted the job before the other five batches. The assertion preceded the timing record. This run yielded neither a verified completion nor a usable rate. Each store's pre-unlink inventory had 1,560 matched fragments and 136,056,832 allocated bytes. The post-stop-condition inventory job produced no result, so the physical allocation delta is unknown.

The client drained and unmounted normally with exit 0, and the three members stopped in order with exits 0. Both holds were released. The client follow-up logs are under the original client log path in `delete-771`. The coordinator retained `delete-before.log`, `delete-timed.log`, `delete-client-exit.log`, `delete-server-exits.log` and `delete-releases.json` in the same D3 evidence directory. The stores, logs and workload directories were retained.

### Five untouched batches

Under tracker reply 5286, the original cluster was mounted again without formatting. Read-only listings of `small-1` were empty at the initial check and after 10 and 60 seconds, leaving no names to stat or open. The original stopped attempt logged neither the first listing's count nor its latency after the last unlink. No unlink was repeated in `small-1`.

Preflight verified the exact remaining 524 names, regular files, sizes and within-batch digests. The digests matched those recorded in the earlier follow-up. On the same shared TCP layout, each unlink loop was timed before verification. Every unlink returned success, and direct stat returned `ENOENT` for every name. Each immediate directory listing still showed every original name in its batch.

| Batch | Files | Unlink seconds | Unlinks/s | Stat ENOENT | Names listed |
|---|---:|---:|---:|---:|---:|
| small-2 | 256 | 0.181528 | 1,410.25 | 256 | 256 |
| small-3 | 256 | 0.178900 | 1,430.97 | 256 | 256 |
| large-1 | 4 | 0.011940 | 335.02 | 4 | 4 |
| large-2 | 4 | 0.012007 | 333.15 | 4 | 4 |
| large-3 | 4 | 0.011736 | 340.84 | 4 | 4 |

The two small batches ranged from 1,410.25 to 1,430.97 unlinks/s. The three large batches ranged from 333.15 to 340.84 unlinks/s, median 335.02. These shared-host client rates are indicative. Store inventories below track observed on-disk changes separately.

For the original `small-1` attempt, the script opened the directory during preflight with `O_DIRECTORY | O_NOFOLLOW`, checked its names and files, then listed and checked file identities again before mutation. It ran 256 sequential `os.unlink(name, dir_fd=directory)` calls on that pre-opened descriptor. After the last call returned, it computed elapsed time and called `os.listdir(directory)` on the same descriptor without requesting a fresh directory open. The nonempty-list assertion stopped execution before reporting elapsed time, listing names or count. Whether the listed names belonged to the 256 targets is unknown. No direct stat followed that unlink loop. The later five-batch script also retained the preflight directory descriptors. It recorded elapsed time after the unlink loop, then called direct stat on each original name, then separately listed each directory and recorded the names.

| Sample start after last unlink | Matched fragments per store | Allocated bytes, slot 08 | Slot 09 | Slot 10 |
|---|---:|---:|---:|---:|
| Before | 1,560 | 135,307,264 | 135,307,264 | 135,307,264 |
| 58.915 s | 0 | 26,365,952 | 26,349,568 | 26,361,856 |
| 58.924 s | 0 | 26,365,952 | 26,349,568 | 26,361,856 |
| 60.001 s | 0 | 24,506,368 | 24,506,368 | 24,506,368 |
| 300.098 s | 0 | 24,506,368 | 24,506,368 | 24,506,368 |

The sampler first read the shared completion marker at about 59 seconds. The nominal immediate and 10-second samples therefore missed their targets and are shown at their actual times. All 1,560 matched fragments per store were gone by the first observed sample. By 60 seconds, measured tree allocation had decreased by 110,800,896 bytes per store and was unchanged at 300 seconds. The reclaim time inside the first 59 seconds is unknown. At both 60 and 300 seconds, each store inventory counted 50 regular files and 36 directories, including the store root. The 24,506,368 allocated bytes are the sum of reported blocks across the entire scanned tree. The 50 regular files had 18,282,806 apparent bytes in total, and zero files matched the fragment naming rule. The aggregate samples do not identify the remaining files or break down their allocation by purpose, so the remaining bytes cannot be attributed to specific store components.

Client evidence is in `final-771` under the retained client log directory. Server inventories `final-pre.log` and `samples.log` are in the retained server scratch directory. The coordinator evidence directory holds those inventories, `observe1.log`, `unlink5.log` and the shutdown evidence.

The final client drain and normal unmount completed with exit 0. All three members exited 0 in ordinary shutdown, and both shared holds were released. All directories, stores and logs were preserved.
