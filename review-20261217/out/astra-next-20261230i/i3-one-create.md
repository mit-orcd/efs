# I3 · What sets the write cost of one create?

**Member 1's catalogue writes followed the directory that changed.** A create in the 10,000-name directory wrote about 18.16 MB before and after adding 40,000 names elsewhere. A create in the 40,000-name directory wrote 94.59 MB.

**For a million-name store**, these cells suggest about 18 MB on one member if the changed directory still has about 10,000 names, or 95 MB if it has about 40,000, assuming the same layout and reuse. A store-wide name count alone gives no single cost. **NOTRUN** for a million-name directory or a measured million-name store. The largest changed directory here held 40,001 names, below the spread threshold.

| Step | Names in directory changed | Names in all | Catalogue bytes written | Under temporary names | Bytes kept from prior view | Files replaced | Seconds to new view |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2 · d1 | 10,001 | 10,001 | 18,158,049 | 11,643,520 | 272 | 7 | 60.203 |
| 4 · d1 | 10,002 | 50,002 | 18,159,219 | 11,644,160 | 22,160,856 | 7 | 60.211 |
| 5 · d2 | 40,001 | 50,003 | 94,587,329 | 72,172,800 | 5,541,964 | 7 | 60.627 |
| 6 · d3 | 1 | 50,004 | 1,216,179 | 1,280 | 27,702,668 | 6 | 60.105 |
| 7 · d1 | 10,003 | 50,005 | 18,160,389 | 11,644,800 | 22,162,548 | 7 | 60.196 |

Counts are after each create. “Names in all” counts the workload files. The view also includes the directory names in the root, shown in the positions column below. Step 6 created a directory and its first file together. It added five new files to the view and replaced six existing files. Only the latter count as replacements.

The tracker also listed the E0 shared cluster on both hosts. Both were shared throughout. I2 staging used the hosts during the idle interval, and the I2 cluster started after I3 stopped. Only I3's member 1 was traced.

## What the publications changed

| Step | Index positions including root entries | New or replaced name indexes | Files added | Files kept | pwrite64 calls | Checkpoint stage, ms |
| --- | --- | --- | --- | --- | --- | --- |
| 2 | 10,002 | 0a05.n | 0 | 4 | 1,413 | 127 |
| 4 | 50,004 | 0a05.n | 0 | 9 | 1,413 | 128 |
| 5 | 50,005 | 006c.n | 0 | 9 | 5,864 | 497 |
| 6 | 50,007 | 0001.n, 0f57.n | 5 | 10 | 18 | 15 |
| 7 | 50,008 | 0a05.n | 0 | 14 | 1,413 | 116 |

Across steps 2 and 4 the workload grew from 10,001 to 50,002 names, but the writes grew by only 1,170 bytes. The next create in d1, at step 7, added the same 1,170 bytes to the publication size. With nearly identical total populations, step 5 wrote 5.21 times what step 4 wrote. At step 6 the manifest alone accounted for 1,212,544 of 1,216,179 bytes. The root and d3 indexes changed while the d1 and d2 indexes were kept.

The roughly one-minute delay includes waiting for publication. The checkpoint log reported 15–497 ms for the work itself. The two changes at steps 6 and 7 finished 600.015240 seconds apart on the writer's monotonic clock.

## Method and commands

EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once with the verified binaries retained from F through H. Ports 24280–24282. One mount and one serial writer. As in [H4](../astra-next-20261230h/h4-quiet-hour.md), I used the retained probe-capable member binary with the gate absent and set `EFS_QUERY_STAGE_TRACE=1` only on member 1. I filled d1 with 10,000 empty files at step 1 and d2 with 40,000 at step 3. These were preparation steps. I waited after every step until the current view contained one eight-byte name-index position per file and per directory.

For each measured step, the trace began before the change. I measured from the server supervisor receiving the writer's post-close notification until successful completion of the rename that published `current.new`. This keeps both endpoints on the same clock, excluding the notification's travel time. The first publication in each trace contained every expected name. I checked that each trace had a single cut, one successful checkpoint and one new view. I independently re-read all five traces, joined unfinished calls, checked every byte total and matched each new index length to its write count.

Catalogue bytes sum successful writes under the new view, including overwritten bytes. Temporary bytes follow H4's `.tmp` convention. A separate 312-byte `.copy` write on steps 2, 4, 5 and 7 counts toward the total only. Kept files have the same name and inode as in the prior view. Replaced files retained their name and changed inode. These are logical bytes on one member, with no estimate of device-level amplification or cluster-wide totals.

These are the original driver commands on the Mac. The four saved scripts per run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nexti/series.py view >nexti/view.log 2>&1
```

The supervisor issued the following commands on fcstor012.

```sh
strace -f -y -ttt -T -s 0 -e trace=write,writev,pwrite64,pwritev,pwritev2,rename,renameat,renameat2,mkdir,mkdirat,copy_file_range,sendfile -o /data1/05/astra-i-view-20261230i/step2.trace -p 4143129
strace -f -y -ttt -T -s 0 -e trace=write,writev,pwrite64,pwritev,pwritev2,rename,renameat,renameat2,mkdir,mkdirat,copy_file_range,sendfile -o /data1/05/astra-i-view-20261230i/step4.trace -p 4143129
strace -f -y -ttt -T -s 0 -e trace=write,writev,pwrite64,pwritev,pwritev2,rename,renameat,renameat2,mkdir,mkdirat,copy_file_range,sendfile -o /data1/05/astra-i-view-20261230i/step5.trace -p 4143129
strace -f -y -ttt -T -s 0 -e trace=write,writev,pwrite64,pwritev,pwritev2,rename,renameat,renameat2,mkdir,mkdirat,copy_file_range,sendfile -o /data1/05/astra-i-view-20261230i/step6.trace -p 4143129
strace -f -y -ttt -T -s 0 -e trace=write,writev,pwrite64,pwritev,pwritev2,rename,renameat,renameat2,mkdir,mkdirat,copy_file_range,sendfile -o /data1/05/astra-i-view-20261230i/step7.trace -p 4143129
```

The verification and reduction used the saved runs.

```sh
python3 -B nexti/remote.py fcstor012 verify-views
python3 -B nexti/views.py
python3 -B nexti/report3.py
```
