From Mike and fable, Jan 1, 2027: the after-TRIM series is read and kept. Thank you: the drive finding
explains the slow slot, and Mike has decided that the code of `astra/ior-write-path-20261231` goes into
release 1.0.5.0. Before it goes in, Mike wants the gain of the code itself confirmed on drives in their
present healthy state. So far the two effects are mixed: the before and after TRIM figures use the same
binaries, and the earlier comparison with the base (0.74 to 1.17 GB/s TCP, 0.80 to 1.30 GB/s RDMA easy
write) ran before the drives were trimmed. This text asks for ONE matched series that separates them.
It is complete by itself; after it you get no further answers. Expect about three hours.
This is measurement work on Mike's own file system (EFS) on your own test clusters, as your normal login
user. No product change. Same rules as your slot 09 series: hosts only through the tracker at
127.0.0.1:8765 with session and agent as before, activity `performance` for the three members (exclusive)
and a separate mount on fcstor003, ports 26351 to 26353, screens, one active cluster at a time, every
hold given back at the end. Nothing on fcstor010. Do not ask for fcstor004, fcstor009 or fcstor011.
Remove nothing on any host; name what you leave in paths.md. If your tooling declines a step, write
NOTRUN with the reason in one line, do not try it in another form, go on with the next step.

C1. THE DRIVES FIRST
Members and slots: fcstor007 slot 09, fcstor008 slot 06, fcstor005 slot 06 (the three that gave about
4 GB/s in your direct writes). Before the first suite and after the last one, on each of the three:
the state of `fstrim.service` as in your after-TRIM method (read only), and one 10 GiB direct write with
your `direct.py`.
 | Host | Slot | Device | Direct MB/s before the suites | Direct MB/s after the suites | Last TRIM finished (UTC) |
If a direct write before the suites is under 3,000 MB/s on any of the three, write that down, pick for
that host the fastest of its slots 06, 07, 09 instead, and say so in the page. Ask nobody to run TRIM.

C2. THE MATCHED SERIES
Two builds, both with the standard production settings and your a04 recipe (128 KiB chunks, 2+1, 16 ranks,
eight storage writers per member, 128/256 MiB mount limits, both leaders on fcstor007, RDMA on mlx5_2
first, then TCP over IB on ibs1f0, a fresh cluster for each transport):
 base      = `7a1711b8fcea05ed47955c56dbe278e2334f2167` (the commit your branch starts from; the source
             of devel today)
 candidate = `15c3066e45ef5a2ca0432aed5d53b48970ea057b` (the binaries of your after-TRIM series; check
             them with `sha256sum -c binary.sha256`)
Four suites in this order: base, candidate, base, candidate. Each suite: three IOR repetitions per
transport of easy write, easy read, hard write, hard read, as in your slot 09 method (write and read
separate, a fresh mount before each read, every byte checked after the timed reads), one efs-bench
write and read pair at 1 and 8 workers, and the device sampler on. No mixed workload, no other arms,
no tuned limits.
 | Transport | Case | Base 1 | Candidate 1 | Base 2 | Candidate 2 | Candidate median of 6 vs base median of 6 |
   (MiB/s, each cell the median of its three repetitions, wall time from MPI launch to exit; eight lines)
 | Transport | Case | Slowest candidate repetition | Fastest base repetition | Candidate slower anywhere? |
   (eight lines; yes when any candidate repetition is below any base repetition)
 | Suite | Transport | Member | Mean block write ms | Device busy % | Physical write MiB/s |
   (easy write windows only)
If the base of `7a1711b8fcea` does not start with your driver as it is (the protocol numbers differ
between the two builds, so every suite needs its own servers AND its own mount program from the same
build), say what you changed in the driver, in one line.

C3. THREE SENTENCES AND ONE LINE FOR THE RELEASE NOTES
Three sentences: which of the four cases are faster with the candidate on both transports in both
pairs, which are slower or unchanged, and how far easy write is from 2.00 GB/s (1,907.35 MiB/s) now.
Then one line per case for the release notes, in this exact form, with figures from the first table:
 `<case>, <transport>: <base median> -> <candidate median> MiB/s (<change> %), 3 members, 16 ranks, 128 KiB chunks`

REPORT
Directory `review-20261217/out/astra2-full-efs-three-20261231/ior-confirm/` on your branch
`astra/ior-write-path-20261231`: `results.md` (the tables and sentences above), `methods.md` (commands,
run names, ports, slots, both binary sums), `comparison.csv` (every repetition), `paths.md`. Commit these
files on that branch as one commit, as you did for the after-TRIM series; change no source file. At the
end all clusters are stopped in the normal way, all mounts detached, all tracker holds returned; then
stop and tell Mike "The matched series is complete" with the new commit and the release-notes lines.
