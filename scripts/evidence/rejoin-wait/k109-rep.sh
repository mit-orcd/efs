#!/bin/bash
# k109-rep.sh ROUNDS PAR TREE...: one case (K109_CASE, default --sigstop --runs 1) of the K109 driver, PAR at once per tree, trees interleaved.
# TREE is a built tree (gate.sh's DIR/tree); results in $O/results, one log per run. Failed runs keep $O/t/<run>.
# With stacks: python3 k109-dbg-patch.py TREE..., then K109_DRIVER=k109_dbg.py K109_CASE='--sigstop --runs 1 --keep'.
O=${O:-/tmp/efs-gate-k109rep}; mkdir -p $O; R=$1; P=$2; shift 2
export EFS_FUSE_PREFIX=$HOME/efs-deps/libfuse
libdir=$EFS_FUSE_PREFIX/lib64; [ -d $libdir/pkgconfig ] || libdir=$EFS_FUSE_PREFIX/lib
export LD_LIBRARY_PATH=$libdir
for r in $(seq $R); do
    for t in "$@"; do n=$(basename $(dirname $t))
        for p in $(seq $P); do
            ( mkdir -p $O/t/$n-$r-$p; s=$(date +%s.%N)
              TMPDIR=$O/t/$n-$r-$p setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child \
                  sh -c "ip link set lo up && cd $t && exec timeout 200 python3 tests/live/${K109_DRIVER:-k109_stalled_member_unmount.py} ${K109_CASE:---sigstop --runs 1}" > $O/$n-$r-$p.log 2>&1
              rc=$?; echo "$n $r $p rc=$rc s=$(echo "$(date +%s.%N) - $s" | bc) $(grep -o 'node 1 stopped with .*exit [0-9-]* in [0-9.]* s' $O/$n-$r-$p.log | grep -o 'exit.*') $(grep -o 'outcome=forced rc=[0-9]* phase=[a-z-]*' $O/$n-$r-$p.log | head -1)" >> $O/results
              [ $rc = 0 ] && ~/bin/edelete --force --delete $O/t/$n-$r-$p >/dev/null 2>&1 ) &
        done
    done
    wait
done
echo REP-DONE >> $O/results
