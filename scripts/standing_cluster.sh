#!/bin/bash
# standing_cluster.sh - one ORCD standing cluster: deploy | init | start | check | stop | gates | gates-status | release
#   scripts/standing_cluster.sh <mini-chain|medium1|medium2> <command> [commit]
#   scripts/standing_cluster.sh selfcheck            (stub inputs only, touches nothing)
#
# Runs on the Mac. ORCD hosts are reached only through .claude/coord-scripts/orcd (shared socket,
# never dials). Remote steps are scripts on stdin. Members and clients run from a copy of the
# binaries and scripts in the host's bin dir (tracker bin_dir). Members start and stop through
# server.sh, clients through client.sh. Stops only what server.sh recorded; no forced unmount.
# Paths come from the tracker's host row; the store slots and ports are fixed in conf().
set -eu

REPO=$(cd "$(dirname "$0")/.." && pwd)
ORCD=/Users/mike/git/efs/.claude/coord-scripts/orcd
CHECKOUT=/Users/mike/git/efs/.claude/coord-scripts/checkout.sh
TRACKER=http://127.0.0.1:8765
# a SKIP is neither pass nor fail: it must be listed here as "test|reason prefix".
# mmap_write_read: a shared writable mmap is refused with ENODEV on every efs-fuse mount
# (FOPEN_DIRECT_IO on every regular open, src/client/efs_fuse/open.c). A stated 1.0 limit.
SKIP_LIST="mmap_write_read|mmap unsupported: [Errno 19]"
STATE=${STANDING_STATE:-$HOME/.standing-cluster}
LIBFUSE=3.18.3
SPARE_GIB=50

die() { echo "standing: $*" >&2; exit 1; }

# conf CLUSTER: fixed values of one cluster. Arrays are per member, index 0 = member 1.
conf() {
  CL=$1; NEIGHBOURS_OK=0   # 1: print foreign entries beside the store instead of refusing
  case "$CL" in
    mini-chain)  # three daemons on node9901 (RDMA), client node9900; shares /data1 with live orcd-mini
      RUN=chain-mini; TRACKER_NAME=orcd-mini-chain; TRANSPORT=rdma
      MEMBERS="node9901 node9901 node9901"; PORTS="18100 18101 18102"
      STORES="/data1/efs/runs/chain-mini/n1 /data1/efs/runs/chain-mini/n2 /data1/efs/runs/chain-mini/n3"
      WIPE_RE=""; WIPE_HOSTS=""
      CLIENT=node9900; MOUNT_NAMES="chain-mini chain-mini-2"
      QUOTA_GIB=10; RANGE_LO=18100; RANGE_HI=18109 ;;
    medium1)     # RDMA, members fcstor007-009 (one efsd each), mounts from fstor007 (client only)
      RUN=medium1; TRACKER_NAME=orcd-medium1; TRANSPORT=rdma
      MEMBERS="fcstor007 fcstor008 fcstor009"; PORTS="18200 18200 18200"
      STORES="/data1/14/m1 /data1/14/m1 /data1/14/m1"   # slot 14: approved (free, no open files, no Grok data)
      WIPE_RE='^/data1/[0-9][0-9]/m1$'; WIPE_HOSTS="fcstor007 fcstor008 fcstor009"
      CLIENT=fstor007; MOUNT_NAMES="medium1 medium1-2"
      QUOTA_GIB=100; RANGE_LO=18200; RANGE_HI=18209; NEIGHBOURS_OK=1 ;;
    medium2)     # TCP, members fcstor011-013, mounts from fstor007 (client only)
      RUN=medium2; TRACKER_NAME=orcd-medium2; TRANSPORT=tcp
      MEMBERS="fcstor011 fcstor012 fcstor013"; PORTS="18300 18300 18300"
      STORES="/data1/03/m2 /data1/03/m2 /data1/03/m2"   # provisional: slot listing still owed
      WIPE_RE='^/data1/[0-9][0-9]/m2$'; WIPE_HOSTS="fcstor011 fcstor012 fcstor013"
      CLIENT=fstor007; MOUNT_NAMES="medium2 medium2-2"
      QUOTA_GIB=100; RANGE_LO=18300; RANGE_HI=18309 ;;
    *) die "unknown cluster '$CL' (mini-chain, medium1, medium2)" ;;
  esac
  M_HOST=($MEMBERS); M_PORT=($PORTS); M_STORE=($STORES)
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

# wipe_ok HOST STORE: 0 only for the allowed store path on an allowed member host (user's standing yes).
wipe_ok() {
  [ -n "$WIPE_RE" ] || return 1
  case " $WIPE_HOSTS " in *" $1 "*) ;; *) return 1 ;; esac
  [[ $2 =~ $WIPE_RE ]] || return 1
  case "$2" in *..*|*//*) return 1 ;; esac
}

