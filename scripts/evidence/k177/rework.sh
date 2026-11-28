#!/bin/bash
# K177 rework runs. Run from a `git archive` tree; WORK (default: its parent)
# takes the logs, TMPDIR and the load files.
#   rework.sh single          make, then the seven gate tests, the stop tests and detached.py, once each
#   rework.sh load ROUNDS     (after single) the seven tests plus a second test_stop_progress,
#                             8 at once, beside our own disk writers
#   rework.sh gate ROUNDS     (after single) the seven tests as scripts/make_test_summary.sh schedules
#                             them with EFS_TEST_JOBS=8 (its pool slots; stop_progress and bench alone),
#                             beside the same disk writers; LIMIT (default 300) seconds per command
#   rework.sh beside CMD...   CMD beside the same disk writers
cd "$(dirname "$0")/../../.." || exit 2
W=${WORK:-$(dirname "$PWD")}
D=$W/load
mkdir -p "$W/tmp" "$W/logs"
export TMPDIR=$W/tmp
SEVEN=(
  "tests/test_stop_progress.py"
  "tests/test_k54_member2_unmount.py"
  "tests/test_bench_published.py"
  "tests/test_k157_stop_lock.py"
  "tests/test_k109_stalled_member_unmount.py"
  "tests/posix/posix_expiry.py --private"
  "tests/test_pump_logging.py"
)
run() { # log-dir name command...
  local L=$1 n=$2; shift 2
  local S=$(date +%s.%N)
  timeout 300 "$@" > "$L/$n.log" 2>&1
  local rc=$?
  echo "$n rc=$rc secs=$(echo "$(date +%s.%N)-$S" | bc) :: $*" >> "$L/summary.txt"
}
# SYNC_WRITERS (default 1) 4 KiB O_DSYNC writers and BIG_WRITERS (default 0) writers of 1 GiB direct files,
# until stop_writers.
start_writers() {
  mkdir -p "$D"; touch "$D/on"; writers=()
  for w in $(seq 1 "${BIG_WRITERS:-0}"); do ( while [ -e "$D/on" ]; do dd if=/dev/zero of="$D/big$w" bs=1M count=1024 oflag=direct conv=fdatasync status=none || break; done ) & writers+=($!); done
  for w in $(seq 1 "${SYNC_WRITERS:-1}"); do ( while [ -e "$D/on" ]; do dd if=/dev/zero of="$D/sync$w" bs=4k count=500 oflag=dsync status=none || break; done ) & writers+=($!); done
}
stop_writers() { rm -f "$D/on"; wait "${writers[@]}"; rm -rf "$D"; }
# sectors written and ms busy of the device under WORK
disk() { awk -v d="$(basename "$(readlink -f "$(df --output=source "$W" | tail -1)")")" '$3==d {print $10, $13}' /proc/diskstats; }

case $1 in
single)
  L=$W/logs/single; mkdir -p "$L"
  run "$L" build make -j8
  run "$L" build-faults make -j8 tests/faults/efsd
  for t in "${SEVEN[@]}"; do n=$(basename "${t%% *}" .py); run "$L" "$n" python3 $t; done
  for t in test_client_processes test_client_stop test_k177_stop_window; do run "$L" $t python3 tests/$t.py; done
  run "$L" stop_control make test-stop-control
  run "$L" detached python3 scripts/evidence/k177/detached.py "$L/detached-evidence"
  echo DONE >> "$L/summary.txt" ;;
load)
  for r in $(seq 1 "$2"); do
    L=$W/logs/load/round$r; mkdir -p "$L"
    start_writers
    read -r s0 b0 <<< "$(disk)"; t0=$(date +%s.%N)
    tests=(); i=0
    for t in "${SEVEN[@]}" "tests/test_stop_progress.py"; do
      i=$((i+1)); n=$i-$(basename "${t%% *}" .py)
      mkdir -p "$W/tmp/r$r-$i"
      TMPDIR=$W/tmp/r$r-$i run "$L" "$n" python3 $t &
      tests+=($!)
    done
    wait "${tests[@]}"
    read -r s1 b1 <<< "$(disk)"; t1=$(date +%s.%N)
    stop_writers
    echo "disk round$r: sync_writers=${SYNC_WRITERS:-1} big_writers=${BIG_WRITERS:-0} secs=$(echo "$t1-$t0" | bc) write_MiB_s=$(echo "($s1-$s0)/2048/($t1-$t0)" | bc) busy_pct=$(echo "($b1-$b0)/10/($t1-$t0)" | bc) refusals=$(cat "$L"/[1-8]-*.log | grep -c 'without a FUSE connection')" >> "$L/summary.txt"
    echo DONE >> "$L/summary.txt"
  done
  echo ALLDONE > "$W/logs/load/done" ;;
gate)
  # The runner's own scheduler block, fed these seven commands instead of the whole recipe.
  sched=$(sed -n '/^python3 - <<"EOP"$/,/^EOP$/p' scripts/make_test_summary.sh | sed '1d;$d')
  [ -n "$sched" ] || { echo "no scheduler block in scripts/make_test_summary.sh" >&2; exit 2; }
  for r in $(seq 1 "$2"); do
    L=$W/logs/gate/round$r; mkdir -p "$L" tmp
    rm -f tmp/fail-*.log
    printf 'python3 %s\n' "${SEVEN[@]}" > cmds.txt
    start_writers
    read -r s0 b0 <<< "$(disk)"; t0=$(date +%s.%N)
    EFS_TEST_JOBS=8 EFS_TEST_CMD_TIMEOUT=${LIMIT:-300} python3 -c "$sched"
    read -r s1 b1 <<< "$(disk)"; t1=$(date +%s.%N)
    stop_writers
    cp summary.txt timings.tsv "$L/"; cp tmp/fail-*.log "$L/" 2>/dev/null
    echo "disk round$r: limit=${LIMIT:-300} sync_writers=${SYNC_WRITERS:-1} big_writers=${BIG_WRITERS:-0} secs=$(echo "$t1-$t0" | bc) write_MiB_s=$(echo "($s1-$s0)/2048/($t1-$t0)" | bc) busy_pct=$(echo "($b1-$b0)/10/($t1-$t0)" | bc) refusals=$(cat "$L"/fail-*.log 2>/dev/null | grep -c 'without a FUSE connection')" >> "$L/summary.txt"
  done
  echo ALLDONE > "$W/logs/gate/done" ;;
beside)
  shift; start_writers; "$@"; rc=$?; stop_writers; exit $rc ;;
*) sed -n 2,10p "$0"; exit 2 ;;
esac
