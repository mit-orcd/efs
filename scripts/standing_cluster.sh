#!/bin/bash
# standing_cluster.sh - one ORCD standing cluster: deploy | start | check | stop | gates | gates-status | release | selfcheck
#   scripts/standing_cluster.sh <mini-chain|medium1|medium2> <command> [commit]
#
# Runs on the Mac. ORCD hosts are reached only through .claude/coord-scripts/orcd (shared socket,
# it never dials). Remote steps are scripts sent on stdin. The runner:
#   - takes one lock per cluster, so one change at a time;
#   - refuses a deploy over a running cluster or a mount of a previous deploy;
#   - wipes only the allowed store path (see conf), printing what it removed;
#   - checks that every member and the client report the same build id;
#   - stops only pids it recorded itself, refuses a busy unmount, never forces one.
# Fixed ports, stores and mounts are in conf() below. Nothing else on a host is touched.
set -eu

ORCD=/Users/mike/git/efs/.claude/coord-scripts/orcd
CHECKOUT=/Users/mike/git/efs/.claude/coord-scripts/checkout.sh
TRACKER=http://127.0.0.1:8765
SESSION=${SESSION:-local_38070bfa}
STATE=${STANDING_STATE:-$HOME/.standing-cluster}
LIBFUSE=3.18.3
QUOTA=100G

die() { echo "standing: $*" >&2; exit 1; }

# conf CLUSTER: sets the fixed values of one cluster as globals (arrays are per member).
conf() {
  CL=$1
  case "$CL" in
    mini-chain)  # three daemons on node9901 (RDMA), client node9900; new stores, never wiped
      TRACKER_NAME=orcd-mini-chain; TRANSPORT=rdma
      MEMBERS="node9901 node9901 node9901"; PORTS="18100 18101 18102"
      STORES="/data1/efs/runs/chain-mini/n1 /data1/efs/runs/chain-mini/n2 /data1/efs/runs/chain-mini/n3"
      WIPE_RE=""; WIPE_HOSTS=""
      CLIENT=node9900; MOUNTS="/data1/efs/mounts/chain-mini /data1/efs/mounts/chain-mini-2"
      RANGE_LO=18100; RANGE_HI=18109 ;;
    medium1)     # RDMA, members fcstor007-009 (one efsd each), mounts from fstor007 (client only)
      TRACKER_NAME=orcd-medium1; TRANSPORT=rdma
      MEMBERS="fcstor007 fcstor008 fcstor009"; PORTS="18200 18200 18200"
      STORES="/data1/02/m1 /data1/02/m1 /data1/02/m1"
      WIPE_RE='^/data1/[0-9][0-9]/m1$'; WIPE_HOSTS="fcstor007 fcstor008 fcstor009"
      CLIENT=fstor007; MOUNTS="/data1/efs/mounts/medium1 /data1/efs/mounts/medium1-2"
      RANGE_LO=18200; RANGE_HI=18209 ;;
    medium2)     # TCP, members fcstor011-013, mounts from fstor007 (client only)
      TRACKER_NAME=orcd-medium2; TRANSPORT=tcp
      MEMBERS="fcstor011 fcstor012 fcstor013"; PORTS="18300 18300 18300"
      STORES="/data1/02/m2 /data1/02/m2 /data1/02/m2"
      WIPE_RE='^/data1/[0-9][0-9]/m2$'; WIPE_HOSTS="fcstor011 fcstor012 fcstor013"
      CLIENT=fstor007; MOUNTS="/data1/efs/mounts/medium2 /data1/efs/mounts/medium2-2"
      RANGE_LO=18300; RANGE_HI=18309 ;;
    *) die "unknown cluster '$CL' (mini-chain, medium1, medium2)" ;;
  esac
  M_HOST=($MEMBERS); M_PORT=($PORTS); M_STORE=($STORES); MNT=($MOUNTS)
  ports_ok || die "$CL: ports outside its range or forbidden"
}

