#!/bin/bash
# run_round2.sh ROUND SPEC...   SPEC = TAG:CELL:SIZE_MIB:NFILES:NSTORES:DELETERS(base|per):SETTLE(0|1):EXTRA(none|dircount|strace)
# Each step is an orcd call from the Mac. Members use the shared home binaries: base = ~/k355/efsd (01879b30a),
# per = ~/k355/d1/efsd (01879b30a + one deleter per store root). Mount on fcstor005 (cluster); members alone (performance).
set -u
ORCD=${ORCD:-$(git rev-parse --show-toplevel)/.claude/coord-scripts/orcd}
SRC=$(cd "$(dirname "$0")" && pwd)
R=$1; shift
OUTROOT=$SRC/results/round$R
LOGBASE=/tmp/efs/logs/01879b30a
MNT_HOST=fcstor005
H_SEED=fcstor007; IP_SEED=10.1.223.61
H_B=fcstor008;    IP_B=10.1.223.62
H_C=fcstor012;    IP_C=10.1.223.66
MEMBERS="$IP_SEED:9301,$IP_B:9301,$IP_C:9301"
rem(){ local f; f=$(mktemp); timeout -k 5 115 "$ORCD" "$1" "$2" </dev/null >"$f" 2>/dev/null; cat "$f"; rm -f "$f"; }
log(){ echo "$(date '+%H:%M:%S') $*"; }
dirs(){ local n=$1 run=$2 out=""; for i in $(seq 1 "$n"); do out+="/data1/$(printf %02d "$i")/k355-$run,"; done; echo "${out%,}"; }
waitfor(){ local max=$1; shift; local t=0
  while [ $t -lt "$max" ]; do
    if [ "$(rem $MNT_HOST "$*")" = YES ]; then return 0; fi
    sleep 10; t=$((t+10))
  done; return 1; }
# fifth-free rule: every store drive of every member must keep at least 20 % of its size free
freecheck(){ local n=$1 bad=0
  for hp in "$H_SEED" "$H_B" "$H_C"; do
    local out; out=$(rem $hp "df -P $(for i in $(seq 1 $n); do printf '/data1/%02d ' $i; done) | awk 'NR>1 && \$4/\$2 < 0.2 {b++} END{print b+0}'")
    [ "${out:-x}" = 0 ] || { log "FREE CHECK FAILED on $hp: $out drives under a fifth free"; bad=1; }
  done
  return $bad; }
