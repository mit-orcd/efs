#!/bin/bash
# own_runs.sh SRC FAULTS OUT tcp|rdma : the single-host own-run batch of the candidate run plan
# (docs/status/2026-11/candidate-run-plan-20261121.md, runs T1 and R1) on this host. One host, private ports
# 19500-19700, any host. TCP leaves owed-harnesses out: the candidate run has them as groups Ha to He; the kill lines are the settled K110 recipe (task-gh/k110-settled-tcp.cmds), not tcp-h01's unsettled ones; rdma needs RDMA_DEV and RDMA_IP (see run_cmds.sh). Exit 1 if any command file failed.
set -u
S=$1; F=$2; out=$3; tr=$4; h=$(dirname "$0")/../task-ey/controller/h; here=$(dirname "$0")
case $tr in
  tcp)  set -- tcp-h01-live k110-settled-tcp tcp-h02 tcp-h03 tcp-h04 tcp-h05 tcp-h06 tcp-h08 tcp-h14b clean-stop;;
  rdma) set -- rdma-h01 rdma-h02 tcp-h03 rdma-h04 rdma-h05 rdma-h06 rdma-h08 rdma-dirops rdma-h14 rdma-k42-e2 owed-harnesses;;
  *) echo "usage: $0 SRC FAULTS OUT tcp|rdma" >&2; exit 2;;
esac
rc=0
for plan in 1 ""; do  # first every command file's planned.tsv, so a batch cut at its ceiling shows what it did not run
  for n in "$@"; do f=$h/$n.cmds; [ -f "$f" ] || f=$here/$n.cmds; [ -f "$f" ] || f=$here/../task-gh/$n.cmds; PLAN_ONLY=$plan "$here/run_cmds.sh" "$S" "$F" "$out" "$n" "$tr" "$f" || rc=1; done
done
exit $rc
