#!/bin/bash
# k106-fcstor013-live.sh <dir> <tag> <group>...: the live tests the K106 ruling names, on <dir>/tree, one at a time,
# logs in <dir>/<tag>/. Groups: units, false-cut, load, halt, k34k35, inflight, sites, rebuild. Tests that pin TCP run through
# scripts/evidence/k205b/live_over.py, which sets the transport, counts the client log lines and checks the RDMA mounts.
D=$1 TAG=$2; shift 2
export EFS_FUSE_PREFIX=$D/fuse2 LD_LIBRARY_PATH=$D/fuse2/lib EFS_RDMA_DEV=mlx5_0 EFS_EVIDENCE_PORTS=20000-20099
export K205B_PORTS=20000-20099 EFS_K205B_RM="$HOME/bin/edelete --force --delete"
O=$D/$TAG; mkdir -p $D/tmp $O; cd $D/tree
over() { # transport log-name test-path-under-tests [args]; an NAME=value before the test goes through env
  local tr=$1 n=$2; shift 2; local e=(); while [[ $1 == *=* ]]; do e+=("$1"); shift; done
  local s=$(date +%s)
  env TMPDIR=$D/tmp K106_QUOTA=16G "${e[@]}" timeout -k 30 600 python3 -u scripts/evidence/k205b/live_over.py $D/tree $tr "$@" </dev/null > $O/$n-$tr.log 2>&1; local rc=$?
  echo "rc=$rc $(( $(date +%s) - s ))s $tr $n $(grep -E '^live_over [^ ]+ ' $O/$n-$tr.log | sed 's/.*transport=[a-z]* rc=[0-9]* //')"
  grep -q 'Exception in thread' $O/$n-$tr.log && echo "    NOTRUN: a driver thread died"
  grep -qE '^(threads=[0-9]+ pulse=1|pulse=1).* pulses=0\b' $O/$n-$tr.log && echo "    NOTRUN: no pulse delivered"
  grep -hE '^threads=|^pulse=|^K106 |^REBUILD |^  count over|^  last status|client log:|PASS|error thread|AssertionError|FAIL' $O/$n-$tr.log | head -6 | cut -c1-420 | sed 's/^/    /'
}
plain() { # transport log-name command...: a test that takes the run's EFS_TRANSPORT
  local tr=$1 n=$2; shift 2; local s=$(date +%s)
  env TMPDIR=$D/tmp MEMBER_PROOF=1 EFS_TRANSPORT=$tr timeout -k 30 600 "$@" </dev/null > $O/$n-$tr.log 2>&1; local rc=$?
  echo "rc=$rc $(( $(date +%s) - s ))s $tr $n rdma-lines=$(grep -c '^MEMBER-TRANSPORT .*transport[ a-z]*: rdma on' $O/$n-$tr.log)"
  grep -hE 'PASS|AssertionError|FAIL' $O/$n-$tr.log | tail -3 | cut -c1-320 | sed 's/^/    /'
}
date -u; uptime
for f in efs-fuse tests/faults/efsd; do echo "BUILD $f $(sha256sum $f | cut -c1-16)"; done
for g in "$@"; do echo "== $g"; case $g in
false-cut) for tr in tcp rdma; do for k in truncate append create chmod utimens xattr flock; do over $tr false-cut-$k test_k114_false_cut.py $k; done; done ;;
load) for r in 1 2 3; do for tr in tcp rdma; do
        over $tr healthy4-pulse-r$r K106_PULSE=1 ../scripts/evidence/task-gg/healthy_load.py
        over $tr healthy16-pulse-r$r K106_PULSE=1 K106_THREADS=16 ../scripts/evidence/task-gg/healthy_load.py
        over $tr moves-pulse-r$r K106_PULSE=1 ../scripts/evidence/task-gg/leader_moves.py
      done; done ;;
stop) for r in 1 2 3; do for s in 4.5 5.5; do over tcp stop$s-r$r K106_STOP_S=$s ../scripts/evidence/task-gg/healthy_load.py; done; done ;;
smoke) over tcp false-cut-append test_k114_false_cut.py append; over rdma false-cut-append test_k114_false_cut.py append
       over tcp moves-pulse K106_PULSE=1 ../scripts/evidence/task-gg/leader_moves.py ;;
final-load) for tr in tcp rdma; do over $tr healthy16-pulse-final K106_PULSE=1 ../scripts/evidence/task-gg/healthy_load.py
            over $tr moves-pulse-final K106_PULSE=1 ../scripts/evidence/task-gg/leader_moves.py; done ;;
final-halt) for r in 1 2 3; do for tr in tcp rdma; do over $tr halt-final-r$r test_k106_halt_fsync_live.py; done; done ;;
units) all=$(sed -n 's/^\tpython3 tests\/test_node_waiter_cut.py \([a-z_]*\).*/\1/p' Makefile); echo "waiter-cut scenarios in the make recipe: $(echo $all | wc -w)"
       for c in $all; do plain tcp waiter-$c python3 tests/test_node_waiter_cut.py $c; done ;;
rebuild) for r in $(seq 1 15); do over tcp rebuild5.5-r$r K106_STOP_S=5.5 ../scripts/evidence/k106/rebuild_after_stall.py; done
         for r in 1 2 3; do over tcp rebuild8-r$r K106_STOP_S=8 ../scripts/evidence/k106/rebuild_after_stall.py; done ;;
halt) for r in 1 2 3 4 5; do for tr in tcp rdma; do over $tr halt-r$r test_k106_halt_fsync_live.py; done; done ;;
k34k35) for tr in tcp rdma; do for t in k34_stop_put k35_fsync_degraded; do plain $tr $t python3 tests/test_$t.py; done; done
        plain tcp k35_placement python3 tests/test_k35_placement.py ;;
inflight) for tr in tcp rdma; do for k in commit report reportrewrite; do over $tr inflight-$k K106_EXPECT_VERDICTS=2 test_k106_inflight_live.py $k; done; done ;;
sites) for tr in tcp rdma; do for k in getchunks query mkdir; do over $tr sites-$k test_k114_read_sites_live.py $k; done; done ;;
*) echo "unknown group $g"; exit 2 ;;
esac; done
date -u; uptime; df -h /tmp | tail -1; echo "LIVE-DONE $*"
