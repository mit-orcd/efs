#!/bin/bash
# member.sh RUN ROLE LISTEN SEED STORES(comma list of /data1/NN/k355-RUN/mI) LOG
# Starts one efsd member in its own screen. Seed: no --join; others: --join SEED --listen LISTEN.
set -u
RUN=$1; ROLE=$2; LISTEN=$3; SEED=$4; STORES=$5; LOG=$6
BIN=${EFSD_BIN:-$HOME/k355/efsd}
mkdir -p "$(dirname "$LOG")"
IFS=, read -ra P <<< "$STORES"
for p in "${P[@]}"; do mkdir -p "$p" || { echo "mkdir failed $p" >&2; exit 3; }; done
if [ "$ROLE" = seed ]; then
  ARGS=("$LISTEN" "$STORES")
else
  ARGS=(--join "$SEED" --listen "$LISTEN" "$STORES")
fi
# The command runs without exec so its exit code is kept in $LOG.rc; screen logs its own output to $LOG.screen.
screen -dmS "k355-$RUN-$LISTEN" -L -Logfile "$LOG.screen" bash -c "$BIN ${ARGS[*]} --quota 4T --discovery-port 0 > $LOG 2>&1; echo \$? > $LOG.rc"
echo "started $ROLE $LISTEN stores=$(echo "$STORES" | tr ',' '\n' | wc -l) log=$LOG"
