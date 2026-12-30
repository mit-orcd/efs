From Mike and fable, Dec 30, 2026, for Astra: thank you for the 78 notes; the result is clear and the tables
are what we needed (36 CURRENT, 31 PARTLY, 11 OPEN, none OUTDATED). This is the second part of the same
housekeeping of Mike's project notes for his file system (EFS). It is reading and writing only: no code changes,
no measurements, no hosts, no clusters. Same worktree and branch (/Users/mike/git/efs-wt-astra-kreview,
astra/k-review), same list file, your own results.tsv as the starting point. No board messages; you get no
answers while you work. Do not open pages under docs/status.

If a step is declined at any note: write NOTRUN in that note's line, do not try it in another form, and go on
with the NEXT note. One note never stops the list.

Results of this part go into /Users/mike/git/efs/review-20261217/out/astra-k-review/part2/, three files, each
committed when it is complete, and a short STATUS.md there at the end.

PART A. THE 31 NOTES YOU CALLED PARTLY: THE SENTENCE AS IT SHOULD READ TODAY
File sentences.tsv: K, the old sentence, your new sentence, file:line.
For each PARTLY note write the one sentence that describes the code as it is now, in the same form as the old
one: what a program or an operator sees, in POSIX terms (the call, the condition, what is returned or how long
it takes), 30 words at most. Keep a figure of the old sentence only with the words "(figure of the old note, not
checked)". Where the old sentence had two halves and one is no longer so, say which half went.
K397 was cut short in the list. Its whole sentence: "fsync() does not return for minutes on a cluster with a
working majority: the request for an upload ticket is repeated up to 50 times, each try running its full 30 s".
Give K397 a fresh line in results.tsv with that sentence, then its line here.
K238 keeps the assessment you wrote; if its first write is still marked NOTRUN, leave the mark.

PART B. THE 23 NOTES THAT ARE CURRENT AND WERE "NOT SMALL": WHAT A CHANGE WOULD TAKE
File changes.tsv: K, files and functions that would change, lines of change as an estimate (under 40, 40 to
200, over 200), new request or new stored format (yes or no), the test that would show the note before the
change (one sentence: what it does and what it would print), what else in the code depends on the place, and
your order of preference from 1 to 23 (most gain for the least change first).
Most of these were "not small" only because their file waits for release 1.0.4. That release is close; this
table is what lets the work start the day after. So judge the size as if the file were free.
For the five you rank first, half a page each in the same directory (K<number>-plan.md): the change step by
step, the test first, what must stay exactly as it is, and how one would see the gain.
No code is written in this part, not even as a trial.

PART C. THE 11 NOTES YOU CALLED OPEN: THE MEASUREMENT THAT WOULD DECIDE EACH
File measurements.tsv: K, what is measured (the call or the stage, in which unit), the load (how many mounts,
writers, files, sizes), how many servers and whether the transport matters, which existing tool does it
(efs-bench, fio, ior, a test under tests/, a script under scripts/evidence; name it with its path) or what is
missing, the two outcomes and what each would mean for the note, and how long one run takes as an estimate.
You already wrote in one sentence what would decide each; this turns the sentence into something that can be
run as written. Look in scripts/evidence and tests for a tool before you call one missing. Run nothing.

STATUS.md at the end: how many lines per file, the five notes of part B with one line each on why they are
first, anything you marked NOTRUN, and what you did not do.
