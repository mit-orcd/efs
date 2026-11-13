#!/bin/sh
# K126 mutants (review round: seven), each alone, on a copy of the tested tree (run from the repository root of a checkout, on a Linux test host).
# usage: scripts/evidence/k126/mutants.sh <tree> <outdir>
# For each mutant: copy <tree> to <outdir>/m, apply the edit, build libefs/efsd/efs-mgmt/efs-fuse, run the five K126 tests and
# record which fail (a mutant is KILLED when at least one fails). Needs TMPDIR on the test host (never /data1, /data2).
set -u
TREE=$1; OUT=$2
mkdir -p "$OUT"
tests='tests/test_k121_dirop.py unlink|tests/test_k121_dirop.py rename|tests/test_k126_victim.py|tests/test_k126_client_refresh.py unlink|tests/test_k126_client_refresh.py rename|scripts/evidence/k126/readindex.py'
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
run client_resend_removed sh -c "perl -0pi -e 's/if \(rc != EFS_ERR_STALE \|\| efs_client_rpc_past_deadline\(\)\)\n            break;\n        fresh_vic = 1;/break;/' src/client/ops.c && perl -0pi -e 's/if \(rc == EFS_ERR_STALE\) \{\n                \/\* a refusal[^\n]*\n                have_vic = 0;\n                fresh_vic = 1;\n                t--;\n                continue;\n            \}/if (rc == EFS_ERR_STALE)\n                break;/' src/client/ops.c"
# 3 the tuple sent as zeros
run tuple_sent_as_zeros perl -0pi -e 's/    if \(victim\)\n        req->victim = \*victim;\n//g' src/client/inode_rpc.c
# 4 the covered mask not passed: the check reads the inode and lane groups again (readindex.py shows the count)
run mask_not_passed perl -0pi -e 's/(            rc = host_read_inode_lanes_reuse\(h, ino, hint, &covered\);)/            covered = 0;\n$1/' src/server/raft_host.c
# 5 the link count not compared
run nlink_not_compared perl -0pi -e 's/if \(nl != v->nlink\)/if (0)/' src/server/raft_host.c
# 6 the revision not compared (size still is)
run revision_not_compared perl -0pi -e 's/\(rev != v->revision \|\| st\.size != v->size\)/(st.size != v->size)/' src/server/raft_host.c
# 7 the transaction path without its own compare
run txn_compare_removed perl -0pi -e 's/    if \(rc == EFS_OK && !expiry\)\n        rc = host_victim_check\(/    if (0)\n        rc = host_victim_check(/' src/server/raft_host.c
