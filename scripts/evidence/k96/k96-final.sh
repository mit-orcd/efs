#!/bin/bash
# final head: one probe round per write size, the committed test 10 times, then twice on the unfixed copy
W=/tmp/efs-gate-k96; cd $W || exit 2
cp k96f.gz k96h.gz && bash k96-build.sh || exit 2
cat > in.sh <<'Q'
W=/tmp/efs-gate-k96
cd $W && mkdir -p tmp || exit 2
for io in 64K 128K; do TMPDIR=$W/tmp K96_IO=$io timeout 400 python3 -u k96-probe.py head io$io 8M; done
for t in head:10 unfixed:2; do
    for i in $(seq ${t#*:}); do
        d=$W/tmp/final-${t%:*}-$i; mkdir -p $d; s=$(date +%s.%N)
        (cd $W/${t%:*} && TMPDIR=$d timeout 400 python3 -u tests/test_k96_status_slots_live.py) > $W/log/final-${t%:*}-$i.log 2>&1; rc=$?
        echo "${t%:*}-$i rc=$rc wall=$(echo "$(date +%s.%N) - $s" | bc) $(grep -ho 'failed=[0-9]* busy_workers=[0-9]*\|^subprocess.TimeoutExpired' $W/log/final-${t%:*}-$i.log | head -1)"
        $HOME/bin/edelete --force --delete $d > /dev/null
    done
done
Q
grep -c "'K96_IO', '128K'" head/tests/test_k96_status_slots_live.py unfixed/tests/test_k96_status_slots_live.py
setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child sh -c 'ip link set lo up && exec bash in.sh'; echo FINAL-DONE
