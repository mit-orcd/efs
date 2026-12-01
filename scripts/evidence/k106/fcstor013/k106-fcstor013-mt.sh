#!/bin/bash
# k106-fcstor013-mt.sh: after the chain. (1) `make -i test` on the branch inside a private network namespace: every
# command runs, the ignored errors name the commands that need a mount (fusermount3 cannot mount there). (2) One stop of
# 4.5, 5.5 and 8 s of member 3 under load with a second mount dialling during it, branch and devel, three rounds.
B=/tmp/efs-k106-b2 V=/tmp/efs-k106-dev H=$HOME
until grep -q ALL-rest-DONE $B/all-rest.log; do sleep 20; done
echo "STAGE maketest-i start $(date -u +%T)"
unshare -rn sh -c "ip link set lo up && exec unshare -U --map-user=$(id -u) --map-group=$(id -g) env EFS_FUSE_PREFIX=$B/fuse2 LD_LIBRARY_PATH=$B/fuse2/lib TMPDIR=$B/tmp EFS_EVIDENCE_PORTS=20000-20099 timeout 1500 make -C $B/tree -i -j8 test" > $B/maketest-i.log 2>&1
echo "STAGE maketest-i rc=$? $(date -u +%T)"; grep -E '\(ignored\)' $B/maketest-i.log
for t in $B $V; do cp $B/healthy_load.new $t/tree/scripts/evidence/task-gg/healthy_load.py; done
export K205B_PORTS=20000-20099 EFS_EVIDENCE_PORTS=20000-20099 EFS_K205B_RM="$H/bin/edelete --force --delete"
for r in 1 2 3; do for s in 4.5 5.5 8; do for t in $B $V; do
  o=$B/live/stopdial$s-r$r-$(basename $t).log
  (cd $t/tree && env EFS_FUSE_PREFIX=$t/fuse2 LD_LIBRARY_PATH=$t/fuse2/lib TMPDIR=$t/tmp K106_STOP_S=$s K106_STOP_DIAL=1 timeout -k 30 600 \
     python3 -u scripts/evidence/k205b/live_over.py $t/tree tcp ../scripts/evidence/task-gg/healthy_load.py </dev/null > $o 2>&1)
  echo "rc=$? stop=$s r=$r $(basename $t) $(grep -h '^threads=' $o)"; grep -q 'Exception in thread' $o && echo "    NOTRUN: a driver thread died"
done; done; done
echo ALL-mt-DONE
