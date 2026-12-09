#!/bin/bash
# from the machine that holds the ORCD socket: each run gets a fresh format. argv: NAME:mode[:verify] ...
O=${ORCD:-/Users/mike/git/efs/.claude/coord-scripts/orcd}
# MEMBERS and ADDRS: three or four, in address order (node ids follow it)
read -ra M <<<"${MEMBERS:-fcstor008 fcstor009 fcstor012 fcstor013}"
read -ra IP <<<"${ADDRS:-172.16.223.62 172.16.223.63 172.16.223.66 172.16.223.67}"
C=${CLIENT:-fcstor007}
q() { grep -v "bashrc\|cargo"; return 0; }
for spec in "$@"; do
  IFS=: read -r name mode verify <<<"$spec"
  for h in "${M[@]}"; do $O $h '~/k260st/member.sh wipe' 2>&1 | q; [ ${PIPESTATUS[0]} = 0 ] || { echo "STOP wipe $h"; exit 1; }; done
  tree=src$(echo "$mode" | sed "s/^[a-z]*//")
  for i in "${!M[@]}"; do
    seed=; [ $i = 0 ] || seed=${IP[0]}:1991
    $O ${M[$i]} "TR=${TR:-rdma} TREE=$tree QUOTA=${QUOTA:-35000000000000} ~/k260st/member.sh start ${IP[$i]} $seed" 2>&1 | q; [ ${PIPESTATUS[0]} = 0 ] || { echo "STOP start ${M[$i]}"; exit 1; }
  done
  $O $C "export TR=${TR:-rdma} EFS_TRANSPORT=${TR:-rdma} EFS_RDMA_DEV=mlx5_2; sleep 5; timeout 60 ~/k260st/src/efs-mgmt raft-mkfs ${IP[0]}:1991 >/tmp/k260st/mkfs.log 2>&1 || { tail -3 /tmp/k260st/mkfs.log; exit 1; }; ~/k260st/pin.sh ${IP[*]} && SEED=${IP[0]}:1991 ONLY=${ONLY:-} PASSES=${PASSES:-} ~/k260st/${RUNNER:-run.sh} $name $mode $verify" 2>&1 | q
  [ ${PIPESTATUS[0]} = 0 ] || { echo "STOP at $name"; exit 1; }
  for h in "${M[@]}"; do $O $h 'p=$(cut -d" " -f1 /tmp/k260st.pid); echo "member $(hostname -s): $(grep -E "^Vm(HWM|Pin)" /proc/$p/status | tr -s " \t" " " | tr "\n" " ")conns=$(ss -tnH state established "( sport = :1991 )" | wc -l)"' 2>&1 | q; done
done
echo ALLDONE
