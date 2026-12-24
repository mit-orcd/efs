#!/bin/bash
# K475 take-over on distinct hosts with hardware RDMA, on the standing cluster orcd-medium1 (1.0.1 gate, part 9).
#   SESSION=<session id> scripts/evidence/k475/takeover.sh COMMIT          run it (about 30 min with the builds)
#   scripts/evidence/k475/takeover.sh COMMIT --dry                         no host, no tracker: every step stubbed
#
# Members fcstor007, fcstor008, fcstor009, port 18200, one store each at /data1/14/m1; mount on fstor007. The cluster
# definition, its guards and the remote functions are scripts/standing_cluster.sh's (--lib).
# WIPES, and nothing else: fcstor007:/data1/14/m1, fcstor008:/data1/14/m1, fcstor009:/data1/14/m1 (user's rule, Dec 19).
# Members run tests/faults/efsd of COMMIT (the fault build: the hang needs EFS_FAULT_RECV_PERSIST_FILE); efs-fuse and
# efs-mgmt are plain. Stops what it started, releases its holds; trees and bin dirs stay and are listed at the end.
# Exit: 0 passed, 1 failed, 3 NOTRUN.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
[ $# -ge 1 ] || { sed -n '2,4p' "$0" >&2; exit 2; }
COMMIT=$1; DRY=${2:-}
COORD=$(cd "$(git -C "$ROOT" rev-parse --git-common-dir)/.." && pwd)/.claude/coord-scripts
. "$ROOT/scripts/standing_cluster.sh" --lib
C=$(git -C "$ROOT" rev-parse --verify --quiet "$COMMIT^{commit}") || die "no commit $COMMIT"
C12=${C:0:12}
SEND=$COORD/send-src.sh
OUT=${TAKEOVER_OUT:-$(mktemp -d "${TMPDIR:-/tmp}/k475-takeover.XXXXXX")}
RUNID=$(date +%Y%m%d-%H%M%S)
TAG=$C12-takeover-$RUNID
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
      *api/cluster\?name=*) echo '[{"state":"down"}]' ;;
      *api/session_use*) echo '[]' ;;
      *-X\ PATCH*) echo 200 ;;
      *) printf '{}\nHTTP 200' ;;
    esac
  }
  tracker_state() { cat "$OUT/tracker-state" 2>/dev/null || echo down; }
  tracker_patch() { case "$1" in *'"up"'*) echo up > "$OUT/tracker-state" ;; *) echo down > "$OUT/tracker-state" ;; esac; }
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

conf medium1
[ "$TRANSPORT" = rdma ] || die "medium1 is not rdma any more"
RSHARE="\$HOME/orcd/scratch/efs/k475-takeover/$TAG"   # on the shared home: the hold files and the result
MNT=$(mounts_of "$CLIENT" | awk '{print $1}')
FBIN_LINE='BIN="$BIN-takeover"'                       # our own bin dir: fault efsd on members

lock

# 1. the tracker: nobody else uses this cluster, and it is down
[ "$(tracker_state)" = down ] || die "$TRACKER_NAME is not down: somebody uses it"
curl -s "$TRACKER/api/session_use" | python3 -c '
import json,sys
me, cl, hosts = sys.argv[1], sys.argv[2], sys.argv[3].split()
rows = [r for r in json.load(sys.stdin) if not r.get("ended_at") and r.get("session_id") != me]
for r in rows:
    if r.get("cluster_name") == cl or r.get("host_name") in hosts:
        print("open hold: %s %s %s %s" % (r.get("host_name"), r.get("session_id"), r.get("activity"), r.get("purpose")))
sys.exit(1 if any(r.get("cluster_name") == cl for r in rows) else 0)' "$SESSION" "$TRACKER_NAME" "${M_HOST[*]} $CLIENT" \
  || die "another session holds $TRACKER_NAME"

HELD=0; UP=0; CLEANED=0
cleanup() {
  [ "$CLEANED" = 0 ] || return 0; CLEANED=1
  if [ "$UP" = 1 ]; then
    set +e
    rscript "$CLIENT" "CL=$CL" "MNTP=$MNT" <<BODY
# STEP:stop-client
$FBIN_LINE
screen -S "k475-takeover-$RUNID" -X quit >/dev/null 2>&1; sleep 2   # our own poller and writer, if still running
for f in $RSHARE/hold-fcstor00?; do [ -f "\$f" ] && : > "\$f"; done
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
    [ "$stuck" = 0 ] && set_state down || echo "standing: something did not stop (not forced); tracker row stays up, holds kept"
    [ "$stuck" = 0 ] || return 0
  fi
  [ "$HELD" = 1 ] && release_holds
  rm -f "$L/pid"; rmdir "$L" 2>/dev/null || true
}
trap cleanup EXIT

