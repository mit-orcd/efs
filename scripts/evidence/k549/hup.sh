#!/bin/bash
# K549: is an efsd started by scripts/server.sh still there after the terminal that ran server.sh ends? One private member
# per case. Run on a test host: hup.sh TREE RUNDIR CASE PORT [check]
#   TREE: a built tree (1.0.1 or 1.0.2). RUNDIR: a new run directory on the data volume. CASE: tty, notty, setsid,
#   setsidw, kill9 (positive control of the unclean-stop line). Without `check`: init, then start in the case's way.
#   With `check` (a later shell): is it alive, the log's end, what the next start says; then stop it. Nothing is removed.
T=$1 D=$2/$3 A=127.0.0.1:$4 L=$2/$3/log/efsd.log
cd "$T" || exit 1
if [ "${5:-}" != check ]; then
  mkdir "$D" || exit 1
  ./scripts/server.sh init $A "$D" > "$D.init" 2>&1 || { cat "$D.init"; exit 1; }
  case $3 in
    tty)     script -qec "./scripts/server.sh $A $D" /dev/null > "$D.start" ;;
    setsid)  script -qec "setsid ./scripts/server.sh $A $D" /dev/null > "$D.start" ;;
    setsidw) script -qec "setsid -w ./scripts/server.sh $A $D" /dev/null > "$D.start" ;;
    *)       ./scripts/server.sh $A "$D" < /dev/null > "$D.start" 2>&1 ;;
  esac
  echo "$3: start returned rc=$?"
  exit 0
fi
pid=$(cat "$D/log/efsd.pid" 2>/dev/null)
[ "$3" = kill9 ] && { sleep 3; kill -9 "$pid"; sleep 1; }
if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then echo "$3: efsd pid $pid ALIVE"; else echo "$3: efsd pid ${pid:-none} GONE"; fi
echo "$3: log ends: $(tail -n 1 "$L" | cut -c26-170)"
echo "$3: log/efsd.exit: $(head -c 80 "$D/log/efsd.exit" 2>/dev/null | tr '\n' ' ')"
if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then ./scripts/server.sh stop "$D" > /dev/null; fi
N=$(wc -l < "$L")
./scripts/server.sh $A "$D" < /dev/null > /dev/null 2>&1; sleep 8
echo "$3: next start: $(tail -n +$((N+1)) "$L" | grep -E 'recovery uncertain|unclean' | cut -c26-200 | head -1)"
./scripts/server.sh stop "$D" | tail -1
