#!/bin/bash
# K531 pair run, driven from the Mac: client fcstor004, members fcstor012 (RDMA, both held alone).
#   pair.sh HEAD_SHA SESSION_ID         DRY=1 pair.sh ... prints every step and touches nothing.
# A step that fails leaves members, screens and holds as they are: look, stop by pid or screen name, release.
# Before it: fcstor012's other users agreed (the tech lead arranges). Stores and run directories are kept.
set -euo pipefail
H=$(git rev-parse --verify "$1^{commit}"); SID=$2
B=99b14b1145ca00720ec252770288ee2acbb11d6c
C=/Users/mike/git/efs/.claude/coord-scripts
CL=fcstor004; MH=fcstor012; RUN=k531p-${H:0:12}
CD=/data1/03/$RUN; MD=/data1/02/$RUN-build; DRIVES=efs/$RUN.drives
PORT=24531
say() { echo "== $*"; }
# DRY=1 prints each command and each script body, and parses the body with bash -n.
on() { local h=$1; shift; if [ "${DRY:-}" != 1 ]; then "$C/orcd" "$h" "$@"; return; fi
  echo "[$h] $*"; case $1 in *"cat > "*) local body; body=$(cat); echo "$body" | sed 's/^/    | /'; echo "$body" | bash -n;; esac; }
mac() { if [ "${DRY:-}" = 1 ]; then echo "[mac] $*"; else "$@"; fi; }
# Wait for a DONE line in a screen job's log: short calls, the job's own timeouts bound it.
wait_for() { local h=$1 f=$2; [ "${DRY:-}" = 1 ] && { echo "[$h] wait for DONE in $f"; return; }
  until "$C/orcd" "$h" "sleep 60; grep -q ^DONE $f"; do "$C/orcd" "$h" "screen -ls | grep -q $RUN || grep -q ^DONE $f" || { "$C/orcd" "$h" "tail -5 $f"; return 1; }; done; }

say "source and holds"
mac "$C/send-src.sh" "$H"
mac "$C/checkout.sh" "$SID" "K531 pair" "K531 base/head rates" "$CL" performance
mac "$C/checkout.sh" "$SID" "K531 pair" "K531 base/head rates, members" "$MH" performance

say "preflight: nothing of the run exists, the slots are mounted, nobody else has mounts or efsd"
NET=${EXPECT_NET:-172.16.223.}
for x in "$CL $CD 03 mlx5_0" "$MH $MD 02 mlx5_2"; do
  set -- $x
  say "$1: RDMA device $4 and the address, printed; anything but ACTIVE and $NET* stops the run"
  on "$1" "test ! -e $2 && mountpoint -q /data1/$3 && test -w /data1/$3 && ! pgrep -x efsd && ! pgrep -x efs-fuse && cat /sys/class/infiniband/$4/ports/1/state | tee /dev/stderr | grep -q ACTIVE && ip -4 -o addr show | awk '\$2 ~ /^ib/ {print \$2, \$4}' | tee /dev/stderr | grep -q ' $NET'"
done
say "$MH slots 02-07: one ls each; an entry of another owner stops the run"
for s in 02 03 04 05 06 07; do
  on $MH "ls -l /data1/$s && test -z \"\$(ls -l /data1/$s | awk -v me=\$USER 'NR>1 && \$3!=me && \$NF!=\"lost+found\"')\""
done