# mounts_busy FILE PATH...: 0 when a fuse.efs or fuse.efs-fuse mount sits on one of PATH.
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
tracker_patch() {  # PATCH must answer 200
  code=$(curl -s -o /dev/null -w '%{http_code}' -X PATCH "$TRACKER/api/cluster/$TRACKER_NAME" -H 'Content-Type: application/json' -d "$1")
  [ "$code" = 200 ] || { echo "tracker PATCH $1 answered HTTP $code"; return 1; }
}
# set_state up|down: PATCH the row, then read it back and insist on it
set_state() {
  tracker_patch "{\"state\": \"$1\"}"
  got=$(tracker_state); [ "$got" = "$1" ] || { echo "tracker reads state '$got' after PATCH $1"; return 1; }
  echo "tracker state $1 (read back)"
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

# path_for HOST FIELD RUNNAME: a tracker host-row path with <commit> and <run> filled in.
# A leading ~/ becomes $HOME/ and is expanded on the host, not here.
path_for() {
  v=$(host_field "$1" "$2")
  v=${v//<commit>/$C12-standing-$CL-$1}; v=${v//<run>/$3}
  case "$v" in "~/"*) v="\$HOME/${v#\~/}" ;; esac
  printf '%s' "$v"
}
mounts_of() {  # mount paths of this cluster on HOST, space separated
  out=""; for n in $MOUNT_NAMES; do out="$out $(path_for "$1" mount_root "$n")"; done; echo "${out# }"
}
members_on() {  # members on HOST
  n=0; for h in "${M_HOST[@]}"; do [ "$h" = "$1" ] && n=$((n+1)); done; echo "$n"
}

# hdr HOST NAME=VALUE...: remote header. Paths come from the tracker; values with spaces are quoted.
hdr() {
  H=$1; shift
  printf 'set -u\n'
  printf 'SRC="%s"\nBIN="%s"\nLOG="%s"\n' "$(path_for "$H" source_dir "$RUN")" "$(path_for "$H" bin_dir "$RUN")" "$(path_for "$H" log_dir "$RUN")"
  printf 'MOUNTS=%q\n' "$(mounts_of "$H")"
  for kv in "$@"; do printf '%s=%q\n' "${kv%%=*}" "${kv#*=}"; done
}

# rscript HOST NAME=VALUE... < body: header, LIB and body, run on HOST as one script.
rscript() {
  H=$1; shift
  { hdr "$H" "$@"; printf '%s\n' "$LIB"; cat; } | "$ORCD" "$H" 'bash -s'
}

# LIB: remote functions. MOUNTS_FILE defaults to /proc/mounts (selfcheck stubs it).
read -r -d '' LIB <<'LIB_EOF' || true
mounted_at() { awk -v p="$1" '$2==p && $3 ~ /^fuse\.efs(-fuse)?$/ {f=1} END {exit !f}' "${MOUNTS_FILE:-/proc/mounts}"; }
store_pid() { cat "$1/log/efsd.pid" 2>/dev/null || true; }
sockets_of() { ss -ltnp 2>/dev/null | awk -v p="pid=$1," 'index($0,p) {n=split($4,a,":"); print a[n]}' | sort -un; }
start_member() {  # server.sh starts ./efsd of its own root (this bin dir) with join, quota and the transport
  p=$(store_pid "$STORE")
  if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then echo "member already running at $STORE"; return 1; fi
  [ "$ID" != 1 ] || [ -f "$STORE/mdraft/identity.bin" ] || { echo "member 1 has no identity: run '$CL init' once on a new cluster"; return 1; }
  mkdir -p "$LOG" "$STORE/log"; touch "$STORE/log/efsd.log"
  wc -l < "$STORE/log/efsd.log" > "$LOG/off-$ID.txt"
  export EFS_TRANSPORT="$TRANSPORT"; [ "$TRANSPORT" = rdma ] && export EFS_RDMA_DEV="$DEV"
  cd "$BIN" && if [ "$ID" = 1 ]; then ./scripts/server.sh "$ADDR:$PORT" "$STORE:$QUOTA"; else ./scripts/server.sh "$ADDR:$PORT" "$STORE:$QUOTA" "$SEED"; fi
}
sockets_inside() {  # sockets_inside LO HI PORT...: 0 only when every port is in the range and none is forbidden
  lo=$1; hi=$2; shift 2
  for s in "$@"; do
    case "$s" in 17[0-9][0-9][0-9]|1981|27432|27433|29641) return 1 ;; esac
    [ "$s" -ge "$lo" ] && [ "$s" -le "$hi" ] || return 1
  done
}
space_ok() {  # space_ok AVAIL_KIB NEED_KIB
  [ "$1" -ge "$2" ]
}
bin_ok() {  # bin_ok DIR COMMIT BRANCH: the binaries present and executable; both versions carry the commit and the branch
  for f in efsd efs-fuse efs-mgmt; do [ -x "$1/$f" ] || { echo "bin dir $1: $f missing or not executable"; return 1; }; done
  for f in efsd efs-fuse; do
    v=$(cd "$1" && ./$f --version 2>/dev/null | grep -F -- "$2" | grep -F -- "(branch $3," | head -n 1)
    [ -n "$v" ] || { echo "bin dir $1: $f --version does not carry $2 and branch $3"; return 1; }
    echo "bin dir reused: $v"
  done
}
wait_member() {
  off=$(cat "$LOG/off-$ID.txt"); t=0
  while [ "$t" -lt 300 ]; do
    tail -n +$((off+1)) "$STORE/log/efsd.log" | grep -q listening && { echo "member $ID listening"; return 0; }
    p=$(store_pid "$STORE"); kill -0 "$p" 2>/dev/null || { echo "member $ID exited"; tail -n 20 "$STORE/log/efsd.log"; return 1; }
    sleep 1; t=$((t+1))
  done
  echo "member $ID not listening after 300 s"; return 1
}
mkfs_seed() {  # the format marker sits in the seed's store: a wipe removes it, a reboot does not
  [ -f "$STORE/.mkfs-done" ] && { echo "already formatted; storage kept"; return 0; }
  a=0
  while [ "$a" -lt 30 ]; do
    r=$("$BIN/efs-mgmt" raft-mkfs "$SEED" 2>&1) || true
    echo "$r" | tail -n 2
    echo "$r" | grep -q 'raft-mkfs rc=0 ' && { touch "$STORE/.mkfs-done"; echo "formatted"; return 0; }
    a=$((a+1)); sleep 2
  done
  echo "raft-mkfs did not succeed"; return 1
}
leader_wait() {
  t=0
  while [ "$t" -lt 120 ]; do
    for e in $ENDPOINTS; do
      "$BIN/efs-mgmt" raft-status "$e" 2>/dev/null | grep -q 'role=LEADER' && { echo "leader at $e"; return 0; }
    done
    sleep 2; t=$((t+2))
  done
  echo "no leader in 120 s"; return 1
}
mnt_up() {  # mnt_up PATH: client.sh of this bin dir
  mounted_at "$1" && { echo "mount $1 already up; stop first"; return 1; }
  mkdir -p "$1" "$LOG"
  mlog="$(dirname "$1")/efs-fuse-$(basename "$1").log"
  touch "$mlog"; wc -l < "$mlog" > "$LOG/mnt-off-$(basename "$1").txt"
  export EFS_TRANSPORT="$TRANSPORT"; [ "$TRANSPORT" = rdma ] && export EFS_RDMA_DEV="$CDEV"
  "$BIN/scripts/client.sh" "$SEED" "$1" >>"$LOG/client.log" 2>&1 || { echo "client.sh failed for $1"; tail -n 20 "$LOG/client.log"; return 1; }
  t=0
  while [ "$t" -lt 60 ]; do mounted_at "$1" && { echo "mounted $1"; return 0; }; sleep 1; t=$((t+1)); done
  echo "mount $1 not visible"; return 1
}
mnt_down() {  # plain stop: refuses when busy, never forced
  mounted_at "$1" || { echo "$1 not mounted"; return 0; }
  "$BIN/scripts/client.sh" stop "$1" >>"$LOG/client.log" 2>&1 || { echo "client stop refused for $1 (busy); not forcing"; tail -n 5 "$LOG/client.log"; return 1; }
  mounted_at "$1" && { echo "still mounted $1"; return 1; }
  echo "unmounted $1"
}
stop_member() {  # server.sh stop by store: its own pid record, orderly only
  "$BIN/scripts/server.sh" stop "$STORE" || { echo "member $ID not stopped orderly; not forcing"; return 1; }
  echo "member $ID stopped"
}
# run_gate NAME RESULTS NEEDED_MOUNTS CMD...: NOTRUN unless every needed mount is up before and after.
# A lost mount ends the job (ABORT=1): nothing later may run on the Mac's or the host's local disk.
run_gate() {
  n=$1; res=$2; need=$3; shift 3
  if [ "${ABORT:-0}" = 1 ]; then printf '%s\tNOTRUN\trc=-\t0s\tjob aborted earlier\n' "$n" >>"$GO/summary.tsv"; return 0; fi
  for m in $need; do mounted_at "$m" || { printf '%s\tNOTRUN\trc=-\t0s\tmount %s not up before the gate\n' "$n" "$m" >>"$GO/summary.tsv"; ABORT=1; return 0; }; done
  s=$(date +%s); "$@" >"$GO/$n.log" 2>&1; rc=$?; e=$(date +%s)
  for m in $need; do mounted_at "$m" || { printf '%s\tNOTRUN\trc=%s\t%ss\tmount %s lost during the gate\n' "$n" "$rc" "$((e-s))" "$m" >>"$GO/summary.tsv"; ABORT=1; return 0; }; done
  # PASS: rc 0, no FAIL row, at least one PASS, and every SKIP row on SKIP_LIST (gate_verdict)
  if [ "$res" = - ]; then tl=-; v=$([ "$rc" -eq 0 ] && echo PASS || echo FAIL)
  else
    tl=$([ -f "$res" ] && gate_verdict "$res" || echo "no results file")
    v=${tl%% *}; tl=${tl#* }
    [ "$rc" -eq 0 ] || v=FAIL
    [ -f "$res" ] || v=FAIL
  fi
  first=$(grep -m1 -E 'Error|FAIL|Traceback|assert' "$GO/$n.log" | cut -c1-160)
  printf '%s\t%s\trc=%s\t%ss\t%s\t%s\n' "$n" "$v" "$rc" "$((e-s))" "$tl" "$first" >>"$GO/summary.tsv"
  case "$n" in durability-remount*) [ "$v" = PASS ] || ABORT=1 ;; esac
}
# tally_file FILE: "passed/total" of a results TSV (header test<TAB>result<TAB>detail; PASS, FAIL, SKIP).
tally_file() {
  [ -f "$1" ] || { echo "-"; return 0; }
  awk -F'\t' '/^#/ { next }   # suite comment lines come before the test<TAB>result<TAB>detail header
    !h { for (i=1;i<=NF;i++) if ($i=="result") c=i; h=1; next }
    NF>0 { t++; if (c && $c=="PASS") p++ }
    END { printf "%d/%d", p+0, t+0 }' "$1"
}
# gate_verdict FILE: "PASS|FAIL p/t skip N (unlisted U)". SKIP_LIST holds lines "test|reason prefix".
gate_verdict() {
  awk -F'\t' -v list="$SKIP_LIST" '
    BEGIN { m = split(list, L, "\n") }
    /^#/ { next }
    !h { for (i=1;i<=NF;i++) if ($i=="result") c=i; h=1; next }
    NF>0 { t++; r=$c
      if (r=="PASS") p++
      else if (r=="SKIP") { s++; ok=0
        for (k=1;k<=m;k++) { split(L[k], kv, "|"); if (kv[1]==$1 && index($(c+1), kv[2])==1) ok=1 }
        if (!ok) u++ }
      else f++ }
    END { v = (f==0 && p>0 && u==0 && h) ? "PASS" : "FAIL"
      printf "%s %d/%d skip %d (unlisted %d)\n", v, p+0, t+0, s+0, u+0 }' "$1"
}
# proof_transport FILE OFFSET WANT DEV: proof from the lines written since this start only.
proof_transport() {
  new=$(tail -n +$(( $2 + 1 )) "$1" 2>/dev/null)
  up=$(printf '%s\n' "$new" | grep -c 'RDMA transport up' || true)
  if [ "$3" = rdma ]; then
    s=$(printf '%s\n' "$new" | grep -F "transport rdma: rdma on $4" | tail -n 1)
    u=$(printf '%s\n' "$new" | grep -F "RDMA transport up" | grep -F " on $4 " | tail -n 1)
    [ -n "$s" ] && [ -n "$u" ] || { echo "UNPROVEN rdma on $4: startup [${s:-none}] up [${u:-none}]"; return 1; }
    echo "proof rdma: $s"; echo "proof rdma: $u"
  else
    s=$(printf '%s\n' "$new" | grep -F "transport tcp (EFS_TRANSPORT=tcp)" | tail -n 1)
    [ -n "$s" ] && [ "$up" -eq 0 ] || { echo "UNPROVEN tcp: startup [${s:-none}] rdma-up lines $up"; return 1; }
    echo "proof tcp: $s; no RDMA transport up since this start"
  fi
}
LIB_EOF

