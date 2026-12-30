# D173 · Baseline for six metadata operations

30 December 2026 · `astra/meta-102` · [Prior CREATE baseline](d173-window-discovery-digest-20261230.md)

## Five rounds with 32 threads

**PASS** for this workload. All 60 timed cases passed their content checks.
Median throughput is for one direct TCP client on three physical servers.
The existing store held 14,328,000 files. Reads sampled a range of
10 million of these files. Writes used only new benchmark names. Each p99 is
the median of the five within-round p99s. Rates exclude setup and checks
outside each phase. The timed readdir loop checks every returned name.

| Operation | Together /s | Split /s | Change | Together p99 ms | Split p99 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Lookup by parent and name | 111,214 | 143,575 | +29.1% | 0.430 | 0.362 |
| Getattr by inode | 134,207 | 168,752 | +25.7% | 0.375 | 0.302 |
| Readdir, full listings | 3,754 | 5,302 | +41.2% | 15.546 | 9.361 |
| Rename within a directory | 3,152 | 3,032 | −3.8% | 22.068 | 46.546 |
| Unlink empty file | 3,664 | 3,807 | +3.9% | 14.300 | 18.045 |
| Mkdir | 12,062 | 11,896 | −1.4% | 3.782 | 17.174 |

Each directory contained 1,000 entries, returned in four pages. The listing
rates correspond to 3.75 and 5.30 million entries/s. The measured bursts
were short, especially readdir (median 34 / 24 ms) and mkdir (170 / 172 ms).
The leaders ran together first. Cache warmth, growing state and time order
can affect this comparison. Treat small changes in write throughput as
inconclusive. Further experiments should repeat both placements and watch
latency as well as throughput.

## Rates by round

| Leaders | Operation | 1 | 2 | 3 | 4 | 5 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Together | lookup | 121805 | 107307 | 120267 | 104419 | 111214 |
| Together | getattr | 130896 | 145552 | 132748 | 134207 | 136298 |
| Together | readdir | 3746 | 3754 | 3764 | 3772 | 3587 |
| Together | rename | 3152 | 3682 | 2954 | 2783 | 3262 |
| Together | unlink | 3664 | 3457 | 3693 | 3945 | 3509 |
| Together | mkdir | 9279 | 12062 | 14956 | 8754 | 14945 |
| Split | lookup | 145711 | 139685 | 140782 | 155898 | 143575 |
| Split | getattr | 168752 | 168156 | 177172 | 162067 | 176057 |
| Split | readdir | 4764 | 5302 | 5158 | 5637 | 5385 |
| Split | rename | 3147 | 2887 | 3032 | 3098 | 2872 |
| Split | unlink | 3775 | 3807 | 3843 | 3739 | 3884 |
| Split | mkdir | 13023 | 11896 | 10776 | 12062 | 11708 |

## Where time went

Separate profile runs used one measured round per placement. They are
excluded from the baseline. Each cell shows together / split. The RPC
columns are deltas of the client-wide `rpc_prof_add` counters during
the phase, divided by completed operations. Receiving includes server
work, scheduling and transport. It does not measure network delay alone.

| Operation | Mean wall µs | RPC attempts per op | Pool checkout µs | Waiting for responses µs |
| --- | ---: | ---: | ---: | ---: |
| lookup | 292 / 237 | 1 / 1 | 3 / 2 | 277 / 225 |
| getattr | 258 / 200 | 1 / 1 | 4 / 2 | 242 / 188 |
| readdir | 7518 / 4768 | 4 / 4 | 8 / 5 | 7442 / 4691 |
| rename | 11178 / 11087 | 3 / 3 | 9 / 6 | 10903 / 10110 |
| unlink | 8621 / 8880 | 1.98 / 1.96 | 1 / 1 | 1956 / 2103 |
| mkdir | 3676 / 3666 | 1 / 1 | 5 / 7 | 3191 / 2708 |

### Lookup and getattr

