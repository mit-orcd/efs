#!/bin/bash
# V5: five VERIFY rows' cells on one host. usage: run_cases.sh TREE RUNDIR tcp|rdma [CASE...]   (CASE = row name below; none = all)
# Run from a screen on a host held through the tracker; stores and TMPDIR under RUNDIR (a store_root run directory).
# One line per case on RUNDIR/summary.tsv: row, case, transport, rc, seconds, log. rc 0 pass, 77 NOTRUN, else fail.
tree=$1; run=$2; tr=$3; shift 3
cd "$tree" || exit 2
mkdir -p "$run/tmp"
export TMPDIR=$run/tmp EFS_STORE_ROOT=$run EFS_TRANSPORT=$tr MEMBER_PROOF=1 EFS_EVIDENCE_PORTS=30000-31999 EFS_K205_PORTS=30000-31999
[ "$tr" = rdma ] && export EFS_RDMA_DEV=${EFS_RDMA_DEV:-mlx5_0}
c() { # c ROW NAME CMD...   (leading VAR=val words of CMD are environment)
  local row=$1 name=$2; shift 2
  [ $# -gt 0 ] || return
  if [ -n "${WANT:-}" ] && ! echo " $WANT " | grep -q " $row "; then return; fi
  local log=$run/$row-$name-$tr.log s=$(date +%s)
  env "$@" > "$log" 2>&1 < /dev/null; local rc=$?
  printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$row" "$name" "$tr" "$rc" "$(( $(date +%s) - s ))" "$log" >> "$run/summary.tsv"
}
WANT=${WANT:-}
c K048 migrate_set python3 tests/test_k075_k048_migrate_set.py
c K048 readdir python3 tests/test_k48_readdir.py
c K113 snapshot_import python3 tests/test_k22_snapshot_import.py
c K136 digest_alone python3 tests/test_k136_replica_digest.py
c K205 write_stop3 K205_STOP=3 python3 tests/test_k205_write_stopped.py
c K205 write_stop2 K205_STOP=2 python3 tests/test_k205_write_stopped.py
c K205 write_stop3_term K205_STOP=3 K205_SIG=term python3 tests/test_k205_write_stopped.py
c K205 prepare_stopped python3 tests/test_k205_prepare_stopped.py
c K205 utimens_stopped python3 tests/test_k205_utimens_stopped.py
c K217 dropped_read python3 tests/test_k217_dropped_read.py
c K217 shapes python3 tests/test_k217_shapes.py
c K217 k201_window_tail python3 tests/test_k201_mounted.py window tail
echo ALLDONE > "$run/done"
