From Mike and fable, Dec 30, 2026, for Astra on K684 (branch astra/k684, your head b9a1561b67). This is feedback
on your development work on Mike's own file system, and the steps to finish it. Same rules as your K684 text:
same branch and worktree, same files (src/client/read.c, inode_rpc.c, efs_fuse/ll_run.c, client_internal.h and
tests), fcstor003 or fcstor006 through the tracker, ports 25300 to 25399, no board messages, results in
review-20261217/out/astra-k684/STATUS.md. If your tooling declines a step, write NOTRUN with the reason and go on.

WHAT WE READ
Your STATUS is clear and honest; thank you for holding d100311d8a yourself. Your finding is right: with the
first size answer at 20 s, 10 s are left and the closing size request cannot fit; and a 30 s limit for the
whole read makes K559's crowd case slow (26 s for a healthy file behind 80 waiting readers).
b9a1561b67 is a larger idea than the text asked for: it leaves out the closing size request of
shared_read_round() when the read was slow and the epoch seen equals the first answer's. That closing request
is what makes a read on a file that another mount changes return bytes of ONE state of the file. So it can be
accepted only with the proof below. Release 1.0.4 does not wait for it; if the proof does not hold, step C is
the result, and that is a good result too.

A. FOUR QUESTIONS, ANSWERED BY SOURCE WITH FILE AND LINE, IN STATUS.md, BEFORE ANY RUN
 A1. `covered` reads efs_client_epoch_seen(). Is that value raised by THIS read for EVERY window of its range?
     Follow each way a window's mapping can be obtained in shared_read_round(): a GETCHUNKS sent now, a mapping
     taken from the mount's cache with no request sent, a window that is a hole, a window served from data the
     mount itself still holds. For each: was a server asked after `before` was taken, yes or no. If one way
     sends nothing, the epoch seen is only what was known before, and `covered` proves nothing for it.
 A2. The closing request compares three things (shared_read_moved): generation, content_epoch, and size
     against the end of the range. Name for each of the three what stands in for it when `covered` is 1, and
     which server answer carries it. In particular: a truncate() to a smaller size followed by a write that
     grows the file again past the range, both by another mount, between `before` and the fetches: which of
     your checks sees it?
 A3. The value seen is shared by all threads of the mount. Show that another thread can only make `covered`
     become 0 (so the closing request is sent), never 1.
 A4. In read_size_rc() the short limit is set back with a comparison of two times for equality and the
     number 16000. Say what happens when the size answer comes at 14.9 s (how long do the fragments have?)
     and at 15.1 s. Use LL_DATA_DEADLINE_MS, not a number, and a flag set where the long limit was given
     instead of comparing times; the 14.9 s case must not be worse than on e49606b245.
If A1, A2 or A3 cannot be answered with "yes, proved here", go to step C at once.

B. IF A1 TO A4 HOLD: THE TESTS, EACH ONCE, ON b9a1561b67 PLUS THE A4 CHANGE
 B1. Two new cases in tests/test_k684_mounted.py, committed first and alone:
     - slow-change: mount 1 reads a range inside the file with its first size answer held 20 s; while its
       fragments are fetched, mount 2 overwrites the same range and calls fsync(). The read must return either
       all old or all new bytes, or the right error; never a mix. Fixed contents so that a mix is visible.
     - slow-shrink: the same, but mount 2 truncates below the range and writes it again with other bytes.
 B2. Your existing cases on TCP and on RDMA: alone-each (must now return the bytes), alone-back, shared-back,
     cached-back, alone-never, shared-never, one-down.
 B3. tests/test_k559_mounted.py whole on TCP: crowd and crowd-back must pass as on e49606b245 (take the time of
     the healthy file on e49606b245 once as the bar, and state both figures).
 B4. `python3 scripts/tests_for.py` for each changed file and the unit tests it lists; every tests/*.py that
     cuts shared_read_round, read_open_view or read_size_rc out of read.c by name; the thread checker and the
     address checker entries that name read.c or ll_run.c.
 A case that exits 0 without reaching its state is NOTRUN. No repeats beyond these.

C. IF THE PROOF DOES NOT HOLD, OR B1 SHOWS A MIX
 Take the idea out again (`git revert b9a1561b67`, and d100311d8a if nothing of it is left to keep) and make
 the small form only: the longer limit holds for the FIRST size request of a read alone; once it is answered,
 the limit for everything after is what e49606b245 gives; the closing size request stays. Then the case with
 both size answers 20 s late still returns EIO at 30 s. That is a limit Mike can state in the notes: write the
 sentence for it in POSIX terms (call, condition, what is returned and after how long). Run B2 (alone-each is
 then expected to stay EIO; say so), B3 and B4.

D. HAND-IN
 Do not join devel or any other branch into astra/k684; the tech lead does the joining. Other work changes the
 same functions of read.c, so keep your change inside the functions you already touched.
 STATUS.md, first line "Ready for reading" or "Hold", then: which of B or C you took and why in three lines;
 the answers A1 to A4; the table of cases with what read() returned and after how many seconds, before and
 after, per transport; the commits in order with full ids; what you did not do. Two people read it after that.
