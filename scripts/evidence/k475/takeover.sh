#!/bin/bash
# K475 take-over on distinct hosts with hardware RDMA (1.0.1 gate, part 9).
#   SESSION=<session id> scripts/evidence/k475/takeover.sh COMMIT          run it (about 30 min with the builds)
#   scripts/evidence/k475/takeover.sh COMMIT --dry                         no host, no tracker: every step stubbed
#
# A cluster of its own, no standing cluster and nothing wiped: one member on each of three server hosts, store
# /data1/$SLOT/<run>/store, port 18620; the mount on a fourth host. The remote functions are
# scripts/standing_cluster.sh's (--lib). env: TAKEOVER_MEMBERS, TAKEOVER_MOUNT, TAKEOVER_SLOT (not 14, and a slot
# with no m1 or m2). Members run tests/faults/efsd of COMMIT (the fault build: the hang needs
# EFS_FAULT_RECV_PERSIST_FILE); efs-fuse and efs-mgmt are plain. Stops what it started and releases its holds; the
# run directories, trees and bin dirs stay and are listed at the end. Exit: 0 passed, 1 failed, 3 NOTRUN.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
[ $# -ge 1 ] || { sed -n '2,4p' "$0" >&2; exit 2; }
COMMIT=$1; DRY=${2:-}
COORD=$(cd "$(git -C "$ROOT" rev-parse --git-common-dir)/.." && pwd)/.claude/coord-scripts
. "$ROOT/scripts/standing_cluster.sh" --lib
C=$(git -C "$ROOT" rev-parse --verify --quiet "$COMMIT^{commit}") || die "no commit $COMMIT"
R=$(git -C "$ROOT" rev-parse "$C^{tree}")   # what the hosts archive: send-src.sh does not always put the commit id there
C12=${C:0:12}
SEND=$COORD/send-src.sh
OUT=${TAKEOVER_OUT:-$(mktemp -d "${TMPDIR:-/tmp}/k475-takeover.XXXXXX")}
RUNID=$(date +%Y%m%d-%H%M%S)
TAG=$C12-takeover-$RUNID
SESSION=${SESSION:-${CLAUDE_CODE_HOST_SESSION_ID:-}}
STARTED=$(date +%H:%M)
if [ "$DRY" = --dry ]; then
  SESSION=dry; STATE=$OUT/state; SEND=true; CHECKOUT=true
  ORCD=$OUT/orcd-stub; DRYLOG=$OUT/remote-scripts.sh; : > "$DRYLOG"
  cat > "$ORCD" <<STUB
#!/bin/bash
# every remote script is syntax-checked, kept and answered
h=\$1; shift
case "\$*" in *'bash -s'*) ;; *) cat >/dev/null; exit 0 ;; esac
s=\$(cat); printf '### %s\n%s\n' "\$h" "\$s" >> "$DRYLOG"
printf '%s\n' "\$s" | bash -n || exit 99
case "\$s" in
  *STEP:preflight-member*) echo "member preflight"; echo absent ;;
  *STEP:efsd-pid*|*STEP:entered-pid*) echo 4242 ;;
  *STEP:counts*) echo "1 1" ;;
  *STEP:proof*) echo "ok proof rdma on \$h" ;;
  *STEP:result*) cat "$OUT/canned.json" ;;
esac
STUB
  chmod +x "$ORCD"
  curl() {   # the tracker, canned
    case "$*" in
      *api/host\?name=fstor007*) echo '[{"tcp_addr":"10.1.4.127","rdma_dev":"mlx5_0","bin_dir":"/data1/efs/bin/<commit>","mount_root":"/data1/efs/mounts/<run>","log_dir":"/data1/efs/logs/<commit>/<run>","source_dir":"/data1/efs/src/<commit>"}]' ;;
      *api/host\?name=*) echo '[{"tcp_addr":"10.1.223.61","rdma_dev":"mlx5_2","bin_dir":"/tmp/efs/bin/<commit>","log_dir":"/tmp/efs/logs/<commit>/<run>","source_dir":"~/efs/src/<commit>"}]' ;;
      *) echo '{}' ;;
    esac
  }
  sleep() { :; }
  /usr/bin/python3 - "$OUT/canned.json" <<'PY'
import json, sys
ok = 'Cluster state: OK (3 up, 0 down)\nProtection: full (2+1)\n'
bad = ('Cluster state: DEGRADED (3 up, 0 down)\nNot storing: node 3, no progress for 2 s or more\n'
       'Protection: DEGRADED: node 3 is not up\n')