hold_cluster "K475 take-over $C12"; HELD=1
"$CHECKOUT" "$SESSION" "K475 take-over" "client for $TRACKER_NAME, K475 take-over $C12" "$CLIENT" cluster >/dev/null || die "client hold refused on $CLIENT"
pre_client
i=0
while [ "$i" -lt 3 ]; do
  H=${M_HOST[$i]}
  # standing's pre_member: host name, port free, no member running, only the allowed store path, space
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
  mkdir -p "\$T" && git -C \$HOME/orcd/scratch/efs/efs-src.git archive \$C Makefile include src tests scripts deps | tar -x -C "\$T" || exit 7
  cd "\$T" && export EFS_GIT_ID=\$C EFS_GIT_DESCRIBE=\$C EFS_GIT_BRANCH=takeover-\$C12
  targets="efsd efs-fuse efs-mgmt"; [ "\$MEMBER" = 0 ] || targets="\$targets tests/faults/efsd"
  make -j8 \$targets LIBFUSE_VERSION=\$FUSEV > build.log 2>&1 || { tail -n 40 build.log; exit 6; }
  mkdir -p "\$BIN" && cp efs-fuse efs-mgmt "\$BIN/" && cp -R scripts "\$BIN/" || exit 6
  if [ "\$MEMBER" = 1 ]; then cp tests/faults/efsd "\$BIN/efsd"; else cp efsd "\$BIN/"; fi
  : > "\$BIN/built"
fi
cd "\$BIN" && ./efsd --version | grep -F \$C && ./efs-fuse --version | grep -F \$C
BODY
done

# 3. empty stores, then the cluster: init, three members, format, mount
for i in 0 1 2; do
  H=${M_HOST[$i]}; S=${M_STORE[$i]}
  wipe_ok "$H" "$S" || die "$H:$S is not an allowed store"
  rscript "$H" "CL=$CL" "STORE=$S" "WIPE_RE=$WIPE_RE" "EXPECT_HOST=$H" "PORT=${M_PORT[$i]}" <<BODY || die "wipe refused on $H"
# STEP:wipe
[ "\$(hostname -s)" = "\$EXPECT_HOST" ] || { echo "refuse: host is \$(hostname -s)"; exit 5; }
if [ -e "\$STORE" ]; then
  [[ "\$STORE" =~ \$WIPE_RE ]] || { echo "refuse to wipe \$STORE"; exit 7; }
  ss -ltn | awk '{print \$4}' | grep -q ":\$PORT\\\$" && { echo "refuse: port \$PORT busy"; exit 3; }
  [ -z "\$(find /proc -maxdepth 3 -path '/proc/[0-9]*/fd/*' -lname "\$STORE/*" 2>/dev/null | head -n 1)" ] || { echo "refuse: files open under \$STORE"; exit 12; }
  [ -x "\$HOME/bin/edelete" ] || { echo "refuse: no ~/bin/edelete"; exit 8; }
  echo "removing \$STORE"; "\$HOME/bin/edelete" --force --delete "\$STORE" || exit 9
fi
mkdir -p "\$STORE" $RSHARE && echo "store ready: \$STORE"
BODY
done
# the stores now belong to this run's commit: standing's "start" must not run an older deploy's binaries on them
rm -f "$STATE/$CL.commit"; tracker_patch "{\"build_commit\": \"$C12\"}" || die "tracker row not updated"
set_hosts
UP=1; set_state up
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
n=0; : > "$OUT/result.json"
while [ "$n" -lt 80 ]; do
  result > "$OUT/result.json" 2>/dev/null && break
  n=$((n+1)); sleep 5
done
[ -s "$OUT/result.json" ] || { echo "K475 take-over: NOTRUN (no result file after 400 s)"; exit 3; }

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
cleanup
echo "medium1 now holds a cluster of $C12: redeploy it before any other use"
echo "commit $C; cluster $TRACKER_NAME; result and extra: $OUT"
echo "kept on the hosts: ~/orcd/scratch/efs/$C12-takeover-<host>, ~/orcd/scratch/efs/k475-takeover/$TAG, <bin_dir>-takeover, the three stores"
rc=0; python3 "$HERE/takeover_cell.py" judge "$OUT/result.json" "$OUT/extra.json" || rc=$?
exit $rc
