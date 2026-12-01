#!/bin/bash
# The K96 detection check on a gate host that is idle right now: the committed test on the unfixed build, then on
# the head, each in a private user, network, mount and PID namespace. Stops itself, and everything it started, when
# a gate or sanitizer run of this account appears. In $K96_W: k96-build.sh and k96h.gz.
export K96_W=${K96_W:-/tmp/efs-gate-k96-n9900}; cd $K96_W || exit 2
# every FUSE mount here, and what /tmp is on, must pass its unmount on to a copy
{ findmnt -no PROPAGATION -T /tmp; findmnt -rno FSTYPE,PROPAGATION | awk '$1 ~ /^fuse(\.|$)/ {print $2}'; } | grep -qv shared &&
    { echo "NOTRUN: a mount is not shared: a copy of it would be held"; exit 3; }
busy() {
    ps -u $USER -o args= | grep -qE '[m]ake_test_summary|[s]anitizer_check' ||
        SCREENDIR=$HOME/.screen screen -ls | grep -v Dead | grep -qE "[.]w[0-9]+-[a-z0-9-]*$(hostname -s)"
}
guarded() {
    busy && { echo "STOPPED: a gate or sanitizer run is there before: $*"; exit 3; }
    # slave: a host unmount reaches this namespace. Private (the default) keeps every copied FUSE mount alive.
    unshare -rnmpf --mount-proc --propagation slave --kill-child "$@" & u=$!
    trap 'kill -KILL $u 2>/dev/null' EXIT
    while kill -0 $u 2>/dev/null; do
        busy && { kill -KILL $u; wait $u; echo "STOPPED $(date +%T): a gate or sanitizer run appeared during: $*"; exit 3; }
        read -t 1 <> <(:)   # no namespace of mine beside a gate: gone within about 1 s of its start
    done
    wait $u; local rc=$?; trap - EXIT; return $rc
}
cat > in.sh <<'Q'
cd $K96_W/$1 && ip link set lo up || exit 2
d=$K96_W/tmp/$1-$2; log=$K96_W/log/$1-$2.log; mkdir -p $d; s=$(date +%s.%N)
TMPDIR=$d timeout 400 python3 -u tests/test_k96_status_slots_live.py > $log 2>&1; rc=$?
echo "$1-$2 $(date +%T) rc=$rc wall=$(echo "$(date +%s.%N) - $s" | bc) $(grep -ho 'failed=[0-9]* busy_workers=[0-9]*\|rc=-13\|subprocess.TimeoutExpired' $log | head -1)"
$HOME/bin/edelete --force --delete $d > /dev/null
Q
[ -x unfixed/efs-bench ] || guarded bash k96-build.sh || exit 2
# K96_SERIES=N: instead of the arms, the unfixed build at --io-size 64K and 128K, N pairs, the order swapped every
# pair. A run the guard stopped continues with K96_FIRST at the first unfinished pair.
if [ -n "$K96_SERIES" ]; then
    for i in $(seq ${K96_FIRST:-1} $K96_SERIES); do
        for io in $([ $((i % 2)) = 1 ] && echo 64K 128K || echo 128K 64K); do
            guarded env K96_IO=$io bash in.sh unfixed $io-$i
        done
    done
    echo ROUNDS-DONE; exit 0
fi
for arm in ${K96_ARMS:-unfixed:5 head:3}; do
    for i in $(seq ${arm#*:}); do guarded bash in.sh ${arm%:*} $i; done
done
echo ROUNDS-DONE
