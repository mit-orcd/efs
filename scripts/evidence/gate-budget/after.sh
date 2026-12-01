#!/bin/bash
# after.sh WORK: on a quiet host after compare.sh, 3 runs per tree, alone, of the
# tests the second lane and the readiness waits touch (WORK/after.tsv). The first
# three run in private namespaces as in compare.sh; the expiry flow runs through
# expiry-run.sh beside this script.
W=$(cd "$1" && pwd) || exit 2; here=$(cd "$(dirname "$0")" && pwd)
export EFS_FUSE_PREFIX=${EFS_FUSE_PREFIX:-$HOME/efs-deps/libfuse}
libdir=$EFS_FUSE_PREFIX/lib64; [ -d $libdir/pkgconfig ] || libdir=$EFS_FUSE_PREFIX/lib
mkdir -p "$W/aftertmp"
printf 'tree\trun\tseconds\trc\tcommand\n' > "$W/after.tsv"
for run in 1 2 3; do
    for tag in dev new; do
        for c in 'python3 tests/test_read_proof_shutdown.py' 'python3 tests/test_opid_admission.py' \
                 'python3 tests/test_make_test_summary_runner.py'; do
            s=$(date +%s.%N)
            ( cd "$W/$tag/tree" && TMPDIR=$W/aftertmp PKG_CONFIG_PATH=$libdir/pkgconfig LD_LIBRARY_PATH=$libdir \
                exec setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child bash -c 'ip link set lo up; eval "$0"' "$c" ) > "$W/after-$tag-$run.log" 2>&1
            rc=$?
            printf '%s\t%d\t%.2f\t%d\t%s\n' $tag $run "$(echo "$(date +%s.%N) - $s" | bc)" $rc "$c" >> "$W/after.tsv"
        done
        out=$(bash "$here/expiry-run.sh" "$W" "$W/$tag/tree" $tag-$run)
        echo "$out" >> "$W/after-expiry.txt"
        set -- $(echo "$out" | head -1)
        printf '%s\t%d\t%.2f\t%d\t%s\n' $tag $run "${3#seconds=}" "${2#rc=}" 'posix_expiry (expiry-run.sh)' >> "$W/after.tsv"
    done
done
echo done > "$W/after.done"
