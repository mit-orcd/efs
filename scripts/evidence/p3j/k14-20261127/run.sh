#!/bin/bash
set -u
R="$HOME/efs-p3j-k14-20261127-71649d624"
A="$HOME/efs-artifacts/p3j-k14-20261127-71649d624"
trap 'rc=$?; echo "$rc" > "$A/session.exit"' EXIT
exec >"$A/session.log" 2>&1
export TMPDIR="$R/tmp"
mkdir -p "$TMPDIR" "$A/capture"
date -Is; hostname; uname -a; uptime; lscpu; free -m; df -h "$HOME"; cc --version; python3 --version; pkg-config --modversion fuse3 libibverbs
cd "$R/source" || exit 2
python3 scripts/evidence/p3j/private/instrument.py --dest "$R/private" >"$A/materialize.log" 2>&1 || exit 3
cp "$R/private/p3j-source.json" "$A/private-source.json"
BTIME=$(date -u +%Y-%m-%dT%H:%M:%SZ)
echo "$BTIME" > "$A/build-time.txt"
for variant in source private; do
 cd "$R/$variant" || exit 4
 defs=""
 [ "$variant" = private ] && defs="-DEFS_PRIVATE_P3J_OUTPUT='\"$A/capture/leader\"'"
 timeout 600 make -j2 efsd efs-fuse efs-mgmt EFS_FAULTS=1 EFS_GIT_ID=71649d624c76-k14 EFS_GIT_DESCRIBE=p3j-k14-71649d624c76 EFS_GIT_BRANCH=p3j-private-leader-producer "EFS_BUILD_TIME=$BTIME" "EXTRA_DEFS=$defs" >"$A/build-$variant.log" 2>&1
 rc=$?;echo "$rc" >"$A/build-$variant.exit";[ "$rc" -eq 0 ] || exit 5
 sha256sum efsd efs-fuse efs-mgmt >"$A/binaries-$variant.sha256"
done
# Exact same ordinary clients for both daemon variants.
cp "$R/source/efs-fuse" "$R/source/efs-mgmt" "$R/private/"
for variant in source private; do
 D="$R/run-$variant"
 cd "$R/source" || exit 6
 date -Is >"$A/$variant-start.txt"
 # Entire invocation has its own process group; stop releases any fault barrier,
 # unmounts these exact mounts and terminates only this run's saved daemon PIDs.
 timeout --signal=TERM --kill-after=30 1200 bash scripts/evidence/k14/k14_atomic_cluster.sh run "$R/source" "$D" 19390 "$R/$variant" >"$A/k14-$variant.log" 2>&1
 rc=$?;echo "$rc" >"$A/k14-$variant.exit"
 timeout --signal=TERM --kill-after=10 120 bash scripts/evidence/k14/k14_atomic_cluster.sh stop "$R/source" "$D" 19390 "$R/$variant" >"$A/stop-$variant.log" 2>&1
 echo $? >"$A/stop-$variant.exit"
 mkdir -p "$A/details-$variant";cp -a "$D/logs" "$A/details-$variant/"
 ps -u "$(id -u)" -o pid,args >"$A/post-$variant-processes.txt"
 findmnt -rn >"$A/post-$variant-mounts.txt"
 # Do not start the next variant if cleanup or occupied ports remain.
 if findmnt -rn | grep -F "$D/mnt"; then exit 7; fi
 if ps -u "$(id -u)" -o args= | grep -F "$D/" | grep -v grep; then exit 8; fi
 [ "$rc" -eq 0 ] || exit "$rc"
done
date -Is
