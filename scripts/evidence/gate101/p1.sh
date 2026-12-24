#!/bin/bash
# Part 1 of the 1.0.1 gate: make test-all, group G, on one head. Host node9901 (long runs; store on its data volume).
# About 30 min or more (the freeze page's figure). --small: one unit, tests/test_make_test_recipe.py, after the build.
. "$(dirname "$0")/common.sh"
body() {
    make -j16 all efsd > $D/build.log 2>&1 || return 1
    if [ "$SMALL" = 1 ]; then
        python3 tests/test_make_test_recipe.py
    else
        EFS_TEST_JOBS=8 EFS_TEST_TARGET=test-all bash scripts/make_test_summary.sh || return 1
        grep -h "^TOTAL" summary.txt 2>/dev/null | sed "s/^/COUNT p1: /"
    fi
}
# HOST: the second argument (COMMIT HOST [--small]); the default is the host the part was measured on
case "${2:-}" in ""|--small) HOST_ARG=node9901;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
gate_main p1 "$HOST_ARG" cluster 30 "1.0.1 gate part 1: make test-all, group G" body "$@"
