#!/bin/bash
# 104-level2-rows.sh RUNDIR LIST: run each "name|command" line of LIST in the current tree, once, in order.
# RUNDIR/times.txt gets "<epoch> start|end <name> <host>" (run_table.py's form), RUNDIR/rc.txt "name rc".
# rc is not the verdict: PASS, FAIL or NOTRUN is read from RUNDIR/<name>.log.
set -u
RUN=$1 LIST=$2 H=$(hostname -s)
mkdir -p "$RUN" || exit 2
while IFS='|' read -r name cmd; do
    case $name in ''|'#'*) continue ;; esac
    echo "$(date +%s) start $name $H" >>"$RUN/times.txt"
    rc=0; timeout "${ROW_LIMIT:-1800}" bash -c "$cmd" </dev/null >"$RUN/$name.log" 2>&1 || rc=$?
    echo "$(date +%s) end $name $H" >>"$RUN/times.txt"
    echo "$name $rc" | tee -a "$RUN/rc.txt"
done <"$LIST"
echo ROWSDONE
