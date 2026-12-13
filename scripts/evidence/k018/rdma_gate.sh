#!/bin/bash
# K018 alpha 1.0 gate without ior (D122). DRAFT, never run: step `load` refuses until fable rules on a writer.
# Run on the Mac from the repository. Usage: rdma_gate.sh <commit> <run> <step>...
# Steps in order: build start mount load counters cold scan stop
# Before: check out all four hosts in one tracker call; EFS_SESSION_ID = that session.
# Members M1 M2 (fcstor012, fcstor013), M3 and the client CL (two of fcstor003-006, CL may mount, D117).
set -euo pipefail
C=$(git rev-parse --short=12 "$1"); RUN=$2; shift 2
M=(fcstor012 fcstor013 ${M3:-fcstor004}); CL=${CL:-fcstor005}; SLOT=${SLOT:-01}; PORT=19500
IP=()   # IPoIB addresses (tracker rdma_addr)
for h in "${M[@]}"; do
  IP+=("$(curl -sf "http://127.0.0.1:8765/api/q/login/$h" | python3 -c 'import json,sys;print(json.load(sys.stdin)["rdma_addr"])')")
done
EPS=${IP[0]}:$PORT,${IP[1]}:$PORT,${IP[2]}:$PORT
ORCD=$(cd "$(git rev-parse --git-common-dir)/.." && pwd)/.claude/coord-scripts/orcd
BIN=/tmp/efs/bin/$C; SRC='$HOME/efs/src/'$C; X='$HOME/efs/k018/'$RUN   # X: NFS home, shared by the fcstor hosts
STORE=/data1/$SLOT/k018-$RUN; MNT=/tmp/efs/mounts/$RUN; LOG=/tmp/efs/logs/$C/$RUN
ENV="EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2"   # strict: no TCP fallback
on() { local h=$1; shift; printf 'set -euo pipefail\n%s\nexit\n' "$*" | "$ORCD" "$h" 'bash -s'; }
mgmt() { on "$CL" "$ENV $BIN/efs-mgmt $*"; }

start_member() { # <index>
  local i=$1 h=${M[$1]} args
  if [ "$i" = 0 ]; then args="${IP[0]}:$PORT $STORE"
  else args="--join ${IP[0]}:$PORT --listen ${IP[$i]}:$PORT $STORE"; fi
  on "$h" "mkdir -p $STORE $LOG; $ENV nohup $BIN/efsd $args --quota 64G >>$LOG/efsd.log 2>&1 </dev/null & echo \$! >$LOG/efsd.pid"
}
stop_member() { on "${M[$1]}" "p=\$(cat $LOG/efsd.pid); kill \$p; for n in \$(seq 70); do kill -0 \$p 2>/dev/null || break; sleep 1; done
  if kill -0 \$p 2>/dev/null; then echo \"\$p still running\"; exit 1; fi; cat $STORE/log/efsd.exit"; }
transport_proof() { # every member and the mount must have said RDMA on mlx5_2
  for h in "${M[@]}"; do on "$h" "grep -m1 'transport rdma: rdma on mlx5_2' $LOG/efsd.log"; done
  on "$CL" "grep -m1 'transport rdma: rdma on mlx5_2' $LOG/fuse-$1.log"
}
mount_fs() { # <name>
  on "$CL" "mkdir -p $MNT/$1 $LOG; $ENV nohup $BIN/efs-fuse ${EPS//,/ } $MNT/$1 >>$LOG/fuse-$1.log 2>&1 </dev/null & echo \$! >$LOG/fuse-$1.pid
    for n in \$(seq 60); do mountpoint -q $MNT/$1 && stat $MNT/$1 >/dev/null && exit 0; sleep 1; done; tail $LOG/fuse-$1.log; exit 1"
}
unmount_fs() { on "$CL" "$BIN/efs-fuse --stop $MNT/$1"; }

gc_idle() { # reclaim idle: both groups sampled with nothing pending, on every member, twice 60 s apart
  local n h out before after
  for n in $(seq 60); do
    before=$(for h in 0 1 2; do mgmt gc-status "${IP[$h]}:$PORT" | grep -E 'removed_fragments=|pending_estimate='; done)
    sleep 60
    after=$(for h in 0 1 2; do mgmt gc-status "${IP[$h]}:$PORT" | grep -E 'removed_fragments=|pending_estimate='; done)
    [ "$before" = "$after" ] && ! grep -qE 'pending_estimate=[1-9]|sampled=0' <<<"$after" && return 0
  done
  echo "reclaim never idle" >&2; return 1
}

counters() { # reclaim on every member above zero and error free; folds: see the page, no member counter exists
  local i out
  for i in 0 1 2; do
    out=$(mgmt gc-status "${IP[$i]}:$PORT"); echo "$out"
    grep -q 'removed_fragments=[1-9]' <<<"$out" || { echo "node $i: no fragment reclaimed" >&2; return 1; }
    grep -q 'reclaimed_payload_bytes=[1-9]' <<<"$out" || { echo "node $i: no bytes reclaimed" >&2; return 1; }
    if grep -qE '(delete_errors|mismatches|sweep_errors|reap_errors|ack_errors|scan_errors|missing_exports)=[1-9]' <<<"$out"
    then echo "node $i: reclaim errors" >&2; return 1; fi
  done
}

for step in "$@"; do
  echo "== $step"
  case $step in
    build) scripts/efs-build.sh "$C" "${M[@]}" "$CL" ;;
    start) start_member 0; start_member 1; start_member 2; sleep 30; mgmt status "${IP[0]}:$PORT" ;;
    mount) mount_fs a; mount_fs b; transport_proof a ;;
    load)  # Needed: one writer over mounts a and b; whole- and partial-chunk overwrites with fsync, both mounts
           # on shared chunks (folds); truncate down and up; unlink; manifest as in k018_check.py at $X/manifest;
           # non-zero exit on any errno. None exists. Nobody writes one before fable rules.
           echo "NOTRUN: no existing writer (see the step 1 page)" >&2; exit 3 ;;
    counters) counters ;;
    cold)
      unmount_fs a; unmount_fs b; gc_idle; counters
      for i in 0 1 2; do stop_member $i; done
      start_member 0; start_member 1; start_member 2; sleep 30
      mount_fs cold; transport_proof cold
      on "$CL" "python3 $SRC/scripts/evidence/k018/k018_check.py verify $MNT/cold $X/manifest"
      # used space back to live data: compare by hand, tolerance in the page
      mgmt status "${IP[0]}:$PORT"; on "$CL" "df -B1 $MNT/cold" ;;
    scan)  # after cold: the mount is up and the cluster idle
      gc_idle
      invs=
      for i in 0 1 2; do
        on "${M[$i]}" "mkdir -p $X; python3 $SRC/scripts/evidence/k018/k018_check.py inventory $STORE $X/inv$((i+1)).json"
        invs="$invs $((i+1))=$X/inv$((i+1)).json"   # shortcut: assumes join order gives node ids 1,2,3; check status
      done
      on "$CL" "python3 $SRC/scripts/evidence/k018/k018_check.py scan $MNT/cold $X/manifest $BIN/efs-mgmt $EPS $invs" ;;
    stop)
      unmount_fs cold || true
      for i in 0 1 2; do stop_member $i; done
      for i in 0 1 2; do on "${M[$i]}" "~/bin/edelete --force --delete $STORE"; done ;;
    *) echo "unknown step $step" >&2; exit 2 ;;
  esac
done