Server mean µs from differences between the first and last cumulative
`read-prof` samples inside the timed interval, trimming 20 ms at each end.
The cumulative means are rounded down to whole µs, so these differences
are approximate. The windows cover about 61,000 operations together and
29,000–30,000 per leader when split. The parent and lane columns include
other work besides the authority check.

| Leader | Lookup | Parent step | Name KV step | Getattr | Lanes and proof | Final attribute work |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Together, voter 1 | 245 | 211 | 8 | 213 | 205 | 8 |
| Split, voter 1 | 222 | 189 | 8 | 166 | 159 | 7 |
| Split, voter 3 | 150 | 124 | 6 | 132 | 126 | 7 |

The grouped leader spent about 185 µs per measured leader ReadIndex
on both paths. Only 77 of 61,000 grouped getattr requests hit the stat cache.
See `src/server/raft_host.c:22220–22372` and `21381–21425`, plus
`src/server/read_proof.c:323–451`. Measure whether more concurrent
requests can share an eligible read round. Preserve each group's authority
and the required applied index, including during a leadership change.

### Readdir

Of the leader's sampled user cycles during grouped listings, 40.4% were
in read/write lock release and 26.9% in read acquisition (1,221 samples).
The two split leaders showed 55.9% and 55.2% combined (329 and 435 samples).
These are CPU samples, not elapsed blocked time. The server merges intent
and name scans and resolves each candidate transactionally
(`src/meta/meta_apply/readdir.c:210–255`, `src/meta/txn.c:1920–1954`).
The second profile used frame pointers. 399 of 590 grouped leader
lock samples had `dent_get_tx` on the stack. Split leaders had 86 of 136
and 94 of 154. The next experiment is a page-level read of the transactional
names. Preserve intent resolution, cursor boundaries and consistent results
during concurrent rename and unlink.

### Namespace changes

A second observation client timed calls directly. Means in µs per
operation. Table acquisition and forgetting an inode are inside eviction.

| Phase | Together | Split |
| --- | ---: | ---: |
| Unlink total | 9441 | 8683 |
| Unlink RPC | 1933 | 1715 |
| Evict inode | 6680 | 6172 |
| ↳ Acquire client table lock | 6544 | 6040 |
| ↳ Forget inode | 132 | 127 |
| Rename total | 11581 | 10737 |
| Rename mutation RPC alone | 10450 | 9668 |
| Mkdir total | 2109 | 3450 |
| Mkdir CREATE RPC | 2074 | 3163 |

**Unlink is the first change to test.** One table acquisition per unlink
took 69.3% and 69.6% of elapsed operation time respectively. It takes the
client mutex and all 64 directory locks (`src/client/ops.c:189–199`).
The last-link eviction path then checks the inode and forgets it by
walking loaded shard tables (`src/client/stage_evict.c:825–850`,
`src/meta/metadata.c:2158–2171`). The timing includes acquisition work
and waiting. CPU samples independently show `inode_ptr`, `icnt_get`
and `forget_ino_on_tab`. Try shortening the globally locked section
for clean, unpinned empty files. Keep the safety checks for open
descriptors, hard links, dirty data, locks and concurrent reuse.

**Rename** spent about 90% of its time in the mutation RPC. A destination
lookup and parent refresh bracket that request (`src/client/ops.c:2324–2428`).
Of 654 and 616 split leader CPU samples, 179 and 178 stacks contained
`apply_txn_cmd`. Separate prepare, decision and resolve waits before
changing transaction handling (`src/server/raft_host.c:24298–24361`).
The measurements do not isolate the cause of the p99 spikes.

**Mkdir** spent 92–98% in the directory CREATE RPC in this run. The
server can use one group or a transaction across groups depending on the
child shard (`src/server/raft_host.c:26911–27198`). The next comparison
should separate those cases. Moving the leaders does not change which
groups a directory operation needs.

## Verification and limits

