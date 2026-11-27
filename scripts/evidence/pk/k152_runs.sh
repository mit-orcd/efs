#!/bin/sh
# k152_runs.sh TREE OUT N: N sequential runs of the K152 test in a built TREE, ports from 18700,
# each run's stdout and daemon/mount logs kept under OUT/run-<n>/. Stops if the host stops being free.
tree=$1 out=$2 n=$3
cd "$tree" || exit 2
mkdir -p "$out" "$tree/../tmp" || exit 2
i=0
while [ "$i" -lt "$n" ]; do
    i=$((i + 1))
    if pgrep -x efsd >/dev/null || pgrep -x efs-fuse >/dev/null || grep -v '^tracefs' /proc/mounts | grep -q efs ||
       ss -ltn | grep -q ':187[0-9][0-9] '; then
        echo "STOP before run $i: efs processes, mounts or ports present" | tee -a "$out/results.txt"
        exit 3
    fi
    r=$out/run-$i
    mkdir -p "$r"
    start=$(date +%s.%N)
    TMPDIR=$tree/../tmp EFS_K152_KEEP=1 python3 scripts/evidence/pk/in_range.py 18700 \
        tests/test_k152_double_stale.py >"$r/test.log" 2>&1
    rc=$?
    end=$(date +%s.%N)
    echo "run $i rc=$rc s=$(echo "$end - $start" | bc)" | tee -a "$out/results.txt"
    work=$(sed -n 's/^kept //p' "$r/test.log" | tail -1)
    case $work in
    */efs-k152-*)
        (cd "$work" && find . -type f -name '*.log' ! -path '*/mdraft/*' | tar -cf - -T -) | tar -xf - -C "$r"
        rm -rf "$work" ;;
    esac
done