# ---- Mac-side commands ----

ver_check() {  # build id of every member and the client, from their bin dirs; all must agree
  vers=""
  for H in $(printf '%s\n' "${M_HOST[@]}" "$CLIENT" | awk '!s[$0]++'); do
    out=$(rscript "$H" "CL=$CL" <<'BODY'
cd "$BIN" && ./efsd --version && ./efs-fuse --version
BODY
) || die "version read failed on $H"
    vers="$vers$(printf '%s\n' "$out" | sed "s/^/$H|/")"$'\n'
  done
  # only the efsd and efs-fuse version lines count; efs-fuse also prints a libfuse line
  printf '%s' "$vers" | sed '/^$/d' | grep -E '\|efs(d|-fuse) ' | same_build "$C12" || die "build ids differ or do not carry $C12"
  echo "build id ok: all members and client on $C12"
}

pre_client() {
  rscript "$CLIENT" "CL=$CL" <<'BODY'
gp=$(cat "$LOG/gates.pid" 2>/dev/null || true)
[ -n "$gp" ] && kill -0 "$gp" 2>/dev/null && { echo "gates job $gp alive: refuse"; exit 3; }
for m in $MOUNTS; do mounted_at "$m" && { echo "busy: $m mounted"; exit 4; }; done
echo "client clear"
BODY
}

