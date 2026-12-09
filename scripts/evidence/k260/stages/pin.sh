#!/bin/bash
# on the client, after format: group 0's leader to node2, group 2's to node3 (node ids follow address order)
export EFS_TRANSPORT=${TR:-rdma} EFS_RDMA_DEV=mlx5_2
M=$HOME/k260st/src/efs-mgmt
ip=(x "${@:-}")
[ $# -ge 3 ] || ip=(x 172.16.223.62 172.16.223.63 172.16.223.66 172.16.223.67)
for try in $(seq 20); do
  l=$(timeout 30 $M raft-status ${ip[2]}:1991 2>/dev/null | grep -m1 -o 'leaders .*')
  g0=$(echo "$l" | sed -n 's/.*group0=node\([0-9]*\).*/\1/p'); g2=$(echo "$l" | sed -n 's/.*group2=node\([0-9]*\).*/\1/p')
  [ "$g0" = 2 ] && [ "$g2" = 3 ] && { echo "pinned: $l"; exit 0; }
  [ "${g0:-0}" -gt 0 ] && [ "$g0" != 2 ] && timeout 30 $M raft-step-down ${ip[$g0]}:1991 0 2 >/dev/null 2>&1
  [ "${g2:-0}" -gt 0 ] && [ "$g2" != 3 ] && timeout 30 $M raft-step-down ${ip[$g2]}:1991 2 3 >/dev/null 2>&1
  /bin/sleep 3
done
echo "pin failed: $l"; exit 1
