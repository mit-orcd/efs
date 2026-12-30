# Astra's package D, reviewed (fable, Dec 29, 2026)

EFS 1.0.2 (`4cdd730c418f`), three members on fcstor012, one mount on fstor007, both hosts shared, TCP, one thread.
Reports: `review-20261217/out/astra-next-20261229d/` (five files, committed with this page; nine phrases reworded
by me, no figure, path, command or identifier changed). Nothing was re-run by me. Next: package E,
`review-20261217/in/astra-next-20261229e.md`.

## What I agree with

1. **Create and close costs 8.0 replicated records; 7.0 of them keep open-file state** (per call: lease edge 2.0,
   delegate 1.0, delegation mirror 2.0, delegation sync 2.0), 1 creates name and inode. An exclusive open alone is
   4.0, the close 4.0. mkdir 1.0, unlink 1.0, rename 9.0 (6 prepares, decide, resolve, retire), 4 KiB append 9.4,
   pwrite with fsync 3.1. Each from one window of 2,000 calls, reconciled to the applied indexes.
2. **In a directory past the spread threshold, half of the creates and unlinks go through a transaction over both
   metadata groups**: 1,000 direct CREATE records for 2,000 creates, about 15.1 records per create against 8.4 in a
   small directory; unlink 6.2 against 1.1. This was unchanged after 30 minutes without calls and after 20,000 more
   creates (15.07, 15.05, 15.11). This is the steady cost behind [K633](../k/K633.md), not the catalogue: the three
   large samples had no catalogue writes at all.
3. **The source has the branch that fits it.** Read by me at the tag, `src/server/raft_host.c` `host_create_ex`
   22746-22750: a create goes by a transaction when the layout is HASHED or SPLITTING, the name's lane is in the
   other group, and the lane was never used or the layout is SPLITTING. A directory that stays SPLITTING would give
   exactly one half. Whether it stays there, and why the split does not end, is NOT shown yet; package E step 1.
4. **For unlink in the large directory the extra time is waiting for replies** (about 99 % of the profiled gap), so
   the mount's own work is not the cause. The mount's share alone stays unmeasured (the profile cannot separate it).
5. **[K391](../k/K391.md): no cost that grows with the number of stores is shown.** After a restart the median
   upload rate was 9.1 % lower with 1 store and 7.6 % lower with 12; the five pairs scatter from -218 to +238 ms
   and the leaders differed from pass to pass. With one store there is no search over stores at all, so the
   difference, if real, is not the row's cause.

## What I do not take over

- The restart difference as a finding: not outside the scatter. Package E step 3 repeats it with the leaders equal.
- "Append 9.4 against 10.5 in package C": different windows; neither is wrong, neither is the figure for the row
  until one window has its types named and its fsync inside.

## For the rows (the tech lead's)

- K633: cause candidate "the directory stays in the SPLITTING layout, so every create in a lane of the other group
  is a two-group transaction"; half of the calls, about 7 more records each call on average. Not a repair yet.
- K391: the per-store part is not confirmed on 1.0.2 at 1 and 12 stores.
- The 8 records per create are NOT new (corrected the same day, after the tech lead's note): the page
  [creates48-commands-20261225.md](creates48-commands-20261225.md) had them from source and kept logs, and it answers
  which the program waits for: two, the CREATE and the open step; the other six are waited for by nobody on an empty
  file. Package D confirms the count on 1.0.2. All steps named there together bring 1.3 to 2 times and do not reach
  the NFS goal. What is not known is where 15 of the 19.9 ms of a create with 48 writers go; package E step 2 was
  changed to measure that, and the bytes per catalogue publication (K673).
