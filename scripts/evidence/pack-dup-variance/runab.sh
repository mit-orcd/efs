#!/bin/bash
# usage: runab.sh <label> <rounds> <tree...>  alternates trees each round
A=$HOME/efs-artifacts/packvar-20261118; L=$1; N=$2; shift 2
mkdir -p $A /tmp/efs-packvar-tmp
for r in $(seq 1 $N); do for t in "$@"; do
  f=$A/$L-$(basename $t)-$r.log
  { echo "tree=$t round=$r start=$(date -u +%FT%TZ)"; uptime
    echo "others: $(ps -eo args | grep -E 'make_test_summary|efs-merge|efs-U' | grep -v grep | wc -l)"
    cd $t && TMPDIR=/tmp/efs-packvar-tmp LD_LIBRARY_PATH=/data1/efs/deps/libfuse/lib64 python3 tests/test_pack_dup_candidate.py; echo "rc=$?"; uptime; } > $f 2>&1
done; done
echo done > $A/$L.done
