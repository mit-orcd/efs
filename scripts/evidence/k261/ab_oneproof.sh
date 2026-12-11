#!/bin/bash
# ab_oneproof.sh PAIRS   from the Mac: base (devel 6288972af) and head (+ the one-proof raft_host.c change) alternated.
# ORCD must name the orcd helper. Per run: fresh members of that side on fcstor003-005, raft-mkfs, leaders recorded,
# then a 10 GiB new-file dd and a 10 GiB rewrite through the same plain efs-fuse (base build) on fcstor006.
O=${ORCD:?set ORCD to the orcd helper}
M='~/k261-split-20261209/rdma_member.sh'
ip=(172.16.223.57 172.16.223.58 172.16.223.59)
host=(fcstor003 fcstor004 fcstor005)
for pair in $(seq ${1:-5}); do
  if [ $((pair % 2)) = 1 ]; then sides="base head"; else sides="head base"; fi
  for side in $sides; do
    for h in 0 1 2; do $O ${host[$h]} "$M stop" 2>&1 | grep -v bashrc; done
    $O ${host[0]} "SIDE=$side $M start ${ip[0]}" 2>&1 | grep -v bashrc >/dev/null; sleep 3
    for h in 1 2; do $O ${host[$h]} "SIDE=$side $M start ${ip[$h]} ${ip[0]}" 2>&1 | grep -v bashrc >/dev/null; done
    sleep 6
    $O fcstor006 "cd ~/k261-split-20261209/base; export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2; timeout 60 ./efs-mgmt raft-mkfs ${ip[0]}:21991 | head -n 1; sleep 4; timeout 30 ./efs-mgmt raft-status ${ip[0]}:21991 | grep -m1 -o 'leaders .*'" 2>&1 | grep -v bashrc | sed "s/^/pair=$pair side=$side /"
    for mode in new rewrite; do
      echo "pair=$pair side=$side mode=$mode $($O fcstor006 "CLISIDE=base ~/k261-split-20261209/rdma_fuse.sh r$pair$side$mode $mode" 2>&1 | grep -v bashrc | head -n 3 | cut -c1-200 | tr '\n' ' ')"
    done
  done
done
for h in 0 1 2; do $O ${host[$h]} "$M stop" 2>&1 | grep -v bashrc; done
echo DONE