pre_member() {  # pre_member INDEX: host name, port free, our store or a new one, nothing foreign beside it
  i=$1; H=${M_HOST[$i]}; P=${M_PORT[$i]}; S=${M_STORE[$i]}
  parent=$(dirname "$S"); allowed=$(basename -a "${M_STORE[@]}" | sort -u | tr '\n' ' ')
  need=$(( $(members_on "$H") * QUOTA_GIB + SPARE_GIB ))
  st=$(rscript "$H" "CL=$CL" "PORT=$P" "STORE=$S" "PARENT=$parent" "ALLOWED=$allowed" "EXPECT_HOST=$H" "NEED_GIB=$need" "NEIGHBOURS_OK=$NEIGHBOURS_OK" "LOGDIR=$(path_for "$H" log_dir "$RUN")" <<'BODY'
[ "$(hostname -s)" = "$EXPECT_HOST" ] || { echo "wrong host $(hostname -s)"; exit 5; }
ss -ltn | awk '{print $4}' | grep -q ":$PORT\$" && { echo "port $PORT busy"; exit 3; }
[ -n "$(store_pid "$STORE")" ] && kill -0 "$(store_pid "$STORE")" 2>/dev/null && { echo "member running: stop first"; exit 3; }
nb=""; n=0; mkdir -p "$LOGDIR"; : > "$LOGDIR/neighbours.txt"
if [ -d "$PARENT" ]; then for e in $(ls -A "$PARENT"); do [[ " $ALLOWED " == *" $e "* ]] && continue; n=$((n+1)); echo "$e" >> "$LOGDIR/neighbours.txt"; [ "$n" -le 5 ] && nb="$nb $e"; done; fi
[ "$n" -eq 0 ] || [ "$NEIGHBOURS_OK" = 1 ] || { echo "foreign entries beside $STORE: $n (refused)"; exit 10; }
echo "neighbours beside $STORE: $n in $PARENT, first five:$nb; full list $LOGDIR/neighbours.txt"
d=$STORE; while [ ! -d "$d" ]; do d=$(dirname "$d"); done
read -r avail pct < <(df -Pk "$d" | awk 'NR==2{print $4, 100-$5}')
echo "df $d: $pct% free ($avail KiB)"
space_ok "$avail" $((NEED_GIB * 1048576)) || { echo "free space $avail KiB under $NEED_GIB GiB needed"; exit 11; }
if [ -e "$STORE" ]; then echo exists; else echo absent; fi
BODY
) || die "preflight refused for member $((i+1)) on $H"
  printf '%s\n' "$st" | sed '$d'
  echo "member $((i+1)) $H port $P free, space ok: $(printf '%s\n' "$st" | tail -n 1)"
  [ "$(printf '%s\n' "$st" | tail -n 1)" = exists ] && { wipe_ok "$H" "$S" || die "store $S on $H exists and is not the allowed path"; }
  return 0
}

build_host() {  # reuse an existing bin dir as it is; otherwise archive, build, copy binaries and scripts
  H=$1; SRCDIR=$(path_for "$H" source_dir "$RUN"); BINDIR=$(path_for "$H" bin_dir "$RUN")
  set +e
  rscript "$H" "CL=$CL" "C=$C" "C12=$C12" <<'BODY'
if [ -e "$BIN" ]; then bin_ok "$BIN" "$C" "standing-$CL-$C12" || exit 7; exit 0; fi
exit 13
BODY
  rc=$?; set -e
  [ "$rc" = 0 ] && { echo "$H: bin dir reused, no rebuild"; return 0; }
  [ "$rc" = 13 ] || die "bin dir check refused on $H (rc $rc)"
  git -C "$REPO" archive --format=tar "$C" | "$ORCD" "$H" "mkdir -p \"$SRCDIR\" && tar -xf - -C \"$SRCDIR\"" \
    || die "archive upload failed on $H"
  rscript "$H" "CL=$CL" "C=$C" "C12=$C12" "FUSEV=$LIBFUSE" <<'BODY'
set -eu
cd "$SRC"
export EFS_GIT_ID=$C EFS_GIT_DESCRIBE=$C EFS_GIT_BRANCH=standing-$CL-$C12
make -j8 efsd efs-fuse efs-mgmt LIBFUSE_VERSION=$FUSEV > build.log 2>&1 || { tail -n 40 build.log; exit 6; }
mkdir -p "$BIN"; cp efsd efs-fuse efs-mgmt "$BIN/"; cp -R scripts "$BIN/scripts"; echo "bin dir $BIN created"
cd "$BIN" && ./efsd --version
ldd "$BIN/efs-fuse" | grep libfuse3
BODY
  echo "built $H: $BINDIR"
}

