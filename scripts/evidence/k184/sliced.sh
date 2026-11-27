#!/bin/bash
# usage: sliced.sh TREE [EXTRA_TEST...]: runs every daemon-less python test that reads a touched source file, then the
# extras; prints one line per test, with failures and NOTRUN output
cd "$1" || exit 2; shift
n=0
for t in $(grep -lE "host_create_ex|host_hashed_create_txn|server_raft_host_create_retained|create_refusal|CREATE_REFUSAL|efs_fuse_create_at|efs_fuse_create_resume_wait|host_apply_dispatch|HOST_CREATE_F|host_fault_hold_file|csrc.module\(['\"](raft_host|meta_apply|efs_fuse)['\"]|raft_host\.c|namespace\.c|create\.c" tests/*.py) "$@"; do
    case $t in tests/faults/*) ;; *) grep -q 'k33_daemons' "$t" && continue ;; esac
    n=$((n+1))
    out=$(python3 "$t" 2>&1); rc=$?
    echo "$t rc=$rc"
    [ $rc != 0 ] && echo "$out" | grep -v '^ ' | tail -3 | cut -c1-300
    echo "$out" | grep NOTRUN | cut -c1-200
done
echo "ran $n"
