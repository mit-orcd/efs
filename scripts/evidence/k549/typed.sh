#!/bin/bash
# K549: the upgrade as a user types it, with the shipped scripts/server.sh and scripts/client.sh and the steps of
# docs/release-notes/alpha-1.0.2.md. Run on the Mac, holds taken first:
#   typed.sh RUN TREES MOUNTHOST S1 S2 S3 [tcp]
# TREES: a shared directory holding old/ (1.0.1, built) and new/ (1.0.2, built). Without `tcp` no EFS_TRANSPORT is set,
# as the notes type it. Every command and its output is printed. Nothing is removed; every command runs in a screen.
set -u
[ $# -ge 6 ] || { echo "usage: typed.sh RUN TREES MOUNTHOST S1 S2 S3 [tcp]" >&2; exit 2; }
RUN=$1 TREES=$2 M=$3; S=("$4" "$5" "$6"); TR=${7:-}
ORCD=/Users/mike/git/efs/.claude/coord-scripts/orcd
B=${K549_B:-'$HOME/orcd/scratch/efs'}/$RUN   # shared by the hosts: the step files only
STORE=/data1/05/$RUN/store          # STORAGE, on each server host
MNT=/tmp/efs/mounts/$RUN/mnt        # the mount path
PREP='F=$HOME/efs/libfuse/3.18.3; export LD_LIBRARY_PATH=$F/lib PATH=$F/bin:$PATH'
[ "$TR" = tcp ] && PREP="$PREP EFS_TRANSPORT=tcp"

sh1() { "$ORCD" "$1" "$2" < /dev/null; }
N=0
on() { # host, command as typed; runs it from the installed tree
  N=$((N+1)); local h=$1 cmd=$2 out="$B/out/$N" o t=0
  echo "--- [$N] $h\$ $cmd"
  # The screen stays 20 minutes: server.sh leaves efsd in the shell's process group, so closing it would end efsd.
  printf '%s\n' "$PREP" "cd $B/efs && { $cmd; echo rc=\$?; } > $out 2>&1" "sleep 1200" | "$ORCD" "$h" "cat > $B/cmd/$N && screen -dmS $RUN-$N bash $B/cmd/$N"
  while [ $t -lt 40 ]; do o=$(sh1 "$h" "cat $out" 2>/dev/null); grep -q '^rc=' <<<"$o" && break; sleep 5; t=$((t+1)); done
  echo "$o" | grep -v 'striped XFS' | cut -c1-400
  grep -q '^rc=0$' <<<"$o" || echo "!!! [$N] did not end with rc=0"
}

sh1 "$M" "test ! -e $B && mkdir -p $B/out $B/cmd && ln -s $TREES/old $B/efs && mkdir -p $(dirname $MNT) && mkdir $MNT" || { echo STOP setup; exit 1; }
"$ORCD" "$M" "cat > $B/typed_tree.py" < "$(dirname "$0")/typed_tree.py" || exit 1
IP=()
for h in "${S[@]}"; do
  sh1 "$h" "mountpoint -q /data1/05 && test -w /data1/05 && mkdir /data1/05/$RUN && mkdir $STORE" || { echo "STOP slot on $h"; exit 1; }
  IP+=("$(sh1 "$h" "ip -br -4 addr | awk '\$3 ~ /^10\\.1\\./ {print \$3}' | head -1 | cut -d/ -f1")")
done
A1=${IP[0]}:23100 A2=${IP[1]}:23100 A3=${IP[2]}:23100
echo "=== members ${S[*]} at $A1 $A2 $A3; mount $M at $MNT; transport ${TR:-not set (auto)}"

echo "=== 1.0.1: a new cluster, as its guide types it"
on ${S[0]} "./scripts/server.sh init $A1 $STORE"
on ${S[0]} "./scripts/server.sh $A1 $STORE"
on ${S[1]} "./scripts/server.sh $A2 $STORE $A1"
on ${S[2]} "./scripts/server.sh $A3 $STORE $A1"
sleep 20
on $M "./scripts/client.sh $A1 $MNT"
on $M "python3 $B/typed_tree.py write $MNT $B/list.json"

echo "=== the notes' warning: search every server's log before step 1"
for i in 0 1 2; do on ${S[$i]} "grep -c '(K543)' $STORE/log/efsd.log; true"; done
echo "=== step 1: unmount every mount"
on $M "./scripts/client.sh stop $MNT"
echo "=== step 2: stop every server"
for h in "${S[@]}"; do on $h "./scripts/server.sh stop $STORE"; done
for i in 0 1 2; do on ${S[$i]} "cat $STORE/log/efsd.exit"; done
echo "=== step 3: install 1.0.2 (here: the install directory now names the 1.0.2 build)"
sh1 "$M" "ln -sfn $TREES/new $B/efs && readlink $B/efs"
echo "=== step 4: start every server"
on ${S[0]} "./scripts/server.sh $A1 $STORE"
on ${S[1]} "./scripts/server.sh $A2 $STORE"
on ${S[2]} "./scripts/server.sh $A3 $STORE"
echo "=== step 5: mount again (at once, as the notes type it)"
on $M "./scripts/client.sh $A1 $MNT"
on $M "python3 $B/typed_tree.py check $MNT $B/list.json"
on $M "python3 $B/typed_tree.py after $MNT"
for i in 0 1 2; do on ${S[$i]} "grep -hE 'transport |first start on a|unclean stop|recovery uncertain|missing or damaged|INCOMPATIBLE' $STORE/log/efsd.log | cut -c1-200"; done
on $M "grep -h 'efs-fuse: transport ' ${MNT%/*}/efs-fuse-mnt.log; true"
echo "=== after the run: unmount and stop"
on $M "./scripts/client.sh stop $MNT"
for h in "${S[@]}"; do on $h "./scripts/server.sh stop $STORE"; done
echo "=== end; mounts left: $(sh1 "$M" "grep -c -- $RUN /proc/mounts")"