raft = lambda i: ('  group 0 hosted=1 role=LEADER leader=0 term=2 commit=%d applied=1\n'
                  '    peer 2 next=8 match=7 inflight=0..0 ack_age=1\n' % (100 + i))
json.dump({'healthy': [{'t': 0, 'rc': 0, 'out': ok}] * 3, 'idle_bad': [], 'follower': 3, 'follower_host': 'fcstor009',
           'paused': 100.0, 'released': 180.0,
           'held': [{'t': 101.0 + i, 'rc': 1, 'out': bad, 'raft': [raft(i)]} for i in range(59)],
           'sparse': [{'t': 170, 'rc': 1, 'out': bad}] * 4,
           'writes': [{'start': 101.0 + i, 'end': 101.5 + i, 'err': None} for i in range(30)],
           'return': {'t': 182, 'rc': 0, 'out': ok}, 'writer_stuck': False}, open(sys.argv[1], 'w'))
PY
fi
[ -n "${SESSION:-}" ] || die "SESSION is not set: the session id that takes the holds"

SLOT=${TAKEOVER_SLOT:-12}
[[ $SLOT =~ ^(0[1-9]|1[0-3])$ ]] || die "slot $SLOT: 01 to 13"
CL=k475-$RUNID; RUN=$CL; TRANSPORT=rdma
M_HOST=(${TAKEOVER_MEMBERS:-fcstor008 fcstor009 fcstor011})
M_PORT=(18620 18620 18620); RANGE_LO=18620; RANGE_HI=18629; ports_ok || die "ports"
M_STORE=(/data1/$SLOT/$CL/store /data1/$SLOT/$CL/store /data1/$SLOT/$CL/store)
CLIENT=${TAKEOVER_MOUNT:-fcstor006}; MOUNT_NAMES=$CL
QUOTA_GIB=20; NEIGHBOURS_OK=0; WIPE_RE=""; WIPE_HOSTS=""
[ "${#M_HOST[@]}" = 3 ] && [ "$(printf '%s\n' "${M_HOST[@]}" "$CLIENT" | sort -u | grep -c .)" = 4 ] \
  || die "three member hosts and a fourth for the mount"
RSHARE="\$HOME/orcd/scratch/efs/k475-takeover/$TAG"   # on the shared home: the hold files and the result
MNT=$(mounts_of "$CLIENT" | awk '{print $1}')
FBIN_LINE='BIN="$BIN-takeover"'                       # our own bin dir: fault efsd on members

HELD=""; UP=0; CLEANED=0
cleanup() {
  [ "$CLEANED" = 0 ] || return 0; CLEANED=1
  if [ "$UP" = 1 ]; then
    set +e
    rscript "$CLIENT" "CL=$CL" "MNTP=$MNT" <<BODY
# STEP:stop-client
$FBIN_LINE
screen -S "k475-takeover-$RUNID" -X quit >/dev/null 2>&1; sleep 2   # our own poller and writer, if still running
for f in $RSHARE/hold-*; do case "\$f" in *.entered) ;; *) [ -f "\$f" ] && : > "\$f" ;; esac; done
mnt_down "\$MNTP"
BODY
    mnt=$?
    stuck=0
    if [ "$mnt" = 0 ]; then
      for i in 2 1 0; do
        rscript "${M_HOST[$i]}" "CL=$CL" "ID=$((i+1))" "STORE=${M_STORE[$i]}" <<BODY || stuck=1
# STEP:stop-member
$FBIN_LINE
: > $RSHARE/hold-${M_HOST[$i]}
stop_member
BODY
      done
    else stuck=1; fi
    set -e
    [ "$stuck" = 0 ] || { echo "something did not stop (not forced): holds kept"; return 0; }
  fi
  for H in $HELD; do
    curl -s -H 'Content-Type: application/json' -d "{\"session_id\":\"$SESSION\",\"host\":\"$H\"}" "$TRACKER/api/release"; echo
  done
}
trap cleanup EXIT

for H in "${M_HOST[@]}" "$CLIENT"; do   # every hold first: nothing touches a host before all four are granted
  "$CHECKOUT" "$SESSION" "K475 take-over" "gate part 9, K475 take-over $C12" "$H" cluster >/dev/null || die "hold refused on $H"
  HELD="$HELD $H"
