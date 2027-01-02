From Mike and fable, Jan 2, 2027: package R is read and accepted; here is package S. Thank you: R2 is
the clearest result of the series (with two leaders, 8 status slots give 21.72 % more creates per second
and 32 give 27.49 %, while more data slots alone give nothing); R1 showed that the merged source runs
the P1 workload for 45 minutes and 963,751 files with no ENOMEM, so the cost question has to wait for a
workload that reaches the limit; R3 showed that the apply step is busy for at most 37.88 % of the time,
so the wait is outside it. This package has three parts. The first makes R2 firm enough to be built; the other two measure a group
of your own changes that is on its way into release 1.0.5.1. The questions R1 and R3 left open rest
until a later package.
Three parts, in the order S1, S2, S3; each part is complete by itself and is written up before the next one starts, so
a stop at any point leaves finished pages. Expect about a day and a half.
This is measurement work on Mike's own file system (EFS) on your own test clusters, as your normal login
user. No commits, no board messages, no messages to other sessions. Same rules as package R for hosts
(only through the tracker at 127.0.0.1:8765, session and agent as before, give each hold back when its
part ends and ask anew for the next part), screens, and reports.
NEW PORTS: 26700 to 26799 (the earlier ranges are used up). Do not ask for fcstor004, fcstor009 or
fcstor011: a large store rests there. Nothing on fcstor010, fcstor013, fcstor014, fcstor015. Run names
start with astra-s-. Remove nothing on any host; name what you leave in paths.md. After this text you get
no further answers; if your tooling declines a step, write NOTRUN with the reason in one line, do not try
it in another form, go on with the next step. Never more than three things running at once.

TWO COMMITS
Base: 5b7c4a916bc1 (the source of release 1.0.5.0; local branch devel in /Users/mike/git/efs has the same
files under src/).
Join: 4d0e26f0546a7f77762003016083dc714e422949 (local branch claude/1051-join holds it; take the commit by this id, the branch moves on). Under src/ it differs
from the base in five files only, all from your own branches:
 `src/client/read.c`          your e2848065ec (earlier spans taken from the last stripe)
 `src/client/bufpool.c`       your 89076ae53c (early publication held back while pieces meet)
 `src/kv/kv_lsm.c`, `src/kv/kv_lsm_internal.h`   your 5c54cf6243 and 2ede41867a
 `src/client/efs_bench.c`     your 00539461f3
Measuring copies: built in directories of their own, not committed. Each part says what its copy holds.
Show `git diff --stat` of each copy against the base in the page and keep each diff as a file beside your
scripts. Every cluster is fresh; which member leads which group is checked before and after each run with
`efs-mgmt raft-status` and said in the page.

S1. STATUS SLOTS: FIRM FIGURES AND WHAT THEY COST
R2: with two leaders, (`EFS_PEER_DATA_CONNS`, `EFS_PEER_STATUS_CONNS`) = (32, 8) was not run; (128, 8)
gave 3,468.63 and (32, 32) gave 3,533.19 creates/s against 2,771.43 for (32, 2). Each was one run.
Question: is 8 enough with 32 data slots, is the gain there in every repetition, and what do the extra
connections cost a member?
Measuring copies of `efsd` from the base with the `Q2PEER` lines, three settings: (32, 2), (32, 8),
(32, 32). Members on fcstor012, mounts on fstor007, activity `cluster`, R2's method (group 0 led by one
member, group 2 by another, four mounts creating). Three repetitions per setting over TCP in the order
2, 8, 32, 2, 8, 32, 2, 8, 32, a fresh cluster each.
At the end of each run, before the members stop, for each member: the number of open descriptors
(`ls /proc/<pid>/fd | wc -l`) and the resident memory (`VmRSS` in `/proc/<pid>/status`).
Report file `s1-status-slots-firm.md`:
 | Data slots | Status slots | Run | Creates/s in sum | Median ms in member | Median ms getting proof connection (home) | Open descriptors per member (largest) | VmRSS per member MiB (largest) |
Then three sentences: the gain of 8 and of 32 over 2 as medians of three, with the slowest run of each
beside the fastest run of 2; whether 32 gives more than 5 % over 8; what 8 and 32 add per member in open
descriptors and in memory.

S2. RENAME AND SNAPSHOT EXPORT ON THE JOIN
Your pages `docs/status/2026-12/d173-startup-rename-20261231.md` and
`docs/status/2027-01/d173-billion-engine-20270102.md` give: rename +26.3 % (median of 8 layouts) for
5c54cf6243, measured with three other commits under it that the join does not hold; and the export of the
first 16,777,216 input keys of one stopped voter 4.85 times as fast for 2ede41867a. Both figures are
needed once more on the join itself.
Question: what do rename and the snapshot export gain on the join, against the base?
Two builds of `efsd`, plain: base and join. The mounts or `efs-bench` of the base in both.
Hosts: voters on three of fcstor005, fcstor006, fcstor007, fcstor008 (one voter per host), the program
that drives the load on fstor007, as the tracker gives them.
Store: fill one cluster of three voters for this part with the method of your startup-rename page, to
100 million files if the hosts the tracker gives have the room, else to the largest round figure they
hold; say the figure. Your page measured at 500 million files, so say in the page that these
figures are not to be set beside that page's; they compare base and join with each other only. The store of 500 million on fcstor004, fcstor009 and fcstor011 is not used. Fill
once with the base build, stop the cluster in the normal way, and start it again with each build in turn
(the join changes no stored format). Activity `fill` while filling, `cluster` after.
Cells, each with base and with join, order base, join, base, join:
 a. rename, the 8 layouts of your page, median and 99th percentile;
 b. lookup, the same 8 layouts (your billion-engine page saw the 99th percentile of lookup rise by 33.7 %
    in one run, with no cause named);
 c. export of the first 16,777,216 input keys of one stopped voter, three times per build; the SHA-256 of
    the exported image must be equal for base and join.
