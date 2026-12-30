From Mike and fable, Dec 30, 2026, for Grok: grow the metadata test store to 100 million files, with planned
disturbances on the way. This is a resilience exercise on Mike's own test cluster. You write no product code,
build nothing, bring no source or program to a host, make no branch and no commit, and remove nothing. You only
operate three server programs and one loader that are already on the hosts, and you write down what you see.
Work this text top to bottom without waiting for answers. If your tooling declines a step, write NOTRUN with the
reason in one line, do not try it in another form, and go on with the next step.

1. WHAT IS THERE
- Three members, one per host: voter 1 on fcstor004, voter 2 on fcstor009, voter 3 on fcstor011. All stopped.
- Their stores, kept in place: /data1/03/astra102-d173-three-t0gbig-20261230/n1 (fcstor004), .../n2 (fcstor009),
  .../n3 (fcstor011). They hold 14,328,000 files; 14,486,201 inode rows per voter at the last stop (files, directories of
  later test rounds, and the top directory).
  THIS IS THE ONLY COPY. Nothing in this text repairs, copies, moves or empties a store.
- Programs: /tmp/efs/bin/0f3e66927024-d173obs/ with efsd (the server), efs-bench (the loader) and efs-mgmt (the
  status tool). Use ONLY this directory: an older server cannot read this store any more.
- Two groups, 0 and 2. Group 0 leads on voter 1. Group 2 leads on voter 1 ("together") or voter 3 ("apart").
- Ports 24481, 24482, 24483 in voter order. Metadata only, TCP, nothing is mounted.
- Earlier runs, read only: ~/orcd/scratch/efs/astra102-d173-three-20261230/ ; member logs under
  /tmp/efs/logs/0f3e66927024-d173obs/ ; run files under /tmp/efs/runs/.

2. HOSTS: ONLY THROUGH THE TRACKER, http://127.0.0.1:8765
- Session id `grok-meta-100m`, activity `performance` (you hold the three hosts alone), hosts fcstor004, fcstor009
  and fcstor011. Go on only on HTTP 200 from /api/checkout for all three. If one is not free, wait and ask again
  every 10 minutes; take no other host. Give all three back with /api/release at the very end.
- Enter a host only with /Users/mike/git/efs/.claude/coord-scripts/orcd <host> '<command>'. At most one look in
  three minutes; this text is built so that you never need more. Everything that runs longer than a minute runs
  in a screen whose name starts with g100m-.
- Work only as your login user. Install nothing. Change no clock, no network setting, no system setting.
- You stop only programs you started yourself, by process id, after `ps -o pid,args -p <pid>` shows the efsd from
  the directory above with the store path of that host.
- Your own files: R=/tmp/efs/runs/g100m-20261230/ on each host. Write nowhere under /data1 yourself.

3. BEFORE THE FIRST START (one look per host), written into CARD.md of your report directory
 a. `sha256sum /tmp/efs/bin/0f3e66927024-d173obs/efsd` on each of the three hosts must begin with 446db4969353,
    and efs-bench on fcstor004 with f975e0868ac2. A missing program or another sum: stop here and report. Do
    not copy a program from one host to another.
 b. `df -h /data1/03` on each host. A store is about 6.4 GiB now and may reach 50 GiB. Less than 90 GiB free on
    one host: stop here and report.
 c. The start line of a member, run from the program directory:
       EFS_TRANSPORT=tcp ./efsd <its own address>:<its port> <its store path> --metadata-only --discovery-port 0
    NEVER add --init-cluster or --join, and never run `efs-mgmt mkfs`: each would begin an empty store. Take each
    member's address from its latest log and from ready.txt and origin.txt of the latest run in the evidence
    directory. No single clear address for each member: stop here and report.
 d. The highest file number used so far, from the filebase.txt files there. Yours begin at 30,000,000; if an
    earlier run used 30,000,000 or more, begin at the next full 10,000,000 above it.

4. START AND CHECK
Start voter 1, then 2, then 3, each in its own screen, output appended to a new log in R, process id in a pid
file, waiting for the listener between starts. Then on fcstor004, with `export EFS_TRANSPORT=tcp`, run
`./efs-mgmt status <address>` and `./efs-mgmt raft-status <address>` for all three. Go on only when every member
shows formation_complete=1, both groups ready, three voters (mask 0x7), one leader per group and equal applied
positions per group. Keep the output as R/start.txt, with `ps -o rss= -p <pid>` of each member.

