#!/bin/bash
# K211, the fsync() EIO of a resend packed while its unit's RESOLVE applies, and piece 3 item (d).
#   eio.sh build     builds the trees fix, red and dev, and tools/nonet
#   eio.sh race      tests/test_k211_pack_apply_race.py: 20 rounds on fix, 5 on red (red must fail: fsync() EIO)
#   eio.sh related   the tests of the changed REPORT pack and commit paths, on fix (unit ones under nonet)
#   eio.sh writes    dev: append_beside.py past and below with K211_B_WRITES 1, 4 and 16, three runs each
#   eio.sh admit     dev with one more log line: which member admits reservations and which answers REPORTs
# Run directory, holding this script beside the trees (each without graphify-out/):
#   fix    the commit under test
#   red    fix without the second ticket read: eio.sh itself removes it (the fault hooks stay)
#   dev    devel a502ddd8b with this tree's scripts/evidence/k190/append_beside.py copied in, patched by
#          scripts/evidence/k211/unit_refusal_hooks.py TREE and scripts/evidence/k211/bar_window.py patch TREE
#   tools  nonet.c from scripts/evidence/k171/
# Ports 19500-19599, split leaders (K204_LEADERS=1,3), every step at most 290 s; leftover processes and mounts of this
# directory are stopped by pid; exit 99 on a kernel error in the journal.
R=$(cd "$(dirname "$0")" && pwd)
export PYTHONDONTWRITEBYTECODE=1 EFS_EVIDENCE_PORTS=19500-19599 EFS_EVIDENCE_REUSE=1
run() { # TREE NAME COMMAND...
  local t=$1 name=$2 start log rc; shift 2; start=$(date +%s); log=$R/logs/$t/$name.log
  mkdir -p "$R/logs/$t" "$R/tmp/$t-$name"
  (cd "$R/$t" && TMPDIR=$R/tmp/$t-$name timeout -k 5 290 "$@") > "$log" 2>&1; rc=$?
  for p in /proc/[0-9]*; do x=$(readlink "$p/exe" 2>/dev/null) || continue
    case $x in "$R"/*) echo "SWEEP kill ${p#/proc/} $x"; kill -9 "${p#/proc/}" ;; esac; done
  awk -v b="$R" 'index($2,b)==1{print $2}' /proc/mounts | while read -r m; do echo "SWEEP umount $m"; fusermount3 -u -z "$m"; done
  echo "$t $name rc=$rc wall=$(( $(date +%s)-start ))s"
  err=$(journalctl -k -p err --since "@$start" --no-pager 2>/dev/null | grep -v '^-- ')
  [ -z "$err" ] || { echo "KERNEL ERRORS, stopping:"; echo "$err" | tail -5; exit 99; }
  return $rc
}
case $1 in
build)
  python3 - "$R/red/src/server/raft_host.c" <<'EOF' || exit 3
import sys
p = sys.argv[1]
s = open(p).read()
a = s.find('        /* The mapping names this object. The apply writes it')
if a >= 0:
    end = 'if (rc != EFS_OK && rc != EFS_ERR_NOT_FOUND) return rc;\n'
    b = s.index(end, a) + len(end)
    open(p, 'w').write(s[:a] + s[b:])
print('red: second ticket read %s' % ('removed' if a >= 0 else 'already absent'))
EOF
  for t in fix red dev; do
    run $t build make -j8 efsd efs-fuse efs-mgmt || exit 3
    (cd "$R/$t" && sha256sum efsd efs-fuse efs-mgmt | cut -c1-16,65-)
  done
  for t in fix red; do run $t build-faults make -j8 tests/faults/efsd efs-fuse efs-mgmt || exit 3
    (cd "$R/$t" && sha256sum tests/faults/efsd | cut -c1-16,65-); done
  cc -O2 -o "$R/tools/nonet" "$R/tools/nonet.c" || exit 3 ;;
race)
  run fix race20 python3 tests/test_k211_pack_apply_race.py 20; grep -aE '^(round|rounds|K211|NOTRUN)|Error' "$R/logs/fix/race20.log"
  run red race5 python3 tests/test_k211_pack_apply_race.py 5; grep -aE '^(round|rounds|K211|NOTRUN)|Error' "$R/logs/red/race5.log" | cut -c1-400 ;;
related)
  run fix libefs make -j8 libefs.a efsd
  for x in k194_report_resolve k32_entry_count dir_migrate_visibility report_units_fast report_resolved_retry \
           report_partial_verdict publication_host publication_rpc publication_session_rpc; do
    run fix u-$x "$R/tools/nonet" python3 tests/test_$x.py; tail -2 "$R/logs/fix/u-$x.log" | cut -c1-300
  done
  run fix u-mkdir_alloc "$R/tools/nonet" python3 tests/mkdir_alloc_claim_gate.py; tail -2 "$R/logs/fix/u-mkdir_alloc.log"
  for x in pub_unit_forward_abort k209_late_prepare k189_commit_aborted k211_append_beside settings_listing; do
    [ -f "$R/fix/tests/test_$x.py" ] || continue
    run fix m-$x python3 tests/test_$x.py; tail -3 "$R/logs/fix/m-$x.log" | cut -c1-300
  done ;;
writes)
  export K204_LEADERS=1,3
  for i in 1 2 3; do for n in 1 4 16; do for s in past below; do
    d=$R/logs/dev/trace-$s-w$n-$i
    run dev $s-w$n-$i env K211_B_WRITES=$n EFS_RECEIPT_TRACE=1 K190_KEEP=1 K190_TRACE="$d" \
        python3 scripts/evidence/k190/append_beside.py 60 "$s"
    grep -aE '^append_beside: (shape|aborted|longest)' "$R/logs/dev/$s-w$n-$i.log" | cut -c1-600
  done; done; done ;;
admit)
  # item (a): which member admits the appender's reservations, and which answers the writer's REPORTs.
  python3 - "$R/dev/src/server/raft_host.c" <<'EOF' || exit 3
import sys
p = sys.argv[1]
s = open(p).read()
old = 'rc=host_append_transaction(h,ino,len,&q,&reserved,&hint);\n'
if 'k211 admit ' not in s:
    assert s.count(old) == 1
    s = s.replace(old, old + '        efs_telemetry_log(0,"k211 admit ino=%llu rc=%d\\n",(unsigned long long)ino,rc);\n')
    open(p, 'w').write(s)
EOF
  run dev build-admit make -j8 efsd efs-fuse efs-mgmt || exit 3
  (cd "$R/dev" && sha256sum efsd | cut -c1-16,65-)
  for l in 1,3 3,1; do
    d=$R/logs/dev/trace-admit-${l%,*}
    run dev admit-${l%,*} env K204_LEADERS=$l K190_KEEP=1 K190_TRACE="$d" \
        python3 scripts/evidence/k190/append_beside.py 30 past
    grep -aE '^append_beside: (shape|aborted|longest)' "$R/logs/dev/admit-${l%,*}.log" | cut -c1-600
    for i in 1 2 3; do
      echo "leaders $l member$i: admitted $(grep -ac 'k211 admit .* rc=0' "$d/member$i.log")" \
           "writer REPORTs $(grep -acE 'report-receipt .* nrec=([89]|[1-9][0-9]+) ' "$d/member$i.log")" \
           "file groups (odd ino shard = group 0): $(grep -ahoE 'k211 admit ino=[0-9]+' "$d/member$i.log" |
             awk -F= '{g[($2 % 2) ? 0 : 2]++} END {for (x in g) printf "g%s:%d ", x, g[x]}')"
    done
  done ;;
*) echo "usage: eio.sh build | race | related | writes | admit"; exit 2 ;;
esac
echo "EIO $1 DONE"
