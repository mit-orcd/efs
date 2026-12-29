#!/bin/bash
# One member of the three-host wire run, on its own host, in a screen: wire_member.sh CTL ID ADDR:PORT SEED:PORT STORE TRANSPORT
# CTL is the run's directory on the shared home (tree/, logs, flag files). Flags: term<ID> (SIGTERM), up<ID> (start again), quit.
ctl=$1 id=$2 addr=$3 seed=$4 store=$5 t=$6
mkdir -p $store || exit 1
export EFS_TRANSPORT=$t EFS_RDMA_DEV=mlx5_2
E=$ctl/../tree/efsd a=(--quota 40G --writers 2 --discovery-port 0) log=$ctl/n$id.log
say() { echo "$(date -u +%H:%M:%S) member $id $*" >> $ctl/pids.log; }
start() {
  if [ $id = 1 ]; then $E $addr $store "${a[@]}" >> $log 2>&1 & else $E --join $seed --listen $addr $store "${a[@]}" >> $log 2>&1 & fi
  pid=$!; say "pid $pid on $(hostname -s)"
}
if [ $id = 1 ]; then timeout 60 $E --init-cluster $addr $store >> $log 2>&1 || exit 1
else for _ in $(seq 600); do grep -qs 'raft-host: up' $ctl/n1.log && break; sleep 1; done; fi
start
for _ in $(seq 36000); do   # two hours at most
  seen=" $(ls $ctl | tr '\n' ' ') "   # a listing: NFS may cache a name's absence
  [[ $seen == *" quit "* ]] && break
  if [[ $seen == *" term$id "* && $seen != *" termed$id "* ]]; then kill -TERM $pid; wait $pid; say "SIGTERM exit $?"; touch $ctl/termed$id; fi
  if [[ $seen == *" up$id "* && $seen != *" upped$id "* ]]; then start; touch $ctl/upped$id; fi
  sleep 0.2
done
kill -TERM $pid; wait $pid; say "ended exit $?"
