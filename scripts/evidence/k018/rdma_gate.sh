#!/bin/bash
# K018 alpha 1.0 gate without ior (D122). Run on the Mac from the repository root.
#   rdma_gate.sh <commit> <run> <step>...     steps in order: build start mount load cold scan stop
#   concurrent run (two mounts x four writers, packed files): build start mount small packed mix compact cold scan stop
#   sizes: SMALL SHARED SHARED_MIB OWN OWN_MIB WRITE_MIB MIN_LIVE; FAIL_AT=N makes one writer fail (self-check)
# RDMA gate: check out all four hosts in one tracker call first; EFS_SESSION_ID = that session. Members M1 M2
# (fcstor012, fcstor013) and M3, client CL: two of fcstor003-006 (CL may mount, D117). Builds go under /tmp/efs.
# Dry run of the same steps on one host over TCP (proves the harness, not the row): DRY=<ssh alias>; the commit's
# tree must be built at /data1/efs/src/<commit> with libefs.a, efsd, efs-fuse, efs-mgmt.
set -euo pipefail
C=$(git rev-parse --short=12 "$1"); RUN=$2; shift 2
SEED=${SEED:-18}; OPS=${OPS:-1500}
SMALL=${SMALL:-1600}; SHARED=${SHARED:-4}; SHARED_MIB=${SHARED_MIB:-64}
OWN=${OWN:-4}; OWN_MIB=${OWN_MIB:-72}; WRITE_MIB=${WRITE_MIB:-1280}   # WRITE_MIB: rewritten per writer, after the fill
MIN_LIVE=${MIN_LIVE:-2147483648}
# Every host command goes through onhost.sh (refuses a host the session does not hold); the tag of the tagged trees is
# the first 8 characters of EFS_SESSION_ID (run book "Paths"). Run from a clean worktree at the commit: efs-build.sh --suffix.
ORCD=$(cd "$(dirname "$0")" && pwd)/onhost-orcd.sh
: "${EFS_SESSION_ID:?EFS_SESSION_ID: the tracker session that holds the four hosts}"
TAG=${EFS_SESSION_ID:0:8}; CT=$C-$TAG
RD=/tmp/efs/runs/k018-$RUN        # per host: logs, pids; on the client also manifest and results (local disk)
if [ -n "${DRY:-}" ]; then
  H=("$DRY" "$DRY" "$DRY"); CL=$DRY; IP=(127.0.0.1 127.0.0.1 127.0.0.1); PORT=(19500 19501 19502)
  SRC=/data1/efs/src/$C; BIN=$SRC; ROWS=$SRC/k018_rows; MNT=/data1/efs/mounts/k018-$RUN
  STORE=(/data1/efs/runs/k018-$RUN/n1 /data1/efs/runs/k018-$RUN/n2 /data1/efs/runs/k018-$RUN/n3)
  ENV="EFS_TRANSPORT=tcp"; PROOF='transport .*tcp'
