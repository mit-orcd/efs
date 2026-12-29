#!/bin/bash
# The K549 upgrade cells (files.py, killed and clean stop, TCP then RDMA) with the three members on three server hosts.
# Run on the Mac, holds taken first:  hosts.sh SHA OLD_SHA MOUNTHOST SERVER1 SERVER2 SERVER3   (SHA sent: send-src.sh)
# Every directory is new for SHA; nothing is removed; each process is in a screen and every wait has a limit.
set -u
[ $# -eq 6 ] || { echo "usage: hosts.sh SHA OLD_SHA MOUNTHOST S1 S2 S3" >&2; exit 2; }
SHA=$1 OLD=$2 M=$3; S=("$4" "$5" "$6")
ORCD=/Users/mike/git/efs/.claude/coord-scripts/orcd
RUN=${K549_RUN:-k549-55d4e71a-${SHA:0:10}}
B=${K549_B:-'$HOME/orcd/scratch/efs'}/$RUN   # shared, expanded on the hosts: logs, commands, maybe trees; no store
LOCAL=/data1/05/$RUN                     # on each server host: the stores
SLOT=/data1/05

sh1() { "$ORCD" "$1" "$2" < /dev/null; }
wait_for() { # host, command, pattern, limit seconds
  local t=0 out
  while [ $t -lt "$4" ]; do out=$(sh1 "$1" "$2" 2>/dev/null); grep -q "$3" <<<"$out" && { echo "$out"; return 0; }; sleep 15; t=$((t+20)); done
  echo "$out"; return 1; }

sh1 "$M" "test ! -e $B && mkdir -p $B/agent/1 $B/agent/2 $B/agent/3 $B/c" || { echo "STOP $B exists"; exit 1; }
NEW=$B/new OLDT=$B/old
if [ -z "${K549_TREES:-}" ]; then
"$ORCD" "$M" "cat > $B/build.sh" <<EOF
set -u
G=\$HOME/orcd/scratch/efs/efs-src.git
tree() { c=\$2; git -C \$G cat-file -e "\$c^{commit}" 2>/dev/null || c=src/\${2:0:12}-tree
  mkdir $B/\$1 && git -C \$G archive \$c | tar -x -C $B/\$1; [ -f $B/\$1/Makefile ] || exit 1; }
tree new $SHA; tree old $OLD
( cd $B/new && nice make -j8 all > $B/build-new.log 2>&1 ); echo build-new rc=\$?
( cd $B/old && nice make -j8 all tests/faults/efsd > $B/build-old.log 2>&1 ); echo build-old rc=\$?
echo built
EOF
sh1 "$M" "screen -dmS $RUN-build bash -c 'bash $B/build.sh > $B/build.out 2>&1'"
wait_for "$M" "cat $B/build.out" '^built' 900 || { echo "STOP build"; exit 1; }
sh1 "$M" "cat $B/build.out" | grep -q 'rc=[1-9]' && { echo "STOP build rc"; exit 1; }
else NEW=$K549_TREES/new OLDT=$K549_TREES/old; fi   # built on every host by trees.sh

n=0
for h in "${S[@]}"; do
  n=$((n+1))
  sh1 "$h" "mountpoint -q $SLOT && test -w $SLOT && mkdir $LOCAL && screen -dmS $RUN-agent bash -c 'python3 $NEW/scripts/evidence/k549/agent.py $B/agent/$n $LOCAL > $B/agent$n.out 2>&1'" \
    || { echo "STOP agent on $h"; exit 1; }
done

"$ORCD" "$M" "cat > $B/cases.sh" <<EOF
set -u
B=$B
export EFS_MOUNT_ROOT=/tmp/efs/mounts/$RUN
F=\$HOME/efs/libfuse/3.18.3; export LD_LIBRARY_PATH=\$F/lib:\${LD_LIBRARY_PATH:-} PATH=\$F/bin:\$PATH
mkdir \$EFS_MOUNT_ROOT || exit 1
ip() { getent ahostsv4 "\$1" >/dev/null; }
port=23100
for tr in tcp rdma; do
  for mode in ${MODES:-killed clean}; do
    C=\$B/c/\$tr-\${mode:0:1}; mkdir -p \$C
    if [ \$tr = rdma ]; then ips=\$RDMA_IPS dev=mlx5_2; else ips=\$TCP_IPS dev=; fi
    env -u EFS_STORE_ROOT TMPDIR=\$C EFS_EVIDENCE_PORTS=\$port-\$((port+99)) EFS_TRANSPORT=\$tr \${dev:+EFS_RDMA_DEV=\$dev} \\
      K549_AGENTS=\$B/agent/1,\$B/agent/2,\$B/agent/3 K549_IPS=\$ips PYTHONUNBUFFERED=1 \\
      timeout -s INT -k 60 1800 python3 $NEW/scripts/evidence/k549/files.py $OLDT \$([ \$mode = clean ] && echo clean) > \$C.log 2>&1
    echo \$tr-\$mode rc=\$?
    port=\$((port+100))
  done
done
echo "mounts left: \$(grep -c -- "\$EFS_MOUNT_ROOT" /proc/mounts)"; echo done
EOF
TCP_IPS= RDMA_IPS=
for h in "${S[@]}"; do
  addr=$(sh1 "$h" "ip -br -4 addr | awk '\$3 ~ /^10\\.1\\./ {print \$3}' | head -1; ip -br -4 addr show ibs1f0 | awk '{print \$3}'")
  set -- $addr
  TCP_IPS=$TCP_IPS${TCP_IPS:+,}${1%/*}; RDMA_IPS=$RDMA_IPS${RDMA_IPS:+,}${2%/*}
done
echo "members: ${S[*]} tcp $TCP_IPS rdma $RDMA_IPS; mount $M"
sh1 "$M" "screen -dmS $RUN-cases bash -c 'TCP_IPS=$TCP_IPS RDMA_IPS=$RDMA_IPS bash $B/cases.sh > $B/results 2>&1'"
wait_for "$M" "cat $B/results" '^done' 3600
for n in 1 2 3; do sh1 "$M" "echo '{\"op\":\"quit\"}' > $B/agent/$n/zz.tmp && mv $B/agent/$n/zz.tmp $B/agent/$n/zz-quit.cmd"; done
