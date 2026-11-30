#!/bin/bash
# own_runs.sh SRC FAULTS OUT tcp|rdma : the single-host own-run batch of the candidate run plan
# (docs/status/2026-11/candidate-run-plan-20261121.md, runs T1 and R1) on this host. One host, private ports
# 19500-19700, any host. TCP leaves owed-harnesses out: the candidate run has them as groups Ha to He; the kill lines are the settled K110 recipe (task-gh/k110-settled-tcp.cmds), not tcp-h01's unsettled ones; rdma needs RDMA_DEV and RDMA_IP (see run_cmds.sh). Exit 1 if any command file failed.
set -u
S=$1; F=$2; out=$3; tr=$4; h=$(dirname "$0")/../task-ey/controller/h; here=$(dirname "$0")
case $tr in
  tcp)  set -- tcp-h01-live k110-settled-tcp tcp-h02 tcp-h03 tcp-h04 tcp-h05 tcp-h06 tcp-h08 tcp-h14b clean-stop;;
  rdma) set -- rdma-h01 rdma-h02 tcp-h03 rdma-h04 rdma-h05 rdma-h06 rdma-h08 rdma-dirops rdma-h14 rdma-k42-e2 owed-harnesses k43-rdma-variant;;
  *) echo "usage: $0 SRC FAULTS OUT tcp|rdma" >&2; exit 2;;
esac
run_files() {
  local plan=$1; shift
  local failed=0 n f
  for n in "$@"; do
    f=$h/$n.cmds; [ -f "$f" ] || f=$here/$n.cmds; [ -f "$f" ] || f=$here/../task-gh/$n.cmds; [ -f "$f" ] || f=$here/../task-gd/h/$n.cmds
    PLAN_ONLY=$plan "$here/run_cmds.sh" "$S" "$F" "$out" "$n" "$tr" "$f" || failed=1
  done
  return "$failed"
}
rc=0
# Publish the entire plan before either lane starts; a cut still names every
# missing repetition. Each command file retains its serial repetitions and its
# own results/log directory; run_cmds gives every repetition a private TMPDIR.
run_files 1 "$@" || rc=1
long= rest=()
if [ "$tr" = tcp ]; then
  for n in "$@"; do
    if [ "$n" = tcp-h04 ]; then long=$n; else rest+=("$n"); fi
  done
fi
if [ -n "$long" ]; then
  # tcp-h04 is the long membership/payload series. Its fixtures use private
  # dynamic ports, except the peer loop's dedicated 19600 range. The other
  # files use separate 19500..19580 ranges or private dynamic ports. Overlap
  # these independent files, not repetitions sharing a fixed port or fixture.
  # Both lanes remain descendants of this batch for candidate_run's timeout
  # cleanup. No test, repetition, assertion or deadline is removed or changed.
  run_files "" "$long" &
  long_pid=$!
  run_files "" ${rest[@]+"${rest[@]}"} || rc=1
  wait "$long_pid" || rc=1
else
  run_files "" "$@" || rc=1
fi
exit $rc
