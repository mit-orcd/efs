#!/bin/bash
# compare.sh WORK: devel against a runner change. WORK/dev/tree and WORK/new/tree
# are built trees (`make test-bins`); WORK holds gate-sampled.sh. First the
# commands whose pool position changes, alone, 3 runs per tree (WORK/alone.tsv);
# then whole gates, 3 of devel and 4 of the change, as WORK/<tree>/gate-<round>. Each run
# of a command or gate is in private namespaces: no host port is bound.
W=$(cd "$1" && pwd) || exit 2
CMDS=('./tests/test_kv_snap_import' './tests/test_snap_import_pump' 'python3 tests/test_raft_rotate_stall.py'
      'python3 tests/test_leak_gate.py' 'python3 tests/test_storage_root_inventory.py' 'python3 tests/test_make_test_recipe.py'
      'EFS_QUERY_DELTA_DIRS=1 ./tests/test_query_delta' './tests/test_kv_lsm')
export EFS_FUSE_PREFIX=${EFS_FUSE_PREFIX:-$HOME/efs-deps/libfuse}
libdir=$EFS_FUSE_PREFIX/lib64; [ -d $libdir/pkgconfig ] || libdir=$EFS_FUSE_PREFIX/lib
mkdir -p "$W/alonetmp"
printf 'tree\trun\tseconds\trc\tcommand\n' > "$W/alone.tsv"
for run in 1 2 3; do
    for tag in dev new; do
        for c in "${CMDS[@]}"; do
            s=$(date +%s.%N)
            ( cd "$W/$tag/tree" && TMPDIR=$W/alonetmp PKG_CONFIG_PATH=$libdir/pkgconfig LD_LIBRARY_PATH=$libdir \
                exec setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child bash -c 'ip link set lo up; eval "$0"' "$c" ) > "$W/alone-$tag-$run.log" 2>&1
            rc=$?
            printf '%s\t%d\t%.2f\t%d\t%s\n' $tag $run "$(echo "$(date +%s.%N) - $s" | bc)" $rc "$c" >> "$W/alone.tsv"
        done
    done
done
# order new dev, dev new, new dev, new: neither tree always follows the other
k=0
for tag in new dev dev new new dev new; do
    k=$((k+1))
    echo "$(date +%T) gate $k $tag load $(cut -d' ' -f1-3 /proc/loadavg)" >> "$W/progress"
    bash "$W/gate-sampled.sh" "$W/$tag" "$W/$tag/tree" >> "$W/gates.log" 2>&1
    mv "$W/$tag/gate" "$W/$tag/gate-$k" || exit 2
    # a failed command leaves its stores under TMPDIR: keep them (paths in its log say gtmp, they are in gtmp-$k)
    mv "$W/$tag/gtmp" "$W/$tag/gtmp-$k" || exit 2
    echo "$(date +%T) gate $k $tag $(head -1 "$W/$tag/gate-$k/summary.txt")" >> "$W/progress"
done
echo done > "$W/done"