done
pre_client
i=0
while [ "$i" -lt 3 ]; do
  H=${M_HOST[$i]}
  rscript "$H" "CL=$CL" "SLOT=$SLOT" <<'BODY' || die "slot refused on $H"
# STEP:slot
findmnt -n "/data1/$SLOT" >/dev/null || { echo "/data1/$SLOT is not mounted"; exit 5; }
[ ! -e "/data1/$SLOT/m1" ] && [ ! -e "/data1/$SLOT/m2" ] || { echo "/data1/$SLOT holds a standing store"; exit 7; }
BODY
  # standing's pre_member: host name, port free, a new store, space
  (pre_member "$i") >"$OUT/pre-$H.log" 2>&1 || { cat "$OUT/pre-$H.log"; exit 3; }
  i=$((i+1))
done

# 2. source and builds, one bin dir per host
"$SEND" "$C"
i=0
for H in "${M_HOST[@]}" "$CLIENT"; do
  member=1; [ "$H" != "$CLIENT" ] || member=0
  rscript "$H" "CL=$CL" "C=$C" "C12=$C12" "MEMBER=$member" "FUSEV=$LIBFUSE" <<BODY || die "build failed on $H"
# STEP:build
$FBIN_LINE
T=\$HOME/orcd/scratch/efs/$C12-takeover-\$(hostname -s)
if [ ! -f "\$BIN/built" ]; then
  [ ! -e "\$T" ] || { echo "partial tree \$T: remove it first"; exit 7; }
  mkdir -p "\$T" && git -C \$HOME/orcd/scratch/efs/efs-src.git archive $R Makefile include src tests scripts deps | tar -x -C "\$T" || exit 7
  cd "\$T" && export EFS_GIT_ID=\$C12 EFS_GIT_DESCRIBE=\$C12 EFS_GIT_BRANCH=takeover-\$C12
  targets="efsd efs-fuse efs-mgmt"; [ "\$MEMBER" = 0 ] || targets="\$targets tests/faults/efsd"
  make -j8 \$targets LIBFUSE_VERSION=\$FUSEV > build.log 2>&1 || { tail -n 40 build.log; exit 6; }
  mkdir -p "\$BIN" && cp efs-fuse efs-mgmt "\$BIN/" && cp -R scripts "\$BIN/" || exit 6
  if [ "\$MEMBER" = 1 ]; then cp tests/faults/efsd "\$BIN/efsd"; else cp efsd "\$BIN/"; fi
  : > "\$BIN/built"
fi
# members start the fault daemon, the mount a plain client (scripts/evidence/gate101/gate_hooks.sh)
$(cat "$ROOT/scripts/evidence/gate101/gate_hooks.sh" | sed -n '/^gate_hooks() {/,/^}/p;/^gate_tree_check() {/,/^}/p')
GATE_RELEASE='${GATE_RELEASE:-}'
C=$C12
git -C \$HOME/orcd/scratch/efs/efs-src.git -c core.quotepath=false ls-tree -r $R -- Makefile include src tests scripts deps | gate_tree_check "\$T" || exit 8
if [ "\$MEMBER" = 1 ]; then gate_hooks faults "\$BIN/efsd" || exit 8; else gate_hooks plain "\$BIN/efs-fuse" || exit 8; fi
cd "\$BIN" && ./efsd --version | grep "^efsd \$C " && ./efs-fuse --version | grep "^efs-fuse \$C "
BODY
done

# 3. new stores, then the cluster: init, three members, format, mount
for i in 0 1 2; do
  H=${M_HOST[$i]}
  rscript "$H" "CL=$CL" "STORE=${M_STORE[$i]}" <<BODY || die "store refused on $H"
# STEP:store
[ ! -e "\$STORE" ] || { echo "store \$STORE exists"; exit 7; }
mkdir -p "\$STORE" $RSHARE && echo "store ready: \$STORE"
BODY
done
set_hosts
UP=1
rscript "${M_HOST[0]}" "CL=$CL" "ADDR=$(host_field "${M_HOST[0]}" tcp_addr)" "PORT=${M_PORT[0]}" "STORE=${M_STORE[0]}" <<BODY || die "init refused"
# STEP:init
$FBIN_LINE
cd "\$BIN" && ./scripts/server.sh init "\$ADDR:\$PORT" "\$STORE"
BODY
for i in 0 1 2; do
  H=${M_HOST[$i]}
  rscript "$H" "CL=$CL" "ID=$((i+1))" "ADDR=$(host_field "$H" tcp_addr)" "PORT=${M_PORT[$i]}" "STORE=${M_STORE[$i]}" \
    "SEED=$SEED" "TRANSPORT=$TRANSPORT" "DEV=$(host_field "$H" rdma_dev)" "QUOTA=${QUOTA_GIB}G" <<BODY || die "member $((i+1)) on $H not started"