Use the same three TCP voters and numbered local NVMe volumes as in the
[previous run](d173-window-discovery-digest-20261230.md). Voters 1, 2 and 3
were fcstor004, fcstor009 and fcstor011. The client ran on voter 1.
Group 0 stayed on voter 1. Group 2 ran first on voter 1, then voter 3.
The metadata-only servers used the existing persistence settings without
a direct I/O override. Raft majority and sync settings stayed unchanged. No volume quota or host setting changed.
Exact servers `0f3e66927024`, SHA-256
`446db496935391a8f935a07303da67555b7e0e7b3e9f48b70d8e6bba4df09bd7`.
The baseline used the existing observation build with batch counters and
without event files, CPU recording or the optional RPC profiles.

Each row below has one separate run directory per placement. SHA-256
prefixes identify `six.log`. The warmup is included in checks and excluded
from all figures.

| Purpose | Client commit | Client binary SHA prefix | Together | Split | Log SHA prefixes |
| --- | --- | --- | --- | --- | --- |
| Baseline | `a93c372adff1` | `ebefa95a77ac` | x1gbaselineb | x1sbaselineb | f16254189991f07a / b6ff78942bdef3ff |
| Cycle profiles | `a93c372adff1` | `ebefa95a77ac` | x1gprofilea | x1sprofilea | dad605c2045a111d / c2b0771e1592fa65 |
| Direct timers and stacks | `ea462e0bff97` | `db1379519a44` | x2gprofilea | x2sprofilea | 5f9f724586e24d5d / b52665166c78473b |

Both groups matched across all voters at identical applied and committed
positions after every run. No leadership change during timing. The later
no-quorum logs followed the normal shutdown of two voters. All 18 daemon
exits reported orderly stop and completed metadata persistence. One earlier
preflight used a parent path under a directory not yet created. It stopped
before server startup and contributed no samples.

The original 14,328,000 files stayed in place. Inode rows went from
14,342,329 to 14,380,601. The 38,272 additional directories are the
expected test parents and mkdir results. Only the benchmark's own moved
files were unlinked. No database copies, store resets or host cleanups.

The final offline walks of all three stores matched each other and the
last live counts and per-kind digests. At applied indexes 7,457,541 and
7,432,476, the two groups contained 14,491,781 and 14,478,226 keys per
voter. The three stopped result files had the same SHA-256
`efb251bbd685250283b8e1631243e1ba62b308eb1ec48d22fb2c7e8f10a4e1c6`.
All three tracker reservations were released.

The operation mix is isolated. There is no overwrite, cross-directory
rename, nonempty file data, mount, RDMA, cold-cache reset, fault exercise
or release gate here. Large CPU sample fractions were unresolved, including
roughly half the client read samples in the cycle profiles. All quoted
shares include those samples. Thread timing and CPU samples answer
different questions. No production speed changes were made.

## Repeat

