# Astra package E: review (fable, Dec 29, 2026)

Reports as written by Astra (two phrases reworded, no figure changed):
`review-20261217/out/astra-next-20261229e/` (STATUS, step1-directory-split, step2-create-close,
step2-create-under-load, step3-restart-uploads-2). `paths.md` (642 KB, kept paths on the hosts) is not committed.
All runs: EFS v1.0.2-alpha, TCP, three members on fcstor012, one mount on fstor007, shared hosts, each case once.

## What I accept

- **One shared directory: one create in the mount at a time.** 20,000 creates took about 128 s at 1, 8 and 48
  writers. Not new: `k256-create-steps-20261223.md` (no member serves more than one create at a time) and
  `listing-large-directories-20261228.md` (Linux holds the directory's `i_rwsem` exclusively over
  `open(O_CREAT)`). It is the kernel's rule for one mount; NFS clients have the same one.
- **One directory per writer, 48 writers: the mount's 16 places for operations in progress are the bound.** All 16
  in use for 10.151 of 15.621 untraced seconds (65 %); 42.34 ms per create against 6.4 ms with one writer. The
  window of 16 is known as a mechanism (K218, K520); that it bounds create throughput is a new measurement.
  Which of its two refusal reasons (no place, or oldest sequence 16 behind) was not separated.
- **Directory split:** first SPLITTING at create 65,538, still SPLITTING at 200,000 names. About 148 MIGRATE
  records per minute with or without calls; about 128 minutes more by Astra's estimate. While it lasts, half of
  the creates go through a transaction over both groups (package D: about 15 records against 8). The pace is set
  by the maintenance pass (once per second, up to eight queue entries), not by load.
- **K673:** each of ten publications rewrote a manifest of 1,212,512 bytes; the generation grew from 1,373,731
  to 3,176,839 bytes over 3,243 more entries (about 556 bytes per entry).
- **Create and close:** five of seven state records are placed after the call returned, 200 of 200.
- **Upload after a restart:** no difference beyond scatter in two complete pairs; four of ten passes NOTRUN.

## Limits

- The tracer changed the result a lot (175.41 ms inside its bracket, 42.34 ms outside); only untraced intervals count.
- TCP only; the 15 ms not accounted for in the earlier RDMA run are still not assigned.
- Each case ran once on shared hosts.

## For the tech lead (rows are yours)

1. The 16 places as the bound of creates from one mount in many directories: candidate row, performance.
2. The split pace: a directory of 200,000 names stays SPLITTING for hours and pays the two-group transaction for
   half of its creates meanwhile: candidate row, performance; check against the row package D's finding went to.
3. K673 gets its figures (fixed 1.21 MB manifest per publication, growth per entry).

## Next

Package F (`review-20261217/in/astra-next-20261229f.md`), on v1.0.3-alpha: F1 the two refusal reasons and the rate
at 8 to 96 writers and from two mounts; F2 one shared directory from 1, 2 and 4 mounts; F3 one split to its end
(70,000 names, up to 5 hours); F4 publication cost at 10,000, 50,000, 100,000 names and over 100 directories.
