# A · K633 · Large directory creation and lookup

[Board #858](http://127.0.0.1:8765/ui/board/858) · EFS 1.0.1 · `156e831bb7bdf2d3337ff3c8cca1f2d0e9835943`

Before the threshold, 63 untraced batches through 65,000 averaged **153.24 files/s**. Files 65,001–66,000 ran at **124.99**. The next 131 untraced batches averaged **89.06**, and the last ten untraced batches averaged **87.97 files/s**.

The fastest later batch reached **99.62 files/s** at 78,001–79,000. Of the 131 later batches, 0 reached the pre-threshold average. The rate never recovered to that average.

## A1 · One writer through 200,000 files

One writer opened each new name with `O_WRONLY | O_CREAT | O_EXCL` and closed it without writing. Each row spans 1,000 files. In the five marked batches, the first 500 creates were traced. The time combines the two half batches and excludes attaching, detaching and writing timing logs. The rate comparison excludes each mixed batch in full. Other rates use 1,000 divided by measured seconds. Period averages weight by elapsed time.

| Files through | Batch s | Files/s |
| --- | --- | --- |
| 1,000 | 7.009276 | 142.67 |
| 2,000 | 6.958554 | 143.71 |
| 3,000 | 6.631523 | 150.79 |
| 4,000 | 6.032142 | 165.78 |
| 5,000 | 6.075057 | 164.61 |
| 6,000 | 6.002262 | 166.60 |
| 7,000 | 6.856100 | 145.86 |
| 8,000 | 7.169063 | 139.49 |
| 9,000 | 6.939499 | 144.10 |
| 10,000 | 6.016282 | 166.22 |
| 11,000 | 6.317964 | NOTRUN (500 traced, excluded) |
| 12,000 | 6.009295 | 166.41 |
| 13,000 | 6.650720 | 150.36 |
| 14,000 | 7.116740 | 140.51 |
| 15,000 | 7.039567 | 142.05 |
| 16,000 | 6.086872 | 164.29 |
| 17,000 | 6.086343 | 164.30 |
| 18,000 | 6.046532 | 165.38 |
| 19,000 | 6.530363 | 153.13 |
| 20,000 | 7.165343 | 139.56 |
| 21,000 | 7.125786 | 140.34 |
| 22,000 | 6.194312 | 161.44 |
| 23,000 | 6.128905 | 163.16 |
| 24,000 | 6.086836 | 164.29 |
| 25,000 | 6.436524 | 155.36 |
| 26,000 | 7.127528 | 140.30 |
| 27,000 | 7.106024 | 140.73 |
| 28,000 | 6.354463 | 157.37 |
| 29,000 | 6.056491 | 165.11 |
| 30,000 | 6.164140 | 162.23 |
| 31,000 | 6.199041 | 161.32 |
| 32,000 | 7.141447 | 140.03 |
| 33,000 | 7.150218 | 139.86 |
| 34,000 | 6.562122 | 152.39 |
| 35,000 | 6.065592 | 164.86 |
| 36,000 | 6.080310 | 164.47 |
| 37,000 | 6.113862 | 163.56 |
| 38,000 | 7.150043 | 139.86 |
| 39,000 | 7.133089 | 140.19 |
| 40,000 | 6.787403 | 147.33 |
| 41,000 | 6.038943 | 165.59 |
| 42,000 | 6.051004 | 165.26 |
| 43,000 | 6.072904 | 164.67 |
| 44,000 | 6.881699 | 145.31 |
| 45,000 | 7.155609 | 139.75 |
| 46,000 | 7.026389 | 142.32 |
| 47,000 | 6.066728 | 164.83 |
| 48,000 | 6.048170 | 165.34 |
| 49,000 | 6.015014 | 166.25 |
| 50,000 | 6.627339 | 150.89 |
| 51,000 | 7.160750 | 139.65 |
| 52,000 | 7.172938 | 139.41 |
| 53,000 | 6.059306 | 165.04 |
| 54,000 | 6.010043 | 166.39 |
| 55,000 | 6.164085 | 162.23 |
| 56,000 | 6.447017 | 155.11 |
| 57,000 | 7.072468 | 141.39 |
| 58,000 | 7.084922 | 141.14 |
| 59,000 | 6.076473 | 164.57 |
| 60,000 | 5.825702 | 171.65 |
| 61,000 | 6.155792 | NOTRUN (500 traced, excluded) |
| 62,000 | 6.091417 | 164.17 |
| 63,000 | 7.045211 | 141.94 |
| 64,000 | 6.972851 | 143.41 |
| 65,000 | 6.359084 | 157.26 |
| 66,000 | 8.000666 | 124.99 |
| 67,000 | 10.502582 | 95.21 |
| 68,000 | 11.611236 | 86.12 |
| 69,000 | 10.683280 | 93.60 |
| 70,000 | 10.354675 | 96.57 |
| 71,000 | 11.791078 | NOTRUN (500 traced, excluded) |
| 72,000 | 10.936291 | 91.44 |
| 73,000 | 10.473402 | 95.48 |
| 74,000 | 11.583298 | 86.33 |
| 75,000 | 11.078467 | 90.27 |
| 76,000 | 10.767162 | 92.87 |
| 77,000 | 11.573294 | 86.41 |
| 78,000 | 10.922162 | 91.56 |
| 79,000 | 10.037911 | 99.62 |
| 80,000 | 11.495782 | 86.99 |
| 81,000 | 10.996548 | 90.94 |
| 82,000 | 10.478426 | 95.43 |
| 83,000 | 11.779887 | 84.89 |
| 84,000 | 11.110045 | 90.01 |
| 85,000 | 10.240380 | 97.65 |
| 86,000 | 11.661428 | 85.75 |
| 87,000 | 11.611046 | 86.12 |
| 88,000 | 10.640097 | 93.98 |
| 89,000 | 11.589674 | 86.28 |
| 90,000 | 11.469065 | 87.19 |
| 91,000 | 10.575948 | 94.55 |
| 92,000 | 11.958617 | 83.62 |
| 93,000 | 11.712319 | 85.38 |
| 94,000 | 10.936128 | 91.44 |
| 95,000 | 11.788784 | 84.83 |
| 96,000 | 11.727984 | 85.27 |
| 97,000 | 10.797362 | 92.62 |
| 98,000 | 12.018213 | 83.21 |
| 99,000 | 11.923775 | 83.87 |
| 100,000 | 10.890098 | 91.83 |
| 101,000 | 11.508447 | 86.89 |
| 102,000 | 11.387731 | 87.81 |
| 103,000 | 10.263160 | 97.44 |
| 104,000 | 11.099989 | 90.09 |
| 105,000 | 11.419341 | 87.57 |
| 106,000 | 10.144995 | 98.57 |
| 107,000 | 11.217484 | 89.15 |
| 108,000 | 11.699853 | 85.47 |
| 109,000 | 10.310445 | 96.99 |
| 110,000 | 11.209968 | 89.21 |
| 111,000 | 11.435808 | 87.44 |
| 112,000 | 10.343050 | 96.68 |
| 113,000 | 11.218640 | 89.14 |
| 114,000 | 11.911018 | 83.96 |
| 115,000 | 10.540041 | 94.88 |
| 116,000 | 11.267627 | 88.75 |
| 117,000 | 11.880305 | 84.17 |
| 118,000 | 10.667301 | 93.74 |
| 119,000 | 11.614339 | 86.10 |
| 120,000 | 11.862139 | 84.30 |
| 121,000 | 10.850935 | 92.16 |
| 122,000 | 11.473351 | 87.16 |
| 123,000 | 12.160029 | 82.24 |
| 124,000 | 11.147232 | 89.71 |
| 125,000 | 11.396292 | 87.75 |
| 126,000 | 11.452101 | 87.32 |
| 127,000 | 10.267814 | 97.39 |
| 128,000 | 10.832641 | 92.31 |
| 129,000 | 11.589310 | 86.29 |
| 130,000 | 10.650235 | 93.89 |
| 131,000 | 10.977619 | NOTRUN (500 traced, excluded) |
| 132,000 | 11.626917 | 86.01 |
| 133,000 | 10.498721 | 95.25 |
| 134,000 | 10.774777 | 92.81 |
| 135,000 | 11.839464 | 84.46 |
| 136,000 | 10.639146 | 93.99 |
| 137,000 | 10.893385 | 91.80 |
| 138,000 | 11.644725 | 85.88 |
| 139,000 | 10.866338 | 92.03 |
| 140,000 | 11.005049 | 90.87 |
| 141,000 | 12.005619 | 83.29 |
| 142,000 | 11.039524 | 90.58 |
| 143,000 | 11.031995 | 90.65 |
| 144,000 | 11.874386 | 84.21 |
| 145,000 | 11.152967 | 89.66 |
| 146,000 | 11.416140 | 87.60 |
| 147,000 | 12.152687 | 82.29 |
| 148,000 | 11.236891 | 88.99 |
| 149,000 | 11.222001 | 89.11 |
| 150,000 | 12.296652 | 81.32 |
| 151,000 | 11.788018 | 84.83 |
| 152,000 | 11.322309 | 88.32 |
| 153,000 | 11.588692 | 86.29 |
| 154,000 | 10.703077 | 93.43 |
| 155,000 | 10.364779 | 96.48 |
| 156,000 | 11.762321 | 85.02 |
| 157,000 | 10.894971 | 91.79 |
| 158,000 | 10.423822 | 95.93 |
| 159,000 | 11.617497 | 86.08 |
| 160,000 | 10.936188 | 91.44 |
| 161,000 | 10.647872 | 93.92 |
| 162,000 | 11.902944 | 84.01 |
| 163,000 | 11.140931 | 89.76 |
| 164,000 | 10.549095 | 94.79 |
| 165,000 | 11.767976 | 84.98 |
| 166,000 | 11.212398 | 89.19 |
| 167,000 | 10.836521 | 92.28 |
| 168,000 | 11.883979 | 84.15 |
| 169,000 | 11.371633 | 87.94 |
| 170,000 | 10.737309 | 93.13 |
| 171,000 | 11.984311 | 83.44 |
| 172,000 | 11.590849 | 86.27 |
| 173,000 | 10.895262 | 91.78 |
| 174,000 | 12.112323 | 82.56 |
| 175,000 | 11.726828 | 85.27 |
| 176,000 | 10.882907 | 91.89 |
| 177,000 | 12.283093 | 81.41 |
| 178,000 | 12.221063 | 81.83 |
| 179,000 | 11.153161 | 89.66 |
| 180,000 | 11.657604 | 85.78 |
| 181,000 | 11.327986 | 88.28 |
| 182,000 | 10.178408 | 98.25 |
| 183,000 | 11.660604 | 85.76 |
| 184,000 | 11.321221 | 88.33 |
| 185,000 | 10.203154 | 98.01 |
| 186,000 | 11.426768 | 87.51 |
| 187,000 | 11.420506 | 87.56 |
| 188,000 | 10.504570 | 95.20 |
| 189,000 | 11.290921 | 88.57 |
| 190,000 | 11.499660 | 86.96 |
| 191,000 | 10.528642 | NOTRUN (500 traced, excluded) |
| 192,000 | 11.491125 | 87.02 |
| 193,000 | 11.465879 | 87.22 |
| 194,000 | 10.797465 | 92.61 |
| 195,000 | 11.500596 | 86.95 |
| 196,000 | 11.754913 | 85.07 |
| 197,000 | 10.613192 | 94.22 |
| 198,000 | 11.638513 | 85.92 |
| 199,000 | 12.133810 | 82.41 |
| 200,000 | 10.783709 | 92.73 |

## A2 · Request counts and waits on the mount

The mount ran under `strace -f -ttt -T -s 0` for 500 creates at each size. Each trace selected sendmsg, sendto, recvfrom, recvmsg, close and writev. The wait starts when the first successful `sendmsg` returns and ends on the first positive non-peek receive on that socket inside the create window, before reuse or a new send. This measures time to first response data. CPU is the sum of user and system tick deltas for the traced mount in `/proc/PID/stat`. The call count covers the attached window, including any background calls. All three figures include tracing overhead.

| Entries in directory | sendmsg calls per create | Median wait for first answer, ms | Longest, ms | Mount CPU ms per create |
| --- | --- | --- | --- | --- |
| 10,000 | 9.124 | 0.142000 | 5.560000 | 0.7000 |
| 60,000 | 9.124 | 0.133500 | 5.896000 | 0.6000 |
| 70,000 | 9.246 | 0.146000 | 7.004000 | 0.6400 |
| 130,000 | 9.248 | 0.151000 | 2.425000 | 0.6600 |
| 190,000 | 9.248 | 0.151000 | 2.399000 | 0.5800 |

All 2,500 first sends had a matching receive. At both 60,000 and 70,000 entries, exactly 4,496 positive sends fell inside the 500 application calls (8.992 per create). The difference in total sends came from outside those calls. The first-receive medians and the mount CPU time per create changed little while the untraced rate fell.

For comparison, measuring to the last positive receive before the next send, close or end of the create gives these median / longest waits in ms. 10,000 entries — 0.1780 / 5.622, 60,000 entries — 0.1630 / 5.931, 70,000 entries — 0.1770 / 7.045, 130,000 entries — 0.1850 / 2.464, 190,000 entries — 0.1810 / 2.437. These are socket timings. A2 did not decode protocol headers.

- 10,000 entries, 500/500 paired, 4562/4562 sends positive, 4496 in writer windows
- 60,000 entries, 500/500 paired, 4562/4562 sends positive, 4496 in writer windows
- 70,000 entries, 500/500 paired, 4623/4623 sends positive, 4496 in writer windows
- 130,000 entries, 500/500 paired, 4624/4624 sends positive, 4497 in writer windows
- 190,000 entries, 500/500 paired, 4624/4624 sends positive, 4497 in writer windows

## A3 · After 15 minutes idle and after a new mount

The mounted idle interval was 900.100048 s. Each 5,000-file addition has 4,500 untraced creates for rate and 500 traced creates for request count. Neither interval recovered the earlier rate.

| Step | Files/s | sendmsg per create (500 traced) |
| --- | --- | --- |
| After idle | 85.17 | 9.246 |
| After remount | 90.29 | 9.248 |

## A4 · Existing names in two directory sizes

To restore exactly 200,000 names, the writer moved the 10,000 A3 names to `saved-a3` outside the timed window. Each test began on a new mount. The writer made 10,000 `stat` calls on existing names, iterated one full `scandir` listing, then unlinked the same 10,000 names. Time to first name includes opening the directory stream. Directory size comes from the timed listing.

| Directory entries | stat per s | Listing s to first name / total s | unlink per s |
| --- | --- | --- | --- |
| 200,000 | 3869.71 | 0.606981 / 0.739608 | 181.37 |
| 60,000 | 4374.56 | 0.114579 / 0.135150 | 595.37 |

## A5 · Separate run on the leader

The worker checked `efs-mgmt raft-status` on all three members before and after each interval. Member 1 led both groups (0 and 2) in all four checks. `strace -c -f` sums reported syscall seconds across that member’s threads. Each denominator is 2,000 successful creates. The trace includes background work while the separate supervisors coordinate the start and end of each sample. The syscall seconds can overlap across threads and cannot be treated as writer wall time.

| Entries | pwrite64 calls per create | fdatasync calls per create | s in fdatasync per create | All calls per create |
| --- | --- | --- | --- | --- |
| 60,000 | 15.9925 | 12.4865 | 0.010011254 | 992.3080 |
| 70,000 | 35.5460 | 18.4845 | 0.012294157 | 1778.7430 |

At 60,000 entries, member 1 (PID 2874672) logged 31,985 pwrite64 calls, 24,973 fdatasync calls in 20.022508 s, and 1,984,616 total calls. At 70,000 entries, member 1 (PID 2874672) logged 71,092 pwrite64 calls, 36,969 fdatasync calls in 24.588314 s, and 3,557,486 total calls.

## A6 · Source observations only

- **read in the source** — Entry 65,537 changes the parent from `LOCAL` to `SPLITTING`, advances its layout epoch and flags it for migration. `src/meta/meta_apply/create.c:282–286`, `src/meta/dir_layout.c:10–14,27–41`, `include/efs/dir_layout.h:8–12`
- **read in the source** — Create uses the layout and name to choose the entry shard. The directory sequence counter moves from fixed lane zero to a lane selected by name. `src/meta/meta_apply/create.c:161–167,347–355`
- **read in the source** — If a split changed the name’s shard after proposal, apply returns `EFS_ERR_STALE` so a resend can use the new route. `src/meta/meta_apply/create.c:191–195`
- **read in the source** — During `SPLITTING`, a name routed away from the parent’s shard gets a second transaction check on its original key. `src/meta/meta_apply/create.c:70–86,195–197`
- **read in the source** — While splitting, create calls the queue helper again. It locks the queue, checks for a duplicate inode and adds it only if absent and space remains. `src/meta/meta_apply/create.c:287–289`, `include/efs/dir_spread.h:16–21`, `src/meta/dir_spread.c:11–27`
- **read in the source** — For both spread layouts, create records directory timestamps in the name’s lane. It writes the parent inode only when it sets a new bit in `used_shards`. `src/meta/meta_apply/create.c:276–304,331–346`
- **read in the source** — An established `HASHED` lane in another group can use logged parent information and look up the entry directly on its destination shard. `src/meta/meta_apply/create.c:135–153,199–204,495–512`
- **read in the source** — The host’s garbage collector drains the queue separately. The layout can reach `HASHED` once no movable entry or blocking intent remains. `include/efs/dir_spread.h:8–11`, `src/meta/dir_layout.c:273–296,316–340`

## Reproduction and retained files

Normal login `erbmi1`, three private TCP members with 16 GiB per member on drive 07 of `fcstor012`, one private FUSE mount at a time on `fstor007`. Both shared hosts verified the binary manifest in `/home/erbmi1/orcd/scratch/efs/M1-20261228/verified/`. No product changes. Rates are observations on shared hosts. The measurements do not establish a cause for the rate change.

A1–A4 use ports 24280–24282 and A5 uses 24284–24286. Control ports 24283 and 24287 synchronize only the two test supervisors. Run scripts are `cluster.py`, `session.py` and `atest.py` in the run directories. The client logs are `events.jsonl`, `samples.jsonl`, `*.writer.tsv`, `*.waits.tsv`, `*.strace`, `*.fuse.log` and `run.*`. A5 stores copies of the member summaries and Raft status records under `member/`. The CSV is `A-large-directory.csv`. The run roots are `fcstor012:/data1/07/astra-A-20261229/`, `fcstor012:/data1/07/astra-A5-20261229/`, `fstor007:/data1/efs/runs/astra-A-20261229/` and `fstor007:/data1/efs/runs/astra-A5-20261229/`. The full store and mount paths are listed in `next-20261229-paths.md`.