Use `scripts/evidence/d173-batch/six.mk` with the root Makefile in a clean
Linux test archive. The separate harness `scripts/evidence/d173-batch/six.c`
uses the production RPCs and benchmark bootstrap. No daemon change.
The fixture needs `/fill-1000-1000` through `/fill-1000-10999`, each
containing 1,000 empty files named `f%012u` from 1,000,000 to 10,999,999.
Reserve all three members and verify the retained store before starting.
Use the [previous observation build](d173-window-discovery-digest-20261230.md#reproducing-the-measurements)
for all servers. Verify the matching stop receipt, mounted volume and free
port before resuming `/data1/03/astra102-d173-three-t0gbig-20261230/nN`
on voter N. Use the persisted address on each voter, ports 24481–24483
respectively. With the tracker holds, start one server per voter.

```sh
EFS_STORE_ROOT="$store" EFS_TRANSPORT=tcp EFS_BATCH_OBS=1 EFS_OPID_STATS=1 \
  ./efsd "$address" "$store" --metadata-only --discovery-port 0
```

Wait for all three reports of complete formation with voters `0x7` on
both groups. For placement use `./efs-mgmt raft-step-down "$current" "$group" "$target"`
as needed. Save positions with `./efs-mgmt kvdigest "$address" "$group" position`.
Use voter 1 for `seed`. Check `./efs-bench --meta-fill "$seed" 1000 "$offset" 1000 0`
at offsets 1000000, 6000000 and 10999000. Send each client source archive
with `send-src.sh` and build on voter 3. Run on voter 1 with a fresh
5–48 character prefix of lowercase letters, digits or hyphens and an
unused output path for `new_phases`.

```sh
make -j4 -f Makefile -f scripts/evidence/d173-batch/six.mk EXTRA_DEFS=-march=x86-64-v3 six
EFS_TRANSPORT=tcp ./six "$seed" "$fresh_prefix" baseline "$new_phases"
```

First resolve the 10,000 parent inodes. Round 0 warms up. Each of five
rounds looks up 65,536 names and reads their attributes by inode in a
different order. Read 128 full directories to the end cursor and check
every name. Create 32 fresh parents and 2,048 empty files. Time one rename
per file within its own parent. Verify every old name is absent and every
new name has the expected inode. Unlink only these new names, check absence,
then time 2,048 mkdir calls and check their inodes. Leave all directories.
Phase times exclude setup and explicit verification passes.

For the separate profile, use `profile` in place of `baseline` and set
`EFS_RPC_PROF=1` on the client. Filter the phases file to round 1.
`scripts/evidence/d173-batch/six_perf.py` reduces one process recording
from `perf script --ns -F time,ip,sym,dso`. Use `--clockid mono` on record
and supply the recording host's realtime minus monotonic offset in ns.
Trim 20 ms from both ends of each interval. Shares mean sampled user CPU.

Use `scripts/evidence/d173-batch/six_summary.py FOLDER` on each set of
receipts. Add `--split` or `--profile` to match the run. For separate
client timings build in another clean archive with `WAITS=1`. This
links `scripts/evidence/d173-batch/six_wait.h` only into the observation
client. The `waits` lines report calls and mean microseconds per benchmark
operation. Timings for nested calls overlap.

For the two profile passes per placement, also set `EFS_READ_PROF=1` and
`EFS_WRITE_PROF=1` on the servers. A measured profile round uses 512
listings and 4,096 operations of each mutation type. The point read counts
are unchanged. Record each server separately. To profile the client replace
`-p "$pid"` with `-- ./six "$seed" "$fresh_prefix" profile "$new_phases"`.
Use a separate file per recording.

```sh
perf record -B -e cycles:u -F 699 --clockid mono -o "$cycles" -p "$pid"
perf record -B -e cpu-clock:u -F 499 --call-graph fp --clockid mono -o "$stacks" -p "$pid"
```

Use the first command for cycles and the second for the direct timer run.
For the latter, group `perf script` frames by sample, apply the same
interval cut and count `dent_get_tx` ancestry for samples with
`pthread_rwlock_rdlock` or `pthread_rwlock_unlock` at the top.

After each run, compare `./efs-mgmt kvdigest "$address" "$group"` on
each voter for both groups before normal shutdown. Check exit status,
completed metadata persistence and closed ports. For the final offline
comparison run `timeout 250 ./stopped-digest "$store/mdraft/kv"` on each
stopped store. Compare counts and digests by group and kind. Leave the
store and evidence in place.

## Evidence

The run names above are subdirectories of
`~/orcd/scratch/efs/astra102-d173-three-20261230/` and the local
`astra102-package5/d173-three-20261230/`. The local table is
`six-operation-baseline.tsv`. Each directory includes `six.log`,
`phase.tsv`, placement reports, `digest.txt` and the three exit receipts.
The last run includes `stopped1.txt` through `stopped3.txt`. Original
profile recordings are under `/tmp/efs/runs/astra102-d173-three-CASE-20261230/`
on the corresponding hosts.