run_one(){
  local tag=$1 cell=$2 size=$3 nfiles=$4 nstores=$5 deleters=$6 settle=$7 extra=$8 writers=12
  local BINPATH COMMIT
  if [ "$deleters" = per ]; then BINPATH='$HOME/k355/d1/efsd'; COMMIT="01879b30a-plus-deleter-per-store-build-01879b30a-k355-d1"; DN=$nstores
  else BINPATH='$HOME/k355/efsd'; COMMIT="01879b30a-build-01879b30a-k355"; DN=4; fi
  local RUN="r$R-$tag-s$nstores-d$DN-$(date +%H%M%S)"; local D; D=$(dirs "$nstores" "$RUN")
  mkdir -p "$OUTROOT/$RUN"
  log "== $RUN cell=$cell size_MiB=$size files=$nfiles stores=$nstores deleters=$DN settle=$settle extra=$extra"
  freecheck "$nstores" || { log "stopped before $RUN: fifth-free rule"; return 1; }
  rem $H_SEED "pgrep -fc '[k]355/efsd' | grep -q '^0$' || echo BUSY" | grep -q BUSY && { log "members busy before $RUN"; return 1; }
  start_members(){
  rem $H_SEED "mkdir -p $LOGBASE/$RUN ~/k355/out; screen -dmS k355s-$RUN bash ~/k355/member_sample2.sh $RUN '$D' 4000 ~/k355/out/$RUN.sample.csv; screen -dmS k355-$RUN-$IP_SEED:9301 env EFSD_BIN=$BINPATH bash ~/k355/member.sh $RUN seed $IP_SEED:9301 '' '$D' $LOGBASE/$RUN/m0.log" >/dev/null
  rem $H_B "mkdir -p $LOGBASE/$RUN ~/k355/out; screen -dmS k355s-$RUN bash ~/k355/member_sample2.sh $RUN '$D' 4000 ~/k355/out/$RUN.sample.csv; screen -dmS k355-$RUN-$IP_B:9301 env EFSD_BIN=$BINPATH bash ~/k355/member.sh $RUN join $IP_B:9301 $IP_SEED:9301 '$D' $LOGBASE/$RUN/m1.log" >/dev/null
  rem $H_C "mkdir -p $LOGBASE/$RUN ~/k355/out; screen -dmS k355s-$RUN bash ~/k355/member_sample2.sh $RUN '$D' 4000 ~/k355/out/$RUN.sample.csv; screen -dmS k355-$RUN-$IP_C:9301 env EFSD_BIN=$BINPATH bash ~/k355/member.sh $RUN join $IP_C:9301 $IP_SEED:9301 '$D' $LOGBASE/$RUN/m2.log" >/dev/null
  }
  cleanup_members(){
    for hp in "$H_SEED $IP_SEED" "$H_B $IP_B" "$H_C $IP_C"; do set -- $hp
      rem $1 "screen -S k355-$RUN-$2:9301 -X quit >/dev/null 2>&1; screen -S k355s-$RUN -X quit >/dev/null 2>&1; pkill -TERM -f '[k]355/.*efsd.*$RUN'; sleep 2; screen -wipe >/dev/null 2>&1; echo efsd_left=\$(pgrep -fc '[k]355/.*efsd.*$RUN')" >/dev/null
    done
  }
  ready_check(){ waitfor 150 "ok=1; for a in $(echo $MEMBERS | tr , ' '); do ~/k355/efs-mgmt gc-status \$a >/dev/null 2>&1 || ok=0; done; [ \$ok = 1 ] && echo YES || echo NO"; }
  start_members
  # No retry: a retry would reuse this attempt's stores. An efsd that wrote no log line stops the arm.
  nolog=$(rem $H_SEED "for lg in m0 m1 m2; do test -s $LOGBASE/$RUN/\$lg.log || echo \$lg; done" 2>/dev/null)
  if [ -n "$(echo $nolog)" ]; then log "efsd wrote no log line ($nolog); arm stopped, members stopped, stores kept"; cleanup_members; return 1; fi
  if ! ready_check; then log "members not ready; arm stopped, members stopped, stores kept (no retry)"; cleanup_members; return 1; fi
  # 2. mount through the mount host, nosuid, RDMA by default
  rem $MNT_HOST "mkdir -p /tmp/efs/mounts/$RUN/mnt /tmp/efs/runs/$RUN $LOGBASE/$RUN; screen -dmS k355m-$RUN bash -c 'exec $( [ "$extra" = strace ] && echo "strace -f -tt -T -o $LOGBASE/$RUN/strace.txt" ) ~/k355/efs-fuse $IP_SEED:9301 /tmp/efs/mounts/$RUN/mnt -o nosuid -f > $LOGBASE/$RUN/mount.log 2>&1'; sleep 12; mount | grep -c /tmp/efs/mounts/$RUN/mnt" >/dev/null
  # 3. driver: fill, settle gate (SETTLE=1), calls, drain on journal empty
  rem $MNT_HOST "screen -dmS k355d-$RUN bash -c 'DIRPAUSE=$( [ "$extra" = dircount ] && echo 60 ) SETTLE=$settle DELETERS=$DN COMMIT=\"$COMMIT\" python3 ~/k355/k355_drive4.py $RUN $cell $nfiles $size $writers $MEMBERS /tmp/efs/mounts/$RUN/mnt /tmp/efs/runs/$RUN > /tmp/efs/runs/$RUN/drv.out 2>&1; echo DRV_RC=\$? >> /tmp/efs/runs/$RUN/drv.out'" >/dev/null
  if [ "$extra" = dircount ] || [ "$extra" = strace ]; then
    waitfor 1500 "test -f /tmp/efs/runs/$RUN/settled && echo YES || echo NO" || { log "not settled"; }
    rem $MNT_HOST "cat /tmp/efs/runs/$RUN/settled" > "$OUTROOT/$RUN/settled.json"
  fi
  if [ "$extra" = dircount ]; then
    for hp in "$H_SEED" "$H_B" "$H_C"; do
      rem $hp "for x in $(echo $D | tr , ' '); do echo \"\$x files=\$(find \$x -type f | wc -l) frag4k=\$(find \$x/data -type f -size +4k | wc -l) dirs=\$(find \$x -type d | wc -l)\"; done" >> "$OUTROOT/$RUN/dircount-before.txt"
    done
  fi
  waitfor 1500 "test -f /tmp/efs/runs/$RUN/done && echo YES || echo NO" || log "driver not done in time"
  # 4. stop: unmount, then members and samplers
  rem $MNT_HOST "~/k355/efs-fuse --stop /tmp/efs/mounts/$RUN/mnt >/dev/null 2>&1; sleep 2; fusermount -u /tmp/efs/mounts/$RUN/mnt >/dev/null 2>&1; screen -S k355m-$RUN -X quit >/dev/null 2>&1; echo mounts_left=\$(mount | grep -c $RUN)" >> "$OUTROOT/$RUN/stop.txt"
  for hp in "$H_SEED $IP_SEED" "$H_B $IP_B" "$H_C $IP_C"; do set -- $hp
    rem $1 "screen -S k355-$RUN-$2:9301 -X quit >/dev/null 2>&1; screen -S k355s-$RUN -X quit >/dev/null 2>&1; pkill -TERM -f '[k]355/efsd'; sleep 3; echo efsd_left=\$(pgrep -fc '[k]355/efsd')" >> "$OUTROOT/$RUN/stop.txt"
  done
  # 5. dir count after the drain, then pull everything to the Mac before anything is removed
  if [ "$extra" = dircount ]; then
    for hp in "$H_SEED" "$H_B" "$H_C"; do
      rem $hp "for x in $(echo $D | tr , ' '); do echo \"\$x files=\$(find \$x -type f | wc -l) frag4k=\$(find \$x/data -type f -size +4k | wc -l) dirs=\$(find \$x -type d | wc -l)\"; done" >> "$OUTROOT/$RUN/dircount-after.txt"
    done
  fi
  rem $MNT_HOST "cat /tmp/efs/runs/$RUN/gc.csv" > "$OUTROOT/$RUN/gc.csv"
  rem $MNT_HOST "cat /tmp/efs/runs/$RUN/summary.json; cat /tmp/efs/runs/$RUN/calls_end 2>/dev/null; cat /tmp/efs/runs/$RUN/settled 2>/dev/null; echo commit=$COMMIT deleters=$DN; grep -c . /tmp/efs/runs/$RUN/gc.csv" > "$OUTROOT/$RUN/summary.txt"
  [ "$extra" = strace ] && rem $MNT_HOST "cat $LOGBASE/$RUN/strace.txt" > "$OUTROOT/$RUN/strace.txt"
  for hp in "$H_SEED $IP_SEED" "$H_B $IP_B" "$H_C $IP_C"; do set -- $hp
    rem $1 "cat ~/k355/out/$RUN.sample.\$(hostname -s).csv" > "$OUTROOT/$RUN/sample-$2.csv"
  done
  log "done $RUN: $(head -c 240 "$OUTROOT/$RUN/summary.txt" | tr '\n' ' ')"
}
mkdir -p "$OUTROOT"
# arms: ARG lines given on the command line
for spec in "$@"; do
  IFS=: read -r tag cell size nfiles nst dl settle extra <<< "$spec"
  run_one "$tag" "$cell" "$size" "$nfiles" "$nst" "$dl" "$settle" "$extra" || log "arm $spec did not finish"
done
log "round $R batch finished"