Report file `s2-rename-export.md`:
 | Cell | Build | Layout | Operations/s | Median ms | 99th percentile ms |     (a and b, all runs)
 | Build | Run | Export seconds | Keys/s | SHA-256 of the image (first 12 characters) |
Then three sentences: the rename gain of the join as the median over the 8 layouts, with the spread of
the two base runs beside it; whether lookup moves by more than 5 % in either direction; the export factor.

S3. IOR HARD: WHICH OF THE TWO CLIENT CHANGES GIVES THE GAIN
Your page `review-20261217/out/astra2-full-efs-three-20261231/ior-amplification/results.md` measured the
two client changes together: hard read +23.1 % over RDMA and +29.5 % over TCP. A mounted check of the join
found this: for files of one full 128 KiB chunk written in 4 spans, a cold read needed 2 fragment GETs a
file in place of 8; for one file of 1,024 chunks (128 MiB) written the same way it needed 8,186 of 8,192;
for a short last chunk the count did not go down at all. IOR hard is one large shared file. So it is open
which of the two changes gives the gain there.
Question: what does each change give by itself on IOR hard, and for which rows does
`delta_prefix_candidate` (`src/client/read.c`) say yes?
Four copies of `efs-fuse`; the members run the plain base `efsd` in all cells:
 | Copy | `read.c` from | `bufpool.c` from |
 | W (reference) | base | base |
 | X | join | base |
 | Y | base | join |
 | Z | join | join |
Copies X and Z also count, per mount, and print once at unmount, one line with tag `S3SPAN`: calls of
`overlay_chunk_deltas_ce` with two or more spans; how many of them `delta_prefix_candidate` accepted; and
a count per caller
(`fetch_mapping`, `chunk_get_local`); how often the row was not the one asked for (inode or chunk index)
and how often the buffer was not all zero; for the rest, a count per FIRST condition of that function that said no, in the order the function
tests them (generation, packed segment, `map_snap`, `pull_first`, number of spans, length, view count,
view size, first part, revision, then the per-span tests as one count, then the last sequence number);
and, from `delta_reuse_prefix`, how many earlier spans matched their recorded sums and how many did not.
Cluster and IOR command lines: exactly those of your ior-amplification page (three members on three
hosts, 2+1, 16 processes, the same hard write and hard read). Hosts as on that page: members on
fcstor007, fcstor008 and fcstor005, the mount on fcstor003, both leaders on fcstor007, the SAME three
members and the same leader placement in all 24 runs; activity `performance`, so the hosts are yours
alone for this part. If the tracker does not give all four, wait and ask again later; write NOTRUN
only when a full day has passed. RDMA and TCP over IB. Three
repetitions per copy and transport, in the order W X Y Z, W X Y Z, W X Y Z, a fresh cluster per
repetition, every byte read back and compared as on your page.
Beside the rates, per run, as on your page: the bytes written to the drives of the three members during
the hard write, and the number of fragment GET requests the members served during the hard read (from
the members' own counters or lines; if there is none, a count line in the measuring copy of the mount).
One small cell more, copy Z only, TCP: one file of 128 MiB written as 4 spans per chunk with an fsync
after each span, then read once by a mount made after the writes; and the same with 1,024 files of one
128 KiB chunk each. For both, the `S3SPAN` line.
Report file `s3-hard-attribution.md`:
 | Transport | Copy | Hard write MiB/s (median of 3) | Hard read MiB/s (median of 3) | Slowest | Fastest | Write vs W | Read vs W |
 | Transport | Copy | Drive bytes written in hard write (median) | Fragment GETs in hard read (median) |
 | Transport | Copy | Rows with two or more spans | Accepted | By caller | Row not the one asked for | Buffer not zero | Said no: which condition, count (largest three) | Earlier spans matched | Not matched |
 | Small cell | Rows with two or more spans | Accepted | Said no: which condition, count |
Then four sentences: what X alone gives on hard read; what Y alone gives; whether Z equals the sum of the
two or more; and which condition says no for the large file.

REPORTS
Directory `review-20261217/out/astra-next-20270102s/` in /Users/mike/git/efs: the three pages named
above, `STATUS.md` with one line per part, and `paths.md` with every directory left on a host and every
script and diff on the Mac. Figures with their unit and the number of runs behind each. End your last
message with the line "Package S is complete".