# STEP:start
$FBIN_LINE
export EFS_FAULT_RECV_PERSIST_FILE=$RSHARE/hold-$H
: > "\$EFS_FAULT_RECV_PERSIST_FILE"
start_member
BODY
done
for i in 0 1 2; do
  rscript "${M_HOST[$i]}" "CL=$CL" "ID=$((i+1))" "STORE=${M_STORE[$i]}" <<BODY || die "member $((i+1)) did not listen"
# STEP:wait
$FBIN_LINE
wait_member
BODY
done
rscript "${M_HOST[0]}" "CL=$CL" "SEED=$SEED" "STORE=${M_STORE[0]}" "ENDPOINTS=$ENDPOINTS" <<BODY || die "format or leader failed"
# STEP:mkfs
$FBIN_LINE
mkfs_seed && leader_wait
BODY
rscript "$CLIENT" "CL=$CL" "SEED=$SEED" "TRANSPORT=$TRANSPORT" "CDEV=$(host_field "$CLIENT" rdma_dev)" "MNTP=$MNT" <<BODY || die "mount refused"
# STEP:mount
$FBIN_LINE
rm -f $RSHARE/probe; : > $RSHARE/probe
mnt_up "\$MNTP"
BODY
# the shared home carries the hold files: every member must see what the client writes
for H in "${M_HOST[@]}"; do
  rscript "$H" "CL=$CL" <<BODY || die "$H does not see the client's file on the shared home"
# STEP:probe
for n in 1 2 3 4 5; do [ -f $RSHARE/probe ] && exit 0; sleep 1; done; exit 1
BODY
done

# 4. the cell, in a screen on the client
EPS=""; HMAP=""
for i in 0 1 2; do
  A=$(host_field "${M_HOST[$i]}" tcp_addr)
  EPS="$EPS${EPS:+,}\"$A:${M_PORT[$i]}\""; HMAP="$HMAP${HMAP:+,}\"$A\":\"${M_HOST[$i]}\""
done
"$ORCD" "$CLIENT" "cat > \$HOME/orcd/scratch/efs/k475-takeover/$TAG/takeover_cell.py" < "$HERE/takeover_cell.py"
rscript "$CLIENT" "CL=$CL" "MNTP=$MNT" "RUNID=$RUNID" <<BODY || die "the cell did not start"
# STEP:cell
$FBIN_LINE
S=$RSHARE
args="{\"mgmt\":\"\$BIN/efs-mgmt\",\"endpoints\":[$(printf '%s' "$EPS" | sed 's/"/\\"/g')],\"mount\":\"\$MNTP\",\"dir\":\"k475-\$RUNID\",\"hold_dir\":\"\$S\",\"hosts\":{$(printf '%s' "$HMAP" | sed 's/"/\\"/g')},\"result\":\"\$S/result.json\",\"idle\":60}"
screen -dmS "k475-takeover-\$RUNID" python3 "\$S/takeover_cell.py" run "\$args"
BODY
result() {
  rscript "$CLIENT" "CL=$CL" <<BODY
# STEP:result
[ -f $RSHARE/result.json ] && cat $RSHARE/result.json
BODY
}
# report RC REASON [JUDGE-LOG]: the line the gate's collector reads, on the shared home while the holds are ours
report() {
  local v; case $1 in 0) v=passed ;; 3) v=NOTRUN ;; *) v=failed ;; esac
  local d="\$HOME/orcd/scratch/efs/gate101/$C12/p9/$CL"
  local line="RESULT p9 $C12 $v${2:+ $2} (rc $1, $(date +%H:%M))"
  rscript "$CLIENT" "CL=$CL" <<BODY || echo "result.txt not written"
