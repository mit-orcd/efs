#!/bin/bash
# usage: mutants.sh TREE   (a tree at the fix head, run on the test host; EFS_FUSE_PREFIX and TMPDIR as for the build)
# Rebuilds tests/test_find_res_interface for the fix and for each mutant of the close exemption in
# src/client/efs_fuse/find_res.c. Expected: "fixed: rc=0", every mutant rc!=0 (134 abort, 124 hang killed by timeout).
cd "$1" || exit 2
F=src/client/efs_fuse/find_res.c; SAVE=$(mktemp); cp $F "$SAVE"
run() {
  make tests/test_find_res_interface >/dev/null 2>&1 || { echo "$1: BUILD FAIL"; return; }
  timeout 20 ./tests/test_find_res_interface >/dev/null 2>&1; echo "$1: rc=$?"
}
run fixed
for m in 's/int close_only=command.token \&\& !command.limit;/int close_only=command.token;/' \
         's/int close_only=command.token \&\& !command.limit;/int close_only=!command.limit;/' \
         's/int close_only=command.token \&\& !command.limit;/int close_only=0;/' \
         's/g_find_work>=2 \&\& !close_only/g_find_work>=2/'; do
  cp "$SAVE" $F; sed -i "$m" $F; cmp -s $F "$SAVE" && echo "mutant did not apply: $m"
  run "mutant $m"
done
cp "$SAVE" $F; rm -f "$SAVE"; make tests/test_find_res_interface >/dev/null 2>&1