5. THE FILL: ONE LOOP IN ONE SCREEN ON fcstor004
Save this as R/fill.sh; A1 A2 A3 are the three addresses with ports, in voter order.

   #!/bin/bash
   # fill.sh A1 A2 A3 FIRST BLOCKS SIZE ; one line per block into blocks.tsv
   cd /tmp/efs/bin/0f3e66927024-d173obs || exit 1
   export EFS_TRANSPORT=tcp
   R=/tmp/efs/runs/g100m-20261230; A1=$1; A2=$2; A3=$3; first=$4; blocks=$5; size=$6
   for ((b = 1; b <= blocks; b++)); do
     while [ -e "$R/pause" ]; do sleep 5; done
     [ -e "$R/stop" ] && break
     t0=$(date +%s)
     timeout 1800 ./efs-bench --meta-fill "$A1" 1000 "$first" "$size" 32 > "$R/block-$first.log" 2>&1; rc=$?
     t1=$(date +%s); names=-; ok=-; dig=-
     if [ $rc -ne 0 ]; then touch "$R/pause"; fi
     if [ $rc -eq 0 ] && { [ -e "$R/names-next" ] || [ $((b % 10)) -eq 0 ]; }; then
       [ -e "$R/names-next" ] && mv "$R/names-next" "$R/names-done-$first"
       timeout 3600 ./efs-bench --meta-fill "$A1" 1000 "$first" "$size" 0 > "$R/names-$first.log" 2>&1; names=$?
       ok=$(grep -c 'plan ok' "$R/names-$first.log")
     fi
     if [ $rc -eq 0 ] && { [ -e "$R/digest-next" ] || [ $((b % 20)) -eq 0 ]; }; then
       [ -e "$R/digest-next" ] && mv "$R/digest-next" "$R/digest-done-$first"
       for g in 0 2; do for a in "$A1" "$A2" "$A3"; do
         echo "== $a group $g"; timeout 1800 ./efs-mgmt kvdigest "$a" "$g"; echo "rc=$?"
       done; done > "$R/digest-$first.txt" 2>&1; dig=done
     fi
     for a in "$A1" "$A2" "$A3"; do echo "== $a"; ./efs-mgmt raft-status "$a"; done > "$R/raft-$first.txt" 2>&1
     echo "$b $first size=$size rc=$rc secs=$((t1 - t0)) names_rc=$names plan_ok=$ok digest=$dig free=$(df -BG --output=avail /data1/03 | tail -1) $(tail -1 "$R/block-$first.log")" >> "$R/blocks.tsv"
     first=$((first + size))
   done
   echo "loop ended at first=$first" >> "$R/blocks.tsv"

 a. First `bash R/fill.sh A1 A2 A3 <FIRST> 1 16000` with R/names-next present: the block and its name check
    must both end with 0 and 16 `plan ok`. Then one block of 100,000. Then the long loop in a screen:
    `screen -dmS g100m-fill bash R/fill.sh A1 A2 A3 <next FIRST> 86 1000000`. If a block of 1,000,000 does not
    end with 0, use blocks of 100,000 (860 of them) and say so.
 b. A file number is used once and never again, also when a block did not finish.
 c. Target: 100,000,000 files. Count the files of blocks with rc=0; the last digest gives the inode rows.
 d. You look at `tail -3 R/blocks.tsv` once every three minutes at most. A line with rc other than 0 means the
    loop paused itself: read that block's log, see section 6 or 7, and continue with `mv R/pause R/pause-off-<n>`.
 e. Less than 20 GiB free in a line: `touch R/stop`, then section 8.
 f. A kvdigest that is declined as busy or too large: the loop does not repeat it. Once, with R/pause set and one
    minute idle, run it by hand; if declined again write "declined" with its message and go on.
 g. Pace seen earlier at 14 million files: about 15,000 files per second. Whether that holds to 100 million is
    the question; a rate that falls as the store grows is a finding, keep going. Plan for 6 to 10 hours.

6. THE DISTURBANCES
One at a time, while a block is running, never two members away together. Before each one `touch R/names-next`
so that the block's names are checked; for D4, D5 and D7 also `touch R/digest-next`. Go through D1 to D7 twice,
spread over the fill, with at least three undisturbed blocks between two disturbances.
 D1  Move group 2's leadership to the other placement: `./efs-mgmt raft-step-down <address of its current
     leader> 2 <voter number that shall lead>`.
 D2  Stop voter 2 in an orderly way (signal TERM to its process id). The loop keeps filling with two members.
     At your next look start voter 2 again with the start line.
 D3  The same with voter 3; if it leads group 2 at that moment, note that a leader was stopped.
 D4  Stop voter 2 abruptly (signal 9 to its process id), as a sudden loss of the machine would. At your next
     look start it again.
 D5  The same with voter 3.
 D6  Stop voter 1 in an orderly way while the loader talks to it. The loader ends early or reports errors and
     the loop pauses itself: that is expected. Write down what the block log says and its exit code. Start
     voter 1 again, wait until both groups are ready, move group 0 back to voter 1 with raft-step-down if it
     leads elsewhere, run the name check of that block by hand (0 threads) and note how many directories are
     complete, then let the loop continue.
 D7  `touch R/pause`, wait for the running block's line, then stop all three in an orderly way (3, 2, 1), start
     them again (1, 2, 3), and when all are ready with equal positions let the loop continue.
For each: one line in STATUS.md: block, disturbance, what the loader saw (rate, exit code, errors), the first
block after which the three applied positions were equal again and how many minutes that was, leaders and terms
after, name check, digest. A member that is not equal with the others 30 minutes after its start is a finding:
section 7.

7. WHEN TO STOP EARLY
`touch R/stop`, wait for the loop's last line, stop the members in an orderly way (3, 2, 1), keep everything and
report, if you see one of:
- positions equal, but the digest or the counts of a group differ between members;
- a name check with fewer `plan ok` than directories for a block that ended with rc=0;
- a member that does not start, or is not equal with the others 30 minutes after its start;
- less than 20 GiB free on a host;
- the same step declined twice by your tooling.
Do not repair, do not start a member with other options, do not remove or copy a store. What you found is the
result, and it is a good one to have.

8. THE END
At 100,000,000 files or at an early stop: with the loop ended, one last kvdigest of both groups on all three
members and raft-status; then stop the members in the order 3, 2, 1. Each log must show an orderly end with
`metadata_persist=done` and exit code 0. Note the final inode rows, keys, applied positions and digests per
group, the resident memory of each member at the start and at the end, the free space by `df` before and after
(no walk over directories), and give the three hosts back.

9. REPORT
Directory /Users/mike/git/efs/review-20261217/out/grok-meta-100m/ with CARD.md and STATUS.md; write STATUS.md
again at least after every tenth block and after every disturbance. It begins with the table of section 6, then
a table of blocks (number, FIRST, files per second, free space), the totals (files, inode rows, bytes per file
per member, slowest and fastest block), every finding in plain words (the command or call, the condition, what
came back), every path you left on the hosts, and what you did not do. No message boards; the files are the
report.
