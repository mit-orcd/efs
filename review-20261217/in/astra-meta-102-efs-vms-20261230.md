From Mike and fable, Dec 30, 2026: package 4 is accepted and read. The checked merge 7bda96a88c is with the tech
lead for the code reading; Part C stays held, as you proposed. Here is package 5. This is development and
measurement work on Mike's own file system (EFS), on Mike's own three test machines, as your normal login user
there. Its goal: a metadata-only cluster that keeps running on efs1, efs2 and efs3, one member on each, and a page
that lets Mike try it himself by hand. No board messages, no messages to other sessions. After this text you get
no further answers; section 7 has the rule for every stop.

THE MACHINES
efs1, efs2 and efs3 are small Linux machines on Mike's Mac (arm64, about 6 GB of memory each). You reach each with
`ssh efs1`, `ssh efs2`, `ssh efs3`. Take all three through the tracker at 127.0.0.1:8765 before the first command
on them (session and agent as before, activity `cluster`), and KEEP that hold at the end: Mike uses the cluster
after you. If one of them does not answer, it is not started; only Mike starts them. Then write that in STATUS.md
and stop this package. Work only as the login user that `ssh` gives you. Install nothing. Change no clock. Make no
keys between the machines. If a build tool is missing, list what is missing and stop.
Layout on each machine: source in /data1/efs/src/7bda96a88c-astra, the member's directory in
/data1/efs/runs/astra-meta-efs/n1 (n2 on efs2, n3 on efs3), logs beside it. Write nowhere else under /data1.
Ports: 24250 on each machine. Each member listens on that machine's own address as the other two reach it, not on
127.0.0.1; read the address with `hostname -I` and note all three in the report.

P1. SOURCE AND BUILD
Commit 7bda96a88c8dcd7b65858bdf031b5e9f8768fb30 of your branch astra/meta-102. Bring it to each machine with
`git archive 7bda96a88c | ssh efsN 'mkdir -p /data1/efs/src/7bda96a88c-astra && tar -x -C /data1/efs/src/7bda96a88c-astra'`
from the Mac. Build on each machine by itself what the cluster needs and no more: efsd, efs-mgmt, efs-bench. No
mount program is needed.
 | Machine | Address | Build seconds | efsd checksum | efs-mgmt checksum | efs-bench checksum |

P2. CREATE THE CLUSTER ONCE AND LEAVE IT RUNNING
Follow your own page docs/using/metadata-only-cluster.md, with A, B and C the three addresses at port 24250 and
one member per machine, each started in a screen named astra-meta-n1 (n2, n3) so that it stays up after you log
out. Initialize only member 1, start 1, then 2, then 3, run mkfs once, and wait for formation_complete=1 on all
three.
 | Member | Machine | `efs-mgmt status` line that names the mode | Leader of group 0 / group 2 as this member reports it | Voters | formation_complete |
If the page's commands need a change to work across three machines, change the page in the same commit as P3 and
say in one line what was wrong.

P3. ONE SMALL HELPER, THE ONLY NEW CODE OF THIS PACKAGE
Mike wants to list and count names by hand. `efs-mgmt raft-readdir` returns one page; a large directory needs the
next page asked for with the last name. Write scripts/meta-ls.py (Python 3.9, standard library only): it calls
`efs-mgmt raft-readdir` page after page for one parent and prints, by option, every name on a line of its own,
or one line `entries=N distinct=N pages=N seconds=S`. It changes nothing in a cluster. Give it a selftest that
needs no cluster (the page parser and the distinct count, with one repeated name across two pages). Files you may
change: scripts/meta-ls.py (new), docs/using/metadata-only-cluster.md, and one line in the test list that runs the
selftest if your branch has such a list. One commit on astra/meta-102. No product source changes.

P4. A SMALL LOAD THAT MIKE CAN LOOK AT
With efs-bench from efs1, against member 1:
 a) 10,000 empty files, 1,000 per directory, 4 workers: `./efs-bench --meta-fill A 1000 0 10000 4`, then the same
    with 0 workers to verify.
 b) with scripts/meta-ls.py: the count line of the first of those directories from each of the three members.
    This is also the listing of 1,000 names that stayed NOTRUN in package 4: give its seconds.
 c) `efs-mgmt kvdigest` of group 0 and of group 2 on each member, after 30 seconds without writes.
 | Step | Command | Result line | Seconds |
 | Group | Digest on member 1 | member 2 | member 3 | Equal |
One sentence: do the three members hold the same rows?

P5. ONE MEMBER AWAY AND BACK, THEN ALL THREE
 a) Stop member 3 in the orderly way of your page. Create 1,000 more names in a new directory through member 1.
    Start member 3 again. When it reports both groups ready: the count line of that directory asked from member 3,
    and the digests again.
 b) Stop all three in order, start all three, and repeat the count line of one old directory and the lookup of
    one name whose inode number you noted before.
 | Step | What was stopped | Seconds until both groups were ready again | Count line | Inode number before / after | Digests equal |
Leave the cluster RUNNING at the end, all three members in their screens.

P6. THE PAGE FOR MIKE
Write /Users/mike/git/efs/review-20261217/out/astra-meta-102-efs-howto.md. Mike is a storage administrator; he
will paste these commands on his Mac or on efs1. For each line give the exact command with the real addresses
filled in, and under it the output you saw when you ran it. In this order:
 1. Is the cluster up: status and raft-status of each member, and which words to look for.
 2. Create one directory and one file by hand, look the file up, read its attributes.
 3. List a directory and count its names (scripts/meta-ls.py), small and large.
 4. Rename a name, remove a name, and show that the listing follows.
 5. Compare the three members (kvdigest), and what a difference would mean.
 6. Add 10,000 more names with efs-bench and verify them.
 7. Stop one member and start it again; stop and start the whole cluster. The exact lines for each machine.
 8. Where the logs and the stores are on each machine, and how much room and memory the cluster uses now.
 9. What this cluster cannot do, in three lines at most (no mount, no file data, and anything else you met).
Run every command of the page once yourself, as written, before you call the page done.

7. RULES FOR EVERY STOP
- If a step is declined by your tooling or cannot be done as your normal login user: write NOTRUN with the reason
  in one line, do not try it in another form, and go on with the next step.
- A run that does not end within three times its expected duration is stopped by you (your own programs only, by
  process id), noted with its last output line, and the next step begins.
- Remove nothing on any machine. Keep every directory and list it by its full path.
- Loads stay small: at most 1,000,000 names in all, and stop adding when a member's memory use passes 3 GB.
- Do not push. Do not merge into devel.

8. REPORTS
/Users/mike/git/efs/review-20261217/out/astra-meta-102-efs-howto.md (P6) and
/Users/mike/git/efs/review-20261217/out/astra-meta-102-status-5.md with the tables of P1, P2, P4 and P5, the
commit of P3, every path you made, and a STATUS block of six lines at the top (one per step: the result in one
sentence, or NOTRUN and why). Plain Markdown, the result first, the exact commands at the end.
