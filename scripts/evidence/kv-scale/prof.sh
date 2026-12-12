#!/bin/sh
# Profile a create burst into random directories of a filled store, sampled after a third:
# sh prof.sh BINDIR STORE FILES BIGDIRS COUNT OUTDIR
set -u
b=$1; s=$2; files=$3; big=$4; count=$5; o=$6
mkdir -p "$o" || exit 1
ulimit -n "$(ulimit -Hn)"
"$b/efs-kv-bench" load burst "$s" "$files" "$big" "$count" >"$o/burst.log" 2>&1 &
p=$!
sh "$b/sample.sh" "$p" "$o/burst.log" $((count / 100 * 33)) "$o/sample"
wait "$p" && echo "DONE prof" || echo "FAIL prof"
