#!/bin/bash
# K594 member, one per host, started in its own screen by the orchestrator. Nothing is removed: the store is a new
# directory for this run; a directory that exists is a STOP.
# member.sh BUILD IP PORT SEED(IP:PORT or -) RUN STORE TRANSPORT(tcp|rdma) RDMA_DEV PIDFILE
set -u
B=$1 IP=$2 PORT=$3 SEED=$4 RUN=$5 STORE=$6 TR=$7 DEV=$8 PIDF=$9
[ -x "$B/efsd" ] || { echo "STOP no efsd in $B"; exit 1; }
[ -e "$STORE" ] && { echo "STOP store exists: $STORE"; exit 1; }
mkdir -p "$STORE" || { echo "STOP mkdir $STORE"; exit 1; }
export EFS_TRANSPORT=$TR
[ "$TR" = rdma ] && export EFS_RDMA_DEV=$DEV
echo $$ > "$PIDF"
if [ "$SEED" = - ]; then
  "$B/efsd" --init-cluster "$IP:$PORT" "$STORE" --quota 64G --discovery-port 0 || { echo "STOP init $RUN"; exit 1; }
  exec "$B/efsd" "$IP:$PORT" "$STORE" --quota 64G --discovery-port 0
fi
exec "$B/efsd" --join "$SEED" --listen "$IP:$PORT" "$STORE" --quota 64G --discovery-port 0
