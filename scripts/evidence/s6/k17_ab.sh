#!/bin/bash
# k17_ab.sh DIR [RUNS_PER_SOURCE [SECONDS]]: the K017 two-source comparison (coordinator, Nov 27). Run it inside screen.
# DIR (local disk) holds new.tar.gz and old.tar.gz: each a `git archive` of one product commit with the same
# scripts/evidence/k17 and scripts/evidence/w125 laid over it. Both are built as the failing run of Nov 27 was (plain
# make, no EFS_FAULTS=1; the harness runs tests/faults/efsd, efs-fuse and efs-mgmt). When DIR/xroot holds the kept stores
# of the xorinox run, their two bad files are read back first with the new build (k17_replay.py). Then c1_one_host.py, new
# and old alternating: first RUNS_PER_SOURCE each with --no-reread (the earlier check: phase unchanged), then the same with
# B verifying after A exited (phase fixed). Lines per run, saved read and settled file go to DIR/results.txt
# (k17_ab_report.py). A run with nothing wrong and no saved read is deleted; any other keeps its stores and logs under
# DIR/runs. The series ends at wrong data (STOP in DIR/rc), a harness failure or a process left behind. DIR/rc is the done
# marker. Environment: EFS_FUSE_PREFIX (required), NEW_SHA, OLD_SHA (build identity), EDELETE (default edelete). It refuses
# a DIR already used, except with RESUME=1: a stopped series goes on with the binaries identity.txt names (no build, no
# replay), moving the old rc aside and skipping every run results.txt already has a start line for.
set -u
D=$(cd "$1" && pwd) N=${2:-10} S=${3:-150}
here=$(cd "$(dirname "$0")" && pwd)
done_() { echo "$1 $(date -u '+%FT%TZ')" | tee "$D/rc"; exit; }
export TMPDIR=$D/tmp EFS_FUSE_PREFIX=${EFS_FUSE_PREFIX:?}
if [ "${RESUME:-}" ]; then
  [ -f "$D/rc" ] && [ -f "$D/results.txt" ] || { echo "k17_ab: $D holds no stopped series" >&2; exit 2; }
  mv "$D/rc" "$D/rc.before-resume-$(date -u '+%H%M%S')" || exit 2
  mkdir -p "$D/tmp" "$D/runs" || done_ SETUP
  for src in new old; do
    (cd "$D/$src" && sha256sum efsd efs-fuse efs-mgmt tests/faults/efsd) > "$D/tmp/sums" || done_ "SETUP $src"
    while read -r line; do grep -qxF "$line" "$D/identity.txt" || done_ "SETUP $src differs from identity.txt"; done < "$D/tmp/sums"
  done
  echo "resume $(date -u '+%FT%TZ')" >> "$D/results.txt"
else
[ -e "$D/runs" ] || [ -e "$D/new" ] || [ -e "$D/old" ] && { echo "k17_ab: $D was used" >&2; exit 2; }
mkdir "$D/tmp" "$D/runs" || done_ SETUP
for src in new old; do
  case $src in new) sha=${NEW_SHA:?} ;; old) sha=${OLD_SHA:?} ;; esac
  mkdir "$D/$src" && tar -xzf "$D/$src.tar.gz" -C "$D/$src" || done_ "SETUP $src"
  (cd "$D/$src" && EFS_GIT_ID=${sha:0:9} EFS_GIT_DESCRIBE=${sha:0:9} EFS_GIT_BRANCH=k17ab make -j16 efsd efs-fuse efs-mgmt tests/faults/efsd) > "$D/build-$src.log" 2>&1 || done_ "BUILD-FAILED $src"
  { echo "$src $sha"; "$D/$src/efsd" --version; (cd "$D/$src" && sha256sum efsd efs-fuse efs-mgmt tests/faults/efsd); } >> "$D/identity.txt" 2>&1
done
if [ -d "$D/xroot" ]; then
  python3 "$here/k17_replay.py" "$D/new" "$D/new/scripts/evidence/w125/w125_concurrent.py" --work "$D/replay" \
    --stores "$D/xroot/w/k17" --ports 45441,53839,57575 w3/d002/f000302 w0/d001/f000401 > "$D/replay.log" 2>&1
  rc=$?
  { echo "replay rc=$rc $(date -u '+%FT%TZ')"; grep '^REPLAY' "$D/replay.log"; } >> "$D/results.txt"
  [ $rc = 3 ] && done_ "STOP replay: a file equals no version or cannot be read"
fi
fi
for phase in unchanged fixed; do
  flag=""; [ $phase = unchanged ] && flag=--no-reread
  for ((i = 1; i <= N; i++)); do
    for src in new old; do
      W=$D/runs/$phase-$src-$i
      grep -qs "^start $phase $src $i " "$D/results.txt" && continue
      mkdir "$W" || done_ "SETUP $W"
      echo "start $phase $src $i $(date -u '+%FT%TZ')" >> "$D/results.txt"
      (cd "$D/$src" && python3 scripts/evidence/k17/c1_one_host.py --seconds "$S" $flag --work "$W") > "$W.log" 2>&1
      echo "c1 rc=$? $(date -u '+%FT%TZ')" >> "$D/results.txt"
      pgrep -af -- "$D/$src/(efsd|efs-fuse|tests/faults/efsd)|$W/" > "$D/left.txt" && done_ "LEFT-BEHIND $phase $src $i (left.txt)"
      grep -F " $W/" /proc/mounts >> "$D/left.txt" && done_ "LEFT-MOUNTED $phase $src $i"
      python3 "$here/k17_ab_report.py" "$W" "$W.log" $phase $src $i "$D/$src/scripts/evidence/w125/w125_concurrent.py" >> "$D/results.txt" 2>> "$D/report-errors.txt"
      case $? in
        0) ${EDELETE:-edelete} --force --delete "$W" >> "$D/delete.log" 2>&1 || echo "not deleted $W" >> "$D/results.txt" ;;
        1) ;;
        3) done_ "STOP wrong data $phase $src $i" ;;
        *) done_ "HARNESS-FAILED $phase $src $i" ;;
      esac
    done
  done
done
done_ COMPLETE
