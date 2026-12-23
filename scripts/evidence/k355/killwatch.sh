#!/bin/bash
# Kills member 10.1.223.62 with SIGKILL right after its journal empties (first time after it had records),
# then restarts it with the identical argv. Writes a timeline to ~/k355/out/kill9-<TAG>.txt.
TAG=$1; OUT=~/k355/out/kill9-$TAG.txt; M=10.1.223.62:9301
seen=0; t0=$(date +%s.%N)
for i in $(seq 1 4800); do
  j=$(~/k355/efs-mgmt gc-status $M 2>/dev/null | grep -o 'journal_records=[0-9]*' | cut -d= -f2)
  if [ -n "$j" ]; then
    [ "$j" -gt 0 ] && seen=1
    if [ "$seen" = 1 ] && [ "$j" = 0 ]; then
      pid=$(for p in $(pgrep -x efsd); do tr '\0' ' ' < /proc/$p/cmdline | grep -q "10.1.223.62" && echo $p; done | head -1)
      [ -z "$pid" ] && { echo "no pid" >> $OUT; exit 1; }
      mapfile -d '' argv < /proc/$pid/cmdline
      echo "$(date +%T.%N) journal_records=0 seen; SIGKILL pid $pid" >> $OUT
      kill -9 $pid; sleep 2
      echo "$(date +%T.%N) killed; argv: ${argv[*]}" >> $OUT
      nohup setsid "${argv[@]}" > ~/k355/out/kill9-$TAG.m1b.log 2>&1 < /dev/null &
      sleep 6; echo "$(date +%T.%N) restarted; efsd_on_62=$(for p in $(pgrep -x efsd); do tr '\0' ' ' < /proc/$p/cmdline | grep -q 10.1.223.62 && echo $p; done | wc -l)" >> $OUT
      exit 0
    fi
  fi
  sleep 0.25
done
echo "timeout" >> $OUT