# ports_ok: every port inside the cluster's range; none in 17000-17999, 1981, 27432/27433, 29641.
ports_ok() {
  for p in "${M_PORT[@]}"; do
    [[ $p =~ ^[0-9]+$ ]] || return 1
    [ "$p" -ge "$RANGE_LO" ] && [ "$p" -le "$RANGE_HI" ] || return 1
    case "$p" in 17[0-9][0-9][0-9]|1981|27432|27433|29641) return 1 ;; esac
  done
}

# wipe_ok HOST STORE: 0 only for the allowed store path on a member host (user's standing yes).
wipe_ok() {
  [ -n "$WIPE_RE" ] || return 1
  case " $WIPE_HOSTS " in *" $1 "*) ;; *) return 1 ;; esac
  [[ $2 =~ $WIPE_RE ]] || return 1
  case "$2" in *..*|*//*) return 1 ;; esac
}

# mounts_busy FILE PATH...: 0 when a fuse.efs or fuse.efs-fuse mount sits on one of PATH (file in /proc/mounts format).
mounts_busy() {
  f=$1; shift
  for p in "$@"; do
    awk -v p="$p" '$2==p && $3 ~ /^fuse\.efs(-fuse)?$/ {f=1} END {exit !f}' "$f" && return 0
  done
  return 1
}

# same_build: stdin "host|<prog> <version> (branch B, built T on H)" lines; 0 when all agree and carry $1.
same_build() {
  norm=$(sed 's/^[^|]*|[^ ]* //; s/, built .*$//' | sort -u)
  [ "$(printf '%s\n' "$norm" | grep -c .)" = 1 ] && printf '%s\n' "$norm" | grep -qF -- "$1"
}

lock() {
  mkdir -p "$STATE"; L="$STATE/$CL.lock"
  if ! mkdir "$L" 2>/dev/null; then
    p=$(cat "$L/pid" 2>/dev/null || true)
    if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then die "$CL is locked by pid $p (one change at a time)"; fi
    rm -f "$L/pid"; rmdir "$L" 2>/dev/null || die "$CL lock is stale and cannot be taken"; mkdir "$L"
  fi
  echo $$ > "$L/pid"
  trap 'rm -f "$L/pid"; rmdir "$L" 2>/dev/null || true' EXIT
}

tracker_state() {
  curl -s "$TRACKER/api/cluster?name=$TRACKER_NAME" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d[0]["state"] if d else "none")'
}
host_field() { curl -s "$TRACKER/api/host?name=$1" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d[0].get(sys.argv[1]) or "")' "$2"; }
tracker_patch() {
  curl -s -X PATCH "$TRACKER/api/cluster/$TRACKER_NAME" -H 'Content-Type: application/json' -d "$1"; echo
}
hold_cluster() {  # POST /api/checkout as a cluster; the tracker decides
  body=$(python3 -c 'import json,sys; print(json.dumps({"session_id":sys.argv[1],"agent":"claude","title":"standing "+sys.argv[2],"purpose":sys.argv[3],"cluster":sys.argv[2],"transport":sys.argv[4]}))' "$SESSION" "$TRACKER_NAME" "$1" "$TRANSPORT")
  resp=$(curl -s -w '\nHTTP %{http_code}' -H 'Content-Type: application/json' -d "$body" "$TRACKER/api/checkout")
  case "$resp" in *"HTTP 200") echo "cluster hold granted: $TRACKER_NAME" ;; *) die "cluster hold refused: $resp" ;; esac
}
release_holds() {
  curl -s -H 'Content-Type: application/json' -d "{\"session_id\":\"$SESSION\",\"cluster\":\"$TRACKER_NAME\"}" "$TRACKER/api/release"; echo
  curl -s -H 'Content-Type: application/json' -d "{\"session_id\":\"$SESSION\",\"host\":\"$CLIENT\"}" "$TRACKER/api/release"; echo
}

# tag_of HOST: the private tagged tree for this commit, cluster and host (never shared across hosts).
tag_of() { echo "$C12-standing-$CL-$1"; }

