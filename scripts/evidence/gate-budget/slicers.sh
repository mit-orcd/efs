#!/bin/bash
# slicers.sh WORK: the two tests that read tests/live/gc_reclamation.py and fail
# in gate-sampled.sh's namespaces, in a private network namespace only (the
# host's process view), in WORK/dev/tree and WORK/new/tree.
W=$(cd "$1" && pwd) || exit 2
export EFS_FUSE_PREFIX=${EFS_FUSE_PREFIX:-$HOME/efs-deps/libfuse}
libdir=$EFS_FUSE_PREFIX/lib64; [ -d $libdir/pkgconfig ] || libdir=$EFS_FUSE_PREFIX/lib
export PKG_CONFIG_PATH=$libdir/pkgconfig LD_LIBRARY_PATH=$libdir
mkdir -p "$W/slicetmp"
for tree in dev new; do
    for t in test_qualify_driver test_gate_rounds_cancel; do
        ( cd "$W/$tree/tree" && TMPDIR=$W/slicetmp timeout 60 unshare -rn bash -c 'ip link set lo up && exec python3 tests/$0.py' $t ) > "$W/slice-$tree-$t.log" 2>&1
        echo "$tree $t rc=$? : $(tail -1 "$W/slice-$tree-$t.log" | cut -c1-160)"
    done
done