deploy() {  # deploy COMMIT
  C=$(git -C "$REPO" rev-parse --verify --quiet "$1^{commit}") || die "no commit $1 in $REPO"
  C12=${C:0:12}
  lock
  [ "$(tracker_state)" != up ] || die "$TRACKER_NAME is up: stop it first"
  hold_cluster "deploy $C12"
  "$CHECKOUT" "$SESSION" "standing $CL client" "client for $TRACKER_NAME deploy $C12" "$CLIENT" >/dev/null || die "client hold refused on $CLIENT"
  pre_client
  i=0; while [ "$i" -lt "${#M_HOST[@]}" ]; do pre_member "$i"; i=$((i+1)); done
  for H in $(printf '%s\n' "${M_HOST[@]}" "$CLIENT" | awk '!s[$0]++'); do build_host "$H"; done
  ver_check
  i=0
  while [ "$i" -lt "${#M_HOST[@]}" ]; do
    H=${M_HOST[$i]}; S=${M_STORE[$i]}
    rscript "$H" "CL=$CL" "STORE=$S" "WIPE_RE=$WIPE_RE" "EXPECT_HOST=$H" "PORT=${M_PORT[$i]}" <<'BODY'
[ "$(hostname -s)" = "$EXPECT_HOST" ] || { echo "refuse: host is $(hostname -s)"; exit 5; }
PATH="$HOME/bin:$PATH"  # edelete lives in ~/bin; the non-interactive ORCD PATH lacks it
if [ -e "$STORE" ]; then
  [ -n "$WIPE_RE" ] && [[ "$STORE" =~ $WIPE_RE ]] || { echo "refuse to wipe $STORE"; exit 7; }
  ss -ltn | awk '{print $4}' | grep -q ":$PORT\$" && { echo "refuse: port $PORT busy"; exit 3; }
  if [ -n "$(find /proc -maxdepth 3 -path '/proc/[0-9]*/fd/*' -lname "$STORE/*" 2>/dev/null | head -n 1)" ]; then echo "refuse: a process holds files under $STORE"; exit 12; fi
  E=$(command -v edelete); echo "edelete: $E"
  [ "$E" = /home/erbmi1/bin/edelete ] || { echo "refuse: edelete is '$E' on $(hostname -s)"; exit 8; }
  ls -ld "$STORE"
  echo "removing $STORE ($(du -sh "$STORE" | cut -f1)):"
  edelete --force --delete "$STORE" || exit 9
  echo "removed $STORE"
fi
mkdir -p "$STORE"; echo "store ready: $STORE"
BODY
    [ -n "${WIPE_FIRST_ONLY:-}" ] && { echo "WIPE_FIRST_ONLY: stopped after member 1 ($H $S); release the holds and rerun without it"; exit 0; }
    i=$((i+1))
  done
  mkdir -p "$STATE"; echo "$C12" > "$STATE/$CL.commit"
  tracker_patch "{\"build_commit\": \"$C12\", \"transport\": \"$TRANSPORT\"}" || die "tracker row not updated"
  echo "DEPLOY $CL $C12 ok (not started); bin dirs above are kept, list them in every report"
}

read_commit() { C12=$(cat "$STATE/$CL.commit" 2>/dev/null) || die "no deployed commit for $CL: deploy first"; }

set_hosts() {  # sets SEED, ENDPOINTS, ID-independent addresses for this run
  SEED="$(host_field "${M_HOST[0]}" tcp_addr):${M_PORT[0]}"
  ENDPOINTS=""; i=0
  while [ "$i" -lt "${#M_HOST[@]}" ]; do ENDPOINTS="$ENDPOINTS $(host_field "${M_HOST[$i]}" tcp_addr):${M_PORT[$i]}"; i=$((i+1)); done
}

init_first() {  # once per cluster, after deploy onto empty stores: member 1's store gets its identity (K498)
  read_commit; lock
  H=${M_HOST[0]}
  rscript "$H" "CL=$CL" "ADDR=$(host_field "$H" tcp_addr)" "PORT=${M_PORT[0]}" "STORE=${M_STORE[0]}" <<'BODY' || die "init refused on $H"
cd "$BIN" && ./scripts/server.sh init "$ADDR:$PORT" "$STORE"
BODY
  echo "INIT $CL ok"
}

fail_up() {  # fail_up MSG: after a launch, say how many members are still running
  echo "standing: $1"
  [ "${started:-0}" -gt 0 ] && echo "members left running: $started of ${#M_HOST[@]}"
  exit 1
}
start() {
  read_commit; lock; set_hosts
  SECS=$(date +%s); started=0
  i=0   # launch every member before waiting: raft needs quorum to come up
  while [ "$i" -lt "${#M_HOST[@]}" ]; do
    H=${M_HOST[$i]}
    rscript "$H" "CL=$CL" "ID=$((i+1))" "ADDR=$(host_field "$H" tcp_addr)" "PORT=${M_PORT[$i]}" "STORE=${M_STORE[$i]}" \
      "SEED=$SEED" "TRANSPORT=$TRANSPORT" "DEV=$(host_field "$H" rdma_dev)" "QUOTA=${QUOTA_GIB}G" <<'BODY' || fail_up "launch refused for member $((i+1)) on $H"
start_member
BODY
    started=$((started+1)); i=$((i+1))
  done
  i=0
  while [ "$i" -lt "${#M_HOST[@]}" ]; do
    H=${M_HOST[$i]}
    rscript "$H" "CL=$CL" "ID=$((i+1))" "STORE=${M_STORE[$i]}" <<'BODY' || fail_up "member $((i+1)) on $H did not start"
wait_member
BODY
    i=$((i+1))
  done
  rscript "${M_HOST[0]}" "CL=$CL" "SEED=$SEED" "STORE=${M_STORE[0]}" <<'BODY' || fail_up "format failed"
mkfs_seed
BODY
  rscript "${M_HOST[0]}" "CL=$CL" "ENDPOINTS=$ENDPOINTS" <<'BODY' || fail_up "no leader"
leader_wait
BODY
  for m in $(mounts_of "$CLIENT"); do
    rscript "$CLIENT" "CL=$CL" "SEED=$SEED" "TRANSPORT=$TRANSPORT" "CDEV=$(host_field "$CLIENT" rdma_dev)" "MNTP=$m" <<'BODY' || fail_up "mount $m refused"
mnt_up "$MNTP"
BODY
  done
  set_state up || fail_up "tracker row not up"
  echo "START $CL $C12 ok in $(( $(date +%s) - SECS )) s"
}

check() {  # every line is proof: build, transport, sockets, libfuse, mounts
  read_commit; set_hosts; bad=0
  i=0
  while [ "$i" -lt "${#M_HOST[@]}" ]; do
    H=${M_HOST[$i]}
    rscript "$H" "CL=$CL" "ID=$((i+1))" "STORE=${M_STORE[$i]}" "PORT=${M_PORT[$i]}" "RLO=$RANGE_LO" "RHI=$RANGE_HI" "EXPECT=$TRANSPORT" "DEV=$(host_field "$H" rdma_dev)" <<'BODY' || { echo "FAIL member $((i+1)) $H"; bad=1; }
p=$(store_pid "$STORE")
kill -0 "$p" 2>/dev/null || { echo "FAIL member $ID not running"; exit 1; }
cmp -s "/proc/$p/exe" "$BIN/efsd" || { echo "FAIL member $ID is not the bin copy"; exit 1; }
socks=$(sockets_of "$p")
sockets_inside "$RLO" "$RHI" $socks || { echo "FAIL member $ID sockets [$socks] outside $RLO-$RHI: stop it"; exit 1; }
echo "ok member $ID pid $p sockets [$socks] build $("$BIN/efsd" --version | sed 's/, built .*$//')"
proof_transport "$STORE/log/efsd.log" "$(cat "$LOG/off-$ID.txt")" "$EXPECT" "$DEV" || exit 1
BODY
    i=$((i+1))
  done
  for m in $(mounts_of "$CLIENT"); do
    rscript "$CLIENT" "CL=$CL" "MNTP=$m" "EXPECT=$TRANSPORT" "CDEV=$(host_field "$CLIENT" rdma_dev)" <<'BODY' || { echo "FAIL mount $m"; bad=1; }
mounted_at "$MNTP" || { echo "FAIL mount $MNTP not up"; exit 1; }
p=$(awk -v m="$MNTP" 'index($0,m) && /efs-fuse/ {print $1}' <(ps -eo pid=,args=) | head -n 1)
[ -n "$p" ] && cmp -s "/proc/$p/exe" "$BIN/efs-fuse" || { echo "FAIL mount $MNTP runs another build"; exit 1; }
echo "ok mount $MNTP pid $p"
echo "ldd: $(ldd "$BIN/efs-fuse" | grep libfuse3)"
proof_transport "$(dirname "$MNTP")/efs-fuse-$(basename "$MNTP").log" "$(cat "$LOG/mnt-off-$(basename "$MNTP").txt")" "$EXPECT" "$CDEV" || exit 1
BODY
  done
  ver_check || bad=1
  [ "$bad" = 0 ] && echo "CHECK $CL $C12 ok" || { echo "CHECK $CL $C12 FAILED"; exit 1; }
}

stop() {
  read_commit; lock; set_hosts
  rscript "$CLIENT" "CL=$CL" <<'BODY' || die "gates job or a client stop refused: members left running"
gp=$(cat "$LOG/gates.pid" 2>/dev/null || true)
[ -n "$gp" ] && kill -0 "$gp" 2>/dev/null && { echo "gates job $gp alive: refuse stop"; exit 3; }
for m in $MOUNTS; do mnt_down "$m" || exit 1; done
BODY
  i=${#M_HOST[@]}
  while [ "$i" -gt 0 ]; do
    i=$((i-1)); H=${M_HOST[$i]}
    rscript "$H" "CL=$CL" "ID=$((i+1))" "STORE=${M_STORE[$i]}" <<'BODY' || die "member $((i+1)) on $H not stopped (not forced)"
stop_member
BODY
  done
  set_state down || die "tracker row not down"
  echo "STOP $CL ok (holds kept; release with: standing_cluster.sh $CL release)"
}

gates() {  # starts the four POSIX gates as one detached job on the client; poll with gates-status
  read_commit; set_hosts
  [ "$(tracker_state)" = up ] || die "$TRACKER_NAME is not up: start it first"
  rscript "$CLIENT" "CL=$CL" <<'BODY' >/dev/null || die "a gates job is alive on $CLIENT: refuse"
if [ -f "$LOG/gates.pid" ] && kill -0 "$(cat "$LOG/gates.pid")" 2>/dev/null; then exit 3; fi
BODY
  M1=$(path_for "$CLIENT" mount_root "$(echo "$MOUNT_NAMES" | awk '{print $1}')")
  M2=$(path_for "$CLIENT" mount_root "$(echo "$MOUNT_NAMES" | awk '{print $2}')")
  TAG="$C12-standing-$CL"
  script=$(mktemp)
  { hdr "$CLIENT" "CL=$CL" "C12=$C12" "TRANSPORT=$TRANSPORT" "SEED=$SEED" "M1=$M1" "M2=$M2" "TAG=$TAG" \
      "CDEV=$(host_field "$CLIENT" rdma_dev)" "ENDPOINTS=$ENDPOINTS" "SKIP_LIST=$SKIP_LIST"
    printf '%s\n' "$LIB"
    cat <<'BODY'
if [ -f "$LOG/gates.pid" ] && kill -0 "$(cat "$LOG/gates.pid")" 2>/dev/null; then echo "gates job $(cat "$LOG/gates.pid") alive: refuse"; exit 3; fi
GO="$LOG/gates"; mkdir -p "$GO"; : > "$GO/summary.tsv"; ABORT=0
echo "$$" > "$LOG/gates.pid"
bld=$("$BIN/efs-fuse" --version | head -n 1 | sed 's/, built .*$//')
printf '# commit %s cluster %s transport %s build %s\n' "$C12" "$CL" "$TRANSPORT" "$bld" > "$GO/summary.tsv"
cd "$SRC"
run_gate posix-core "$GO/core.tsv" "$M1" python3 tests/posix/posix_suite.py "$M1" --results "$GO/core.tsv" --jobs 4 --timeout-s 30 --suite core
run_gate posix-extras "$GO/extras.tsv" "$M1" python3 tests/posix/posix_extras.py "$M1" --results "$GO/extras.tsv" --jobs 4 --timeout-s 150
run_gate posix-2client "$GO/2client.tsv" "$M1 $M2" python3 tests/posix/posix_2client.py --local "$M1" "$M2" --results "$GO/2client.tsv"
run_gate durability-prepare "$GO/persist-prepare.tsv" "$M1" python3 tests/posix/posix_persist.py "$M1" --tag "$TAG" --phase prepare --results "$GO/persist-prepare.tsv"
run_gate durability-remount - "" mnt_down "$M1"
printf '# mount dir %s while down: %s entries\n' "$M1" "$(ls -A "$M1" | wc -l)" >> "$GO/summary.tsv"
run_gate durability-remount2 - "" mnt_up "$M1"
run_gate durability-verify "$GO/persist-verify.tsv" "$M1" python3 tests/posix/posix_persist.py "$M1" --tag "$TAG" --phase verify --results "$GO/persist-verify.tsv"
echo ALL-DONE >> "$GO/summary.tsv"; rm -f "$LOG/gates.pid"
BODY
  } > "$script"
  GLOG=$(path_for "$CLIENT" log_dir "$RUN")   # the wrapper lives in the run's log dir, never /tmp/efs
  printf '%s\n' "$(cat "$script")" | "$ORCD" "$CLIENT" "mkdir -p \"$GLOG\" && cat > \"$GLOG/gates.sh\"" \
    || die "could not write the gates job on $CLIENT"
  rm -f "$script"
  "$ORCD" "$CLIENT" "setsid nohup bash \"$GLOG/gates.sh\" >\"$GLOG/gates.out\" 2>&1 </dev/null & echo started" \
    || die "gates job did not start on $CLIENT"
  echo "GATES $CL $C12 started on $CLIENT; poll with: standing_cluster.sh $CL gates-status"
}

gates_status() {
  read_commit
  rscript "$CLIENT" "CL=$CL" <<'BODY'
cat "$LOG/gates/summary.tsv" 2>/dev/null || echo "no gates summary yet"
BODY
}

release() { release_holds; }

# selfcheck: the checks above against stub inputs; every refusal must refuse. Runs in a subshell.
selfcheck() {
  fails=0
  expect() { want=$1; label=$2; shift 2; if "$@" >/dev/null 2>&1; then got=0; else got=1; fi
    if [ "$got" = "$want" ]; then echo "ok   $label"; else echo "FAIL $label"; fails=$((fails+1)); fi; }
  expect_out() { want=$1; label=$2; shift 2; out=$("$@" 2>&1 || true)
    if printf '%s' "$out" | grep -q -- "$want"; then echo "ok   $label"; else echo "FAIL $label (got: $out)"; fails=$((fails+1)); fi; }
  stub=$(mktemp -d)
  printf 'fcstor008 /data1/efs/mounts/medium1 fuse.efs-fuse rw 0 0\n' > "$stub/busy"
  printf 'proc /proc proc rw 0 0\n' > "$stub/clear"
  for c in mini-chain medium1 medium2; do conf "$c"; echo "cluster $c: $TRANSPORT ports $PORTS stores $STORES quota ${QUOTA_GIB}G"; done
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
  expect 1 "port in 17000-17999 refused" bash -c "source '$0' --lib; conf medium1; M_PORT=(17432); RANGE_LO=17000; RANGE_HI=17999; ports_ok"
  expect 1 "port 27432 refused" bash -c "source '$0' --lib; conf medium1; M_PORT=(27432); RANGE_LO=27000; RANGE_HI=27999; ports_ok"
  sleep 120 & live=$!
  mkdir -p "$stub/medium1.lock" && echo "$live" > "$stub/medium1.lock/pid"
  expect 1 "live lock refuses second change" bash -c "STANDING_STATE='$stub'; source '$0' --lib; conf medium1; lock"
  echo 999999 > "$stub/medium1.lock/pid"
  expect 0 "stale lock is taken over" bash -c "STANDING_STATE='$stub'; source '$0' --lib; conf medium1; lock"
  kill "$live" 2>/dev/null || true
  # the remote functions, run here against stub inputs
  expect 0 "gate writes NOTRUN when its mount is gone" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; MOUNTS_FILE='$stub/clear'; GO='$stub/g1'; mkdir -p \"\$GO\"; : > \"\$GO/summary.tsv\"; ABORT=0; run_gate posix-core - '/data1/efs/mounts/medium1' true; grep -q NOTRUN \"\$GO/summary.tsv\""
  expect 0 "gate runs when its mount is up" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; MOUNTS_FILE='$stub/busy'; GO='$stub/g2'; mkdir -p \"\$GO\"; : > \"\$GO/summary.tsv\"; ABORT=0; run_gate posix-core - '/data1/efs/mounts/medium1' true; grep -q PASS \"\$GO/summary.tsv\""
  expect 0 "gates job aborts after a lost mount" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; MOUNTS_FILE='$stub/clear'; GO='$stub/g3'; mkdir -p \"\$GO\"; : > \"\$GO/summary.tsv\"; ABORT=0; run_gate a - '/data1/efs/mounts/medium1' true; run_gate b - '' true; grep -c NOTRUN \"\$GO/summary.tsv\" | grep -qx 2"
  expect 0 "sockets inside the range pass" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; sockets_inside 18200 18209 18200 18201"
  expect 1 "socket outside the range refused" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; sockets_inside 18200 18209 18200 17432"
  expect 1 "forbidden socket 1981 refused" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; sockets_inside 1900 2000 1981"
  expect 0 "free space above need passes" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; space_ok 200 100"
  expect 1 "free space below need refuses" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; space_ok 99 100"
  printf 'test\tresult\tdetail\na\tPASS\t\nb\tSKIP\tno rdma\n' > "$stub/res-skip.tsv"
  printf '# suite=core\n# select\tx\ntest\tresult\tdetail\na\tPASS\t\nb\tPASS\t\n' > "$stub/res-comment.tsv"
  printf 'test\tresult\tdetail\n' > "$stub/res-empty.tsv"
  printf 'test\tresult\tdetail\na\tPASS\t\nb\tPASS\t\n' > "$stub/res-pass.tsv"
  expect_out "^1/2$" "a SKIP row keeps the tally below total" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; tally_file '$stub/res-skip.tsv'"
  expect_out "^FAIL 1/2 skip 1 [(]unlisted 1[)]$" "an unlisted SKIP fails the gate" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; SKIP_LIST=\"\"; gate_verdict '$stub/res-skip.tsv'"
  expect_out "^PASS 1/2 skip 1 [(]unlisted 0[)]$" "a listed SKIP keeps the gate PASS" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; SKIP_LIST=\"b|no rdma\"; gate_verdict '$stub/res-skip.tsv'"
  expect_out "^PASS 2/2 skip 0 [(]unlisted 0[)]$" "all PASS rows pass the gate" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; SKIP_LIST=\"\"; gate_verdict '$stub/res-pass.tsv'"
  expect_out "^FAIL 0/0 skip 0 [(]unlisted 0[)]$" "a header-only file fails the gate" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; SKIP_LIST=\"\"; gate_verdict '$stub/res-empty.tsv'"
  expect_out "^2/2$" "comment lines before the header do not count" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; tally_file '$stub/res-comment.tsv'"
  expect_out "^0/0$" "an empty results file tallies 0/0" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; tally_file '$stub/res-empty.tsv'"
  expect 0 "a results file with all PASS passes the gate" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; MOUNTS_FILE='$stub/busy'; GO='$stub/g4'; mkdir -p \"\$GO\"; : > \"\$GO/summary.tsv\"; ABORT=0; run_gate t '$stub/res-pass.tsv' '' true; grep -q '	PASS	' \"\$GO/summary.tsv\""
  expect 0 "an empty results file fails the gate" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; MOUNTS_FILE='$stub/busy'; GO='$stub/g5'; mkdir -p \"\$GO\"; : > \"\$GO/summary.tsv\"; ABORT=0; run_gate t '$stub/res-empty.tsv' '' true; grep -q '	FAIL	' \"\$GO/summary.tsv\""
  expect 0 "a failed remount sets ABORT" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; MOUNTS_FILE='$stub/busy'; GO='$stub/g6'; mkdir -p \"\$GO\"; : > \"\$GO/summary.tsv\"; ABORT=0; run_gate durability-remount - '' false; [ \"\$ABORT\" = 1 ]"
  printf 'x: transport tcp (EFS_TRANSPORT=tcp)\n' > "$stub/log-tcp"
  printf 'x: transport rdma: rdma on mlx5_0 (TCP carries setup)\nefs: RDMA transport up segmented-v1 on mlx5_0 qpn=7\n' > "$stub/log-rdma"
  printf 'x: transport rdma: rdma on mlx5_0 (TCP carries setup)\n' > "$stub/log-rdma-noup"
  expect 0 "tcp proof: startup line, no RDMA up" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; proof_transport '$stub/log-tcp' 0 tcp mlx5_0"
  expect 1 "tcp proof refused when an RDMA up line is present" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; proof_transport '$stub/log-rdma' 0 tcp mlx5_0"
  expect 0 "rdma proof: startup on the device and an up line" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; proof_transport '$stub/log-rdma' 0 rdma mlx5_0"
  expect 1 "rdma proof refused without an up line" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; proof_transport '$stub/log-rdma-noup' 0 rdma mlx5_0"
  expect 1 "rdma proof refused on another device" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; proof_transport '$stub/log-rdma' 0 rdma mlx5_2"
  mkdir -p "$stub/bin"
  for f in efsd efs-fuse; do printf '#!/bin/bash\necho "%s abc123def456789 (branch standing-medium1-abc123def456, built X on h)"\n' "$f" > "$stub/bin/$f"; chmod +x "$stub/bin/$f"; done
  printf '#!/bin/bash\n' > "$stub/bin/efs-mgmt"; chmod +x "$stub/bin/efs-mgmt"
  expect 0 "bin dir with all binaries and the commit is reused" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; bin_ok '$stub/bin' abc123def456789 standing-medium1-abc123def456"
  expect 0 "start failure after a launch names the members left running" bash -c "source '$0' --lib; started=2; M_HOST=(a b c); fail_up boom | tail -n 1 | grep -qx 'members left running: 2 of 3'"
  expect 0 "start failure before any launch prints no members line" bash -c "source '$0' --lib; started=0; M_HOST=(a b c); ! fail_up boom | grep -q members"
  expect 0 "medium1 slot /data1/14/m1 is wipe-allowed and neighbours are not refused" bash -c "source '$0' --lib; conf medium1; wipe_ok fcstor008 /data1/14/m1 && [ \"\$NEIGHBOURS_OK\" = 1 ]"
  expect 1 "mini-chain keeps refusing foreign entries" bash -c "source '$0' --lib; conf mini-chain; [ \"\$NEIGHBOURS_OK\" = 1 ]"
  expect 1 "a missing binary refuses the reuse" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; mv '$stub/bin/efs-mgmt' '$stub/bin/efs-mgmt.x'; bin_ok '$stub/bin' abc123def456789 standing-medium1-abc123def456; r=\$?; mv '$stub/bin/efs-mgmt.x' '$stub/bin/efs-mgmt'; exit \$r"
  expect 1 "another branch refuses the reuse" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; bin_ok '$stub/bin' abc123def456789 standing-medium2-abc123def456"
  expect 1 "another commit refuses the reuse" bash -c "eval \"\$(source '$0' --lib; printf '%s' \"\$LIB\")\"; bin_ok '$stub/bin' fff999000111222 standing-medium1-abc123def456"
  rm -f "$stub/bin"/efsd "$stub/bin"/efs-fuse "$stub/bin"/efs-mgmt "$stub/bin"/efs-mgmt.x; rmdir "$stub/bin"
  rm -f "$stub"/busy "$stub"/clear "$stub"/res-*.tsv "$stub"/log-*; rm -rf "$stub/medium1.lock" "$stub"/g[0-9]*; rmdir "$stub" 2>/dev/null || true
  echo "selfcheck: $fails failure(s)"
  [ "$fails" = 0 ]
}

# --lib: load the functions without running a command (used by selfcheck).
if [ "${1:-}" = "--lib" ]; then return 0 2>/dev/null || exit 0; fi

main() {
  [ $# -ge 1 ] || { sed -n '2,3p' "$0" >&2; exit 2; }
  if [ "$1" = selfcheck ]; then (selfcheck); exit $?; fi
  [ $# -ge 2 ] || { sed -n '2,3p' "$0" >&2; exit 2; }
  [ -n "${SESSION:-}" ] || die "SESSION is not set: set it to the session id that holds the cluster (no default)"
  conf "$1"; cmd=$2; shift 2
  case "$cmd" in
    deploy)       [ $# -eq 1 ] || die "deploy needs one commit"; (selfcheck) >/dev/null || die "selfcheck failed: run selfcheck"; deploy "$1" ;;
    init)         init_first ;;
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
