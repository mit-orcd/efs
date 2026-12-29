#!/bin/bash
# K594 members across hosts: run on each member host; the hosts share $CTL (NFS home).
# members.sh CTL TREES ADDRESS SEED_ADDRESS SLOT "RUN:PORTBASE ..." "IDS"   (RUN is <tree>-<transport>)
# The cell (mounted_cell.py, K594_CTL) asks for a stop or the end by files in $CTL/RUN. Nothing is removed.
ctl=$1 trees=$2 addr=$3 seed=$4 slot=$5 runs=$6 ids=$7
for spec in $runs; do
  run=${spec%:*} base=${spec#*:} tree=$trees-${run%-*} t=${run#*-} d=$ctl/${spec%:*}
  mkdir -p $d $slot/$(basename $ctl)-$run || exit 1
  declare -A pid=()
  for i in $ids; do
    store=$slot/$(basename $ctl)-$run/n$i; mkdir -p $store || exit 1
    a=(--quota 4G --writers 2 --discovery-port 0)
    export EFS_TRANSPORT=$t EFS_RDMA_DEV=mlx5_2
    if [ $i = 1 ]; then
      timeout 60 $tree/tests/faults/efsd --init-cluster $addr:$((base+i)) $store >> $d/n$i.log 2>&1 || exit 1
      $tree/tests/faults/efsd $addr:$((base+i)) $store "${a[@]}" >> $d/n$i.log 2>&1 &
    else
      for _ in $(seq 600); do grep -qs 'raft-host: up' $d/n1.log && break; sleep 1; done
      $tree/tests/faults/efsd --join $seed:$((base+1)) --listen $addr:$((base+i)) $store "${a[@]}" >> $d/n$i.log 2>&1 &
    fi
    pid[$i]=$!; echo "$run member $i pid ${pid[$i]} on $(hostname -s)"
  done
  for _ in $(seq 6000); do   # at most 20 minutes a run, then the members end anyway
    seen=$(ls $d | tr "\n" " ")   # a listing: NFS may cache a name's absence
    for i in $ids; do
      case " $seen " in *" stop$i "*) [[ " $seen " == *" stopped$i "* ]] || { kill -STOP ${pid[$i]}; touch $d/stopped$i; };; esac
      case " $seen " in *" cont$i "*) [[ " $seen " == *" conted$i "* ]] || { kill -CONT ${pid[$i]}; touch $d/conted$i; };; esac
    done
    [[ " $seen " == *" quit "* ]] && break
    sleep 0.2
  done
  for i in $ids; do kill -CONT ${pid[$i]}; kill -TERM ${pid[$i]}; done
  wait
  echo "$run members ended"
done
echo DONE
