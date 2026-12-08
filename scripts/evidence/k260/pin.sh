#!/bin/bash
# on the client: format is done; move group 0's leader to node2 and group 2's to node3, print them
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
M=$HOME/k260ab/base/efs-mgmt
# node ids of a formation follow the addresses: node2 is .58 (fcstor004), node3 .67 (fcstor013)
ip=(x 172.16.223.66 172.16.223.58 172.16.223.67 172.16.223.59)
for try in $(seq 20); do
  l=$(timeout 30 $M raft-status ${ip[2]}:1991 2>/dev/null | grep -m1 -o 'leaders .*')
  g0=$(echo "$l" | sed -n 's/.*group0=node\([0-9]*\).*/\1/p'); g2=$(echo "$l" | sed -n 's/.*group2=node\([0-9]*\).*/\1/p')
  [ "$g0" = 2 ] && [ "$g2" = 3 ] && { echo "pinned: $l"; exit 0; }
  [ "${g0:-0}" -gt 0 ] && [ "$g0" != 2 ] && timeout 30 $M raft-step-down ${ip[$g0]}:1991 0 2 >/dev/null 2>&1
  [ "${g2:-0}" -gt 0 ] && [ "$g2" != 3 ] && timeout 30 $M raft-step-down ${ip[$g2]}:1991 2 3 >/dev/null 2>&1
  /bin/sleep 3
done
echo "pin failed: $l"; exit 1
