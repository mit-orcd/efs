#!/bin/bash
# from the machine that holds the ORCD socket: for each run a fresh format, then one 10 GiB dd. argv: runs as NAME:side:mode[:verify]
O=${ORCD:-/Users/mike/git/efs/.claude/coord-scripts/orcd}
M=(fcstor012 fcstor013 fcstor004 fcstor005); IP=(172.16.223.66 172.16.223.67 172.16.223.58 172.16.223.59); C=fcstor006
q() { grep -v "bashrc\|cargo"; return 0; }
for spec in "$@"; do
  IFS=: read -r name side mode verify <<<"$spec"
  for h in "${M[@]}"; do $O $h '~/k260ab/member.sh wipe' 2>&1 | q; [ ${PIPESTATUS[0]} = 0 ] || { echo "STOP wipe $h"; exit 1; }; done
  for i in 0 1 2 3; do
    seed=; [ $i = 0 ] || seed=${IP[0]}:1991
    $O ${M[$i]} "~/k260ab/member.sh start ${IP[$i]} $seed" 2>&1 | q; [ ${PIPESTATUS[0]} = 0 ] || { echo "STOP start ${M[$i]}"; exit 1; }
  done
  $O $C "export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2; sleep 5; timeout 60 ~/k260ab/base/efs-mgmt raft-mkfs ${IP[0]}:1991 >/tmp/k260ab/mkfs.log 2>&1 || { tail -3 /tmp/k260ab/mkfs.log; exit 1; }; ~/k260ab/pin.sh && ~/k260ab/run.sh $name $side $mode $verify" 2>&1 | q
  [ ${PIPESTATUS[0]} = 0 ] || { echo "STOP at $name"; exit 1; }
done
echo ABDONE