else
  H=(fcstor012 fcstor013 "${M3:-fcstor004}"); CL=${CL:-fcstor005}; SLOT=${SLOT:-01}; IP=(); PORT=(19500 19500 19500)
  for h in "${H[@]}"; do   # the tracker's IPoIB address
    IP+=("$(curl -sf "http://127.0.0.1:8765/api/q/login/$h" | python3 -c 'import json,sys;print(json.load(sys.stdin)["rdma_addr"])')")
  done
  SRC=/tmp/efs/src/$CT; BIN=/tmp/efs/bin/$CT; ROWS=$BIN/k018_rows; MNT=/tmp/efs/mounts/k018-$RUN
  STORE=("/data1/$SLOT/k018-$RUN" "/data1/$SLOT/k018-$RUN" "/data1/$SLOT/k018-$RUN")
  ENV="EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2"; PROOF='transport rdma: rdma on mlx5_2'   # strict, no TCP fallback
fi
EP=("${IP[0]}:${PORT[0]}" "${IP[1]}:${PORT[1]}" "${IP[2]}:${PORT[2]}"); EPS=${EP[0]},${EP[1]},${EP[2]}
K=$SRC/scripts/evidence/k018

on() { # <host> <script>
  local h=$1 script; shift; script=$(printf 'set -euo pipefail\n%s\nexit\n' "$*")
  if [ -n "${DRY:-}" ]; then ssh -o BatchMode=yes "$h" 'bash -s' <<<"$script"; else "$ORCD" "$h" 'bash -s' <<<"$script"; fi
}
mgmt() { on "$CL" "$ENV $BIN/efs-mgmt $*"; }
put() { # <client path>: stdin to that file
  if [ -n "${DRY:-}" ]; then ssh -o BatchMode=yes "$CL" "cat >$1"; else "$ORCD" "$CL" "cat >$1"; fi
}
frags() { # <suffix>: each store's fragment listing to $RD/<suffix><node id>.txt on the client
  local i; FRAGS=
  for i in 0 1 2; do
    local id; id=$(node_id $i); FRAGS="$FRAGS $id=$RD/$1$id.txt"
    on "${H[$i]}" "$ROWS frags ${STORE[$i]}" | put "$RD/$1$id.txt"
  done
}
# Packer figures of every member (summary only: the 0 queues nothing), and a wait until they hold still.
packer() { mgmt pack-compact "${EP[0]}" 0; }
figures() { packer | grep -oE ' (segments|files_packed|compacted_total|built)=[0-9]+' | tr '\n' ' '; }
pack_still() {
  local n before after
  for n in $(seq 20); do
    before=$(figures); sleep 75; after=$(figures)
    [ "$before" != "$after" ] || { packer; return 0; }
  done
  packer; echo "packer never settled" >&2; return 1
}

build() {
  [ -z "${DRY:-}" ] || { on "$CL" "cd $SRC && cc -O2 -std=c99 -D_GNU_SOURCE -Iinclude -Isrc/common -Ideps/blake3 \
      scripts/evidence/k018/k018_rows.c libefs.a -lpthread -lm -ldl -libverbs -o k018_rows
      python3 -m py_compile scripts/evidence/k018/*.py"; return; }
  local t h b=${H[2]}
  t=$(mktemp -d); mkdir "$t/scripts"; cp scripts/efs-build.sh "$t/scripts/"
  for h in "${H[@]}" "$CL"; do
    printf '%s\tA\t%s\torcd\t/tmp/efs/src\t/tmp/efs/bin\t-\t$HOME/efs/libfuse\n' "$h" "$b"
  done >"$t/scripts/build-groups.tsv"
  EFS_ORCD=$ORCD sh "$t/scripts/efs-build.sh" --suffix "$TAG" "$PWD" "${H[@]}" "$CL"
  rm -f "$t/scripts/efs-build.sh" "$t/scripts/build-groups.tsv"; rmdir "$t/scripts" "$t"
  for h in "${H[@]}" "$CL"; do   # the checkers and b_checks.py, on every role
    git archive --format=tar.gz "$C" scripts include src deps | "$ORCD" "$h" "mkdir -p $SRC && tar -xzmf - -C $SRC"
  done
  on "$b" "cd $SRC && cc -O2 -std=c99 -D_GNU_SOURCE -Iinclude -Isrc/common -Ideps/blake3 scripts/evidence/k018/k018_rows.c \
      libefs.a -lpthread -lm -ldl -libverbs -o $ROWS"
  on "$CL" "cd $SRC && python3 -m py_compile scripts/evidence/k018/*.py"   # the client's Python is 3.9
  for h in "${H[0]}" "${H[1]}" "$CL"; do "$ORCD" "$b" "cat $ROWS" | "$ORCD" "$h" "cat >$ROWS && chmod +x $ROWS"; done
}

start_member() { # <index> <pattern that says the group is up>
  local i=$1 args
  if [ "$i" = 0 ]; then args="${EP[0]} ${STORE[0]}"; else args="--join ${EP[0]} --listen ${EP[$i]} ${STORE[$i]}"; fi
  on "${H[$i]}" "mkdir -p $RD; $ENV nohup $BIN/efsd $args --quota 64G >$RD/efsd$i.log 2>&1 </dev/null & echo \$! >$RD/efsd$i.pid"
}
wait_log() { # <index> <regex>
  on "${H[$1]}" "for n in \$(seq 120); do grep -qE '$2' $RD/efsd$1.log && exit 0; kill -0 \$(cat $RD/efsd$1.pid) || break; sleep 1; done
    tail -5 $RD/efsd$1.log; exit 1"
}
proof() { # <mount name>: every member of the current start, and the mount, on the wanted transport
  local i
  for i in 0 1 2; do on "${H[$i]}" "grep -m1 -E '$PROOF' $RD/efsd$i.log"; done
  on "$CL" "grep -m1 -E '$PROOF' $RD/fuse-$1.log"
}
stop_member() {
  on "${H[$1]}" "p=\$(cat $RD/efsd$1.pid); kill \$p; for n in \$(seq 70); do kill -0 \$p 2>/dev/null || break; sleep 1; done
    if kill -0 \$p 2>/dev/null; then echo \$p still running; exit 1; fi; cat ${STORE[$1]}/log/efsd.exit; echo"
}
mount_fs() { # <name>
  on "$CL" "mkdir -p $MNT/$1 $RD; $ENV nohup $BIN/efs-fuse ${EP[*]} $MNT/$1 >$RD/fuse-$1.log 2>&1 </dev/null & echo \$! >$RD/fuse-$1.pid
    for n in \$(seq 90); do mountpoint -q $MNT/$1 && timeout 5 stat -f $MNT/$1 >/dev/null && exit 0; sleep 1; done; tail $RD/fuse-$1.log; exit 1"
}
unmount_fs() { # as scripts/client.sh stop: drain, detach, then the daemon (its own pid, not nohup's) must end
  on "$CL" "p=\$(grep -oE 'daemon pid=[0-9]+' $RD/fuse-$1.log | tail -1 | cut -d= -f2)
    $BIN/efs-fuse --stop $MNT/$1; fusermount3 -u $MNT/$1
    for n in \$(seq 90); do kill -0 \$p 2>/dev/null || break; sleep 1; done
    if kill -0 \$p 2>/dev/null || mountpoint -q $MNT/$1; then echo client \$p still running or mounted; exit 1; fi"
}
used() { on "$CL" "python3 -c 'import os;s=os.statvfs(\"$MNT/$1\");print((s.f_blocks-s.f_bfree)*s.f_frsize)'"; }

# Reclaim idle: over 60 s no member removed anything, every group some member sampled has nothing pending.
gc_idle() {
  local n i before after
  gc() { for i in 0 1 2; do mgmt gc-status "${EP[$i]}"; done; }
  for n in $(seq 40); do
    before=$(gc | grep -oE 'removed_fragments=[0-9]+'); sleep 60; after=$(gc)
    if [ "$before" = "$(grep -oE 'removed_fragments=[0-9]+' <<<"$after")" ] &&
       ! grep -qE 'pending_estimate=[1-9]|trunc_pending.*=[1-9]' <<<"$after" &&
       grep -q 'group=0 sampled=1' <<<"$after" && grep -q 'group=2 sampled=1' <<<"$after"; then echo "$after"; return 0; fi
  done
  echo "$after"; echo "reclaim never idle" >&2; return 1
}
counters() { # <gc-status output>: reclaim above zero and error free on every member
  local i out
  for i in 0 1 2; do
    out=$(mgmt gc-status "${EP[$i]}")
    grep -qE 'removed_fragments=[1-9]' <<<"$out" || { echo "member $i: no fragment reclaimed" >&2; return 1; }
    if grep -qE '(delete_errors|mismatches|sweep_errors|reap_errors|ack_errors|scan_errors|missing_exports)=[1-9]' <<<"$out"
    then echo "$out"; echo "member $i: reclaim errors" >&2; return 1; fi
    echo "member $i: $(grep -oE '(removed_fragments|reclaimed_payload_bytes|unlinked_file_bytes)=[0-9]+' <<<"$out" | tr '\n' ' ')"
  done
}
node_id() { on "${H[$1]}" "grep -oE 'node [0-9]+ listening on ' $RD/efsd$1.log | tail -1 | grep -oE '[0-9]+'"; }

for step in "$@"; do
  echo "== $step ($(date +%T))"
  case $step in
    build) build ;;
    start)
      for i in 0 1 2; do
        on "${H[$i]}" "d=${STORE[$i]}; test ! -e \$d
          case \$d in /data1/[0-9][0-9]/*) m=\${d%/*}; mountpoint -q \$m && test -w \$m ;; esac; mkdir -p \$d"
      done
      start_member 0; start_member 1; start_member 2
      for i in 0 1 2; do wait_log $i 'raft-host: formed: 3 members'; done
      mgmt status "${EP[0]}" ;;
    mount) mount_fs a; mount_fs b; proof a; on "$CL" "mkdir -p $RD"; u=$(used a); on "$CL" "echo $u >$RD/used0"; echo "used on the empty cluster: $u" ;;
    load)
      on "$CL" "$ENV python3 $K/k018_load.py $MNT/a $MNT/b $RD/manifest $SEED $OPS $RD/folds.json $BIN/efs-mgmt $EPS"
      for i in 0 1 2; do on "${H[$i]}" "echo member $i log lines naming a fold: \$(grep -ciw fold $RD/efsd$i.log || true)"; done ;;
    small) on "$CL" "$ENV python3 $K/k018_conc.py small $MNT/a $MNT/b $RD/ops $SEED $SMALL" ;;
    packed)
      for n in $(seq 60); do
        got=$(packer | grep -oE 'files_packed=[0-9]+' | cut -d= -f2 | paste -sd+ - | bc)
        [ "$got" -lt "$SMALL" ] || break; sleep 10
      done
      pack_still; [ "$got" -ge "$SMALL" ] || { echo "only $got of $SMALL small files packed" >&2; exit 1; }
      frags packed ;;
    mix)
      on "$CL" "$ENV K018_FAIL_AT=${FAIL_AT:-} python3 $K/k018_conc.py mix $MNT/a $MNT/b $RD/ops $SEED $RD/folds.json \
        $BIN/efs-mgmt $EPS $SHARED $SHARED_MIB $OWN $OWN_MIB $WRITE_MIB
        out=\$(python3 $K/k018_check.py replay $RD/ops $RD/manifest); echo \"\$out\"
        n=\${out#*live_bytes=}; [ \${n%% *} -ge $MIN_LIVE ] || { echo \"live bytes below $MIN_LIVE\"; exit 1; }" ;;
    compact) pack_still; mgmt pack-compact "${EP[0]}" 1000000 >/dev/null; pack_still ;;
    cold)
      unmount_fs a; unmount_fs b; gc_idle; counters
      for i in 0 1 2; do stop_member $i; done
      for i in 0 1 2; do start_member $i; done
      for i in 0 1 2; do wait_log $i 'raft-host: up raft_id=[0-9]+ n=3 formed'; done
      mount_fs cold; proof cold
      on "$CL" "python3 $K/k018_check.py verify $MNT/cold $RD/manifest $RD/folds.json"
      on "$CL" "python3 $K/k018_check.py selfcheck $MNT/cold $RD/manifest $RD" ;;
    scan)
      gc_idle >/dev/null
      if on "$CL" "test -d $RD/ops"; then pack_still >/dev/null; fi   # the restarted packer may repack or compact
      inos=$(on "$CL" "python3 $K/k018_check.py inos $MNT/cold $RD/manifest" | tr '\n' ' ')
      rows() { on "$CL" "$ENV $ROWS rows ${EP[0]} $inos >$RD/$1"; }
      for n in 1 2 3; do   # a comparison needs metadata that held still around the store listings
        rows rows.txt; frags frags; rows rows.after
        if on "$CL" "cmp -s $RD/rows.txt $RD/rows.after"; then break; fi
        echo "rows moved during the listing (try $n)"
        [ $n != 3 ] || { echo "rows never held still" >&2; exit 1; }
      done
      on "$CL" "wc -l <$RD/rows.txt"
      # statfs back to live data is checked by the scan from what metadata names, within 2%
      now=$(used cold); base=$(on "$CL" "cat $RD/used0")
      on "$CL" "python3 $K/k018_check.py scan $RD/rows.txt $FRAGS used=$((now - base))"
      on "$CL" "python3 $K/k018_check.py scanself $RD $RD/rows.txt $FRAGS"
      if on "$CL" "test -d $RD/ops"; then   # concurrent run: old segments gone from every member
        for i in 0 1 2; do id=$(node_id $i); on "$CL" "python3 $K/k018_check.py reclaimed $RD/packed$id.txt $RD/frags$id.txt"; done
      fi ;;
    stop)
      for m in a b cold; do unmount_fs $m 2>/dev/null || true; done   # a failed run leaves a and b mounted
      for i in 0 1 2; do stop_member $i; done
      for i in 0 1 2; do on "${H[$i]}" "~/bin/edelete --force --delete ${STORE[$i]} >/dev/null"; done ;;
    *) echo "unknown step $step" >&2; exit 2 ;;
  esac
done