build='git -C $HOME/orcd/scratch/efs/efs-src.git archive'
say "build on the client: base (with the put-stream-full print), head, the load writer"
on $CL "mkdir $CD && cat > $CD/build.sh && screen -dmS $RUN bash $CD/build.sh" <<EOF
set -eu
export EFS_FUSE_PREFIX=\$HOME/efs/libfuse/3.18.3
cd $CD; mkdir base head
$build $B | tar -x -C base
$build $H | tar -x -C head
git -C \$HOME/orcd/scratch/efs/efs-src.git show $H:scripts/evidence/k531/k531_line.patch > line.patch
(cd base && git apply ../line.patch)
for a in base head; do make -C \$a -j24 efs-fuse > build-\$a.log 2>&1; done
gcc -O2 -pthread -o k473_load head/scripts/evidence/k473/k473_load.c
echo DONE > done
EOF
say "build on the member host: efsd and efs-mgmt from base (the change is client only, both arms share the members)"
on $MH "mkdir $MD && cat > $MD/build.sh && screen -dmS $RUN bash $MD/build.sh" <<EOF
set -eu
export EFS_FUSE_PREFIX=\$HOME/efs/libfuse/3.18.3
cd $MD; mkdir base
$build $B | tar -x -C base
git -C \$HOME/orcd/scratch/efs/efs-src.git show $H:scripts/evidence/k531/members.sh > members.sh
make -C base -j24 efsd efs-mgmt > build.log 2>&1
echo DONE > done
EOF
wait_for $CL $CD/done; wait_for $MH $MD/done

say "members up, then the drive sampler (epoch, sectors written on slots 02-07, bytes written by the three efsd)"
IP=$([ "${DRY:-}" = 1 ] && echo MEMBER_IP || "$C/orcd" $MH "ip -4 -o addr show | awk -v n=$NET '\$2 ~ /^ib/ && index(\$4,n)==1 {split(\$4,a,\"/\"); print a[1]; exit}'")
[ -n "$IP" ] || { say "STOP: no member address in $NET*"; exit 1; }
echo "member address $IP"
on $MH "cd $MD && IP=$IP PORT=$PORT T=$MD/base TAG=-p K531_TREE=$MD EFS_RDMA_DEV=mlx5_2 bash members.sh start"
UP=$(date +%s)
on $MH "cat > $MD/drives.sh && screen -dmS $RUN-d bash $MD/drives.sh" <<EOF
devs=\$(for s in 02 03 04 05 06 07; do basename \$(findmnt -no SOURCE /data1/\$s); done)
while :; do
  d=0; for x in \$devs; do d=\$((d + \$(awk -v n=\$x '\$3==n {print \$10}' /proc/diskstats))); done
  e=0; for p in \$(cat $MD/members-p.pids); do e=\$((e + \$(awk '/^write_bytes/ {print \$2}' /proc/\$p/io))); done
  n=0; for i in 0 1 2; do v=\$(grep -o 'put ops=[0-9]*' $MD/efsd\$i-p.log | tail -1); v=\${v##*=}; n=\$((n + \${v:-0})); done
  echo "\$(date +%s.%N) \$d \$e \$n" >> \$HOME/$DRIVES
  sleep 1
done
EOF

say "the cells on the client (about 40 minutes: 4 cells x 5 rounds x 2 arms)"
on $CL "cat > $CD/run.sh && screen -dmS $RUN bash $CD/run.sh" <<EOF
cd $CD
git -C \$HOME/orcd/scratch/efs/efs-src.git show $H:scripts/evidence/k531/pair.py > pair.py
CLUSTER_UP=$UP python3 pair.py $IP:$PORT $CD \$HOME/$DRIVES > results 2>&1
echo "DONE rc=\$?" >> results
EOF
wait_for $CL $CD/results

say "results; members are stopped only after a whole run with no mount left"
on $CL "grep -h '^CELL\|^DRIVES\|^PEAK\|^WALKS\|^VERDICT\|^PERF\|^RUN_DONE\|^DONE' $CD/results"
on $CL "grep -q '^DONE rc=0' $CD/results && ! grep -q efs/mounts/$RUN /proc/mounts" || { say "STOP: run not whole or a mount left; members and holds left as they are"; exit 1; }
say "stop members and sampler, release"
on $MH "screen -S $RUN-d -X quit; cd $MD && K531_TREE=$MD T=$MD/base TAG=-p bash members.sh stop"
for h in $CL $MH; do mac curl -s -H 'Content-Type: application/json' -d "{\"session_id\":\"$SID\",\"host\":\"$h\"}" http://127.0.0.1:8765/api/release; done
