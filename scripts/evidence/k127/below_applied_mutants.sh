#!/bin/bash
# K127 below-applied: build the branch tree, run the two unit tests, then each mutant (a copy of the tree with
# one edit) and report which named test fails. usage: below_applied_mutants.sh <tree> <outdir>
# env: EFS_FUSE_PREFIX (libfuse with lib64 and include), TMPDIR.
set -u
BR=$1; A=$2; mkdir -p "$A"; T=$A/times.tsv; : > "$T"
step() { local n=$1 d=$2; shift 2; local t0=$(date +%s)
  (cd "$d" && "$@") > "$A/$n.log" 2>&1; local rc=$?
  printf "%s\t%d\t%d\n" "$n" $rc $(( $(date +%s) - t0 )) >> "$T"; return $rc; }
step br-build "$BR" make -j16 tests/test_raft tests/test_snap_import_pump
step br-test_raft "$BR" ./tests/test_raft
step br-test_pump "$BR" ./tests/test_snap_import_pump
for m in m1 m2 m3 m4 m5 m6 m7 m8 m9; do
  D=$BR-$m; rm -rf "$D"; cp -a "$BR" "$D"
  python3 - "$D" "$m" > "$A/$m-patch.log" 2>&1 <<'PY'
import sys
d, m = sys.argv[1], sys.argv[2]
raft, host = d + '/src/raft/raft.c', d + '/src/server/raft_host.c'
rep = {
 # clean member may roll back
 'm1': (raft, 'int repair = r->resync_requested && incl >= r->snap_idx &&', 'int repair = incl >= r->snap_idx &&'),
 # only the wave 103 equal index
 'm2': (raft, 'incl <= r->last_applied;\n    if (incl == 0', 'incl == r->last_applied;\n    if (incl == 0'),
 # host install guard back to refusing below applied
 'm3': (raft, 'term != r->imp_term || incl < r->snap_idx ||', 'term != r->imp_term || incl < r->last_applied || incl < r->snap_idx ||'),
 # host drops an image below applied although a resync is pending
 'm4': (host, 'if ((applied >= incl && !efs_raft_resync_pending(h->g[gi].r)) ||', 'if (applied >= incl ||'),
 # no checkpoint rewind before the mark goes
 'm5': (host, 'if (ok && host_applied_rewind(h, g) != EFS_OK) {', 'if (0 && ok && host_applied_rewind(h, g) != EFS_OK) {'),
 # deferred request never applied
 # install guard drops the resync condition
 'm7': (raft, '(incl <= r->last_applied && !r->resync_requested))', '(0))'),
 # commit not dropped on a rollback
 'm8': (raft, 'if (rolled_back && r->commit_index > incl)', 'if (0 && rolled_back && r->commit_index > incl)'),
 # the no-resync equal-index drop removed from the host pass
 'm9': (host, 'if ((applied >= incl && !efs_raft_resync_pending(h->g[gi].r)) ||', 'if (applied > incl ||'),
 'm6': (raft, '    if (r->resync_deferred) {\n        r->resync_deferred = 0;\n        (void)efs_raft_request_resync(r);\n    }\n', ''),
}[m]
s = open(rep[0]).read()
assert s.count(rep[1]) == 1, m
open(rep[0], 'w').write(s.replace(rep[1], rep[2]))
print('patched', m, rep[0])
PY
  step $m-build "$D" make -j16 tests/test_raft tests/test_snap_import_pump
  step $m-test_raft "$D" ./tests/test_raft
  step $m-test_pump "$D" ./tests/test_snap_import_pump
done
echo done > "$A/ALLDONE"