# rhost HOST SCRIPT: run SCRIPT on HOST through the orcd helper.
rhost() { printf '%s\n' "$2" | "$ORCD" "$1" 'bash -s'; }

# hdr HOST NAME=VALUE...: remote header with fixed names; values are shell-quoted.
hdr() {
  H=$1; shift
  printf 'set -u\nTREE="$HOME/efs/src/%s"\nLOG=/tmp/efs/logs/standing-%s\n' "$(tag_of "$H")" "$CL"
  for kv in "$@"; do printf '%s=%q\n' "${kv%%=*}" "${kv#*=}"; done
}

# LIB: remote functions shared by start, check, stop and the gates job.
LIB=$(cat <<'LIB_EOF'
mounted_at() { awk -v p="$1" '$2==p && $3 ~ /^fuse\.efs(-fuse)?$/ {f=1} END {exit !f}' /proc/mounts; }
start_one() {
  pidf="$LOG/efsd-$ID.pid"
  if [ -f "$pidf" ] && kill -0 "$(cat "$pidf")" 2>/dev/null; then echo "member $ID already running"; return 1; fi
  mkdir -p "$LOG" "$STORE"
  touch "$LOG/efsd-$ID.log"; wc -l < "$LOG/efsd-$ID.log" > "$LOG/efsd-$ID.off"
  export EFS_TRANSPORT="$TRANSPORT"; [ "$TRANSPORT" = rdma ] && export EFS_RDMA_DEV="$DEV"
  if [ "$ID" = 1 ]; then SA="$ADDR:$PORT"; else SA="--join $SEED --listen $ADDR:$PORT"; fi
  nohup "$TREE/efsd" $SA "$STORE" --quota "$QUOTA" >>"$LOG/efsd-$ID.log" 2>&1 </dev/null &
  echo $! > "$pidf"; echo "member $ID launched pid $(cat "$pidf")"
}
wait_one() {
  off=$(cat "$LOG/efsd-$ID.off"); t=0
  while [ "$t" -lt 300 ]; do
    tail -n +$((off+1)) "$LOG/efsd-$ID.log" | grep -q listening && { echo "member $ID listening"; return 0; }
    kill -0 "$(cat "$LOG/efsd-$ID.pid")" 2>/dev/null || { echo "member $ID exited"; tail -n 20 "$LOG/efsd-$ID.log"; return 1; }
    sleep 1; t=$((t+1))
  done
  echo "member $ID not listening after 300 s"; return 1
}
mkfs_seed() {
  [ -f "$LOG/mkfs-done" ] && { echo "already formatted; storage kept"; return 0; }
  a=0
  while [ "$a" -lt 30 ]; do
    r=$("$TREE/efs-mgmt" raft-mkfs "$SEED" 2>&1) || true
    echo "$r" | tail -n 2
    echo "$r" | grep -q 'raft-mkfs rc=0 ' && { touch "$LOG/mkfs-done"; echo "formatted"; return 0; }
    a=$((a+1)); sleep 2
  done
  echo "raft-mkfs did not succeed"; return 1
}
leader_wait() {
  t=0
  while [ "$t" -lt 120 ]; do
    for e in $ENDPOINTS; do
      "$TREE/efs-mgmt" raft-status "$e" 2>/dev/null | grep -q 'role=LEADER' && { echo "leader at $e"; return 0; }
    done
    sleep 2; t=$((t+2))
  done
  echo "no leader in 120 s"; return 1
}
mnt_up() {
  mounted_at "$1" && { echo "mount $1 already up; stop first"; return 1; }
  mkdir -p "$1"
  export EFS_TRANSPORT="$TRANSPORT"; [ "$TRANSPORT" = rdma ] && export EFS_RDMA_DEV="$CDEV"
  "$TREE/scripts/client.sh" "$SEED" "$1" >>"$LOG/client.log" 2>&1 || { echo "client.sh failed for $1"; tail -n 20 "$LOG/client.log"; return 1; }
  t=0
  while [ "$t" -lt 60 ]; do mounted_at "$1" && { echo "mounted $1"; return 0; }; sleep 1; t=$((t+1)); done
  echo "mount $1 not visible"; return 1
}
mnt_down() {
  mounted_at "$1" || { echo "$1 not mounted"; return 0; }
  "$TREE/scripts/client.sh" stop "$1" >>"$LOG/client.log" 2>&1 || { echo "client stop refused for $1 (busy); not forcing"; tail -n 5 "$LOG/client.log"; return 1; }
  mounted_at "$1" && { echo "still mounted $1"; return 1; }
  echo "unmounted $1"
}
stop_one() {
  pidf="$LOG/efsd-$ID.pid"
  [ -f "$pidf" ] || { echo "member $ID has no pid record"; return 0; }
  p=$(cat "$pidf")
  kill -0 "$p" 2>/dev/null || { echo "member $ID not running"; rm -f "$pidf"; return 0; }
  cmp -s "/proc/$p/exe" "$TREE/efsd" || { echo "pid $p is not this build's efsd; refusing"; return 1; }
  kill -TERM "$p"; t=0
  while [ "$t" -lt 120 ]; do
    kill -0 "$p" 2>/dev/null || { echo "member $ID stopped (pid $p)"; rm -f "$pidf"; return 0; }
    sleep 1; t=$((t+1))
  done
  echo "member $ID pid $p still running after 120 s; not forcing"; return 1
}
check_one() {
  p=$(cat "$LOG/efsd-$ID.pid" 2>/dev/null || echo 0)
  kill -0 "$p" 2>/dev/null || { echo "FAIL member $ID not running"; return 1; }
  cmp -s "/proc/$p/exe" "$TREE/efsd" || { echo "FAIL member $ID runs another build"; return 1; }
  ss -ltn | awk '{print $4}' | grep -q ":$PORT\$" || { echo "FAIL member $ID not listening on $PORT"; return 1; }
  echo "ok member $ID pid $p port $PORT build $("$TREE/efsd" --version | sed 's/, built .*$//')"
}
LIB_EOF
)

