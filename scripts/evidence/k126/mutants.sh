#!/bin/sh
# K126 mutants, each alone, on a copy of the tested tree (run from the repository root of a checkout, on a Linux test host).
# usage: scripts/evidence/k126/mutants.sh <tree> <outdir>
# For each mutant: copy <tree> to <outdir>/m, apply the edit, build libefs/efsd/efs-mgmt/efs-fuse, run the five K126 tests and
# record which fail (a mutant is KILLED when at least one fails). Needs TMPDIR on the test host (never /data1, /data2).
set -u
TREE=$1; OUT=$2
mkdir -p "$OUT"
tests='tests/test_k121_dirop.py unlink|tests/test_k121_dirop.py rename|tests/test_k126_victim.py|tests/test_k126_client_refresh.py unlink|tests/test_k126_client_refresh.py rename'
run() {
  name=$1; shift
  rm -rf "$OUT/m"; mkdir -p "$OUT/m"; (cd "$TREE" && tar -cf - --exclude='*.o' --exclude=.git . ) | (cd "$OUT/m" && tar -xf -)
  (cd "$OUT/m" && "$@") || { echo "$name: EDIT FAILED"; return; }
  (cd "$OUT/m" && make -j16 >/dev/null 2>&1 && make -j16 tests/faults/efsd >/dev/null 2>&1) || { echo "$name: BUILD FAILED"; return; }
  echo "== $name"
  echo "$tests" | tr '|' '\n' | while read -r t; do
    (cd "$OUT/m" && python3 $t > "$OUT/$name.$(echo "$t" | tr ' /' '__').log" 2>&1); echo "  $t -> rc=$?"
  done
}
# 1 the handler compare removed
run handler_compare_removed perl -0pi -e 's/(    if \(!v\)\n        v = &none;\n)/$1    return EFS_OK; \/* MUTANT *\/\n/' src/server/raft_host.c
# 2 the client resend removed (unlink and rename)
run client_resend_removed sh -c "perl -0pi -e 's/if \(rc != EFS_ERR_STALE \|\| efs_client_rpc_past_deadline\(\)\)\n            break;\n        fresh_vic = 1;/break;/' src/client/ops.c && perl -0pi -e 's/if \(rc == EFS_ERR_STALE\) \{\n                have_vic = 0;\n                fresh_vic = 1;\n                continue;\n            \}/if (rc == EFS_ERR_STALE)\n                break;/' src/client/ops.c"
# 3 the tuple sent as zeros
run tuple_sent_as_zeros perl -0pi -e 's/    if \(victim\)\n        req->victim = \*victim;\n//g' src/client/inode_rpc.c
