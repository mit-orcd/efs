#!/bin/bash
# Part 1 of the 1.0.1 gate: make test-all, group G, on one head. Host node9901 (long runs; store on its data volume).
# About 30 min or more (the freeze page's figure). --small: one unit, tests/test_make_test_recipe.py, after the build.
. "$(dirname "$0")/common.sh"
body() {
    make -j16 all efsd > $D/build.log 2>&1 || return 1
    export EFS_TRANSPORT=tcp   # node9901 has mlx5_0: a test that sets no transport would take RDMA
    echo "p1: transport tcp (EFS_TRANSPORT=$EFS_TRANSPORT)"
    if [ "$SMALL" = 1 ]; then
        python3 tests/test_make_test_recipe.py
        return
    fi
    local rc=0
    EFS_TEST_JOBS=8 EFS_TEST_TARGET=test-all bash scripts/make_test_summary.sh || rc=$?
    grep -h "^TOTAL" summary.txt 2>/dev/null | sed "s/^/COUNT p1: /"
    # two lines judged by name. K62: it ran and is neither FAIL nor NOTRUN.
    local k62=tests/test_k062_shrink_regrow.py k234=tests/test_k190_unmount_hold.py v=PASS n=1 r
    { grep -qF $k62 cmds.txt && ! grep -v '^OVERBUDGET' summary.txt | grep -qF $k62; } || v=FAIL
    echo "COUNT K62 $v ($k62)"; [ $v = PASS ] || rc=1
    # K234: NOTRUN there means its trigger was not reached: run it alone, ten tries in all
    v=PASS
    if ! grep -qF $k234 cmds.txt || grep -v -e '^OVERBUDGET' -e '^NOTRUN' summary.txt | grep -qF $k234; then
        v=FAIL
    elif grep '^NOTRUN' summary.txt | grep -qF $k234; then
        v=NOTRUN
        while [ $v = NOTRUN ] && [ $n -lt 10 ]; do
            n=$((n+1)); r=0; timeout 600 python3 $k234 > $D/k234-$n.out 2>&1 || r=$?
            if [ $r -ne 0 ] && [ $r -ne 77 ]; then v=FAIL; elif [ $r -eq 0 ] && ! grep -q NOTRUN $D/k234-$n.out; then v=PASS; fi
        done
    fi
    echo "COUNT K234 $v (run $n of at most 10; $k234)"; [ $v = PASS ] || rc=1
    [ $rc -eq 0 ] || return 1
}
# HOST: the second argument (COMMIT HOST [--small]); the default is the host the part was measured on
case "${2:-}" in ""|--small) HOST_ARG=node9901;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
gate_main p1 "$HOST_ARG" cluster 30 "1.0.1 gate part 1: make test-all, group G" body "$@"
