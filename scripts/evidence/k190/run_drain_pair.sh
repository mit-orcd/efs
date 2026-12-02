#!/bin/bash
# run_drain_pair.sh ROUNDS CASE...: many_files.py on trees old (devel e6d3a2457) and new (piece C head) under $HOME/efs-k190-c, alternating
R=$HOME/efs-k190-c; n=$1; shift
export PYTHONDONTWRITEBYTECODE=1
export EFS_EVIDENCE_PORTS=19600-19699 EFS_EVIDENCE_REUSE=1 EFS_RAFT_OBS=1
cd $R
sweep() {
    for p in /proc/[0-9]*; do x=$(readlink $p/exe 2>/dev/null) || continue
        case $x in $R/*) echo "SWEEP kill ${p#/proc/} $x"; kill -9 ${p#/proc/} ;; esac; done
    awk -v b=$R/ 'index($2,b)==1{print $2}' /proc/mounts | while read -r m; do echo "SWEEP umount $m"; fusermount3 -u -z $m; done
}
cases=("$@"); order="old new"
for r in $(seq 1 $n); do
    for c in "${cases[@]}"; do for T in $order; do
        k=r$r-$T-${c//:/-}
        [ ! -d tmp ] || ~/bin/edelete --force --delete $R/tmp >/dev/null; mkdir tmp
        s=$(date +%s)
        (cd $T && TMPDIR=$R/tmp K190_ONE_WRITE=1 K190_LOGS=$R/logs/$k timeout -k 5 290 python3 scripts/evidence/k190/many_files.py $c >$R/out/$k.out 2>&1)
        rc=$?; sweep
        echo "== $k rc=$rc wall=$(($(date +%s)-s))s"; grep -v '^ *$' out/$k.out | tail -2 | head -1 | cut -c1-1100
    done; done
    cases=("${cases[@]:1}" "${cases[0]}"); order="$(echo $order | awk '{print $2, $1}')"
done
echo RUN DONE