# ---- Mac-side commands ----

ver_check() {  # print the build id of every member and the client; refuse unless all agree
  vers=""
  for H in $(printf '%s\n' "${M_HOST[@]}" "$CLIENT" | awk '!s[$0]++'); do
    out=$(rhost "$H" "$(hdr "$H" "CL=$CL" "C12=$C12")
cd \"\$TREE\" && ./efsd --version && ./efs-fuse --version") || die "version read failed on $H"
    vers="$vers$(printf '%s\n' "$out" | sed "s/^/$H|/")"$'\n'
  done
  printf '%s' "$vers" | sed '/^$/d'
  printf '%s' "$vers" | sed '/^$/d' | same_build "$C12" || die "build ids differ or do not carry $C12"
  echo "build id ok: all members and client on $C12"
}

deploy() {  # deploy COMMIT
  C=$(git -C /Users/mike/git/efs-standing-driver rev-parse --verify --quiet "$1^{commit}") || die "no commit $1"
  C12=${C:0:12}
  lock
  [ "$(tracker_state)" != up ] || die "$TRACKER_NAME is up on the tracker: stop it first"
  hold_cluster "deploy $C12"
  resp=$("$CHECKOUT" "$SESSION" "standing $CL client" "client for $TRACKER_NAME deploy $C12" "$CLIENT") || die "client hold refused on $CLIENT"
  echo "$resp" | tail -n 1
  # preflight: no mount of a previous deploy, no running member, ports free, store path ours or new
  for H in $(printf '%s\n' "$CLIENT" | awk '!s[$0]++'); do
    rhost "$H" "$(hdr "$H" "CL=$CL" "MOUNTS=$MOUNTS")
for m in \$MOUNTS; do
  if awk -v p=\"\$m\" '\$2==p && \$3 ~ /^fuse\\.efs(-fuse)?\$/ {f=1} END {exit !f}' /proc/mounts; then echo \"busy: \$m mounted from a previous deploy\"; exit 4; fi
done
echo \"client $H mounts clear\"" || die "preflight refused on $H"
  done
  i=0
  while [ "$i" -lt "${#M_HOST[@]}" ]; do
    H=${M_HOST[$i]}; P=${M_PORT[$i]}; S=${M_STORE[$i]}
    st=$(rhost "$H" "$(hdr "$H" "CL=$CL" "PORT=$P" "STORE=$S")
[ -e \"\$STORE\" ] && echo exists || echo absent
pid=\$(cat \"\$LOG/efsd-$i.pid\" 2>/dev/null || true)
[ -n \"\$pid\" ] && kill -0 \"\$pid\" 2>/dev/null && { echo \"running pid \$pid: stop first\"; exit 3; }
ss -ltn | awk '{print \$4}' | grep -q \":\$PORT\$\" && { echo \"port \$PORT busy\"; exit 3; }
echo \"port \$PORT free\"") || die "preflight refused for member $((i+1)) on $H"
    echo "member $((i+1)) $H port $P: $st"
    if [ "$(printf '%s\n' "$st" | tail -n 2 | head -n 1)" = exists ]; then
      wipe_ok "$H" "$S" || die "store $S on $H exists and is not the allowed path: not touching it"
      echo "store $S on $H exists: will be wiped (allowed path)"
    fi
    i=$((i+1))
  done
  # build once per unique host: a private tree, libfuse 3.18.3 inside it
  for H in $(printf '%s\n' "${M_HOST[@]}" "$CLIENT" | awk '!s[$0]++'); do
    T=$(tag_of "$H")
    git -C /Users/mike/git/efs-standing-driver archive --format=tar "$C" | "$ORCD" "$H" "mkdir -p \"\$HOME/efs/src/$T\" && tar -xf - -C \"\$HOME/efs/src/$T\"" \
      || die "archive upload failed on $H"
    rhost "$H" "set -eu
cd \"\$HOME/efs/src/$T\"
export EFS_GIT_ID=$C EFS_GIT_DESCRIBE=$C EFS_GIT_BRANCH=standing-$CL-$C12
make clean >/dev/null 2>&1 || true
make libfuse LIBFUSE_VERSION=$LIBFUSE >build-libfuse.log 2>&1 || { tail -n 30 build-libfuse.log; exit 6; }
make -j8 efsd efs-fuse efs-mgmt LIBFUSE_VERSION=$LIBFUSE EFS_FUSE_PREFIX=\"\$PWD/deps/libfuse\" >build.log 2>&1 || { tail -n 40 build.log; exit 6; }
echo built on \$(hostname -s)" || die "build failed on $H"
  done
  ver_check
  # fresh store on each member (allowed path only), the format marker goes with it
  i=0
  while [ "$i" -lt "${#M_HOST[@]}" ]; do
    H=${M_HOST[$i]}; S=${M_STORE[$i]}
    rhost "$H" "$(hdr "$H" "CL=$CL" "STORE=$S" "WIPE_RE=$WIPE_RE")
if [ -e \"\$STORE\" ]; then
  [ -n \"\$WIPE_RE\" ] && [[ \"\$STORE\" =~ \$WIPE_RE ]] || { echo \"refuse to wipe \$STORE\"; exit 7; }
  command -v edelete >/dev/null || { echo \"edelete missing on \$(hostname -s)\"; exit 8; }
  echo \"removing \$STORE (\$(du -sh \"\$STORE\" | cut -f1)):\"
  edelete --force --delete \"\$STORE\" || exit 9
  echo \"removed \$STORE\"
fi
mkdir -p \"\$STORE\"; rm -f \"\$LOG/mkfs-done\"; echo \"store ready: \$STORE\"" || die "store wipe refused on $H"
    i=$((i+1))
  done
  mkdir -p "$STATE"; echo "$C12" > "$STATE/$CL.commit"
  tracker_patch "{\"build_commit\": \"$C12\", \"transport\": \"$TRANSPORT\"}"
  echo "DEPLOY $CL $C12 ok (not started)"
}

read_commit() { C12=$(cat "$STATE/$CL.commit" 2>/dev/null) || die "no deployed commit for $CL: deploy first"; }

start() {
  read_commit; lock
  seed_ep="${M_HOST[0]}"
  SEED="$(host_field "${M_HOST[0]}" tcp_addr):${M_PORT[0]}"
  ENDPOINTS=""
  i=0
  while [ "$i" -lt "${#M_HOST[@]}" ]; do ENDPOINTS="$ENDPOINTS $(host_field "${M_HOST[$i]}" tcp_addr):${M_PORT[$i]}"; i=$((i+1)); done
  SECS=$(date +%s)
  i=0   # launch every member before waiting: raft needs quorum to come up
  while [ "$i" -lt "${#M_HOST[@]}" ]; do
    H=${M_HOST[$i]}
    rhost "$H" "$(hdr "$H" "CL=$CL" "ID=$((i+1))" "ADDR=$(host_field "$H" tcp_addr)" "PORT=${M_PORT[$i]}" "STORE=${M_STORE[$i]}" \
      "SEED=$SEED" "TRANSPORT=$TRANSPORT" "DEV=$(host_field "$H" rdma_dev)" "QUOTA=$QUOTA")
$LIB
start_one" || die "launch failed for member $((i+1)) on $H"
    i=$((i+1))
  done
  i=0
  while [ "$i" -lt "${#M_HOST[@]}" ]; do
    H=${M_HOST[$i]}
    rhost "$H" "$(hdr "$H" "CL=$CL" "ID=$((i+1))" "PORT=${M_PORT[$i]}")
$LIB
wait_one" || die "member $((i+1)) on $H did not start"
    i=$((i+1))
  done
  rhost "${M_HOST[0]}" "$(hdr "${M_HOST[0]}" "CL=$CL" "SEED=$SEED")
$LIB
mkfs_seed" || die "format failed"
  rhost "${M_HOST[0]}" "$(hdr "${M_HOST[0]}" "CL=$CL" "ENDPOINTS=$ENDPOINTS")
$LIB
leader_wait" || die "no leader"
  for m in "${MNT[@]}"; do
    rhost "$CLIENT" "$(hdr "$CLIENT" "CL=$CL" "SEED=$SEED" "TRANSPORT=$TRANSPORT" "CDEV=$(host_field "$CLIENT" rdma_dev)" "MNT=$m")
$LIB
mnt_up \"\$MNT\"" || die "mount $m refused"
  done
  tracker_patch '{"state": "up"}' >/dev/null
  echo "START $CL $C12 ok in $(( $(date +%s) - SECS )) s"
}

check() {
  read_commit
  i=0
  while [ "$i" -lt "${#M_HOST[@]}" ]; do
    H=${M_HOST[$i]}
    rhost "$H" "$(hdr "$H" "CL=$CL" "ID=$((i+1))" "PORT=${M_PORT[$i]}")
$LIB
check_one" || { echo "check FAILED on member $((i+1)) $H"; exit 1; }
    i=$((i+1))
  done
  for m in "${MNT[@]}"; do
    rhost "$CLIENT" "$(hdr "$CLIENT" "CL=$CL" "MNT=$m")
$LIB
mounted_at \"\$MNT\" && echo \"ok mount \$MNT\" || { echo \"FAIL mount \$MNT\"; exit 1; }" || { echo "check FAILED on mount $m"; exit 1; }
  done
  ver_check
  echo "CHECK $CL $C12 ok"
}

stop() {
  read_commit; lock
  for m in "${MNT[@]}"; do
    rhost "$CLIENT" "$(hdr "$CLIENT" "CL=$CL" "MNT=$m")
$LIB
mnt_down \"\$MNT\"" || die "client stop refused on $m; members left running"
  done
  i=${#M_HOST[@]}
  while [ "$i" -gt 0 ]; do
    i=$((i-1)); H=${M_HOST[$i]}
    rhost "$H" "$(hdr "$H" "CL=$CL" "ID=$((i+1))")
$LIB
stop_one" || die "member $((i+1)) on $H not stopped"
  done
  tracker_patch '{"state": "down"}' >/dev/null
  echo "STOP $CL ok (holds kept; release with: standing_cluster.sh $CL release)"
}

gates() {  # starts the four POSIX gates detached on the client; poll with gates-status
  read_commit; lock
  SEED="$(host_field "${M_HOST[0]}" tcp_addr):${M_PORT[0]}"
  M1=${MNT[0]}; M2=${MNT[1]}; TAG="$C12-standing-$CL"
  body=$(hdr "$CLIENT" "CL=$CL" "M1=$M1" "M2=$M2" "TAG=$TAG" "SEED=$SEED" "TRANSPORT=$TRANSPORT" "CDEV=$(host_field "$CLIENT" rdma_dev)")
  script="$body
$LIB
GO=\"\$LOG/gates\"; mkdir -p \"\$GO\"; : > \"\$GO/summary.tsv\"
gate() {
  n=\$1; shift; s=\$(date +%s); \"\$@\" >\"\$GO/\$n.log\" 2>&1; rc=\$?; e=\$(date +%s)
  v=PASS; [ \$rc -eq 0 ] || v=FAIL
  first=\$(grep -m1 -E 'Error|FAIL|Traceback|assert' \"\$GO/\$n.log\" | cut -c1-160)
  printf '%s\t%s\trc=%s\t%ss\t%s\n' \"\$n\" \"\$v\" \"\$rc\" \"\$((e-s))\" \"\$first\" >>\"\$GO/summary.tsv\"
}
remount_m1() { mnt_down \"\$M1\" && mnt_up \"\$M1\"; }
cd \"\$TREE\"
gate posix-core python3 tests/posix/posix_suite.py \"\$M1\" --results \"\$GO/core.tsv\" --jobs 4 --timeout-s 30 --suite core
gate posix-extras python3 tests/posix/posix_extras.py \"\$M1\" --results \"\$GO/extras.tsv\" --jobs 4 --timeout-s 150
gate posix-2client python3 tests/posix/posix_2client.py --local \"\$M1\" \"\$M2\" --results \"\$GO/2client.tsv\"
gate durability-prepare python3 tests/posix/posix_persist.py \"\$M1\" --tag \"\$TAG\" --phase prepare --results \"\$GO/persist-prepare.tsv\"
gate durability-remount remount_m1
gate durability-verify python3 tests/posix/posix_persist.py \"\$M1\" --tag \"\$TAG\" --phase verify --results \"\$GO/persist-verify.tsv\"
echo ALL-DONE >>\"\$GO/summary.tsv\""
  [ "$(tracker_state)" = up ] || die "$TRACKER_NAME is not up: start it first"
  # the job script goes to the client first, then starts detached (survives the ssh session)
  printf '%s\n' "$script" | "$ORCD" "$CLIENT" "mkdir -p /tmp/efs/logs && cat > /tmp/efs/logs/standing-$CL.gates.sh" \
    || die "could not write the gates job on $CLIENT"
  "$ORCD" "$CLIENT" "setsid nohup bash /tmp/efs/logs/standing-$CL.gates.sh >/tmp/efs/logs/standing-$CL.gates.out 2>&1 </dev/null & echo started" \
    || die "gates job did not start on $CLIENT"
  echo "GATES $CL $C12 started on $CLIENT; poll with: standing_cluster.sh $CL gates-status"
}

gates_status() {
  rhost "$CLIENT" "cat /tmp/efs/logs/standing-$CL/gates/summary.tsv 2>/dev/null || echo 'no gates summary yet'"
}

release() { release_holds; }

# selfcheck: the checks above against stub inputs; every refusal must refuse. Runs before deploy.
selfcheck() {
  fails=0
  expect() { want=$1; label=$2; shift 2; if "$@" >/dev/null 2>&1; then got=0; else got=1; fi
    if [ "$got" = "$want" ]; then echo "ok   $label"; else echo "FAIL $label"; fails=$((fails+1)); fi; }
  stub=$(mktemp -d)
  printf 'fcstor008 /data1/efs/mounts/medium1 fuse.efs-fuse rw 0 0\n' > "$stub/busy"
  printf 'proc /proc proc rw 0 0\n' > "$stub/clear"
  for c in mini-chain medium1 medium2; do conf "$c"; echo "cluster $c: $TRANSPORT ports ${PORTS} stores ${STORES}"; done
  conf medium1
  expect 0 "medium1 wipe m1 on fcstor008" wipe_ok fcstor008 /data1/02/m1
  expect 1 "wipe refuses grok7 kept data" wipe_ok fcstor008 /data1/01/grok7-w1
  expect 1 "wipe refuses m2 on medium1" wipe_ok fcstor008 /data1/02/m2
  expect 1 "wipe refuses non-member host" wipe_ok fcstor010 /data1/02/m1
  expect 1 "wipe refuses path traversal" wipe_ok fcstor008 /data1/02/m1/../m1
  expect 1 "wipe refuses data1 root" wipe_ok fcstor008 /data1
  expect 0 "busy: stub fuse mount refuses deploy" mounts_busy "$stub/busy" /data1/efs/mounts/medium1
  expect 1 "clear: no fuse mount allows deploy" mounts_busy "$stub/clear" /data1/efs/mounts/medium1
  expect 0 "same build agrees" bash -c "printf '%s\n' 'fcstor007|efsd 0.1.0 (branch standing-medium1-abc123def456, built T1 on fcstor007)' 'fcstor008|efsd 0.1.0 (branch standing-medium1-abc123def456, built T2 on fcstor008)' | (source '$0' --lib; same_build abc123def456)"
  expect 1 "mixed build refuses" bash -c "printf '%s\n' 'fcstor007|efsd 0.1.0 (branch standing-medium1-abc123def456, built T1 on fcstor007)' 'fcstor008|efsd 0.1.0 (branch standing-medium1-999999999999, built T2 on fcstor008)' | (source '$0' --lib; same_build abc123def456)"
  expect 1 "port in 17000-17999 refused" bash -c "source '$0' --lib; conf medium1; PORTS=17432; M_PORT=(17432); RANGE_LO=17000; RANGE_HI=17999; ports_ok"
  expect 1 "port 27432 refused" bash -c "source '$0' --lib; conf medium1; M_PORT=(27432); RANGE_LO=27000; RANGE_HI=27999; ports_ok"
  sleep 120 & live=$!   # a process this self-check started, so the lock holder is alive
  mkdir -p "$stub/medium1.lock" && echo "$live" > "$stub/medium1.lock/pid"
  expect 1 "live lock refuses second change" bash -c "STANDING_STATE='$stub'; source '$0' --lib; conf medium1; lock"
  echo 999999 > "$stub/medium1.lock/pid"
  expect 0 "stale lock is taken over" bash -c "STANDING_STATE='$stub'; source '$0' --lib; conf medium1; lock"
  kill "$live" 2>/dev/null || true
  rm -f "$stub/busy" "$stub/clear"; rm -rf "$stub/medium1.lock"; rmdir "$stub" 2>/dev/null || true
  echo "selfcheck: $fails failure(s)"
  [ "$fails" = 0 ]
}

# --lib: load the functions without running a command (used by selfcheck).
if [ "${1:-}" = "--lib" ]; then return 0 2>/dev/null || exit 0; fi

main() {
  [ $# -ge 2 ] || { sed -n '2,3p' "$0" >&2; exit 2; }
  if [ "$1" = selfcheck ] || [ "$2" = selfcheck ]; then selfcheck; exit $?; fi
  conf "$1"; cmd=$2; shift 2
  case "$cmd" in
    deploy)       [ $# -eq 1 ] || die "deploy needs one commit"; (selfcheck) >/dev/null || die "selfcheck failed: run selfcheck"; deploy "$1" ;;
    start)        start ;;
    check)        check ;;
    stop)         stop ;;
    gates)        gates ;;
    gates-status) gates_status ;;
    release)      release ;;
    *) die "unknown command '$cmd'" ;;
  esac
}

main "$@"
