#!/bin/sh
# K128 mutants (eight: the K128 ones, two for the K132 owner guard in the batch, three from the review of Nov 13: M16, M10, M9), each alone, on a copy of the tested tree (run on a Linux test host with FUSE).
# usage: scripts/evidence/k128/mutants.sh <tree> <outdir> [gate runs, default 3]
# For each mutant: copy <tree> to <outdir>/m, apply the edit, build, run the unit test (tests/test_mtime_prepare_batch.py)
# and the gate (tests/test_k128_utimens_writer.py, <runs> times) and record rc per run (a mutant is KILLED when one fails).
# Needs TMPDIR on the test host (never /data1, /data2).
set -u
TREE=$1; OUT=$2; RUNS=${3:-3}
mkdir -p "$OUT"
run() {
  name=$1; shift
  [ -d "$OUT/m" ] && "${EDELETE:-$HOME/bin/edelete}" --force --delete "$OUT/m" >/dev/null 2>&1; mkdir -p "$OUT/m"; (cd "$TREE" && tar -cf - --exclude='*.o' --exclude=.git . ) | (cd "$OUT/m" && tar -xf -)
  (cd "$OUT/m" && "$@") || { echo "$name: EDIT FAILED"; return; }
  (cd "$OUT/m" && make -j8 >/dev/null 2>&1 && make -j8 tests/faults/efsd >/dev/null 2>&1) || { echo "$name: BUILD FAILED"; return; }
  echo "== $name"
  (cd "$OUT/m" && python3 tests/test_mtime_prepare_batch.py > "$OUT/$name.unit.log" 2>&1); echo "  tests/test_mtime_prepare_batch.py -> rc=$?"
  (cd "$OUT/m" && python3 tests/test_append_owner_guard.py > "$OUT/$name.owner.log" 2>&1); echo "  tests/test_append_owner_guard.py -> rc=$?"
  i=1
  while [ "$i" -le "$RUNS" ]; do
    (cd "$OUT/m" && timeout 600 python3 tests/test_k128_utimens_writer.py > "$OUT/$name.gate$i.log" 2>&1); echo "  tests/test_k128_utimens_writer.py run $i -> rc=$? ($(grep -h 'utimens x' "$OUT/$name.gate$i.log" | cut -c1-40); $(grep -h 'fraction of alone' "$OUT/$name.gate$i.log" | sed 's/.*fraction/fraction/'))"
    i=$((i+1))
  done
}
# 1 the STALE-to-BUSY mapping removed
run stale_to_busy_removed perl -0pi -e 's/return rc == EFS_ERR_STALE \? EFS_ERR_BUSY : rc;/return rc;/' src/server/raft_host.c
# 2 batching removed: each image is proposed on its own with its own wait (host_mtime_prepare as before)
run batching_removed perl -0pi -e 's/    if \(!ctx->batch\.cap\)\n        host_txn_batch_init\(&ctx->batch, HOST_TXN_BATCH_BYTES, 0, ctx->refs, &ctx->nrefs,\n                            \(int\)\(sizeof\(ctx->refs\) \/ sizeof\(ctx->refs\[0\]\)\)\);\n    rc = host_txn_batch_add\(ctx->base\.host, &ctx->batch,\n        efs_raft_shard_group\(\(\(uint32_t\)image->key\[0\] << 8\) \| image->key\[1\]\),\n        cmd, n, ctx->base\.hint\);\n    if \(rc == EFS_OK\) \+\+ctx->images;\n    return rc;/    return host_propose_wait(ctx->base.host, efs_raft_shard_group(((uint32_t)image->key[0] << 8) | image->key[1]), cmd, n, ctx->base.hint);/' src/server/raft_host.c
# 3 the abort after a refused batch member removed: a COMMIT goes ahead although a PREPARE did not apply
run abort_after_refusal_removed perl -0pi -e 's/if \(decision == EFS_TXN_COMMIT && prepared != EFS_OK\) \{/if (0) {/' src/server/raft_host.c
# 4 the owner row exclusive again in utimens (K132 guard routing removed from host_mtime_prepare)
run owner_exclusive perl -0pi -e 's/if \(host_owner_row_unchanged\(image->key, image->klen, EFS_TXN_PUT/if (0 \&\& host_owner_row_unchanged(image->key, image->klen, EFS_TXN_PUT/' src/server/raft_host.c
# 5 the owner row left out of the batch
run owner_skipped perl -0pi -e 's/int kind = EFS_TXN_EXCL_VALUE, rc;\n/int kind = EFS_TXN_EXCL_VALUE, rc;\n    if (host_owner_row_unchanged(image->key, image->klen, EFS_TXN_PUT, image->expected, image->expected_len, image->value, image->new_len)) return EFS_OK;\n/' src/server/raft_host.c
# 6 (review M16) the STALE-to-BUSY return dead-coded, the text kept: only a test that calls host_regular_mtime sees it
run stale_dead_coded perl -0pi -e 's/(static int host_regular_mtime\(.*?)return rc == EFS_ERR_STALE \? EFS_ERR_BUSY : rc;/$1if (0) return rc == EFS_ERR_STALE ? EFS_ERR_BUSY : rc;\n    return rc;/s' src/server/raft_host.c
# 7 (review M10) COMMIT without proposing the buffered batch: the PREPAREs never reach the log
run commit_without_flush perl -0pi -e 's/if \(decision == EFS_TXN_COMMIT && ctx->batch\.cap\)\n        sent = host_txn_batch_flush/if (0)\n        sent = host_txn_batch_flush/' src/server/raft_host.c
# 8 (review M9) the second image forced to the guard kind: its PREPARE hangs the utimens (the gate's wall bound ends it)
run image2_forced_guard perl -0pi -e 's/if \(host_owner_row_unchanged\(image->key, image->klen, EFS_TXN_PUT, image->expected,/if (ctx->images == 1 || host_owner_row_unchanged(image->key, image->klen, EFS_TXN_PUT, image->expected,/' src/server/raft_host.c