# STEP:report
mkdir -p $d && { echo "gate101 p9 tests commit $C12 ($STARTED) host $CLIENT members ${M_HOST[*]}; TAKEOVER_MOUNT=$CLIENT ($([ -n "${TAKEOVER_MOUNT:-}" ] && echo given || echo defaulted)) TAKEOVER_MEMBERS='${M_HOST[*]}' ($([ -n "${TAKEOVER_MEMBERS:-}" ] && echo given || echo defaulted))"; cat <<'LOG'; } > $d/log.txt
$([ -z "${3:-}" ] || cat "$3")
LOG
echo "$line log $d" > $d/result.txt
BODY
  echo "$line"
}
n=0; : > "$OUT/result.json"
while [ "$n" -lt 80 ]; do
  result > "$OUT/result.json" 2>/dev/null && break
  n=$((n+1)); sleep 5
done
[ -s "$OUT/result.json" ] || { report 3 "no result file after 400 s"; exit 3; }

# 5. what only the member and client hosts know
get() { python3 -c 'import json,sys; v=json.load(open(sys.argv[1])).get(sys.argv[2]); print("" if v is None else v)' "$OUT/result.json" "$1"; }
FH=$(get follower_host); FID=$(get follower)
PID=""; EPID=""; STUCK=0; AGAIN=0; PROOFS=""
for i in 0 1 2; do
  H=${M_HOST[$i]}
  if [ "$H" = "$FH" ]; then
    PID=$(rscript "$H" "CL=$CL" "STORE=${M_STORE[$i]}" <<'BODY'
# STEP:efsd-pid
store_pid "$STORE"
BODY
)
    EPID=$(rscript "$H" "CL=$CL" <<BODY || true
# STEP:entered-pid
cat $RSHARE/hold-$H.entered 2>/dev/null
BODY
)
  fi
  c=$(rscript "$H" "CL=$CL" "ID=$((i+1))" "STORE=${M_STORE[$i]}" "F=${FID:-0}" <<BODY
# STEP:counts
new=\$(tail -n +\$((\$(cat "\$LOG/off-\$ID.txt") + 1)) "\$STORE/log/efsd.log")
echo "\$(printf '%s\n' "\$new" | grep -c "voter node \$F stores nothing") \$(printf '%s\n' "\$new" | grep -c "voter node \$F stores again")"
BODY
)
  STUCK=$((STUCK + ${c% *})); AGAIN=$((AGAIN + ${c#* }))
  p=$(rscript "$H" "CL=$CL" "ID=$((i+1))" "STORE=${M_STORE[$i]}" "DEV=$(host_field "$H" rdma_dev)" <<BODY || true
# STEP:proof
proof_transport "\$STORE/log/efsd.log" "\$(cat "\$LOG/off-\$ID.txt")" rdma "\$DEV" >/dev/null && echo "ok member \$ID rdma \$DEV" || echo "UNPROVEN member \$ID"
BODY
)
  PROOFS="$PROOFS$p"$'\n'
done
p=$(rscript "$CLIENT" "CL=$CL" "MNTP=$MNT" "CDEV=$(host_field "$CLIENT" rdma_dev)" <<BODY || true
# STEP:proof
proof_transport "\$(dirname "\$MNTP")/efs-fuse-\$(basename "\$MNTP").log" "\$(cat "\$LOG/mnt-off-\$(basename "\$MNTP").txt")" rdma "\$CDEV" >/dev/null && echo "ok client rdma \$CDEV" || echo "UNPROVEN client"
BODY
)
PROOFS="$PROOFS$p"
python3 - "$OUT/extra.json" "${M_HOST[*]}" "$CLIENT" "${PID:-0}" "$STUCK" "$AGAIN" "$PROOFS" "${EPID:-0}" <<'PY'
import json, sys
o, hosts, client, pid, stuck, again, proofs, epid = sys.argv[1:]
json.dump({'member_hosts': hosts.split(), 'client_host': client, 'efsd_pid': int(pid), 'entered_pid': int(epid), 'log_stuck': int(stuck),
           'log_again': int(again), 'proofs': [l for l in proofs.splitlines() if l]}, open(o, 'w'))
PY
rc=0; python3 "$HERE/takeover_cell.py" judge "$OUT/result.json" "$OUT/extra.json" > "$OUT/judge.log" 2>&1 || rc=$?
cat "$OUT/judge.log"
report "$rc" "" "$OUT/judge.log"
cleanup
echo "commit $C; run $CL; result and extra: $OUT"
echo "kept on the hosts: ~/orcd/scratch/efs/$C12-takeover-<host>, ~/orcd/scratch/efs/k475-takeover/$TAG, <bin_dir>-takeover, /data1/$SLOT/$CL on the three members"
exit $rc
