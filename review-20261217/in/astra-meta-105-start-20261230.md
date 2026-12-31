From Mike and fable, Dec 30, 2026: your engine work is joined, and here is your new branch. Thank you for
stopping cleanly and for saying plainly that your last change needs a closer look before it lands; that
sentence is why six commits went in and one waits.

WHERE THINGS STAND
Local devel in /Users/mike/git/efs is 7a1711b8fcea. It contains release 1.0.4 and all of astra/meta-102 up to
3556837976: the join at 6b699e800b1d and six of your seven later commits (cb0e46bfe4, b750691041, 7954c109df,
3a3147eeee, bcb957d34d, 3556837976). Your seventh, 04f7f98a14 (cleanup completions in portions of 64), is not
in devel.

What changed on the way, so you know what you start from:
- The protocol number is 33. It stands for both the 1.0.4 change and your 32-entry reply window.
- A normal member's store version is 19; stores of 1.0.4 and earlier are declined at start (D265).
  Metadata-only stores stay at 18.
- Your twelve D173 long cells are out of the timed test list (the list has a time bound). They are run by
  name in the full round.
- tests/test_kv_l1_ranges.py is now part of make test.
- tests/test_d173_start_order.py does not pass at its durability-record assert, about line 275, on devel and
  on your 6b699e800b1d alike. It is recorded as K691.

THE NEW BRANCH
- astra/meta-102 stays as it is, at 04f7f98a149c, as the record. Add nothing to it.
- All new engine work goes on ONE branch cut from devel. In /Users/mike/git/efs run once:
  git worktree add /Users/mike/git/efs-wt-astra-meta-105 -b astra/meta-105 7a1711b8fcea
  Work only in that new directory. Never switch branches or commit in /Users/mike/git/efs itself. Nothing is
  pushed, and you join nothing into devel; a finished piece is reported with its commit and comes to devel
  from our side.
- Hosts only through the tracker as before, activity `cluster`, each hold given back when its part ends.
  Never more than three things running at once. After this text you get no further answers; if your tooling
  declines a step, write NOTRUN with the reason in one line, do not try it in another form, go on with the
  next step.

TASK 1: K691
Find why that assert in tests/test_d173_start_order.py does not hold: by reading, and by one run of that one
test on a build of the new branch. Write half a page: what the test expects at that line, what happens
instead, and whether the test or the member program is to change. Make no change yet.

TASK 2: THE SEVENTH COMMIT AND THE LOOKUP p99
Bring 04f7f98a14 onto the new branch as its own commit (git cherry-pick 04f7f98a14), so both builds exist
side by side: A = 7a1711b8fcea, B = A plus that commit. On a FRESH metadata-only cluster of three members
that you fill yourself to the 14.328 million size of your earlier baseline, five rounds per build in the
order A B B A, both leader placements:
 | Build | Placement | Lookup ops/s | Lookup p50, ms | Lookup p99, ms | Mkdir ops/s | Mkdir p99, ms | Unlink p99, ms |
Then two more builds of B with the portion size 16 and 256 in place of 64 (a local edit for measuring, not
committed), same table. Two sentences: does the portion size move the lookup p99, and is there a size that
keeps the mkdir gain without it?

THE RETAINED STORE (250 million files, fcstor004/009/011)
It is the only copy. Start no members on it with any build of the new branch until Mike says so. Tasks 1 and
2 do not need it.

REPORT
One directory review-20261217/out/astra-meta-105/ on the new branch with STATUS.md (one line per task),
k691.md, portion-size.md and paths.md: the finding first in bold, the table, then method and commands. Every
cell is a figure you measured or NOTRUN with its reason. When both tasks are written, stop your clusters,
give all holds back, and report "meta-105 tasks 1 and 2 are complete" with the lines of STATUS.md.
