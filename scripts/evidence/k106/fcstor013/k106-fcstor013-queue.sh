#!/bin/bash
# k106-fcstor013-queue.sh <root> <stage>...: the measurements of the K106 queue rule, one at a time. Trees under <root>:
# new (the branch), after (devel), before (devel with node_cache.c of 676afdb54), each built with k106-fcstor013-b.sh;
# new and after-or-before carry scripts/evidence/k106/emfile.py of the branch. Stage logs: <root>/q-<stage>.log.
# Trees later: fix (the branch head) and dev (devel); TREES names the trees of an EMFILE stage; check and outside run
# k106-fcstor013-check.sh and -outside.sh on fix. NEW names the tree of live, forced and m13 (default new) and
# suffixes the stage logs.
R=$1 H=$HOME; shift
L="K106_WINDOW=120 K106_THREADS=4 K106_LOGS=$R/logs"
emfile() { bash $H/k106-fcstor013-emfile.sh $R $1 ${TREES:-before after new}; }
stage() { local n=$1; shift; echo "STAGE $n start $(date -u +%T)"; "$@" > $R/q-$n${NEW:+-$NEW}.log 2>&1; echo "STAGE $n rc=$? $(date -u +%T)"; }
for s in "$@"; do case $s in
follower) echo "3 $L K106_BURST=12 K106_LEAD=1" | stage follower emfile follower.log ;;
leader) echo "2 $L K106_BURST=12 K106_LEAD=3" | stage leader emfile leader.log ;;
controls) printf '%s\n' "1 $L K106_BURST=0 K106_LEAD=1" "1 $L K106_BURST=12 K106_LEAD=1 K106_MODE=prlimit" | stage controls emfile controls.log ;;
live) stage live bash $H/k106-fcstor013-live.sh $R/${NEW:-new} live units false-cut final-halt k34k35 final-load inflight sites ;;
forced) stage forced bash $H/k106-fcstor013-forced.sh $R/${NEW:-new} forced ;;
m13) stage m13 bash $H/k106-fcstor013-m13.sh $R/${NEW:-new} ;;
forced-after) stage forced-after bash $H/k106-fcstor013-forced.sh $R/after forced ;;
m13-after) stage m13-after bash $H/k106-fcstor013-m13.sh $R/after ;;
stall) echo "6 $L K106_BURST=12 K106_LEAD=3 K106_STACKS=3,12,25" | stage stall emfile stall.log ;;
stall3) echo "6 $L K106_BURST=12 K106_LEAD=3 K106_STACKS=3,12,25" | stage stall3 emfile stall3.log ;;
stall6) echo "6 $L K106_BURST=12 K106_LEAD=3 K106_MEMBERS=6 K106_STACKS=3,12,25" | stage stall6 emfile stall6.log ;;
pool) stage pool bash $H/k106-fcstor013-pool.sh $R/${NEW:-fix} ;;
k109) stage k109 bash -c "cd $R/${NEW:-fix}/tree && export EFS_FUSE_PREFIX=$R/${NEW:-fix}/fuse2 LD_LIBRARY_PATH=$R/${NEW:-fix}/fuse2/lib TMPDIR=$R/${NEW:-fix}/tmp EFS_EVIDENCE_PORTS=20000-20099 EFS_EVIDENCE_REUSE=1 && python3 tests/test_k109_stalled_member_unmount.py" ;;
slowhello) stage slowhello bash -c "cd $R/${NEW:-fix}/tree && python3 scripts/evidence/k106/slow_hello.py . 20090" ;;
check) stage check bash $H/k106-fcstor013-check.sh $R/fix ;;
outside) stage outside bash $H/k106-fcstor013-outside.sh $R/fix ;;
*) echo "unknown stage $s"; exit 2 ;;
esac; done
echo ALL-QUEUE-DONE
